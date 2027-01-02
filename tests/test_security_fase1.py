"""Fase 1 de segurança: (1) texto do usuário nunca vira linha de comando no crontab; (2) a chave das sessões do
painel nunca vai no backup e é trocada na restauração."""
import io
import json
import tarfile
from pathlib import Path

import pytest
from test_web import inst  # noqa: F401 — fixture do painel

from noc_toolkit.core import backup as bk
from noc_toolkit.core.schedule import crontab, one_line, parse_jobs
from noc_toolkit.web import cronblock

EVIL = ["ok\n* * * * * touch /tmp/PWNED #", "ok\r* * * * * touch /tmp/PWNED", "a\x0b* * * * * x", "a\x0cb",
        "a\x85b", "a\u2028* * * * * x", "a\x1c* * * * * x"]


@pytest.mark.parametrize("desc", EVIL)
def test_schedule_description_cannot_break_crontab(desc):
    jobs = parse_jobs({"jobs": [{"name": "x1", "modules": ["system"], "at": "03:00", "tags": ["borda"],
                                 "description": desc}]}, ["system"])
    assert "\n" not in jobs[0].description and not any(ord(c) < 32 for c in jobs[0].description)
    text = crontab(jobs, Path("/opt/x"), "/opt/x/.venv/bin/noc-toolkit", Path("/opt/x/config/schedule.yaml"))
    cmd_lines = [ln for ln in text.split("\n") if ln.strip() and not ln.startswith("#")]
    assert len(cmd_lines) == 1 and "PWNED" not in cmd_lines[0] and cmd_lines[0].startswith("0 3 * * *")
    cronblock.check_block(text)                     # e o bloco passa na última barreira


def test_cronblock_rejects_foreign_lines_and_control_chars():
    with pytest.raises(RuntimeError, match="linha inesperada"):
        cronblock.replace_block("", "# ok\n* * * * * touch /tmp/x")
    with pytest.raises(RuntimeError, match="caractere de controle"):
        cronblock.replace_block("", "# ok\r* * * * * cd /x && y")
    out = cronblock.replace_block("1 2 * * * do-usuario\n", "# comentário\n0 3 * * * cd /opt/x && run")
    assert out.startswith("1 2 * * * do-usuario") and "0 3 * * * cd /opt/x && run" in out


def test_one_line():
    assert one_line("a\n\tb\r\x00c  d\u2029e") == "a b c d e"
    assert len(one_line("x" * 500)) == 120


def test_panel_schedule_description_injection_blocked(inst):
    import test_web as tw
    root, app = inst
    c = tw.login(app)
    tw.post(c, "/agendas/nova", name="x1", modules="system", mode="at", at="03:00", tags="borda", enabled="1",
            description="ok\n* * * * * touch /tmp/PWNED_BY_DESC #")
    assert "PWNED_BY_DESC" in (root / "config" / "schedule.yaml").read_text()       # texto fica, numa linha só
    assert "\\n" not in (root / "config" / "schedule.yaml").read_text()
    tw.post(c, "/agendas/instalar")
    ct = (root / "crontab.txt").read_text()
    assert not [ln for ln in ct.splitlines() if "PWNED" in ln and not ln.startswith("#")]


# ------------------------------------------------------------------------------------------------- chave de sessão
def _inst(tmp_path):
    root = tmp_path / "inst"
    (root / "config").mkdir(parents=True)
    (root / "inventory").mkdir()
    (root / "config" / "settings.yaml").write_text("general: {}\n")
    (root / "inventory" / "devices.yaml").write_text("devices: []\n")
    st = root / "state"
    st.mkdir()
    (st / bk.SESSION_KEY).write_bytes(b"K" * 48)
    (st / "web_users.json").write_text("{}")
    return root, st, root / "logs"


def test_session_key_never_in_backup(tmp_path):
    root, st, logs = _inst(tmp_path)
    f = bk.create(root, st, logs, None, "t")
    with tarfile.open(f, "r:gz") as tar:
        names = tar.getnames()
        man = json.loads(tar.extractfile("MANIFEST.json").read())
    assert "state/web_users.json" in names and f"state/{bk.SESSION_KEY}" not in names
    assert f"state/{bk.SESSION_KEY}" not in man["files"]


def test_restore_ignores_old_key_and_rotates(tmp_path):
    root, st, logs = _inst(tmp_path)
    good = bk.create(root, st, logs, None, "t", label="base")
    # backup antigo (de antes da correção), com a chave dentro: monta um igual acrescentando o arquivo
    old = bk.backup_dir(st) / "noc-toolkit-backup_20261201_000000_antigo.tar.gz"
    leaked = b"L" * 48
    with tarfile.open(good, "r:gz") as src, tarfile.open(old, "w:gz") as dst:
        man = json.loads(src.extractfile("MANIFEST.json").read())
        import hashlib
        man["files"][f"state/{bk.SESSION_KEY}"] = {"sha256": hashlib.sha256(leaked).hexdigest(), "size": 48}
        data = json.dumps(man).encode()
        ti = tarfile.TarInfo("MANIFEST.json")
        ti.size = len(data)
        dst.addfile(ti, io.BytesIO(data))
        for m in src:
            if m.name != "MANIFEST.json":
                dst.addfile(m, src.extractfile(m))
        ti = tarfile.TarInfo(f"state/{bk.SESSION_KEY}")
        ti.size = 48
        dst.addfile(ti, io.BytesIO(leaked))
    res = bk.restore(old, root, st, None)
    assert f"state/{bk.SESSION_KEY}" in res["skipped"] and res["session_key_rotated"] is True
    assert not (st / bk.SESSION_KEY).exists()                      # o painel gera outra ao reiniciar
    assert bk.rotate_session_key(st) is False


def test_cli_rotate_key(tmp_path, monkeypatch, capsys):
    from noc_toolkit.cli import main
    root, st, logs = _inst(tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert main(["web-user", "rotate-key"]) == 0
    assert "Chave das sessões apagada" in capsys.readouterr().out and not (st / bk.SESSION_KEY).exists()
    assert "chave-sessao-trocada" in (logs / "web-audit.log").read_text()


def test_panel_key_permissions_fixed(tmp_path):
    import os
    from noc_toolkit.web.common import _secret_key
    p = tmp_path / "k"
    p.write_bytes(b"x" * 48)
    os.chmod(p, 0o644)
    assert _secret_key(p) == b"x" * 48 and (p.stat().st_mode & 0o777) == 0o600


# ------------------------------------------------------------------------------------------------- itens 3 e 4
@pytest.mark.parametrize("cmd", ["display version\rreboot", "display version\r", "show ver\x0bx", "show ver\tx",
                                 "show ver\x0cx", "show ver\x85x", "show ver\u2028reload", "show ver\x03",
                                 "display version\x00", "show ver\x7f"])
def test_read_only_guard_rejects_control_chars(cmd):
    from noc_toolkit.core.connection import UnsafeCommandError, assert_read_only
    with pytest.raises(UnsafeCommandError):
        assert_read_only(cmd)


@pytest.mark.parametrize("cmd", ["display version", "show bgp summary", "display ip interface brief | include Up",
                                 "show ospf neighbor extensive | display xml", "dir flash:", "compare configuration",
                                 "display current-configuration | include sysname  "])
def test_read_only_guard_still_accepts_normal(cmd):
    from noc_toolkit.core.connection import assert_read_only
    assert_read_only(cmd)


def test_generated_encryption_password_never_in_cookie(inst):
    import re as _re
    import test_web as tw
    root, app = inst
    c = tw.login(app)
    r = tw.post(c, "/backup/externo/senha-cifra", action="gerar", password=tw.ADMIN_PW)
    ser = app.session_interface.get_signing_serializer(app)
    cookies = [h for k, h in r.headers.items() if k.lower() == "set-cookie"]
    page = c.get("/backup").get_data(as_text=True)
    pw = _re.search(r'<span class="mono" style="user-select:all">([^<]+)</span>', page).group(1)
    for h in cookies:
        val = h.split(";", 1)[0].split("=", 1)[1]
        assert pw not in json.dumps(ser.loads(val))
    assert pw not in c.get("/backup").get_data(as_text=True)                # uma vez só
    # outro administrador com o código não vê
    app.extensions["noc"]["users"].add("admin2", "Outro-Admin-pw-123", "admin")
    tw.enroll(app.extensions["noc"]["users"], "admin2")
    c2 = tw.login(app, "admin2", "Outro-Admin-pw-123")
    tw.post(c, "/backup/externo/senha-cifra", action="gerar", password=tw.ADMIN_PW)
    with c.session_transaction() as s1:
        tok = s1.get("bk_newpw_tok")
    with c2.session_transaction() as s2:
        s2["bk_newpw_tok"] = tok
    assert "user-select:all" not in c2.get("/backup").get_data(as_text=True)
