"""Painel web — entrada no painel: login, CSRF, bloqueio por tentativas, IP do cliente, reautenticação."""
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.web import auth  # noqa: E402
from noc_toolkit.web.app import create_app  # noqa: E402
from webfake import ADMIN_PW, READ_PW, inst, login, post, tok  # noqa: E402,F401


def test_login_required_and_headers(inst):
    _, app = inst
    c = app.test_client()
    r = c.get("/equipamentos")
    assert r.status_code == 302 and "/login?next=/equipamentos" in r.headers["Location"]
    r = c.get("/login")
    assert "default-src 'none'" in r.headers["Content-Security-Policy"] and r.headers["X-Frame-Options"] == "DENY"
    assert c.post("/equipamentos/lote", data={}).status_code == 401
    assert c.get("/health").json == {"ok": True}


def test_bad_password_and_throttle(inst):
    """Senha errada de outros IPs não trava o usuário legítimo (trava por usuário + IP); muitas falhas somadas de
    vários IPs (ataque distribuído) travam o usuário inteiro (429)."""
    _, app = inst
    for i in range(auth.MAX_FAILS):
        c = app.test_client()
        c.environ_base["REMOTE_ADDR"] = f"198.51.100.{i + 1}"
        r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "admin", "password": "errada-errada"})
        assert r.status_code == 401
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = "198.51.100.99"
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "admin", "password": ADMIN_PW})
    assert r.status_code == 302                                             # o admin legítimo entra
    throttle = app.extensions["noc"].get("throttle")
    if throttle is None:
        return
    for i in range(auth.USER_MAX_FAILS):
        throttle.fail(f"ug:admin")
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = "198.51.100.98"
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "admin", "password": ADMIN_PW})
    assert r.status_code == 429 and "Muitas tentativas" in r.get_data(as_text=True)


def test_csrf_required(inst):
    _, app = inst
    c = login(app)
    r = c.post("/tags/corrigir", data={"csrf": "x"})
    assert r.status_code == 400


def test_read_only_profile(inst):
    root, app = inst
    c = login(app, "leitor", READ_PW)
    page = c.get("/equipamentos").get_data(as_text=True)
    assert "BORDA-HW-01" in page and "+ Novo" not in page and "perfil é de leitura" in page
    for url in ("/equipamentos/lote", "/tags/corrigir", "/credenciais/novo", "/agendas/instalar", "/usuarios/novo",
                "/coletas", "/identificacao", "/equipamentos/novo"):
        assert post(c, url, name="x", module="system").status_code == 403, url
    assert c.get("/usuarios").status_code == 403 and c.get("/auditoria").status_code == 403


def test_stale_login_page_renews(inst):
    _, app = inst
    c = app.test_client()
    c.get("/login")
    r = c.post("/login?next=/", data={"csrf": "token-velho", "user": "admin", "password": ADMIN_PW})
    assert r.status_code == 302 and r.headers["Location"].endswith("/login?next=/")
    page = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "entre de novo" in page and 'name="csrf" value="' in page
    login(app)                                   # com o token novo, entra normalmente
    app.config["SESSION_COOKIE_SECURE"] = True
    c2 = app.test_client()
    r = c2.post("/login", data={"csrf": "x", "user": "admin", "password": ADMIN_PW}, follow_redirects=True)
    assert "web.cookie_secure" in r.get_data(as_text=True)


def test_parallel_favicon_does_not_break_login(inst):
    """O navegador pede /favicon.ico (e outras URLs) enquanto a tela de login está aberta: o token não muda."""
    _, app = inst
    c = app.test_client()
    t = tok(c.get("/login?next=/"))
    assert c.get("/favicon.ico").status_code in (200, 204)
    assert c.get("/equipamentos").status_code == 302          # outra aba sem login
    r = c.post("/login?next=/", data={"csrf": t, "user": "leitor", "password": READ_PW})
    assert r.status_code == 302 and r.headers["Location"] == "/"
    assert c.get("/equipamentos").status_code == 200


def test_failed_login_shows_no_menus(inst):
    """Senha errada (ou 2FA errado) não pode mostrar menus nem o nome digitado como se tivesse entrado."""
    root, app = inst
    c = app.test_client()
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "admins", "password": "errada"})
    page = r.get_data(as_text=True)
    assert r.status_code == 401 and "Usuário ou senha inválidos" in page
    for x in ('id="mainnav"', 'class="navtoggle"', ">Configurações", "Gestão de equipamentos", ">Sair<", ">admins<", "Modo TV"):
        assert x not in page, x
    # 2FA errado: senha certa do admin, código errado
    c = app.test_client()
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "admin", "password": ADMIN_PW})
    assert r.headers["Location"].endswith("/2fa")
    r = c.post("/2fa", data={"csrf": tok(c.get("/2fa")), "code": "000000"})
    page = r.get_data(as_text=True)
    assert r.status_code == 401 and 'id="mainnav"' not in page and "Sair" not in page
    assert c.get("/").status_code == 302                                    # continua sem sessão
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"user": "admins"' in log and '"action": "login-falhou"' in log and '"action": "2fa-falhou"' in log
    # depois de entrar, os menus aparecem
    assert 'id="mainnav"' in login(app).get("/").get_data(as_text=True)


def test_client_ip_from_proxy_headers(inst):
    root, app = inst
    import json
    c = login(app)
    audit_file = root / "logs" / "web-audit.log"

    def last_ip():
        return json.loads(audit_file.read_text().splitlines()[-1])["ip"]
    post_kw = dict(organization="Prov X", department="NOC")
    c.post("/identificacao", data={"csrf": c.csrf, **post_kw}, headers={"X-Forwarded-For": "203.0.113.7"})
    assert last_ip() == "203.0.113.7"
    c.post("/identificacao", data={"csrf": c.csrf, **post_kw}, headers={"X-Real-IP": "198.51.100.9"})
    assert last_ip() == "198.51.100.9"
    c.post("/identificacao", data={"csrf": c.csrf, **post_kw},
           headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.8"})                 # o último é o que o nginx viu
    assert last_ip() == "203.0.113.8"
    # sem cabeçalho, pelo nginx (Host do site): aviso para o admin; acesso direto na porta (túnel): sem aviso
    ck = c.get_cookie("noc_session")
    c.set_cookie("noc_session", ck.value, domain="noc.exemplo.net")
    base = "http://noc.exemplo.net"
    page = c.get("/", base_url=base).get_data(as_text=True)
    assert "O nginx não está repassando o IP do cliente" in page and "X-Real-IP $remote_addr" in page
    page = c.get("/", base_url=base, headers={"X-Forwarded-For": "203.0.113.7"}).get_data(as_text=True)
    assert "não está repassando" not in page and "Sair" in page
    assert "não está repassando" not in c.get("/").get_data(as_text=True)          # Host localhost (túnel)


def test_client_ip_not_spoofable_and_loopback_never_banned(tmp_path):
    from noc_toolkit.web.clientip import ClientIP
    from noc_toolkit.web.firewall import Firewall
    seen = {}

    def app(env, sr):
        seen["ip"] = env["REMOTE_ADDR"]
        return []
    mw = ClientIP(app, trusted=["10.9.0.0/24"], hops=1)
    mw({"REMOTE_ADDR": "203.0.113.50", "HTTP_X_FORWARDED_FOR": "1.1.1.1"}, None)
    assert seen["ip"] == "203.0.113.50"                                        # cliente direto não forja
    mw({"REMOTE_ADDR": "10.9.0.5", "HTTP_X_FORWARDED_FOR": "203.0.113.51"}, None)
    assert seen["ip"] == "203.0.113.51"                                        # proxy confiável
    mw({"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "lixo"}, None)
    assert seen["ip"] == "127.0.0.1"
    ClientIP(app, hops=2)({"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "203.0.113.60, 10.0.0.2"}, None)
    assert seen["ip"] == "203.0.113.60"
    fw = Firewall(tmp_path / "fw.json")
    assert all(fw.fail("127.0.0.1", "x") is None for _ in range(30)) and fw.blocked("127.0.0.1") is None


def test_login_next_and_back_never_leave_the_panel(inst):
    """v1.9.2: open redirect — /\\evil.com e /<tab>/evil.com viravam //evil.com no navegador."""
    from urllib.parse import quote

    from noc_toolkit.web.safeurl import local_path
    root, app = inst
    for evil in ("/\\evil.com", "/\t/evil.com", "//evil.com", "https://evil.com", "/%5Cevil.com"):
        c = app.test_client()
        c.get("/login")
        with c.session_transaction() as s:
            tok = s["csrf"]
        r = c.post("/login?next=" + quote(evil, safe=""), data={"user": "admin", "password": ADMIN_PW, "csrf": tok})
        loc = r.headers.get("Location", "")
        assert r.status_code == 302 and local_path(loc, "") == loc, (evil, loc)   # sempre caminho do painel
        assert loc in ("/", "/%5Cevil.com", "/2fa/ativar", "/2fa"), (evil, loc)   # %5C fica no caminho, não vira host
    # legítimo continua funcionando
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as s:
        tok = s["csrf"]
    r = c.post("/login?next=" + quote("/relatorios?modulo=bgp", safe=""),
               data={"user": "admin", "password": ADMIN_PW, "csrf": tok})
    assert r.headers["Location"] in ("/relatorios?modulo=bgp", "/2fa/ativar", "/2fa")
    # back= dos formulários (tema)
    c = login(app)
    for evil in ("/\\evil.com", "/\t/evil.com"):
        r = post(c, "/preferencias/tema", back=evil)
        assert r.status_code == 302 and r.headers["Location"] == "/", evil
    assert post(c, "/preferencias/tema", back="/equipamentos").headers["Location"] == "/equipamentos"


def test_reauth_throttle_ends_session_and_blocks(inst):
    """v1.9.3: confirmações de senha de quem já está logado com o mesmo limite do login."""
    root, app = inst
    c = login(app)
    for _ in range(4):
        r = post(c, "/conta", current="errada-123456", new="Outra-Senha-123", confirm="Outra-Senha-123")
        assert r.status_code == 200
    r = post(c, "/conta", current="errada-123456", new="Outra-Senha-123", confirm="Outra-Senha-123")
    assert r.status_code == 302 and "/login" in r.headers["Location"]           # 5º erro: sessão encerrada
    assert c.get("/").status_code == 302                                        # o cookie deixou de valer
    txt = (root / "logs" / "web-audit.log").read_text()
    assert txt.count("reautenticacao-falhou") == 5 and "reautenticacao-bloqueada" in txt
    # entra de novo: a confirmação continua bloqueada (429) e nem a senha certa é testada
    c = login(app)
    r = post(c, "/conta", current=ADMIN_PW, new="Outra-Senha-123", confirm="Outra-Senha-123")
    assert r.status_code == 429 and "muitas confirmações" in r.get_data(as_text=True)
    r = post(c, "/backup/baixar", name="noc-toolkit-backup_20261218_100000.tar.gz", password=ADMIN_PW)
    assert r.status_code in (404, 429)


def test_reauth_success_resets_counter(inst):
    root, app = inst
    c = login(app)
    for _ in range(4):
        post(c, "/conta", current="errada-123456", new="Outra-Senha-123", confirm="Outra-Senha-123")
    r = post(c, "/conta", current=ADMIN_PW, new="Outra-Senha-123", confirm="Outra-Senha-123")
    assert r.status_code == 302
    for _ in range(4):                                                           # zerou: mais 4 sem encerrar
        assert post(c, "/conta", current="errada-123456", new="x", confirm="x").status_code == 200


def test_throttle_persists_across_instances_and_processes(tmp_path):
    """1.10.0: erros de login/confirmação em state/web_throttle.json: valem após reiniciar e entre processos."""
    import json
    import multiprocessing as mp
    from noc_toolkit.web.auth import MAX_FAILS, Throttle
    p = tmp_path / "web_throttle.json"
    t1 = Throttle(p)
    for _ in range(MAX_FAILS - 1):
        t1.fail("u:admin|1.2.3.4", "ug:admin")
    assert not t1.locked("u:admin|1.2.3.4")
    t2 = Throttle(p)                                   # "reiniciou o serviço"
    t2.fail("u:admin|1.2.3.4", "ug:admin")
    assert t2.locked("u:admin|1.2.3.4") > 0 and Throttle(p).locked("u:admin|1.2.3.4") > 0
    assert oct(p.stat().st_mode & 0o777) == "0o600"
    ctx = mp.get_context("fork")
    procs = [ctx.Process(target=lambda: [Throttle(p).fail("u:x|9.9.9.9") for _ in range(10)]) for _ in range(4)]
    [x.start() for x in procs]
    [x.join() for x in procs]
    assert len(json.loads(p.read_text())["fails"]["u:x|9.9.9.9"]) == 40      # nenhum erro perdido (flock)
    t2.ok("u:admin|1.2.3.4")
    assert not Throttle(p).locked("u:admin|1.2.3.4")
    p.write_text("lixo")                               # arquivo estragado não derruba o painel
    assert Throttle(p).locked("u:admin|1.2.3.4") == 0
    Throttle(p).fail("k")
    assert "k" in json.loads(p.read_text())["fails"]


def test_login_lock_survives_panel_restart(inst):
    from noc_toolkit.web.app import create_app
    root, app = inst
    for _ in range(5):
        c = app.test_client()
        c.get("/login")
        with c.session_transaction() as s:
            tok = s["csrf"]
        c.post("/login", data={"user": "admin", "password": "errada-123", "csrf": tok})
    assert (root / "state" / "web_throttle.json").is_file()
    app2 = create_app(root, Path("config/settings.yaml"), Path("inventory/devices.yaml"))   # serviço reiniciado
    c = app2.test_client()
    c.get("/login")
    with c.session_transaction() as s:
        tok = s["csrf"]
    r = c.post("/login", data={"user": "admin", "password": ADMIN_PW, "csrf": tok})
    assert r.status_code == 429
