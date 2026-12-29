"""Fase 2 de segurança: HTTPS (cookie Secure automático, HSTS, aviso), sessão revogável, telas de configuração só
para administradores, CSV sem fórmula e criptografia automática no envio externo."""
import re

import pytest
from test_web import ADMIN_PW, READ_PW, inst, login, post, tok  # noqa: F401

from noc_toolkit.core import backup_remote as brem
from noc_toolkit.core.utils import csv_cell


def _cookie_headers(r):
    return [v for k, v in r.headers.items() if k.lower() == "set-cookie" and v.startswith(("noc_session=", "noc_session_https="))]


def test_cookie_secure_auto_and_hsts(inst):
    _, app = inst
    c = app.test_client()
    r = c.get("/login")
    assert all("Secure" not in h for h in _cookie_headers(r)) and "Strict-Transport-Security" not in r.headers
    cs = app.test_client()
    r = cs.get("/login", base_url="https://painel.exemplo")
    assert _cookie_headers(r) and all("Secure" in h for h in _cookie_headers(r))
    assert r.headers["Strict-Transport-Security"] == "max-age=31536000"
    # atrás do nginx: X-Forwarded-Proto https vindo do loopback conta como HTTPS
    r = app.test_client().get("/login", headers={"X-Forwarded-Proto": "https"})
    assert all("Secure" in h for h in _cookie_headers(r))


def _as_host(app, client, host):
    other = app.test_client()
    other.set_cookie("noc_session", client.get_cookie("noc_session").value, domain=host)
    return other


def test_http_notice_for_admin_only(inst):
    _, app = inst
    c = login(app)
    assert "Painel acessado sem HTTPS" not in c.get("/").get_data(as_text=True)      # localhost: sem aviso
    remote = _as_host(app, c, "172.16.0.57")
    assert "Painel acessado sem HTTPS" in remote.get("/", base_url="http://172.16.0.57").get_data(as_text=True)
    remote.set_cookie("noc_session_https", c.get_cookie("noc_session").value, domain="172.16.0.57")
    page = remote.get("/", base_url="http://172.16.0.57", headers={"X-Forwarded-Proto": "https"}).get_data(as_text=True)
    assert "Sair" in page and "Painel acessado sem HTTPS" not in page
    leitor = _as_host(app, login(app, "leitor", READ_PW), "172.16.0.57")
    assert "Painel acessado sem HTTPS" not in leitor.get("/", base_url="http://172.16.0.57").get_data(as_text=True)


def test_http_and_https_sessions_side_by_side(inst):
    """Mesmo navegador e endereço: o cookie Secure do HTTPS não pode impedir o login por HTTP."""
    _, app = inst
    names = {}
    for proto in ("https", "http"):
        r = app.test_client().get("/login", headers={"X-Forwarded-Proto": proto})
        (cookie,) = _cookie_headers(r)
        names[proto] = cookie.split("=", 1)[0]
        assert ("Secure" in cookie) == (proto == "https")
    assert names == {"https": "noc_session_https", "http": "noc_session"}


def test_forwarded_proto_only_from_trusted_peer(inst):
    _, app = inst
    h = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "falso.exemplo"}
    r = app.test_client().get("/login", headers=h, environ_base={"REMOTE_ADDR": "203.0.113.9"})
    assert all("Secure" not in x for x in _cookie_headers(r)) and "Strict-Transport-Security" not in r.headers


def test_waitress_keeps_forwarded_proto(inst, monkeypatch):
    """Com o servidor de verdade e as opções do "noc-toolkit web": o test_client não passa pelo waitress."""
    import threading
    import urllib.request

    import waitress

    from noc_toolkit.cli import main
    root, app = inst
    got = {}
    monkeypatch.setattr(waitress, "serve", lambda app, **kw: got.update(kw))
    monkeypatch.chdir(root)
    assert main(["web"]) == 0
    srv = waitress.create_server(app, **{**got, "host": "127.0.0.1", "port": 0})
    threading.Thread(target=srv.run, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for proto in ("https", "http"):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.effective_port}/login", headers={
                "X-Forwarded-Proto": proto, "X-Forwarded-For": "10.0.0.5", "X-Forwarded-Host": "homologacao.internal"})
            with opener.open(req, timeout=10) as r:
                assert ("Strict-Transport-Security" in r.headers) == (proto == "https")
                assert ("Secure" in r.headers["Set-Cookie"]) == (proto == "https")
    finally:
        srv.close()


def test_logout_revokes_copied_cookie(inst):
    _, app = inst
    c = login(app)
    cookie = c.get_cookie("noc_session").value
    thief = app.test_client()
    thief.set_cookie("noc_session", cookie)
    assert thief.get("/equipamentos").status_code == 200                 # o cookie copiado funcionava
    post(c, "/logout")
    r = thief.get("/equipamentos")
    assert r.status_code == 302 and "/login" in r.headers["Location"]       # depois do Sair, não vale mais


def test_end_other_sessions(inst):
    root, app = inst
    a = login(app)
    b = login(app)
    page = a.get("/conta").get_data(as_text=True)
    assert "Sessões abertas" in page and page.count("<tr><td class=\"nw small\">") >= 2
    post(a, "/conta", action="encerrar-outras")
    assert b.get("/equipamentos").status_code == 302
    assert a.get("/equipamentos").status_code == 200
    assert "sessoes-encerradas" in (root / "logs" / "web-audit.log").read_text()


@pytest.mark.parametrize("url", ["/credenciais", "/jump-hosts", "/configuracoes/sistema", "/host-keys",
                                 "/desempenho", "/identificacao", "/identificacao/previa"])
def test_config_pages_admin_only(inst, url):
    _, app = inst
    leitor = login(app, "leitor", READ_PW)
    assert leitor.get(url).status_code == 403
    assert login(app).get(url).status_code in (200, 404)
    menu = leitor.get("/").get_data(as_text=True)
    for label in (">Credenciais<", ">Jump hosts<", ">Host Keys", ">Identificação da Empresa<"):
        assert label not in menu


def test_csv_cell():
    assert [csv_cell(x) for x in ["=HYPERLINK(\"x\")", "+1", "-cmd", "@SUM(A1)", "\tx", "\rx", "-12,5", "+55",
                                  "-", "ok", 7]] == ["'=HYPERLINK(\"x\")", "+1", "'-cmd", "'@SUM(A1)", "'\tx",
                                                     "'\rx", "-12,5", "+55", "-", "ok", 7]


def test_problems_csv_neutralizes_formula(inst, monkeypatch):
    _, app = inst
    c = login(app)
    r = c.get("/relatorios/problemas.csv")
    assert r.status_code == 200
    from noc_toolkit.core.utils import csv_row
    assert csv_row(["=cmd|' /C calc'!A0", "x"]) == ["'=cmd|' /C calc'!A0", "x"]


def test_remote_encrypt_auto():
    from noc_toolkit.core.backup_crypt import PASSWORD_ENV
    cfg = brem.config({"backup": {"remote": {"protocol": "sftp", "host": "h", "username": "u"}}})
    assert cfg["encrypt"] == "auto"
    assert brem.will_encrypt(cfg, {PASSWORD_ENV: "x" * 12}) and not brem.will_encrypt(cfg, {})
    w = brem.warnings(cfg, {})
    assert any("SEM criptografia" in x for x in w)
    assert brem.warnings(cfg, {PASSWORD_ENV: "x" * 12}) == []
    assert not brem.will_encrypt(brem.config({"backup": {"remote": {"encrypt": False}}}), {PASSWORD_ENV: "x" * 12})
    ftp = brem.config({"backup": {"remote": {"protocol": "ftp", "tls": False}}})
    assert any("FTP sem TLS" in x for x in brem.warnings(ftp, {PASSWORD_ENV: "x" * 12}))
    s3 = brem.config({"backup": {"remote": {"protocol": "s3", "endpoint": "http://minio:9000"}}})
    assert brem.http_blocked(s3)                      # 1.11: bloqueado por padrão (vai para problems, não aviso)
    s3 = brem.config({"backup": {"remote": {"protocol": "s3", "endpoint": "http://minio:9000", "allow_http": True}}})
    assert any("http://" in x for x in brem.warnings(s3, {PASSWORD_ENV: "x" * 12}))
    # explícito true sem senha: erro (não envia sem cifrar)
    forced = brem.config({"backup": {"remote": {"protocol": "s3", "bucket": "b", "encrypt": True}}})
    assert any("criptografia ligada sem senha" in p for p in brem.problems(forced, {}))


def test_backup_page_shows_unencrypted_warning(inst):
    _, app = inst
    c = login(app)
    post(c, "/backup/externo", enabled="1", protocol="sftp", host="backup.exemplo", username="u", password="p")
    assert "SEM criptografia" in c.get("/backup").get_data(as_text=True)
