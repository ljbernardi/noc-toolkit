"""Instalação falsa do painel web para os testes: fixture inst (pasta temporária, crontab falso, sem rede), login e envio
de formulários."""
import os
import re
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.web.app import create_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ADMIN_PW = "Chave-Forte-123"
READ_PW = "Outra-Chave-456"
HK_STARTED: list = []
CLOCK = [0]


@pytest.fixture()
def inst(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "inventory").mkdir()
    shutil.copy2(ROOT / "config" / "settings.example.yaml", tmp_path / "config" / "settings.yaml")
    shutil.copy2(ROOT / "inventory" / "devices.example.yaml", tmp_path / "inventory" / "devices.yaml")
    # crontab falso: guarda em arquivo
    binp = tmp_path / "bin"
    binp.mkdir()
    ct = tmp_path / "crontab.txt"
    (binp / "crontab").write_text(
        f'#!/bin/sh\nif [ "$1" = "-l" ]; then [ -f {ct} ] && cat {ct} || {{ echo "no crontab for x" >&2; exit 1; }}; '
        f'else cat > {ct}; fi\n')
    (binp / "crontab").chmod(0o755)
    monkeypatch.setenv("PATH", f"{binp}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))       # known_hosts do teste, não o do usuário
    from noc_toolkit.web import geo as _geo                    # nada de rede nos testes
    monkeypatch.setattr(_geo, "_fetch_bytes", lambda url, t: (_ for _ in ()).throw(OSError("sem rede no teste")))
    app = create_app(tmp_path, Path("config/settings.yaml"), Path("inventory/devices.yaml"))
    app.config["TESTING"] = True
    users = app.extensions["noc"]["users"]
    users.add("admin", ADMIN_PW, "admin")
    users.add("leitor", READ_PW, "leitura")
    from noc_toolkit.web import totp
    real = time.time
    CLOCK[0] = 0
    monkeypatch.setattr(totp.time, "time", lambda: real() + CLOCK[0])
    enroll(users, "admin")
    # busca de host keys: não sai para a rede nos testes — só registra o pedido
    jm = app.extensions["noc"]["jobs"]
    orig = jm.start
    HK_STARTED.clear()

    def fake_start(args, user, label):
        if args and args[0] == "hostkeys":
            HK_STARTED.append(list(args))
            return orig(["list-modules"], user, label)
        return orig(args, user, label)
    monkeypatch.setattr(jm, "start", fake_start)
    return tmp_path, app


def enroll(users, name):
    from noc_toolkit.web import totp
    sec = users.totp_begin(name)
    return users.totp_confirm(name, totp.code_at(sec, totp.current_step()))


def next_code(users, name):
    """Avança o relógio do TOTP 30 s e devolve o código atual (o mesmo código não vale duas vezes)."""
    from noc_toolkit.web import totp
    CLOCK[0] += totp.PERIOD
    return totp.code_at(users._load()["users"][name]["totp_secret"], totp.current_step())


def tok(r) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', r.get_data(as_text=True)).group(1)


def login(app, user="admin", pw=ADMIN_PW):
    c = app.test_client()
    r = c.get("/login")
    r = c.post("/login", data={"csrf": tok(r), "user": user, "password": pw})
    assert r.status_code == 302, r.get_data(as_text=True)[:300]
    if r.headers["Location"].endswith("/2fa"):
        users = app.extensions["noc"]["users"]
        r = c.post("/2fa", data={"csrf": tok(c.get("/2fa")), "code": next_code(users, user)})
        assert r.status_code == 302, r.get_data(as_text=True)[:300]
    c.csrf = tok(c.get("/conta"))
    return c


def post(c, url, **data):
    data.setdefault("csrf", c.csrf)
    return c.post(url, data=data)


def _report(rep, name, h1, status="critical", summary="3 ocorrência(s)", tags="", filters="", counts=""):
    metas = (f'<meta name="noc-tags" content="{tags}">' if tags else "") + \
            (f'<meta name="noc-filters" content="{filters}">' if filters else "") + \
            (f'<meta name="noc-counts" content="{counts}">' if counts else "")
    (rep / name).write_text(f'<html><head>{metas}</head><body><h1>{h1}</h1>'
                            f'<div class="banner {status}">Status geral: X — {summary}</div></body></html>')
