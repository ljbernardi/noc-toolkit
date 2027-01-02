"""1.11: rotação da chave de sessão, limite por endpoint, backup re-encrypt e bloqueio de S3 por http://."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.core import backup_crypt as bc  # noqa: E402
from noc_toolkit.core import backup_remote as brem  # noqa: E402
from noc_toolkit.web import sessionkey  # noqa: E402
from noc_toolkit.web.ratelimit import RateLimiter, parse_rate  # noqa: E402
from noc_toolkit.web.shared import Shared  # noqa: E402
from test_web import ADMIN_PW, inst, login, post  # noqa: E402,F401

PW = "senha-de-teste-123"


# ------------------------------------------------------------------ chave de sessão
class _App:
    def __init__(self):
        self.secret_key = None
        self.config = {}


def _age(path: Path, days: float) -> None:
    t = time.time() - days * 86400
    os.utime(path, (t, t))


def test_session_key_rotates_and_keeps_previous_as_fallback(tmp_path):
    sk = sessionkey.SessionKeys(tmp_path, rotation_days=30, session_hours=8)
    app = _App()
    sk.apply(app)
    k1 = app.secret_key
    assert len(k1) >= 32 and app.config["SECRET_KEY_FALLBACKS"] == []
    assert oct((tmp_path / sessionkey.CURRENT).stat().st_mode & 0o777) == "0o600"
    assert not sk.tick(app, now=time.time() + 1000)         # dentro do prazo: nada
    _age(tmp_path / sessionkey.CURRENT, 31)
    sk._checked = 0
    assert sk.tick(app)                                      # venceu: troca
    assert app.secret_key != k1 and app.config["SECRET_KEY_FALLBACKS"] == [k1]
    assert (tmp_path / sessionkey.PREVIOUS).read_bytes() == k1
    # passado o session_hours, a anterior deixa de ser aceita
    _age(tmp_path / sessionkey.PREVIOUS, 1)
    sk._checked = 0
    sk.tick(app)
    assert app.config["SECRET_KEY_FALLBACKS"] == []


def test_session_key_rotation_disabled_and_other_process(tmp_path):
    off = sessionkey.SessionKeys(tmp_path, rotation_days=0)
    app = _App()
    off.apply(app)
    _age(tmp_path / sessionkey.CURRENT, 400)
    off._checked = 0
    assert not off.tick(app) and off.next_rotation() is None
    # outro processo trocou: este relê na próxima conferência, sem trocar de novo
    other = sessionkey.SessionKeys(tmp_path, rotation_days=30)
    assert other.rotate(force=True)
    off._checked = 0
    off.tick(app)
    assert app.secret_key == (tmp_path / sessionkey.CURRENT).read_bytes()
    assert off.drop_all() and not (tmp_path / sessionkey.CURRENT).exists()


def test_panel_rotation_keeps_users_logged_in(inst):
    root, app = inst
    c = login(app)
    assert c.get("/").status_code == 200
    _age(root / "state" / "web_secret.key", 45)
    found = [cell.cell_contents.skeys for f in app.before_request_funcs[None] for cell in (f.__closure__ or ())
             if isinstance(cell.cell_contents, Shared)]
    assert found
    found[0]._checked = 0                                # força a próxima conferência
    old = (root / "state" / "web_secret.key").read_bytes()
    assert c.get("/").status_code == 200                 # este pedido troca a chave e o cookie antigo vale
    assert (root / "state" / "web_secret.key").read_bytes() != old
    assert (root / "state" / "web_secret.prev.key").read_bytes() == old
    assert c.get("/equipamentos").status_code == 200     # cookie reassinado com a nova
    assert "chave-sessao-rotacionada" in (root / "logs" / "web-audit.log").read_text()


def test_restore_drops_both_session_keys(tmp_path):
    from noc_toolkit.core import backup as bk
    (tmp_path / "web_secret.key").write_bytes(b"x" * 48)
    (tmp_path / "web_secret.prev.key").write_bytes(b"y" * 48)
    assert bk.rotate_session_key(tmp_path)
    assert not (tmp_path / "web_secret.key").exists() and not (tmp_path / "web_secret.prev.key").exists()
    assert {"web_secret.prev.key", ".web_secret.lock"} <= bk.STATE_SKIP


# ------------------------------------------------------------------ limite por endpoint
def test_parse_rate():
    assert parse_rate("10/min") == (10, 60.0) and parse_rate("5/30s") == (5, 30.0) and parse_rate("100/h") == (100, 3600.0)
    assert parse_rate(0) is None and parse_rate("off") is None
    for bad in ("10", "x/min", "0/min", "10/dia"):
        with pytest.raises(ValueError):
            parse_rate(bad)


def test_rate_limiter_per_endpoint_method_and_user():
    rl = RateLimiter({"default": "3/min", "endpoints": {"runs:POST": "2/min", "marks_state": "off"}})
    t = 1000.0
    assert [rl.hit("runs", "POST", "u:a", t)[0] for _ in range(3)] == [True, True, False]
    assert rl.hit("runs", "POST", "u:b", t)[0]                         # outro usuário: conta própria
    assert all(rl.hit("runs", "GET", "u:a", t)[0] for _ in range(3))   # GET cai no padrão (3/min)
    assert not rl.hit("runs", "GET", "u:a", t)[0]
    ok, wait, rule = rl.hit("runs", "POST", "u:a", t + 30)
    assert not ok and 1 <= wait <= 31 and rule == "runs:POST"
    assert rl.hit("runs", "POST", "u:a", t + 61)[0]                    # janela passou
    assert all(rl.hit("marks_state", "GET", "u:a", t)[0] for _ in range(50))   # desligado
    assert all(rl.hit("health", "GET", "ip:x", t)[0] for _ in range(500))      # isento
    assert RateLimiter({"default": "abc"}).default == (120, 60.0)              # inválido: padrão


def test_panel_rate_limit_429_with_retry_after(inst):
    root, app = inst
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\nweb:\n  rate_limit:\n    endpoints:\n      marks_state: 3/min\n"
                   "      login:POST: 4/min\n")
    c = login(app)
    codes = [c.get("/tratativas/estado", headers={"Accept": "application/json"}).status_code for _ in range(4)]
    assert 429 not in codes[:3] and codes[3] == 429           # conta todo pedido (até os inválidos)
    r = c.get("/tratativas/estado", headers={"Accept": "application/json"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1 and r.is_json and not r.json["ok"]
    assert c.get("/equipamentos").status_code == 200                   # outro endpoint não é afetado
    assert (root / "logs" / "web-audit.log").read_text().count("limite-requisicoes") == 1   # uma vez por janela
    # login por IP: já houve 1 POST (o login acima); mais 3 passam, o 5º é recusado
    from test_web import tok
    anon = app.test_client()
    st = [anon.post("/login", data={"csrf": tok(anon.get("/login")), "user": "x", "password": "y"}).status_code
          for _ in range(4)]
    assert st[-1] == 429 and "muitos pedidos" in anon.post("/login", data={}).get_data(as_text=True)


# ------------------------------------------------------------------ backup re-encrypt
def _old_enc(tmp_path: Path, data: bytes = b"conteudo do backup " * 5000) -> tuple[Path, bytes]:
    src = tmp_path / "noc-toolkit-backup_20261201_100000.tar.gz"
    src.write_bytes(data)
    dst = tmp_path / (src.name + ".enc")
    bc.encrypt_file(src, dst, PW, params=(15, 8, 1))      # como até a 1.10
    src.unlink()
    return dst, data


def test_reencrypt_upgrades_params_without_plaintext_on_disk(tmp_path):
    enc, data = _old_enc(tmp_path)
    mtime = enc.stat().st_mtime
    assert bc.params_of(enc) == (15, 8, 1) and bc.outdated(enc)
    bc.reencrypt_file(enc, PW)
    assert bc.params_of(enc) == bc.CURRENT_PARAMS and not bc.outdated(enc)
    assert abs(enc.stat().st_mtime - mtime) < 1 and oct(enc.stat().st_mode & 0o777) == "0o600"
    assert sorted(p.name for p in tmp_path.iterdir()) == [enc.name]          # nada em claro nem temporário
    out = tmp_path / "x.tar.gz"
    bc.decrypt_file(enc, out, PW)
    assert out.read_bytes() == data


def test_reencrypt_wrong_password_or_tampered_keeps_original(tmp_path):
    enc, _ = _old_enc(tmp_path)
    before = enc.read_bytes()
    with pytest.raises(bc.CryptError):
        bc.reencrypt_file(enc, "senha-errada-1234")
    assert enc.read_bytes() == before
    raw = bytearray(before)
    raw[len(raw) // 2] ^= 1
    enc.write_bytes(bytes(raw))
    with pytest.raises(bc.CryptError):
        bc.reencrypt_file(enc, PW)
    assert enc.read_bytes() == bytes(raw) and sorted(p.name for p in tmp_path.iterdir()) == [enc.name]


def test_reencrypt_new_password(tmp_path):
    enc, data = _old_enc(tmp_path)
    bc.reencrypt_file(enc, PW, new_password="outra-senha-forte-9")
    out = tmp_path / "y.tar.gz"
    with pytest.raises(bc.CryptError):
        bc.decrypt_file(enc, out, PW)
    bc.decrypt_file(enc, out, "outra-senha-forte-9")
    assert out.read_bytes() == data


def test_cli_backup_reencrypt(tmp_path, monkeypatch, capsys):
    import shutil

    from noc_toolkit import cli
    root = Path(__file__).resolve().parents[1]
    (tmp_path / "config").mkdir()
    (tmp_path / "inventory").mkdir()
    shutil.copy2(root / "config" / "settings.example.yaml", tmp_path / "config" / "settings.yaml")
    shutil.copy2(root / "inventory" / "devices.example.yaml", tmp_path / "inventory" / "devices.yaml")
    bdir = tmp_path / "state" / "backups"
    bdir.mkdir(parents=True)
    old, _ = _old_enc(bdir)
    new_src = bdir / "noc-toolkit-backup_20261210_100000.tar.gz"
    new_src.write_bytes(b"novo")
    bc.encrypt_file(new_src, bdir / (new_src.name + ".enc"), PW)
    new_src.unlink()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(bc.PASSWORD_ENV, PW)
    assert cli.main(["backup", "re-encrypt", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert f"regravar {old.name}" in out and "já atual" in out and bc.params_of(old) == (15, 8, 1)
    assert cli.main(["backup", "re-encrypt"]) == 0
    assert bc.params_of(old) == bc.CURRENT_PARAMS
    assert "backup-recifrado" in (tmp_path / "logs" / "web-audit.log").read_text()
    assert cli.main(["backup", "re-encrypt"]) == 0 and "Nada para regravar" in capsys.readouterr().out
    monkeypatch.setenv(bc.PASSWORD_ENV, "senha-errada-xyz")
    assert cli.main(["backup", "re-encrypt", "--force", old.name]) != 0


# ------------------------------------------------------------------ S3 por http://
def _s3(**kw):
    return brem.config({"backup": {"remote": {"enabled": True, "protocol": "s3", "bucket": "b",
                                              "endpoint": "http://minio.lab:9000", **kw}}})


ENV = {brem.S3_ACCESS_ENV: "AKIA", brem.S3_SECRET_ENV: "SEGREDO"}


def test_s3_http_blocked_by_default():
    cfg = _s3()
    assert not cfg["allow_http"] and brem.http_blocked(cfg)
    assert any("bloqueado" in p for p in brem.problems(cfg, ENV))
    with pytest.raises(brem.RemoteError, match="bloqueado"):
        brem._s3_base(cfg)
    lab = _s3(allow_http=True)
    assert not brem.http_blocked(lab) and not brem.problems(lab, ENV)
    assert any("laboratório" in w for w in brem.warnings(lab, ENV))
    assert not brem.http_blocked(_s3(endpoint="https://s3.exemplo"))


def test_s3_does_not_follow_redirects(monkeypatch):
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(301)
            self.send_header("Location", "http://evil.example/roubar")
            self.end_headers()
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg = _s3(endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http=True)
        with pytest.raises(brem.RemoteError, match="301"):
            brem._s3_request(cfg, ENV, "GET", "x")
    finally:
        srv.shutdown()


def test_panel_refuses_http_endpoint_without_flag(inst):
    root, app = inst
    c = login(app)
    post(c, "/backup/externo", enabled="1", protocol="s3", bucket="bkt", region="sa-east-1",
         endpoint="http://minio.lab:9000", s3_access="AKIA", s3_secret="SEGREDO")
    assert "minio.lab" not in (root / "config" / "settings.yaml").read_text()
    post(c, "/backup/externo", enabled="1", protocol="s3", bucket="bkt", region="sa-east-1",
         endpoint="http://minio.lab:9000", allow_http="1", s3_access="AKIA", s3_secret="SEGREDO")
    txt = (root / "config" / "settings.yaml").read_text()
    assert "minio.lab" in txt and "allow_http: true" in txt


def test_old_cookie_accepted_after_rotation_by_other_process(inst):
    """Cookie assinado com a chave anterior continua valendo (SECRET_KEY_FALLBACKS) até session_hours depois."""
    root, app = inst
    c = login(app)
    found = [cell.cell_contents.skeys for f in app.before_request_funcs[None] for cell in (f.__closure__ or ())
             if isinstance(cell.cell_contents, Shared)]
    sessionkey.SessionKeys(root / "state", 30).rotate(force=True)     # "outro processo" troca a chave
    found[0]._checked = 0
    app.test_client().get("/login")                 # um pedido qualquer: este processo relê (nova + anterior)
    assert app.config["SECRET_KEY_FALLBACKS"]
    assert c.get("/equipamentos").status_code == 200    # cookie antigo aceito pela anterior
    # sem a anterior (prazo vencido), o mesmo cookie antigo não vale mais
    c2 = login(app)
    old_cookie = c2.get_cookie("noc_session").value
    sessionkey.SessionKeys(root / "state", 30).rotate(force=True)
    sessionkey.SessionKeys(root / "state", 30).rotate(force=True)    # duas trocas: a do cookie saiu
    found[0]._checked = 0
    app.test_client().get("/login")
    c3 = app.test_client()
    c3.set_cookie("noc_session", old_cookie)
    r = c3.get("/equipamentos")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
