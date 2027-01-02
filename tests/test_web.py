"""Painel web (noc-toolkit web): login, perfis, CSRF, inventário, credenciais, tags, identificação, agendas,
coletas e usuários — com uma instalação falsa e um crontab falso."""
import os
import re
import shutil
import stat
import time
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.web import auth, envfile  # noqa: E402
from noc_toolkit.web.app import create_app  # noqa: E402
from noc_toolkit.web.cronblock import BEGIN, END, replace_block  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ADMIN_PW = "Chave-Forte-123"
READ_PW = "Outra-Chave-456"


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


HK_STARTED: list = []


CLOCK = [0]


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


# ---------------------------------------------------------------------------- autenticação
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


def test_firewall_blocks_ip_and_admin_manages(inst):
    root, app = inst
    fw = app.extensions["noc"]["firewall"]
    bad = app.test_client()
    bad.environ_base["REMOTE_ADDR"] = "203.0.113.9"
    for i in range(5):
        r = bad.post("/login", data={"csrf": tok(bad.get("/login")), "user": f"u{i}", "password": "x"})
    assert r.status_code == 302                                          # a 5ª bloqueou
    r = bad.get("/login")
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and "Acesso bloqueado pelo firewall" in page and "203.0.113.9" in page
    assert 'id="mainnav"' not in page
    assert bad.get("/").status_code == 403 and bad.get("/health").status_code == 200
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"action": "firewall-bloqueio"' in log and '"tempo": "10 min"' in log
    # o administrador (outro IP) vê, desbloqueia, põe na lista branca e bloqueia manualmente
    c = login(app)
    home = c.get("/").get_data(as_text=True)
    assert "5 login(s) com falha nas últimas 24 h" in home and "1 bloqueado(s) agora" in home
    page = c.get("/firewall").get_data(as_text=True)
    assert "203.0.113.9" in page and "automático · 10 min" in page and "Firewall da aplicação" in page
    assert ">Firewall da aplicação</a>" in c.get("/").get_data(as_text=True)
    post(c, "/firewall", action="desbloquear", key="203.0.113.9")
    assert bad.get("/login").status_code == 200
    post(c, "/firewall", action="liberar", key="203.0.113.0/24", note="rede do NOC")
    for i in range(12):
        bad.post("/login", data={"csrf": tok(bad.get("/login")), "user": "x", "password": "x"})
    assert bad.get("/login").status_code == 200                          # lista branca nunca bloqueia
    post(c, "/firewall", action="remover", key="203.0.113.0/24")
    post(c, "/firewall", action="bloquear", key="192.0.2.0/24", duration="perm", note="scanner")
    other = app.test_client()
    other.environ_base["REMOTE_ADDR"] = "192.0.2.55"
    r = other.get("/login")
    assert r.status_code == 403 and "bloqueado pelo administrador" in r.get_data(as_text=True)
    # não deixa o admin se trancar nem bloquear redes enormes
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "bloquear", "key": "127.0.0.0/16", "duration": "1h"},
               follow_redirects=True)
    assert "inclui o seu próprio IP" in r.get_data(as_text=True)
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "bloquear", "key": "10.0.0.0/8", "duration": "1h"},
               follow_redirects=True)
    assert "larga demais" in r.get_data(as_text=True)
    assert login(app, "leitor", READ_PW).get("/firewall").status_code == 403
    log = (root / "logs" / "web-audit.log").read_text()
    for act in ("firewall-desbloqueio", "firewall-lista-branca-add", "firewall-lista-branca-remove",
                "firewall-bloqueio-manual"):
        assert f'"action": "{act}"' in log, act
    assert fw.blocked("192.0.2.55")["kind"] == "manual"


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


# ---------------------------------------------------------------------------- equipamentos e tags
def test_host_crud_and_bulk(inst):
    root, app = inst
    inv = root / "inventory" / "devices.yaml"
    before = inv.read_text()
    c = login(app)
    r = post(c, "/equipamentos/novo", name="SW-TESTE-01", host="10.9.9.9", platform="huawei_s", port="22",
             group="agg", site="POP1", role="", credential="default", series="", tags="Regiao Sul, acesso")
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    txt = inv.read_text()
    assert "name: SW-TESTE-01" in txt and "tags: [regiao-sul, acesso]" in txt
    assert txt.startswith(before.split("\n")[0])                         # comentários mantidos
    assert list(inv.parent.glob("devices.yaml.bak-*"))
    # duplicado e grupo inexistente: não grava
    r = post(c, "/equipamentos/novo", name="SW-TESTE-01", host="10.9.9.8", platform="huawei", port="22",
             group="", site="", role="", credential="", series="", tags="")
    assert r.status_code == 400 and "já existe" in r.get_data(as_text=True)
    r = post(c, "/equipamentos/novo", name="SW-X", host="10.9.9.7", platform="huawei", port="22",
             group="nao-existe", site="", role="", credential="", series="", tags="")
    assert r.status_code == 400 and inv.read_text() == txt
    # edição com renome
    r = post(c, "/equipamentos/SW-TESTE-01/editar", name="SW-TESTE-02", host="10.9.9.9", platform="huawei_s",
             port="2222", group="agg", site="POP1", role="acesso", credential="default", series="", tags="acesso")
    assert r.status_code == 302 and "name: SW-TESTE-02" in inv.read_text() and "port: 2222" in inv.read_text()
    # lote: tag e credencial
    r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": ["SW-TESTE-02", "BORDA-HW-01"],
                                         "action": "add_tag", "value": "Senha Nova"})
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    devs = {d.name: d for d in load_inventory(inv)}
    assert "senha-nova" in devs["SW-TESTE-02"].tags and "senha-nova" in devs["BORDA-HW-01"].tags
    r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": ["SW-TESTE-02"], "action": "set_credential",
                                         "value": "inexistente"})
    assert "inexistente" not in inv.read_text()
    post(c, "/equipamentos/SW-TESTE-02/apagar")
    assert "SW-TESTE-02" not in inv.read_text()
    # auditoria
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"action": "equipamento-novo"' in log and '"user": "admin"' in log


def test_import_preview_then_apply(inst):
    root, app = inst
    c = login(app)
    from io import BytesIO
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (BytesIO(
        b"nome;ip;plataforma;grupo\nOLT-NOVA-01;10.50.0.1;huawei_olt;\n"), "eq.txt")},
        content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Novos: <b>1</b>" in page and "OLT-NOVA-01" not in (root / "inventory" /
                                                                                       "devices.yaml").read_text()
    token = re.search(r'name="token" value="([0-9a-f]{32})"', page).group(1)
    r = post(c, "/equipamentos/importar", token=token, fname="eq.txt", apply="1")
    assert r.status_code == 302 and "OLT-NOVA-01" in (root / "inventory" / "devices.yaml").read_text()
    assert not (root / "state" / "web_import" / f"{token}.txt").exists()


def test_tags_rename_and_remove(inst):
    root, app = inst
    c = login(app)
    post(c, "/tags/renomear", old="transito", new="Transito IP")
    txt = (root / "inventory" / "devices.yaml").read_text()
    assert "transito-ip" in txt and "transito," not in txt
    post(c, "/tags/remover", old="transito-ip")
    assert "transito-ip" not in (root / "inventory" / "devices.yaml").read_text()


# ---------------------------------------------------------------------------- credenciais e identificação
def test_credentials_never_shown(inst):
    root, app = inst
    c = login(app)
    r = post(c, "/credenciais/novo", name="senha-nova", username="noc-ro", password="S3gr3d0'x\"y")
    assert r.status_code == 302
    env = root / ".env"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert "NOC_SENHA_NOVA_PASSWORD" in envfile.defined(env)
    from dotenv import dotenv_values
    assert dotenv_values(env)["NOC_SENHA_NOVA_PASSWORD"] == "S3gr3d0'x\"y"
    page = c.get("/credenciais").get_data(as_text=True)
    assert "S3gr3d0" not in page and "definida" in page
    assert "username: noc-ro" in (root / "config" / "settings.yaml").read_text()
    post(c, "/credenciais/senha-nova/senha", password="outra-senha", confirm="outra-senha")
    assert dotenv_values(env)["NOC_SENHA_NOVA_PASSWORD"] == "outra-senha"
    post(c, "/credenciais/default/apagar")           # em uso: não apaga
    assert "default:" in (root / "config" / "settings.yaml").read_text()
    post(c, "/credenciais/senha-nova/apagar")
    assert "senha-nova" not in (root / "config" / "settings.yaml").read_text()
    assert "NOC_SENHA_NOVA_PASSWORD" not in env.read_text()
    assert "S3gr3d0" not in (root / "logs" / "web-audit.log").read_text()


def test_envfile_rejects_newline(tmp_path):
    with pytest.raises(ValueError):
        envfile.set_var(tmp_path / ".env", "NOC_X_PASSWORD", "a\nb")
    with pytest.raises(ValueError):
        envfile.set_var(tmp_path / ".env", "bad name", "x")


def test_identity_page(inst):
    root, app = inst
    c = login(app)
    from io import BytesIO
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>'
    r = c.post("/identificacao", data={"csrf": c.csrf, "organization": "Provedor W", "department": "NOC",
                                      "logo": (BytesIO(svg), "marca.svg")}, content_type="multipart/form-data")
    assert r.status_code == 302
    txt = (root / "config" / "settings.yaml").read_text()
    assert "Provedor W" in txt and "logo: config/logo.svg" in txt
    page = c.get("/").get_data(as_text=True)
    assert "Provedor W · NOC" in page and 'src="data:image/svg+xml;base64,' in page
    assert '<link rel="icon" href="data:image/svg+xml' in page             # sem favicon: o logotipo
    assert c.get("/favicon.ico").mimetype == "image/svg+xml"
    png = b"\x89PNG\r\n\x1a\nfav"
    r = c.post("/identificacao", data={"csrf": c.csrf, "organization": "Provedor W", "department": "NOC",
                                      "favicon": (BytesIO(png), "icone.png")}, content_type="multipart/form-data")
    assert "favicon: config/favicon.png" in (root / "config" / "settings.yaml").read_text()
    page = c.get("/").get_data(as_text=True)
    assert '<link rel="icon" href="data:image/png;base64,' in page and 'src="data:image/svg+xml;base64,' in page
    r = c.get("/favicon.ico")
    assert r.mimetype == "image/png" and r.data == png
    r = c.post("/identificacao", data={"csrf": c.csrf, "organization": "Provedor W", "department": "NOC",
                                      "favicon": (BytesIO(b"x" * (65 * 1024)), "g.png")},
               content_type="multipart/form-data", follow_redirects=True)
    assert "até 64 KB" in r.get_data(as_text=True)
    post(c, "/identificacao", organization="Provedor W", department="NOC", remove_favicon="1")
    assert "\n  favicon: config" not in (root / "config" / "settings.yaml").read_text()
    assert c.get("/favicon.ico").mimetype == "image/svg+xml"


# ---------------------------------------------------------------------------- agendas e coletas
def test_schedule_create_install_and_delete(inst):
    root, app = inst
    c = login(app)
    r = c.post("/agendas/nova", data={"csrf": c.csrf, "name": "sul-manha", "modules": ["system", "environment"],
                                     "tags": "regiao-sul", "mode": "at", "at": "06:00, 18:00", "days": "seg-sex",
                                     "enabled": "1"})
    assert r.status_code == 302
    sched = (root / "config" / "schedule.yaml").read_text()
    assert "name: sul-manha" in sched and "modules: [system, environment]" in sched
    # inválido não grava
    r = c.post("/agendas/nova", data={"csrf": c.csrf, "name": "ruim", "modules": ["bgp"], "mode": "cron",
                                     "cron": "99 * * *", "enabled": "1"})
    assert "ruim" not in (root / "config" / "schedule.yaml").read_text()
    (root / "crontab.txt").write_text("MAILTO=x\n5 * * * * /bin/true\n")
    post(c, "/agendas/instalar")
    ct = (root / "crontab.txt").read_text()
    assert ct.startswith("MAILTO=x\n5 * * * * /bin/true\n") and BEGIN in ct and END in ct
    assert "0 6 * * 1,2,3,4,5 cd " in ct and "schedule run --file" in ct and "sul-manha" in ct
    assert "crontab em dia" in c.get("/agendas").get_data(as_text=True)
    post(c, "/agendas/sul-manha/apagar")
    post(c, "/agendas/instalar")
    ct = (root / "crontab.txt").read_text()
    assert BEGIN not in ct and "/bin/true" in ct


def test_cron_block_replace():
    base = "A=1\n* * * * * x\n"
    t1 = replace_block(base, "1 1 * * * cd /x && job")
    assert t1 == f"A=1\n* * * * * x\n\n{BEGIN}\n1 1 * * * cd /x && job\n{END}\n"
    assert replace_block(t1, "2 2 * * * cd /x && novo").count(BEGIN) == 1
    assert "1 1 * * *" not in replace_block(t1, "2 2 * * * cd /x && n")
    assert replace_block(t1, None) == base


def test_run_job(inst):
    root, app = inst
    c = login(app)
    r = post(c, "/coletas", module="executive-report", days="7")
    assert r.status_code == 302
    jid = r.headers["Location"].rsplit("/", 1)[1]
    jobs = app.extensions["noc"]["jobs"]
    for _ in range(100):
        meta, log = jobs.get(jid)
        if meta["status"] != "rodando":
            break
        time.sleep(0.2)
    assert meta["status"] in ("ok", "alerta", "crítico", "erro") and meta["user"] == "admin"
    page = c.get(f"/coletas/{jid}").get_data(as_text=True)
    assert "noc-toolkit executive-report --days 7" in page
    r = post(c, "/coletas", module="system", tag="regiao sul")      # espaço no filtro: recusado
    assert r.status_code == 302 and jid in c.get("/coletas").get_data(as_text=True)
    assert post(c, "/coletas", module="rm -rf").status_code == 400


# ---------------------------------------------------------------------------- usuários
def test_users_management(inst):
    _, app = inst
    c = login(app)
    assert post(c, "/usuarios/novo", my_password=ADMIN_PW, name="joao", role="leitura", password="curta", confirm="curta").status_code == 302
    assert "joao" not in [u["name"] for u in app.extensions["noc"]["users"].list()]
    post(c, "/usuarios/novo", my_password=ADMIN_PW, name="joao", role="leitura", password="Segura-Pw-123x", confirm="Segura-Pw-123x")
    j = login(app, "joao", "Segura-Pw-123x")
    assert j.get("/equipamentos").status_code == 200
    post(c, "/usuarios/senha", my_password=ADMIN_PW, name="joao", password="Pw-nova-segura", confirm="Pw-nova-segura")
    assert j.get("/equipamentos").status_code == 302                  # sessão antiga derrubada
    post(c, "/usuarios/perfil", my_password=ADMIN_PW, name="admin", role="leitura")         # último admin: recusado
    assert app.extensions["noc"]["users"].get("admin")["role"] == "admin"
    post(c, "/usuarios/apagar", name="admin")                         # o próprio: recusado
    assert app.extensions["noc"]["users"].get("admin")
    post(c, "/usuarios/apagar", name="joao")
    assert app.extensions["noc"]["users"].get("joao") is None


def test_user_store_file_mode(tmp_path):
    s = auth.UserStore(tmp_path / "u.json")
    s.add("ana", "Pw-da-conta-1", "admin")
    assert stat.S_IMODE((tmp_path / "u.json").stat().st_mode) == 0o600
    assert "Pw-da-conta-1" not in (tmp_path / "u.json").read_text()
    assert s.verify("ana", "Pw-da-conta-1") and not s.verify("ana", "x") and not s.verify("ze", "x")
    with pytest.raises(auth.UserError):
        s.add("Ana!", "Pw-da-conta-1", "admin")
    with pytest.raises(auth.UserError):
        s.add("beto", "beto-senha-123", "admin")                     # contém o nome


# ---------------------------------------------------------------------------- relatórios
def test_reports_served_safely(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    (rep / "system_health_20261211_100000.html").write_text(
        '<html><h1>System Health Check</h1><div class="banner warning">Status geral: ALERTA — 2 alertas</div></html>')
    c = login(app, "leitor", READ_PW)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "System Health Check" in page and "2 alertas" in page
    r = c.get("/relatorios/system_health_20261211_100000.html")
    csp = r.headers["Content-Security-Policy"]
    assert r.status_code == 200 and "script-src 'self' 'sha256-" in csp and "unsafe-inline'; connect" not in csp \
        and "'unsafe-inline' 'sha" not in csp and "connect-src 'self'" in csp
    assert "default-src 'none'" in csp and 'data-can="0"' in r.get_data(as_text=True)    # leitor não trata
    r = c.get("/relatorios/system_health_20261211_100000.html?baixar=1")
    assert "script-src 'sha256-" in r.headers["Content-Security-Policy"] and b"tratativas" not in r.data
    assert c.get("/relatorios/..%2Fconfig%2Fsettings.yaml").status_code == 404
    assert c.get("/relatorios/.env").status_code == 404


# ---------------------------------------------------------------------------- dois fatores (TOTP)
def test_totp_rfc6238_vectors():
    import base64
    from noc_toolkit.web import totp
    sec = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(sec, 59 // 30) == "287082" and totp.code_at(sec, 1111111109 // 30) == "081804"
    assert totp.verify(sec, "287082", now=59) == 1 and totp.verify(sec, "287082", last_step=1, now=59) is None
    assert totp.verify(sec, "287 082", now=59) == 1 and totp.verify(sec, "000000", now=59) is None
    u = totp.uri("ABCD", "ana", "Provedor X NOC")
    assert u.startswith("otpauth://totp/Provedor%20X%20NOC%3Aana?secret=ABCD&issuer=Provedor%20X%20NOC")
    assert totp.qr_data_uri(u).startswith("data:image/svg+xml")


def test_admin_must_enroll_2fa(inst):
    _, app = inst
    users = app.extensions["noc"]["users"]
    users.add("chefe", "Forte-Pw-2026x", "admin")
    c0 = app.test_client()                                  # padrão: 2FA desativado, entra só com a senha
    r = c0.post("/login", data={"csrf": tok(c0.get("/login")), "user": "chefe", "password": "Forte-Pw-2026x"})
    assert not r.headers["Location"].endswith("/2fa/ativar") and c0.get("/equipamentos").status_code == 200
    assert "Verificação em duas etapas desativada na sua conta" in c0.get("/").get_data(as_text=True)
    users.set_mfa_required("chefe", True)                   # administrador ativou o 2FA dele
    assert c0.get("/equipamentos").status_code == 302       # sessão aberta encerrada
    c = app.test_client()
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "chefe", "password": "Forte-Pw-2026x"})
    assert r.headers["Location"].endswith("/2fa/ativar")
    assert c.get("/equipamentos").headers["Location"].endswith("/2fa/ativar")      # bloqueado até ativar
    page = c.get("/2fa/ativar").get_data(as_text=True)
    assert 'src="data:image/svg+xml' in page and "Google Authenticator" in page
    secret = re.search(r'<span class="mono" style="font-size:15px">([A-Z2-7 ]+)</span>', page).group(1)
    t = tok(c.get("/2fa/ativar"))
    assert c.post("/equipamentos/lote", data={"csrf": t}).status_code == 403
    assert "código incorreto" in c.post("/2fa/ativar", data={"csrf": t, "code": "000000"},
                                         follow_redirects=True).get_data(as_text=True)
    from noc_toolkit.web import totp
    r = c.post("/2fa/ativar", data={"csrf": t, "code": totp.code_at(secret.replace(" ", ""), totp.current_step())})
    body = r.get_data(as_text=True)
    assert "<pre" in body, (r.status_code, re.findall(r"flash [a-z]+\">([^<]*)", body), r.headers.get("Location"))
    pre = re.search(r'<pre class="log"[^>]*>(.*?)</pre>', body, re.S).group(1)
    codes = re.findall(r"\b([a-z2-9]{5}-[a-z2-9]{5})\b", pre)
    assert len(codes) == 8 and c.get("/equipamentos").status_code == 200
    assert users.get("chefe")["totp_enabled"] and "totp_secret" not in users.get("chefe")
    # login novo: senha + código; código errado e repetido não valem; recuperação vale uma vez
    c2 = app.test_client()
    r = c2.post("/login", data={"csrf": tok(c2.get("/login")), "user": "chefe", "password": "Forte-Pw-2026x"})
    assert r.headers["Location"].endswith("/2fa") and c2.get("/equipamentos").headers["Location"].endswith("/2fa")
    t2 = tok(c2.get("/2fa"))
    assert c2.post("/2fa", data={"csrf": t2, "code": "123456"}).status_code == 401
    assert c2.post("/2fa", data={"csrf": t2, "code": codes[0]}).status_code == 302
    assert c2.get("/equipamentos").status_code == 200 and users.get("chefe")["recovery_left"] == 7
    c3 = app.test_client()
    c3.post("/login", data={"csrf": tok(c3.get("/login")), "user": "chefe", "password": "Forte-Pw-2026x"})
    assert c3.post("/2fa", data={"csrf": tok(c3.get("/2fa")), "code": codes[0]}).status_code == 401   # já usado
    log = (inst[0] / "logs" / "web-audit.log").read_text()
    assert "2fa-ativado" in log and "senha+recuperacao" in log and "2fa-falhou" in log
    assert secret.replace(" ", "") not in log


def test_2fa_reset_and_read_user_optional(inst):
    root, app = inst
    users = app.extensions["noc"]["users"]
    leitor = login(app, "leitor", READ_PW)                    # leitura: sem 2FA obrigatório
    assert leitor.get("/equipamentos").status_code == 200
    enroll(users, "leitor")
    assert leitor.get("/equipamentos").status_code == 302      # sessão sem 2FA deixa de valer
    leitor = login(app, "leitor", READ_PW)
    t = leitor.csrf
    r = leitor.post("/2fa/desativar", data={"csrf": t, "password": READ_PW, "code": next_code(users, "leitor")})
    assert r.status_code == 302 and not users.get("leitor")["totp_enabled"]
    admin = login(app)
    enroll(users, "leitor")
    post(admin, "/usuarios/2fa", my_password=ADMIN_PW, name="leitor")
    assert not users.get("leitor")["totp_enabled"]
    import subprocess
    import sys
    enroll(users, "leitor")
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "web-user", "reset-2fa", "leitor"], cwd=root,
                       capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert r.returncode == 0 and not users.get("leitor")["totp_enabled"]
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "web-user", "list"], cwd=root, capture_output=True,
                       text=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert "2FA ativo" in r.stdout
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "web-user", "2fa-on", "leitor"], cwd=root,
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0 and users.get("leitor")["mfa_required"]
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "web-user", "list"], cwd=root, capture_output=True,
                       text=True, env=env)
    assert "2FA pendente" in r.stdout
    subprocess.run([sys.executable, "-m", "noc_toolkit", "web-user", "2fa-off", "leitor"], cwd=root, env=env,
                   capture_output=True)
    assert not users.get("leitor")["mfa_required"]


def test_2fa_pending_expires(inst, monkeypatch):
    _, app = inst
    c = app.test_client()
    c.post("/login", data={"csrf": tok(c.get("/login")), "user": "admin", "password": ADMIN_PW})
    real = time.time
    monkeypatch.setattr("noc_toolkit.web.app.time.time", lambda: real() + 400)
    r = c.get("/2fa")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")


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


def test_report_pdf_and_titles(inst, monkeypatch):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    (rep / "ospf-mpls_health_20261211_120045.html").write_text(
        '<html><body><main><h1>IGP &amp; MPLS Health Check</h1><div class="banner critical">Status geral: CRÍTICO — '
        '3 ocorrência(s)</div></main></body></html>')
    calls = []

    def fake_pdf(html, pdf_path, settings, timeout=120, only_problems=False, title=None):
        calls.append((pdf_path.name, only_problems, title))
        pdf_path.write_bytes(b"%PDF-1.4 teste")
        return pdf_path
    monkeypatch.setattr("noc_toolkit.core.pdf.html_to_pdf", fake_pdf)
    c = login(app, "leitor", READ_PW)                          # leitura também gera PDF (não mexe em nada)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "IGP &amp; MPLS Health Check" in page and "&amp;amp;" not in page and "Gerar PDF" in page
    r = post(c, "/relatorios/ospf-mpls_health_20261211_120045.html/pdf", title="Chamado 123", only_problems="1",
             open="1")
    assert r.status_code == 302 and r.headers["Location"].endswith("/relatorios/ospf-mpls_health_20261211_120045.pdf")
    assert calls == [("ospf-mpls_health_20261211_120045.pdf", True, "Chamado 123")]
    assert c.get(r.headers["Location"]).data.startswith(b"%PDF")
    assert "Regerar PDF" in c.get("/relatorios").get_data(as_text=True)
    assert post(c, "/relatorios/..%2Fx.html/pdf").status_code == 404
    assert post(c, "/relatorios/nao-existe.html/pdf").status_code == 404
    r = post(c, "/relatorios/ospf-mpls_health_20261211_120045.html/pdf", title="CON", back="/relatorios")
    assert len(calls) == 1 and "nome inválido" in c.get("/relatorios").get_data(as_text=True)
    assert '"action": "pdf"' in (root / "logs" / "web-audit.log").read_text()


def test_executive_menu(inst):
    root, app = inst
    c = login(app, "leitor", READ_PW)
    page = c.get("/executivo").get_data(as_text=True)
    assert "Gerar relatório executivo" in page and ">Relatório executivo</a>" in page
    assert "Relatório executivo" in login(app).get("/coletas").get_data(as_text=True)   # continua em Coletas
    r = post(c, "/executivo", mode="days", days="30", modules="bgp", json="1")
    assert r.status_code == 302
    jid = r.headers["Location"].rsplit("/", 1)[1]
    jobs = app.extensions["noc"]["jobs"]
    for _ in range(100):
        meta, log = jobs.get(jid)
        if meta["status"] != "rodando":
            break
        time.sleep(0.2)
    assert meta["args"] == ["executive-report", "--days", "30", "-m", "bgp", "--json"], meta
    page = c.get(f"/coletas/{jid}").get_data(as_text=True)
    assert "Abrir Relatório" in page and "executivo_" in page
    assert "executivo_" in c.get("/executivo").get_data(as_text=True)
    assert post(c, "/executivo", mode="days", days="999").status_code == 302
    assert post(c, "/executivo", mode="dates", since="2026-13-01").status_code == 302
    r = post(c, "/executivo", mode="dates", since="2026-12-01", until="2026-12-10", pdf_title="CON")
    assert r.headers["Location"].endswith("/executivo")


def _report(rep, name, h1, status="critical", summary="3 ocorrência(s)", tags="", filters="", counts=""):
    metas = (f'<meta name="noc-tags" content="{tags}">' if tags else "") + \
            (f'<meta name="noc-filters" content="{filters}">' if filters else "") + \
            (f'<meta name="noc-counts" content="{counts}">' if counts else "")
    (rep / name).write_text(f'<html><head>{metas}</head><body><h1>{h1}</h1>'
                            f'<div class="banner {status}">Status geral: X — {summary}</div></body></html>')


def test_dashboard_like_panel(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    from datetime import datetime
    st = datetime.now().strftime("%Y%m%d_%H%M%S")
    _report(rep, f"bgp_health_{st}.html", "BGP Health Check", tags="su-pr-parana", filters="tag=su-pr-parana",
            counts="bgp_nodesc=71;bgp_nodesc_v4=61;bgp_nodesc_v6=10;bgp_nodesc_devices=18")
    _report(rep, f"environment_health_{st}.html", "Environment Health Check", status="warning",
            counts="if_nodesc=2;if_nodesc_devices=2")
    _report(rep, "system_health_20200101_000000_DEMO.html", "System Health Check", status="ok")
    c = login(app, "leitor", READ_PW)
    page = c.get("/").get_data(as_text=True)
    assert "3 relatórios guardados, 1 de demonstração. 2 gerados nas últimas 24 h." in page
    assert '<span class="pill critical">CRÍTICO</span>' in page and '<span class="pill warning">ALERTA</span>' in page
    assert "BGP Health Check" in page and "#su-pr-parana" in page and "há " in page or "agora" in page
    assert "Peers BGP sem descrição" in page and "IPv4 61 · IPv6 10 · em 18 equipamento(s)" in page
    assert "Interfaces ativas sem descrição" in page and "#sem-descricao" in page
    assert "Relatórios por dia (últimos 14 dias)" in page and 'class="mark"' in page and "Ver dados" in page


def test_reports_tag_search(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    _report(rep, "bgp_health_20261211_100000.html", "BGP Health Check", tags="regiao-sul,borda")
    _report(rep, "system_health_20261211_100000.html", "System Health Check", filters="tag=Regiao-Norte")
    _report(rep, "gpon_health_20261211_100000.html", "GPON Health Check", tags="regiao-sul-2")
    c = login(app, "leitor", READ_PW)

    def names(**q):
        return re.findall(r"([a-z-]+_health_\d{8}_\d{6}\.html)</div>", c.get("/relatorios", query_string=q)
                          .get_data(as_text=True))
    assert sorted(names(q="regiao-sul")) == ["bgp_health_20261211_100000.html", "gpon_health_20261211_100000.html"]
    assert names(q="#regiao-sul") == ["bgp_health_20261211_100000.html"]               # exata
    assert names(tag="regiao-norte") == ["system_health_20261211_100000.html"]        # tag do filtro da execução
    assert names(tag="borda", q="bgp") == ["bgp_health_20261211_100000.html"]
    assert '<input type="checkbox" name="t" value="regiao-sul">' in c.get("/relatorios").get_data(as_text=True)


def test_pdf_browser_skips_snap(tmp_path, monkeypatch):
    from noc_toolkit.core import pdf
    (tmp_path / "usr" / "bin").mkdir(parents=True)
    snapbin = tmp_path / "usr" / "bin" / "snap"
    snapbin.write_bytes(b"\x7fELF" + b"\0" * 70000)
    snapbin.chmod(0o755)
    link = tmp_path / "chromium"
    link.symlink_to(snapbin)                                   # como /snap/bin/chromium → /usr/bin/snap
    chrome = tmp_path / "google-chrome"
    chrome.write_bytes(b"\x7fELF" + b"\0" * 70000)
    chrome.chmod(0o755)
    assert pdf.is_snap(str(link)) and pdf.is_snap("/snap/bin/chromium") and not pdf.is_snap(str(chrome))
    monkeypatch.setattr(pdf, "BROWSERS", ("chromium", "google-chrome"))
    monkeypatch.setattr(pdf, "EXTRA_PATHS", ())
    monkeypatch.setenv("PATH", str(tmp_path))
    assert pdf.find_browser({}) == str(chrome)
    assert pdf.find_browser({"general": {"pdf_browser": str(link)}}) == str(chrome)   # configurado snap → .deb
    chrome.unlink()
    assert pdf.find_browser({}) == str(link)


def test_theme_per_user_and_tv(inst):
    _, app = inst
    c = login(app, "leitor", READ_PW)
    page = c.get("/relatorios").get_data(as_text=True)
    assert 'data-theme="auto"' in page and "Tema automático" in page and "Modo TV" in page
    # ordem no menu: tipo de acesso → tema → modo TV → Sair
    i_role, i_theme, i_tv, i_out = (page.index(">Leitura</span>"), page.index("Tema automático"),
                                    page.index("Modo TV</a>"), page.index(">Sair</button>"))
    assert i_role < i_theme < i_tv < i_out
    r = post(c, "/preferencias/tema", back="/relatorios")
    assert r.headers["Location"].endswith("/relatorios")
    assert 'data-theme="light"' in c.get("/relatorios").get_data(as_text=True)
    post(c, "/preferencias/tema")
    assert "Tema escuro" in c.get("/").get_data(as_text=True)
    assert 'data-theme="dark"' in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)   # outro login
    assert 'data-theme="auto"' in login(app).get("/").get_data(as_text=True)                      # outro usuário
    assert post(c, "/preferencias/tema", theme="roxo").status_code == 400
    tv = c.get("/?tv=1&refresh=45").get_data(as_text=True)
    assert 'class="tv"' in tv and 'content="45"' in tv and "sair do modo TV" in tv and "Última execução de cada módulo" not in tv
    assert 'data-theme="dark"' in tv and 'nav class="main"' not in tv
    assert 'data-theme="light"' in c.get("/?tv=1&theme=light").get_data(as_text=True)
    assert 'content="30"' in c.get("/?tv=1&refresh=5").get_data(as_text=True)


def test_pdf_form_opens_new_tab(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    _report(rep, "bgp_health_20261211_100000.html", "BGP Health Check")
    page = login(app, "leitor", READ_PW).get("/relatorios").get_data(as_text=True)
    assert 'action="/relatorios/bgp_health_20261211_100000.html/pdf" target="_blank"' in page


def test_groups_permissions(inst, monkeypatch):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    _report(rep, "bgp_health_20261211_100000.html", "BGP Health Check")
    _report(rep, "system_health_20261211_100000.html", "System Health Check")
    _report(rep, "config-nao-salva_health_20261211_100000.html", "Configuração não salva")
    _report(rep, "gpon_health_20261211_100000.html", "GPON Health Check")
    adm = login(app)
    r = post(adm, "/grupos", name="noc-acesso", desc="só GPON e BGP", perm_bgp="ver", perm_gpon="executar",
             **{"perm_ospf-mpls": "nenhum"})
    assert r.status_code == 302 and "noc-acesso" in adm.get("/grupos").get_data(as_text=True)
    post(adm, "/usuarios/grupos", name="leitor", groups="noc-acesso")
    users = app.extensions["noc"]["users"]
    assert users.get("leitor")["groups"] == ["noc-acesso"]
    c = login(app, "leitor", READ_PW)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "bgp_health" in page and "gpon_health" in page and "system_health" not in page
    assert "config-nao-salva" not in page                                 # segue o system
    assert c.get("/relatorios/system_health_20261211_100000.html").status_code == 403
    assert post(c, "/relatorios/system_health_20261211_100000.html/pdf").status_code == 403
    assert c.get("/executivo").status_code == 403 and ">Relatório executivo</a>" not in c.get("/").get_data(as_text=True)
    started = []
    monkeypatch.setattr(app.extensions["noc"]["jobs"], "start",
                        lambda args, user, label: started.append(args) or "20261211-000000-abc123")
    runs = c.get("/coletas").get_data(as_text=True)
    assert 'value="gpon"' in runs and 'value="bgp"' not in runs and "executive-report" not in runs
    assert post(c, "/coletas", module="bgp").status_code == 403
    assert post(c, "/coletas", module="gpon", tag="olt").status_code == 302 and started == [["gpon", "-t", "olt"]]
    # sem grupo: volta a ver tudo
    post(adm, "/usuarios/grupos", name="leitor")
    c = login(app, "leitor", READ_PW)
    assert "system_health" in c.get("/relatorios").get_data(as_text=True)
    post(adm, "/grupos", name="noc-acesso", action="apagar")
    assert users.groups() == {}


def test_host_severity_overrides(inst):
    root, app = inst
    inv = root / "inventory" / "devices.yaml"
    c = login(app)
    page = c.get("/equipamentos/SW-HW-S-01/editar").get_data(as_text=True)
    assert "Criticidade por item" in page and 'value="mgmt.https"' in page
    r = c.post("/equipamentos/SW-HW-S-01/editar", data={
        "csrf": c.csrf, "name": "SW-HW-S-01", "host": "10.255.0.71", "platform": "huawei_s", "port": "22",
        "group": "agg", "site": "Matriz", "role": "agregador", "credential": "default", "series": "", "tags": "",
        "ov_key": ["mgmt.https", "GE0/0/1", "", "x"], "ov_level": ["warning", "critical", "info", ""]})
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    from noc_toolkit.core.inventory import load_inventory
    d = {x.name: x for x in load_inventory(inv)}["SW-HW-S-01"]
    assert d.vars["severity_overrides"] == {"GE0/0/1": "critical", "mgmt.https": "warning"}
    assert "2 ajuste(s)" in c.get("/equipamentos?q=SW-HW-S-01").get_data(as_text=True)
    r = c.post("/equipamentos/SW-HW-S-01/editar", data={
        "csrf": c.csrf, "name": "SW-HW-S-01", "host": "10.255.0.71", "platform": "huawei_s", "port": "22",
        "group": "agg", "site": "Matriz", "role": "agregador", "credential": "default", "series": "", "tags": "",
        "ov_key": ["mgmt.https"], "ov_level": ["altissimo"]})
    assert r.status_code == 400 and "ajuste de criticidade inválido" in r.get_data(as_text=True)


def test_import_models_download(inst):
    _, app = inst
    c = login(app, "leitor", READ_PW)
    for kind in ("txt", "csv"):
        r = c.get(f"/equipamentos/modelo/{kind}")
        assert r.status_code == 200 and f"modelo-equipamentos.{kind}" in r.headers["Content-Disposition"]
        assert len(r.data) > 50
    assert c.get("/equipamentos/modelo/yaml").status_code == 404
    page = login(app).get("/equipamentos/importar").get_data(as_text=True)
    assert "Modelo TXT" in page and "Modelo CSV" in page


def test_backup_menu(inst):
    root, app = inst
    c = login(app)
    assert "Backup e restauração" in c.get("/backup").get_data(as_text=True)
    assert login(app, "leitor", READ_PW).get("/backup").status_code == 403
    r = post(c, "/backup", action="gerar", label="teste")
    assert r.status_code == 302
    name = next((root / "state" / "backups").glob("*_teste.tar.gz")).name
    # baixar pede a senha
    r = post(c, "/backup/baixar", name=name, password="errada")
    assert r.status_code == 302
    r = post(c, "/backup/baixar", name=name, password=ADMIN_PW)
    assert r.status_code == 200 and r.data[:2] == b"\x1f\x8b"
    # restaurar: confirmação e senha
    inv = root / "inventory" / "devices.yaml"
    original = inv.read_text()
    inv.write_text("devices: []\n")
    post(c, "/backup", action="restaurar", name=name, password=ADMIN_PW, confirm="nao")
    assert inv.read_text() == "devices: []\n"
    r = post(c, "/backup", action="restaurar", name=name, password=ADMIN_PW, confirm="restaurar")
    assert r.status_code == 302 and inv.read_text() == original
    assert any("antes-da-restauracao" in p.name for p in (root / "state" / "backups").iterdir())
    # upload
    from io import BytesIO
    data = (root / "state" / "backups" / name).read_bytes()
    r = c.post("/backup", data={"csrf": c.csrf, "action": "restaurar", "password": ADMIN_PW, "confirm": "RESTAURAR",
                                "file": (BytesIO(data), "meu.tar.gz")}, content_type="multipart/form-data")
    assert r.status_code == 302
    r = c.post("/backup", data={"csrf": c.csrf, "action": "restaurar", "password": ADMIN_PW, "confirm": "RESTAURAR",
                                "file": (BytesIO(b"lixo"), "x.tar.gz")}, content_type="multipart/form-data",
               follow_redirects=True)
    assert "Restauração não feita" in r.get_data(as_text=True)
    post(c, "/backup", action="apagar", name=name, password=ADMIN_PW)
    assert not (root / "state" / "backups" / name).exists()
    # auditoria: tudo registrado e íntegro
    page = c.get("/auditoria").get_data(as_text=True)
    for act in ("backup-gerado", "backup-baixado", "backup-senha-incorreta", "backup-restaurado",
                "backup-enviado", "backup-restauracao-falhou", "backup-apagado"):
        assert act in page, act
    assert "Log íntegro" in page
    assert "backup-gerado" in c.get("/auditoria?q=backup-gerado").get_data(as_text=True)


def test_tag_picker_and_multi_tag(inst):
    root, app = inst
    c = login(app)
    inv = root / "inventory" / "devices.yaml"
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(inv)
    all_tags = sorted({t.lower() for d in devs for t in d.tags})
    assert len(all_tags) >= 2
    page = c.get("/equipamentos").get_data(as_text=True)
    for t in all_tags:
        assert f'<input type="checkbox" value="{t}">' in page
    assert page.count('class="tagpick"') == 2 and 'data-tagpick' in page and 'list="dl-creds"' in page
    form = c.get("/equipamentos/novo").get_data(as_text=True)
    assert 'class="tagpick"' in form and f'value="{all_tags[0]}"' in form
    # filtro com várias tags: qualquer uma
    a, b = all_tags[0], all_tags[-1]
    only = lambda t: {d.name for d in devs if t in [x.lower() for x in d.tags]}   # noqa: E731
    page = c.get(f"/equipamentos?tag={a},%20{b}").get_data(as_text=True)
    assert f"{len(only(a) | only(b))} de {len(devs)} equipamento(s)" in page
    # lote com várias tags marcadas
    name = devs[0].name
    post(c, "/equipamentos/lote", sel=name, action="add_tag", value="x-um, X Dois")
    d = {x.name: x for x in load_inventory(inv)}[name]
    assert {"x-um", "x-dois"} <= set(d.tags)
    post(c, "/equipamentos/lote", sel=name, action="remove_tag", value="x-um, x-dois")
    d = {x.name: x for x in load_inventory(inv)}[name]
    assert not {"x-um", "x-dois"} & set(d.tags)
    # o JavaScript do seletor existe
    assert "nocTagSync" in c.get("/static/app.js").get_data(as_text=True)


def test_tag_picker_counts_similar_and_runs_schedules(inst):
    root, app = inst
    c = login(app)
    inv = root / "inventory" / "devices.yaml"
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(inv)
    name, other = devs[0].name, devs[1].name
    post(c, "/equipamentos/lote", sel=[name, other], action="add_tag", value="regiao-sul")
    post(c, "/equipamentos/lote", sel=other, action="add_tag", value="regiaosul")
    page = c.get("/equipamentos").get_data(as_text=True)
    import re as _re
    m = _re.search(r'value="regiao-sul">.*?<span class="tagdd-c"[^>]*>(\d+)</span>', page)
    assert m and m.group(1) == "2"                                      # contagem
    assert "≈ regiaosul" in page and "≈ regiao-sul" in page and 'class="sim"' in page
    total = {t.lower() for d in load_inventory(inv) for t in d.tags}
    for t in total:
        n = sum(1 for d in load_inventory(inv) if t in [x.lower() for x in d.tags])
        assert _re.search(rf'value="{_re.escape(t)}">.*?<span class="tagdd-c"[^>]*>{n}</span>', page), t
    # Coletas e Agendas usam o mesmo seletor
    runs = c.get("/coletas").get_data(as_text=True)
    assert 'class="tagpick"' in runs and 'name="tag" value="" data-tagpick' in runs and "regiao-sul" in runs
    sched = c.get("/agendas/nova").get_data(as_text=True)
    assert 'class="tagpick"' in sched and 'name="tags" value="" data-tagpick' in sched and "regiaosul" in sched


def test_hostkeys_page_alert_accept_and_triggers(inst, monkeypatch):
    root, app = inst
    c = login(app)
    from noc_toolkit.core import hostkeys as hk
    from noc_toolkit.core.inventory import load_inventory
    import paramiko
    dev = load_inventory(root / "inventory" / "devices.yaml")[0]
    page = c.get("/host-keys").get_data(as_text=True)
    assert "Nenhuma troca de host key pendente" in page and "Sem host key gravada" in page
    # alerta vindo da coleta
    old, new = paramiko.ECDSAKey.generate(), paramiko.ECDSAKey.generate()
    hk.record_mismatch(root / "state", dev, new, old)
    home = c.get("/").get_data(as_text=True)
    assert "Host key SSH trocada em 1 equipamento" in home
    assert "Host key SSH trocada" in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)
    page = c.get("/host-keys").get_data(as_text=True)
    fp = hk.fingerprints(new.get_name(), new.get_base64())["sha256"]
    assert dev.name in page and fp in page and "Trocar no known_hosts" in page
    assert "Trocar no known_hosts" not in login(app, "leitor", READ_PW).get("/host-keys").get_data(as_text=True)
    assert login(app, "leitor", READ_PW).post("/host-keys", data={"action": "verificar"}).status_code in (400, 403)
    # senha errada
    post(c, "/host-keys", action="aceitar", name=dev.name, b64=new.get_base64(), password="errada")
    assert hk.alerts(root / "state")
    # aceitar: o equipamento (simulado) mostra a chave nova
    kh = root / "kh"
    monkeypatch.setattr(hk, "scan", lambda *a, **k: new)
    monkeypatch.setattr(hk, "known_hosts_files", lambda cfg: [kh])
    monkeypatch.setattr(hk, "target_file", lambda cfg: kh)
    kh.write_text(f"{dev.host} {old.get_name()} {old.get_base64()}\nOUTRO ssh-ed25519 AAAA\n")
    r = post(c, "/host-keys", action="aceitar", name=dev.name, b64=new.get_base64(), password=ADMIN_PW)
    assert r.status_code == 302 and not hk.alerts(root / "state")
    txt = kh.read_text()
    assert new.get_base64() in txt and old.get_base64() not in txt and "OUTRO ssh-ed25519 AAAA" in txt
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"action": "hostkey-trocada"' in log and '"action": "hostkey-senha-incorreta"' in log
    # verificar manualmente → tarefa hostkeys scan (admin)
    HK_STARTED.clear()
    post(c, "/host-keys", action="verificar")
    assert HK_STARTED == [["hostkeys", "scan"]]
    # importação dispara a busca só dos importados
    from io import BytesIO
    HK_STARTED.clear()
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (BytesIO(
        b"OLT-HK-01 10.40.0.1 huawei_olt olt Matriz 22\n"), "eq.txt")}, content_type="multipart/form-data")
    import re as _re
    token = _re.search(r'name="token" value="([^"]+)"', r.get_data(as_text=True)).group(1)
    post(c, "/equipamentos/importar", token=token, fname="eq.txt", apply="1")
    assert HK_STARTED == [["hostkeys", "scan", "-d", "OLT-HK-01"]]
    # restauração dispara a de todos
    HK_STARTED.clear()
    post(c, "/backup", action="gerar")
    name = next((root / "state" / "backups").glob("*.tar.gz")).name
    post(c, "/backup", action="restaurar", name=name, password=ADMIN_PW, confirm="RESTAURAR")
    assert HK_STARTED == [["hostkeys", "scan"]]


def test_import_xlsx_mapping_and_new_tags(inst):
    root, app = inst
    c = login(app)
    import io
    import re as _re
    from openpyxl import Workbook
    wb = Workbook()
    for r in (["IP", "Equipamento", "Modelo", "Etiquetas"], ["10.50.0.1", "SW-X1", "huawei_s", "su-rs-capital+regiaosul"],
              ["10.50.0.2", "SW-X2", "huawei_s", "su-rs-litoral"]):
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    post(c, "/equipamentos/lote", sel=load_names(root)[0], action="add_tag", value="regiao-sul")
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (io.BytesIO(buf.getvalue()), "lista.xlsx")},
               content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    token = _re.search(r'name="token" value="([^"]+)"', page).group(1)
    assert page.count('<select name="col">') == 4 and "10.50.0.1" in page and '"Etiquetas"' in page
    assert '<option value="host" selected>' in page                         # coluna de IPs reconhecida
    # mapeia: ip, nome, plataforma, tags
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "token": token, "fname": "lista.xlsx",
                                              "col": ["host", "name", "platform", "tags"], "has_header": "1"})
    page = r.get_data(as_text=True)
    assert "<b>2</b> linha(s) válidas" in page and "Tags novas" in page
    assert "su-rs-capital" in page and "su-rs-litoral" in page and "já existe <b>regiao-sul</b>" in page
    assert page.count('<input type="hidden" name="col"') == 8          # importar + trocar tag
    # mapeamento inválido (sem nome)
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "token": token, "fname": "lista.xlsx",
                                              "col": ["host", "", "platform", "tags"]}, follow_redirects=True)
    assert "precisa de &#39;nome&#39;" in r.get_data(as_text=True) or "precisa de 'nome'" in r.get_data(as_text=True)
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "token": token, "fname": "lista.xlsx", "apply": "1",
                                              "col": ["host", "name", "platform", "tags"], "has_header": "1"})
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    d = {x.name: x for x in load_inventory(root / "inventory" / "devices.yaml")}
    assert d["SW-X1"].host == "10.50.0.1" and set(d["SW-X1"].tags) >= {"su-rs-capital", "regiaosul"}
    assert HK_STARTED[-1] == ["hostkeys", "scan", "-d", "SW-X1", "-d", "SW-X2"]
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (io.BytesIO(b"\xd0\xcf"), "v.xls")},
               content_type="multipart/form-data", follow_redirects=True)
    assert ".xls antiga" in r.get_data(as_text=True)


def load_names(root):
    from noc_toolkit.core.inventory import load_inventory
    return [d.name for d in load_inventory(root / "inventory" / "devices.yaml")]


def test_import_swap_similar_tag(inst):
    root, app = inst
    c = login(app)
    import io
    import re as _re
    post(c, "/equipamentos/lote", sel=load_names(root)[0], action="add_tag", value="regiao-sul")
    txt = b"SW-T1 10.60.0.1 huawei_s acesso POA 22 regiaosul+nova\nSW-T2 10.60.0.2 huawei_s acesso POA 22 regiaosul\n"
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (io.BytesIO(txt), "l.txt")},
               content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    token = _re.search(r'name="token" value="([^"]+)"', page).group(1)
    assert "Usar regiao-sul no lugar de regiaosul" in page and "data-confirm=\"Atenção: trocar a tag nova" in page
    base = {"csrf": c.csrf, "token": token, "fname": "l.txt"}
    page = c.post("/equipamentos/importar", data={**base, "tagmap": "regiaosul=regiao-sul"}).get_data(as_text=True)
    assert "Trocas de tag nesta importação" in page and "regiaosul → <b>regiao-sul</b>" in page
    assert "≈ já existe" not in page and "Usar regiao-sul" not in page                    # não é mais tag nova
    assert 'name="tagmap" value="regiaosul=regiao-sul"' in page and "nova" in page
    # destino precisa existir
    page = c.post("/equipamentos/importar", data={**base, "tagmap": "regiaosul=inexistente"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Troca ignorada" in page and "Trocas de tag nesta importação" not in page
    # importa com a troca
    r = c.post("/equipamentos/importar", data={**base, "tagmap": "regiaosul=regiao-sul", "apply": "1"})
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    d = {x.name: x for x in load_inventory(root / "inventory" / "devices.yaml")}
    assert {"regiao-sul", "nova"} <= set(d["SW-T1"].tags) and "regiao-sul" in d["SW-T2"].tags
    assert "regiaosul" not in d["SW-T1"].tags + d["SW-T2"].tags
    assert "regiaosul" not in (root / "inventory" / "devices.yaml").read_text()
    assert "regiaosul->regiao-sul" in (root / "logs" / "web-audit.log").read_text()


def test_responsive_shell(inst):
    """Menu ☰ em telas estreitas e escala para telas grandes (a conferência visual foi feita no Chrome headless)."""
    _, app = inst
    c = login(app)
    page = c.get("/").get_data(as_text=True)
    assert 'class="navtoggle"' in page and 'aria-controls="mainnav"' in page and 'id="mainnav"' in page
    assert "@media (max-width:900px)" in page and "@media (min-width:3200px)" in page
    assert "header.top.open nav.main{display:block" in page
    assert "navtoggle" in c.get("/static/app.js").get_data(as_text=True)
    from noc_toolkit.core.report import render_html  # noqa: F401 — relatórios: tabelas roláveis no celular
    css = (Path(__file__).resolve().parents[1] / "noc_toolkit" / "templates" / "base.html").read_text()
    assert "table{display:block;overflow-x:auto" in css and "@media screen and (min-width:3200px)" in css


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


def test_firewall_policy_from_settings(inst):
    root, app = inst
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\nweb:\n  require_2fa_admin: true\n  firewall:\n    fails: 3\n"
                   "    stages: [2m, 1d]\n    server_ban: {method: fail2ban}\n")
    bad = app.test_client()
    bad.environ_base["REMOTE_ADDR"] = "203.0.113.50"
    for _ in range(3):
        r = bad.post("/login", data={"csrf": tok(bad.get("/login")), "user": "x", "password": "y"})
    assert r.status_code == 302 and bad.get("/login").status_code == 403          # 3 falhas já bloqueiam (2 min)
    c = login(app)
    page = c.get("/firewall").get_data(as_text=True)
    assert "3 falhas → 2 min, mais 3 → 1 dia" in page and "<b>fail2ban</b>" in page
    assert "automático · 2 min" in page
    post(c, "/firewall", action="bloquear", key="198.51.100.9", duration="7d")
    assert "noc-toolkit BAN 198.51.100.9" in (root / "logs" / "web-firewall.log").read_text()
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "desbloquear", "key": "198.51.100.9"},
               follow_redirects=True)
    assert "fail2ban-client set noc-toolkit unbanip 198.51.100.9" in r.get_data(as_text=True)
    cfg.write_text(cfg.read_text().replace("fails: 3", "fails: abc"))
    assert "web.firewall.fails: &#39;abc&#39; inválido" in c.get("/firewall").get_data(as_text=True)


def test_geo_block_in_panel(inst, monkeypatch):
    root, app = inst
    from noc_toolkit.web import geo as G
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\nweb:\n  require_2fa_admin: true\n  firewall:\n    geo: {allow_countries: [BR]}\n")
    foreign = app.test_client()
    foreign.environ_base["REMOTE_ADDR"] = "8.8.8.8"
    assert foreign.get("/login").status_code == 200                    # sem a lista: ninguém é bloqueado
    c = login(app)                                                     # 127.0.0.1: privado, sempre passa
    page = c.get("/firewall").get_data(as_text=True)
    assert "sem a lista de redes" in page and "Atualizar redes de BR" in page
    monkeypatch.setattr(G, "_fetch", lambda url, t: "2804::/16\n" if "ipv6" in url else
                        "\n".join(f"200.{i}.0.0/16" for i in range(30)))
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "geo-update"}, follow_redirects=True)
    assert "Redes de BR atualizadas: 30 IPv4 e 1 IPv6" in r.get_data(as_text=True)
    r = foreign.get("/login")
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and "só aceita acessos de: BR" in page and 'id="mainnav"' not in page
    br = app.test_client()
    br.environ_base["REMOTE_ADDR"] = "200.5.6.7"
    assert br.get("/login").status_code == 200 and br.get("/health").status_code == 200
    assert foreign.get("/health").status_code == 200
    post(c, "/firewall", action="liberar", key="8.8.8.8")              # lista branca passa
    assert foreign.get("/login").status_code == 200
    page = c.get("/firewall").get_data(as_text=True)
    assert "Só abrem o painel: <b>BR</b>" in page and "30 redes IPv4 e 1 IPv6" in page and "Desligado" in page
    assert '"action": "firewall-paises-atualizado"' in (root / "logs" / "web-audit.log").read_text()


def test_firewall_shows_country(inst):
    root, app = inst
    from noc_toolkit.web import geo as G
    rows = [f"{i}.0.0.0,{i}.255.255.255,{'BR' if i % 2 else 'US'}" for i in range(1, 224)]
    rows += [f"2804:{i:x}::,2804:{i:x}:ffff:ffff:ffff:ffff:ffff:ffff,BR" for i in range(1000)]
    c = login(app)
    assert "Sem a base de países" in c.get("/firewall").get_data(as_text=True)
    G.update_lookup(root / "state" / "geoip", data="\n".join(rows).encode())
    fw = app.extensions["noc"]["firewall"]
    fw.fail("3.4.5.6", "root")                      # 3 = BR (ímpar)
    fw.fail("4.4.4.4", "admin")                     # 4 = US
    page = c.get("/firewall").get_data(as_text=True)
    assert "IP Geolocation by DB-IP" in page
    assert '<td class="mono">3.4.5.6</td><td><span class="pill neutral" title="País pela base DB-IP">BR</span>' in page
    assert '<td class="mono">4.4.4.4</td><td><span class="pill neutral" title="País pela base DB-IP">US</span>' in page
    assert "4.4.4.4</span> US (1)" in c.get("/").get_data(as_text=True)


def test_firewall_shows_geo_update_status(inst):
    root, app = inst
    from noc_toolkit.web import geo as G
    c = login(app)
    page = c.get("/firewall").get_data(as_text=True)
    assert "Atualização automática das listas de países" in page and "Sem agendamento" in page
    G.record_run(root / "state" / "geoip", "agendamento", False, ["ERRO na base de países: 403"])
    page = c.get("/firewall").get_data(as_text=True)
    assert "Última falhou" in page and "ERRO na base de países: 403" in page and "FALHOU" in page
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "geo-update"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "painel (admin)" in page                                    # o botão também entra no histórico


def test_identity_in_settings_menu(inst):
    _, app = inst
    page = login(app).get("/").get_data(as_text=True)
    eq = page[page.index("Equipamentos <span") if "Equipamentos <span" in page else page.index(">Equipamentos"):]
    eq = eq[:eq.index("Configurações")]
    cfg = page[page.index("Configurações <span"):page.index("</nav>")]
    assert "identificacao" not in eq and "Identificação da Empresa</a>" in cfg
    assert "<h1>Identificação da Empresa</h1>" in login(app).get("/identificacao").get_data(as_text=True)
    assert "Identificação da Empresa</a>" not in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)  # só admin


def test_identity_color_themes(inst):
    root, app = inst
    cfg = root / "config" / "settings.yaml"
    c = login(app)
    page = c.get("/identificacao").get_data(as_text=True)
    assert 'type="color"' not in page
    for k in ("padrao", "rosa", "roxo", "azul"):
        assert f'name="color_theme" value="{k}"' in page
    assert re.search(r'value="padrao" data-css="[^"]*" checked', page) and "tons de rosa/magenta" in page and "tons de roxo" in page
    # cor avulsa antiga continua valendo até escolher um tema
    cfg.write_text(cfg.read_text().replace("general:\n", "general:\n  brand_color: '#e4007c'\n", 1))
    assert "--accent:#e4007c" in c.get("/").get_data(as_text=True)
    assert "Escolher um tema a substitui" in c.get("/identificacao").get_data(as_text=True)
    post(c, "/identificacao", organization="Prov X", department="NOC", color_theme="roxo")
    txt = cfg.read_text()
    assert "color_theme: roxo" in txt and "brand_color: '#e4007c'" not in txt
    home = c.get("/").get_data(as_text=True)
    assert ":root{--bg:#d6d0dd;--card:#f5f2f8" in home and "--accent:#660099" in home
    assert ":root[data-theme=dark]{--bg:#17131c" in home and "[data-theme=auto]{--bg:#17131c" in home
    assert re.search(r'value="roxo" data-css="[^"]*" checked', c.get("/identificacao").get_data(as_text=True))
    r = c.post("/identificacao", data={"csrf": c.csrf, "organization": "Prov X", "department": "NOC",
                                      "color_theme": "verde"}, follow_redirects=True)
    assert "Tema de cores inválido" in r.get_data(as_text=True)
    post(c, "/identificacao", organization="Prov X", department="NOC", color_theme="padrao")
    assert "color_theme: roxo" not in cfg.read_text() and "--accent:#660099" not in c.get("/").get_data(as_text=True)


def test_color_theme_css_and_report():
    from noc_toolkit.core.settings import COLOR_THEMES, _lum, color_theme, identity, theme_css
    assert color_theme({"general": {"color_theme": "ROSA"}}) == ("rosa", None)
    assert color_theme({"general": {"color_theme": "x"}})[0] == "padrao"
    for k, t in COLOR_THEMES.items():
        if not t["light"]:
            continue
        rgb = tuple(int(t["light"]["accent"][i:i + 2], 16) for i in (1, 3, 5))
        assert 1.05 / (_lum(rgb) + 0.05) >= 4.5, k                     # botões de texto branco legíveis
        css = theme_css(k, "report")
        assert "--panel:" in css and "--border:" in css and "[data-theme=light]" in css and "!important" in css
        assert "--card:" in theme_css(k, "panel")
    idt = identity({"general": {"color_theme": "azul", "brand_color": "#e4007c"}})
    assert idt["theme"] == "azul" and not idt["color"] and "--accent:#004a94" in idt["css_report"]


def test_home_totals_view(inst):
    root, app = inst
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(root / "inventory" / "devices.yaml")
    a, b = devs[0], devs[1]
    ta = sorted(a.tags)[0]
    tb = next(x for x in sorted({t for d in devs for t in d.tags}) if x != ta)
    rep = root / "reports"
    rep.mkdir(exist_ok=True)

    def mk(name, rows, devices):
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner warning">x</div><h1>T</h1><table>' + body + "</table>" +
                                "".join(f'<details class="device" id="device-{d}"></details>' for d in devices))
    mk("system_health_20261201_080000.html", [("warning", a.name, "CPU", "CPU 85%")], [a.name, b.name])
    mk("system_health_20261202_080000.html", [("critical", a.name, "CPU", "CPU 97%"),
                                               ("warning", b.name, "Disco", "disco 91%")], [a.name, b.name])
    c = login(app)
    page = c.get("/").get_data(as_text=True)
    assert "Última leitura</a>" in page and "Totais do servidor</a>" in page and "Relatórios por dia" in page
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Problemas diferentes" in page and ">2</div>" in page and "Relatórios por dia" not in page
    assert f'<input type="checkbox" name="t" value="{ta}"' in page and 'class="tot-op" hidden' in page
    page = c.get(f"/?view=totais&t={ta}").get_data(as_text=True)
    assert a.name in page and "Filtro:" in page
    page = c.get(f"/?view=totais&t={ta}&t={tb}&op=and").get_data(as_text=True)
    assert 'class="tot-op" hidden' not in page and 'value="and" checked' in page
    assert "<b>E</b>" in page
    assert "nocTotSync" in c.get("/static/app.js").get_data(as_text=True)


def test_reports_multiselect_filters(inst):
    root, app = inst
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(root / "inventory" / "devices.yaml")
    a, b = devs[0], devs[1]
    ta = sorted(a.tags)[0]
    tb = next(x for x in sorted({t for d in devs for t in d.tags}) if x not in a.tags)
    rep = root / "reports"
    rep.mkdir(exist_ok=True)

    def mk(name, rows, devices):
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner critical">x</div><h1>T</h1><table>' + body + "</table>" +
                                "".join(f'<details class="device" id="device-{d}"></details>' for d in devices))
    mk("system_health_20261201_080000.html", [("critical", a.name, "10.0.0.1", "Timeout — inalcançável")], [a.name])
    mk("environment_health_20261201_081000.html", [("critical", a.name, "10.0.0.1", "Timeout — inalcançável")],
       [a.name])
    mk("bgp_health_20261201_082000.html", [("critical", b.name, "10.9.9.9", "peer caído")], [b.name])
    c = login(app)

    def names(qs):
        return sorted(re.findall(r"([a-z-]+_health_\d{8}_\d{6}\.html)</div>", c.get("/relatorios?" + qs)
                                 .get_data(as_text=True)))
    page = c.get("/relatorios").get_data(as_text=True)
    assert f'name="h" value="{a.name}"' in page and 'name="modulo" value="bgp"' in page
    assert 'class="rep-op" hidden' in page and page.count("REPETIDO") == 1
    assert "Mesmo problema já listado em" in page
    assert names(f"h={a.name}") == ["environment_health_20261201_081000.html", "system_health_20261201_080000.html"]
    assert len(names(f"h={a.name}&h={b.name}")) == 3                                  # hosts: OU
    assert names("modulo=bgp&modulo=system") == ["bgp_health_20261201_082000.html",
                                                  "system_health_20261201_080000.html"]  # módulos: OU
    assert names(f"t={tb}") == ["bgp_health_20261201_082000.html"] or b.name not in [d.name for d in devs
                                                                                     if tb in d.tags]
    page = c.get(f"/relatorios?t={ta}&t={tb}&op=and").get_data(as_text=True)
    assert 'class="rep-op" hidden' not in page and 'value="and" checked' in page
    both = {d.name for d in devs if ta in d.tags and tb in d.tags}
    got = set(re.findall(r'<tr id="p\d+"><td>.*?</td><td class="nw"><a [^>]*>([^<]+)</a>', page))
    assert got <= both
    assert "nocMselSync" in c.get("/static/app.js").get_data(as_text=True)


def test_report_marks_flow(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    from noc_toolkit.core.marks import issue_key
    k = issue_key("system", "SW-X", "CPU", "CPU 91%")
    name = "system_health_20261214_080000.html"
    (rep / name).write_text(
        '<html><body><h1>System Health Check</h1><div class="banner warning">x</div><table>'
        f'<tr class="sev-warning" data-k="{k}"><td><span class="pill warning">ALERTA</span></td>'
        '<td class="nw"><a href="#device-SW-X" data-jump="SW-X">SW-X</a></td><td class="mono">CPU</td>'
        '<td>CPU 91%</td></tr></table></body></html>')
    c = login(app)
    page = c.get(f"/relatorios/{name}").get_data(as_text=True)
    assert 'src="/static/tratativas.js?l=pt_BR&amp;v=' in page and 'data-can="1"' in page
    csrf = re.search(r'data-csrf="([^"]+)"', page).group(1)
    js = c.get("/static/tratativas.js").get_data(as_text=True)
    assert "Histórico deste problema" in js and "mk-toast" in js and "Enter salva" in js
    assert "Tratar" in js and "var(--panel" in js and "var(--text" in js    # cores do tema do relatório
    assert "var(--card" not in js and "var(--fg" not in js
    hdr = {"X-Requested-With": "fetch"}
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "severity", "level": "warning"})
    assert r.status_code == 400 and "igual" in r.get_json()["error"]
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-Y",
               "subject": "CPU", "message": "x", "severity": "warning", "action": "ignore"})
    assert r.status_code == 400                                              # equipamento fora do relatório
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "resolved", "comment": "trocado"})
    j = r.get_json()
    assert j["ok"] and j["mark"]["key"] == k and j["mark"]["status"] == "pendente" and j["mark"]["by"] == "admin"
    st = c.get(f"/tratativas/estado?r={name}").get_json()
    assert st["marks"][k]["action"] == "resolved" and st["marks"][k]["history"] == []
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "severity", "level": "critical"})
    h = c.get(f"/tratativas/estado?r={name}").get_json()["marks"][k]["history"]
    assert h[-1]["action"] == "resolved" and h[-1]["comment"] == "trocado" and h[-1]["by"] == "admin" and h[-1]["at_fmt"]
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "resolved", "comment": "trocado"})
    page = c.get("/tratativas").get_data(as_text=True)
    assert "AGUARDANDO" in page and "SW-X" in page and "trocado" in page
    assert "Histórico (2 anteriores)" in page
    audit = (root / "logs" / "audit.jsonl").read_text() if (root / "logs" / "audit.jsonl").exists() else ""
    assert not audit or "tratativa" in audit
    # leitor (sem executar) vê, mas não marca
    c2 = login(app, "leitor", READ_PW)
    page = c2.get(f"/relatorios/{name}").get_data(as_text=True)
    csrf2 = re.search(r'data-csrf="([^"]+)"', page).group(1)
    assert 'data-can="0"' in page
    r = c2.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf2, "report": name, "k": k, "device": "SW-X",
                "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "ignore"})
    assert r.status_code == 403
    assert c2.post("/tratativas/remover", headers=hdr, data={"csrf": csrf2, "k": k}).status_code == 403
    r = c.post("/tratativas/remover", data={"csrf": csrf, "k": k})
    assert r.status_code == 302
    assert "REMOVIDO" in c.get("/tratativas?ver=todas").get_data(as_text=True)


def test_totals_period_status_csv_chart(inst):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()

    def mk(ts, rows):
        name = f"system_health_{ts.strftime('%Y%m%d_%H%M%S')}.html"
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner warning">x</div><h1>T</h1><table>' + body + "</table>"
                                '<details class="device" id="device-SW-A"></details>'
                                '<details class="device" id="device-SW-B"></details>')
    mk(now - timedelta(days=40), [("warning", "SW-B", "Velho", "problema antigo")])
    mk(now - timedelta(days=3), [("critical", "SW-A", "CPU", "CPU 97%"), ("warning", "SW-B", "Disco", "disco 90%")])
    mk(now - timedelta(hours=1), [("critical", "SW-A", "CPU", "CPU 99%")])
    c = login(app)
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Evolução — problemas abertos por dia" in page and '<polyline class="ln open"' in page
    assert "Últimos 45 dias" in page and "Só resolvidos" in page and "⬇ CSV" in page
    page = c.get("/?view=totais&dias=7").get_data(as_text=True)
    assert "últimos 7 dias" in page and "problema antigo" not in page and "melhorando" in page
    page = c.get("/?view=totais&dias=7&sit=resolvidos").get_data(as_text=True)
    assert "disco 90%" in page and "CPU 99%" not in page and "Mostrando <b>só os resolvidos</b>" in page
    r = c.get("/totais.csv?view=totais&dias=7&sit=abertos")
    txt = r.get_data(as_text=True)
    assert r.headers["Content-Type"].startswith("text/csv") and "attachment" in r.headers["Content-Disposition"]
    assert txt.startswith("﻿Situação;Severidade") and "aberto;CRÍTICO;System Health Check;SW-A" in txt
    assert "disco" not in txt and "antigo" not in txt
    assert (root / "state" / "cache" / "relatorios").is_dir()                     # cache em disco
    assert c.get("/?view=totais&dias=13").status_code == 200                      # período inválido = tudo
    page = c.get("/relatorios/" + sorted(p.name for p in rep.glob("*.html"))[-1]).get_data(as_text=True)
    assert "Manutenção programada" in page                                       # comentários prontos


def test_user_theme_dark_logo_and_live_preview(inst):
    import io
    root, app = inst
    cfg = root / "config" / "settings.yaml"
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'
    c = login(app)
    # tema da empresa: azul; logotipo normal + do modo escuro
    r = c.post("/identificacao", data={"csrf": c.csrf, "organization": "Prov X", "department": "NOC",
                                      "color_theme": "azul", "logo": (io.BytesIO(svg), "l.svg"),
                                      "logo_dark": (io.BytesIO(svg.replace(b"/>", b' fill="#fff"/>')), "d.svg")},
               content_type="multipart/form-data")
    assert r.status_code == 302
    txt = cfg.read_text()
    assert "color_theme: azul" in txt and "logo_dark: config/logo_dark.svg" in txt
    home = c.get("/").get_data(as_text=True)
    assert 'class="logo lg-light"' in home and 'class="logo lg-dark"' in home and '<style id="theme-org">' in home
    assert "--accent:#004a94" in home
    page = c.get("/identificacao").get_data(as_text=True)
    assert 'data-live-theme' in page and 'value="azul" data-css=":root{' in page and "theme-live" in \
        c.get("/static/app.js").get_data(as_text=True)
    # tema só do usuário: rosa no painel e nos relatórios abertos por ele
    acc = c.get("/conta").get_data(as_text=True)
    assert "Tema da empresa" in acc and "hoje: Azul" in acc and 'name="color_theme" value="" ' in acc
    post(c, "/preferencias/cores", color_theme="rosa")
    home = c.get("/").get_data(as_text=True)
    assert "--accent:#a01049" in home and "--accent:#004a94" not in home
    assert 'value="azul" data-css' in c.get("/identificacao").get_data(as_text=True)      # empresa segue azul
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    name = "system_health_20261214_080000.html"
    (rep / name).write_text('<html><head><style id="theme-org">:root{--accent:#0050a0}</style></head>'
                            '<body><h1>System Health Check</h1></body></html>')
    doc = c.get(f"/relatorios/{name}").get_data(as_text=True)
    assert '<style id="theme-user">' in doc and "--accent:#a01049" in doc and "#0050a0" not in doc
    assert "#0050a0" in (rep / name).read_text()                                     # arquivo não muda
    post(c, "/preferencias/cores", color_theme="")
    assert "--accent:#004a94" in c.get("/").get_data(as_text=True)
    r = c.post("/preferencias/cores", data={"csrf": c.csrf, "color_theme": "verde"})
    assert r.status_code == 400
    # remover o logotipo escuro
    post(c, "/identificacao", organization="Prov X", department="NOC", remove_logo_dark="1")
    assert "logo_dark" not in cfg.read_text().split("# logo_dark")[0].split("general:")[1].split("\n\n")[0] or \
        "lg-dark" not in c.get("/").get_data(as_text=True).split("<main>")[0]


def test_reports_period_saved_filters_priority_and_export(inst, monkeypatch):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()

    def mk(mod, ts, rows):
        name = f"{mod}_health_{ts.strftime('%Y%m%d_%H%M%S')}.html"
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner critical">x</div><h1>T</h1><table>' + body + "</table>"
                                '<details class="device" id="device-SW-A"></details>')
        return name
    old = mk("system", now - timedelta(days=10), [("warning", "SW-A", "CPU", "CPU velho 80%")])
    s1 = mk("system", now - timedelta(hours=2), [("critical", "SW-A", "10.0.0.1", "Timeout — inalcançável")])
    e1 = mk("environment", now - timedelta(hours=1), [("critical", "SW-A", "10.0.0.1", "Timeout — inalcançável")])
    c = login(app)

    def names(qs):
        return sorted(re.findall(r"([a-z-]+_health_\d{8}_\d{6}\.html)</div>", c.get("/relatorios?" + qs)
                                 .get_data(as_text=True)))
    assert old not in names("periodo=24h") and s1 in names("periodo=24h") and old in names("periodo=30d")
    d = (now - timedelta(days=10)).strftime("%Y-%m-%d")
    assert names(f"periodo=datas&de={d}&ate={d}") == [old]
    page = c.get("/relatorios?periodo=datas&de=" + d).get_data(as_text=True)
    assert 'value="datas" selected' in page and "rep-datas" in page and "período" in page
    # ordem padrão: System antes do Environment → o repetido fica no Environment
    page = c.get("/relatorios?periodo=24h").get_data(as_text=True)
    assert page.index("System Health Check <span") < page.index("REPETIDO")
    assert "System → Environment" in page or "System Health Check → Environment Health Check" in page
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\n" if "web:" not in cfg.read_text() else cfg.read_text())
    txt = cfg.read_text()
    txt = txt.replace("web:\n", "web:\n  module_priority: [environment, bgp]\n", 1) if "\nweb:\n" in txt else \
        txt + "\nweb:\n  module_priority: [environment, bgp]\n"
    cfg.write_text(txt)
    page = c.get("/relatorios?periodo=24h").get_data(as_text=True)
    sec_env = page.index("Environment Health Check <span")
    assert sec_env < page.index("System Health Check <span") and page.index("REPETIDO") > page.index("System Health Check <span")
    # filtros salvos por usuário
    post(c, "/relatorios/filtros", label="Core Sul", qs="periodo=24h&h=SW-A&bogus=1")
    page = c.get("/relatorios").get_data(as_text=True)
    assert ">Core Sul</a>" in page and 'href="/relatorios?periodo=24h&amp;h=SW-A"' in page and "bogus" not in page
    assert ">Core Sul</a>" not in login(app, "leitor", READ_PW).get("/relatorios").get_data(as_text=True)
    post(c, "/relatorios/filtros", label="Core Sul", delete="1")
    assert ">Core Sul</a>" not in c.get("/relatorios").get_data(as_text=True)
    # exportar CSV (só os problemas únicos, com "também em")
    r = c.get("/relatorios/problemas.csv?periodo=24h")
    txt = r.get_data(as_text=True)
    assert txt.startswith("﻿Severidade;Módulo") and txt.count("Timeout") == 1 and "System Health Check" in txt
    assert "Environment Health Check" in txt.split("\r\n")[1] or "System Health Check" in txt.split("\r\n")[1]
    # PDF: sem Chromium aqui, simula o gerador
    from noc_toolkit.core import pdf as pdfmod
    seen = {}

    def fake(html, path, settings, **kw):
        seen["html"], seen["title"] = html, kw.get("title")
        path.write_bytes(b"%PDF-1.4 fake")
        return path
    monkeypatch.setattr(pdfmod, "html_to_pdf", fake)
    r = c.get("/relatorios/problemas.pdf?periodo=24h&titulo=Chamado 12345")
    assert r.status_code == 200 and r.data.startswith(b"%PDF") and "Chamado%2012345.pdf" in r.headers["Content-Disposition"]
    assert "Chamado 12345" in seen["html"] and "REPETIDO" in seen["html"] and "período: Últimas 24 h" in seen["html"]


def test_theme_preview_tv_theme_update_notice(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    name = "system_health_20261214_080000.html"
    (rep / name).write_text('<html><head><meta http-equiv="Content-Security-Policy" content="default-src \'none\'">'
                            '<style id="theme-org">:root{--accent:#0050a0}</style></head><body><h1>System Health Check'
                            '</h1></body></html>')
    c = login(app)
    page = c.get("/identificacao").get_data(as_text=True)
    assert 'class="theme-preview-link" href="/identificacao/previa?tema=padrao"' in page
    assert 'name="tv_color_theme" value=""' in page and "Igual ao da empresa" in page
    r = c.get("/identificacao/previa?tema=roxo")
    doc = r.get_data(as_text=True)
    assert r.status_code == 200 and "--accent:#660099" in doc and "#0050a0" not in doc and "nada foi gravado" in doc
    assert "script-src 'sha256-" in r.headers["Content-Security-Policy"]
    assert "#0050a0" in (rep / name).read_text()
    assert c.get("/identificacao/previa?tema=verde").status_code == 404
    # tema do modo TV: só na TV
    post(c, "/identificacao", organization="Prov X", department="NOC", color_theme="azul", tv_color_theme="rosa")
    assert "tv_color_theme: rosa" in (root / "config" / "settings.yaml").read_text()
    assert "--accent:#a01049" in c.get("/?tv=1").get_data(as_text=True)
    home = c.get("/").get_data(as_text=True)
    assert "--accent:#004a94" in home and "--accent:#a01049" not in home
    post(c, "/preferencias/cores", color_theme="roxo")                    # tema pessoal não muda a TV
    assert "--accent:#a01049" in c.get("/?tv=1").get_data(as_text=True)
    # aviso de versão nova: só acesso total
    upd = app.extensions["noc"]["updater"]
    upd.fetch = lambda root: "99.0.0"
    upd.path.unlink(missing_ok=True)
    upd.status(wait=True)
    page = c.get("/").get_data(as_text=True)
    assert "Versão nova disponível: v99.0.0" in page and "git pull" in page
    assert "Versão nova disponível" not in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)
    upd.fetch = lambda root: "0.0.1"
    upd.path.unlink()
    upd.status(wait=True)
    assert "Versão nova disponível" not in c.get("/").get_data(as_text=True)


def test_schedule_runs_logged(inst, tmp_path):
    root, app = inst
    from noc_toolkit.core.schedlog import SchedLog
    from datetime import datetime, timedelta
    log = SchedLog(root / "state" / "schedule_runs.jsonl")
    rid = log.start("diaria-core", ["system", "bgp"], "tags=core")
    log.end(rid, "diaria-core", [{"module": "system", "rc": 2, "report": "system_health_20261214_080000.html",
                                 "seconds": 12.5}, {"module": "bgp", "rc": 0, "report": "", "seconds": 3}],
            datetime.now() - timedelta(seconds=16))
    log.start("noturna", ["gpon"], "todos")                                  # sem fim: rodando
    import json
    old = {"id": "x1", "event": "start", "job": "velha", "modules": ["bgp"], "filters": "",
           "at": (datetime.now() - timedelta(hours=8)).isoformat(timespec="seconds"), "origin": "painel:ana"}
    with log.path.open("a") as fh:
        fh.write(json.dumps(old) + "\n")
    runs = {r["job"]: r for r in log.runs()}
    assert runs["diaria-core"]["status"] == "crítico" and runs["noturna"]["status"] == "rodando"
    assert runs["velha"]["status"] == "interrompida"
    c = login(app)
    page = c.get("/agendas").get_data(as_text=True)
    assert "Execuções das agendas" in page and "diaria-core" in page and "INTERROMPIDA" in page
    assert "painel — ana" in page and "CRÍTICO" in page
    tbl = c.get("/agendas?resultado=crítico").get_data(as_text=True).split("<th>Início</th>")[1]
    assert "diaria-core" in tbl and "<b>noturna</b>" not in tbl
    (root / "logs").mkdir(exist_ok=True)
    (root / "logs" / "schedule.log").write_text("=== diaria-core · system\nnoc-toolkit system --tag core\n")
    assert "noc-toolkit system --tag core" in c.get("/agendas/log").get_data(as_text=True)
    assert login(app, "leitor", READ_PW).get("/agendas/log").status_code == 403


def test_schedule_run_cli_writes_log(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    from noc_toolkit.core.schedlog import SchedLog
    ROOT = Path(__file__).resolve().parents[1]
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "schedule.yaml").write_text("jobs:\n  - name: teste\n    modules: [system]\n    at: ['03:00']\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path), "NOC_TOOLKIT_ORIGIN": "painel:ana"}
    subprocess.run([sys.executable, "-m", "noc_toolkit", "schedule", "run", "--file", "config/schedule.yaml",
                    "teste"], cwd=tmp_path, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    runs = SchedLog(tmp_path / "state" / "schedule_runs.jsonl").runs()
    assert runs and runs[0]["job"] == "teste" and runs[0]["origin"] == "painel:ana" and runs[0]["end"]
    assert runs[0]["results"][0]["module"] == "system"


def test_update_check_reads_git_tags(tmp_path):
    import subprocess
    from noc_toolkit.web.update_check import latest_from_git, _ver
    origin, clone = tmp_path / "origin", tmp_path / "clone"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
    subprocess.run(git + ["init", "-q", str(origin)], check=True)
    subprocess.run(git + ["-C", str(origin), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    for t in ("v0.9.0", "v0.10.2", "v0.10.10", "nightly"):
        subprocess.run(git + ["-C", str(origin), "tag", t], check=True)
    subprocess.run(git + ["clone", "-q", str(origin), str(clone)], check=True)
    assert latest_from_git(clone) == "0.10.10" and _ver("0.10.10") > _ver("0.9.0")
    import pytest
    with pytest.raises(RuntimeError):
        latest_from_git(tmp_path)


def test_cron_and_missed_schedules():
    from datetime import datetime, timedelta
    from noc_toolkit.core.schedlog import Cron, missed
    from noc_toolkit.core.schedule import Job
    mon = datetime(2026, 12, 14, 10, 0)                                    # segunda-feira
    assert Cron("10 3 * * 1-5").last_before(mon) == datetime(2026, 12, 14, 3, 10)
    assert Cron("0 6,18 * * mon-fri").last_before(datetime(2026, 12, 13, 12)) == datetime(2026, 12, 11, 18, 0)
    assert Cron("*/30 * * * *").last_before(datetime(2026, 12, 14, 10, 17)) == datetime(2026, 12, 14, 10, 0)
    assert Cron("0 0 1 * 0").match(datetime(2026, 12, 1)) and Cron("0 0 1 * 0").match(datetime(2026, 12, 6))
    jobs = [Job("a", ["system"], cron=["10 3 * * *"]), Job("b", ["bgp"], cron=["0 8 * * *"]),
            Job("c", ["bgp"], cron=["0 9 * * *"], enabled=False), Job("d", ["bgp"], cron=["50 9 * * *"])]
    runs = [{"job": "b", "start_dt": datetime(2026, 12, 14, 8, 0, 20), "status": "ok"},
            {"job": "a", "start_dt": datetime(2026, 12, 13, 3, 10), "status": "ok"},
            {"job": "d", "start_dt": datetime(2026, 12, 13, 9, 50), "status": "ok"}]
    m = missed(jobs, runs, mon, since=datetime(2026, 12, 1))
    assert [x["job"] for x in m] == ["a"] and m[0]["expected"] == datetime(2026, 12, 14, 3, 10)
    assert m[0]["last"]["start_dt"].day == 13                    # "d" de hoje (09:50) ainda está na tolerância
    assert missed(jobs, runs, mon, since=datetime(2026, 12, 14, 5)) == []   # antes de começar a registrar


def test_schedule_missed_alert_and_duration_chart(inst):
    root, app = inst
    from datetime import datetime, timedelta
    from noc_toolkit.core.schedlog import SchedLog
    (root / "config" / "schedule.yaml").write_text(
        "jobs:\n  - name: madrugada\n    modules: [system]\n    cron: ['*/5 * * * *']\n"
        "  - name: diaria\n    modules: [bgp]\n    at: ['00:00']\n")
    log = SchedLog(root / "state" / "schedule_runs.jsonl")
    log.path.parent.mkdir(exist_ok=True)
    log.path.with_name(log.path.name + ".since").write_text((datetime.now() - timedelta(days=3)).isoformat())
    for d in (3, 2, 1):
        start = datetime.now() - timedelta(days=d)
        rid = log.start("diaria", ["bgp"], "")
        log.end(rid, "diaria", [{"module": "bgp", "rc": 0, "report": "", "seconds": 60 * d}], start)
    c = login(app)
    home = c.get("/").get_data(as_text=True)
    assert "agenda(s) não rodaram no horário previsto" in home and "<b>madrugada</b>" in home
    assert "não estão instaladas no cron" in home or "Não consegui ler o crontab" in home
    assert "não rodaram" not in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)
    page = c.get("/agendas").get_data(as_text=True)
    assert "Duração das execuções" in page and "diaria" in page and "média" in page and "<polyline" in page
    assert "Duração das execuções" not in c.get("/agendas?agenda=madrugada").get_data(as_text=True)


def test_pagination_counter_and_per_page(inst):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()
    for i in range(45):
        ts = now - timedelta(minutes=i)
        (rep / f"system_health_{ts:%Y%m%d_%H%M%S}.html").write_text("<h1>System</h1>")
    c = login(app)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "Mostrando <b>1–20</b> de <b>45</b> relatório(s)" in page and page.count("_health_") >= 20
    assert 'href="/relatorios?pg=2#lista"' in page and "<b>20</b>" in page
    page = c.get("/relatorios?pg=3").get_data(as_text=True)
    assert "Mostrando <b>41–45</b> de <b>45</b>" in page
    page = c.get("/relatorios?pp=50").get_data(as_text=True)
    assert "Mostrando <b>1–45</b> de <b>45</b>" in page
    assert "Mostrando <b>1–45</b>" in c.get("/relatorios").get_data(as_text=True)      # escolha fica na sessão
    assert "Mostrando <b>1–45</b>" in c.get("/relatorios?pp=todos").get_data(as_text=True)
    assert "Mostrando <b>1–20</b>" in c.get("/relatorios?pp=20&pg=99").get_data(as_text=True).replace("21–40", "")\
        or "Mostrando <b>41–45</b>" in c.get("/relatorios?pp=20&pg=99").get_data(as_text=True)
    for url in ("/auditoria", "/equipamentos", "/tratativas", "/agendas"):
        assert c.get(url).status_code == 200


def test_totals_growth_repeated_and_module_chart(inst):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()

    def mk(mod, ts, rows):
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        devs = "".join(f'<details class="device" id="device-SW-{x}"></details>' for x in "ABC")
        (rep / f"{mod}_health_{ts:%Y%m%d_%H%M%S}.html").write_text(f"<h1>T</h1><table>{body}</table>{devs}")
    mk("environment", now - timedelta(days=2), [("warning", "SW-A", "Gi0/1", "sem descrição")])
    mk("environment", now - timedelta(hours=1), [("warning", d, f"Gi0/{i}", "sem descrição")
                                                  for d in ("SW-A", "SW-B", "SW-C") for i in range(1, 4)])
    mk("system", now - timedelta(hours=1), [("critical", "SW-A", "CPU", "CPU 95%")])
    c = login(app)
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "De onde veio a alta" in page and "+3" in page and "Problemas mais repetidos" in page
    assert "<b>9</b>" in page and "SW-A, SW-B, SW-C" in page
    page = c.get("/?view=totais&evo=modulo").get_data(as_text=True)
    assert 'class="seg on" href="/?evo=modulo&amp;view=totais#evolucao"' in page or "Por módulo</a>" in page
    assert page.count('<polyline class="ln" style="stroke:') == 2 and "Environment" in page


def test_totals_result_and_files_are_cached(inst, monkeypatch):
    root, app = inst
    from noc_toolkit.web import totals as T
    from noc_toolkit.core import inventory as inv
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    (rep / "system_health_20261214_080000.html").write_text(
        '<table><tr class="sev-warning"><td>x</td><td><a href="#device-SW-A" data-jump="SW-A">SW-A</a></td>'
        '<td class="mono">CPU</td><td>CPU 85%</td></tr></table>')
    calls = {"agg": 0, "inv": 0}
    real_agg, real_inv = T.aggregate, inv.load_inventory
    monkeypatch.setattr(T, "aggregate", lambda *a, **k: (calls.__setitem__("agg", calls["agg"] + 1), real_agg(*a, **k))[1])
    import noc_toolkit.web.routes.helpers as helpers
    monkeypatch.setattr(helpers, "load_inventory", lambda p: (calls.__setitem__("inv", calls["inv"] + 1), real_inv(p))[1])
    T._agg_cache.clear()
    c = login(app)
    for _ in range(3):
        assert c.get("/?view=totais").status_code == 200
    assert calls["agg"] == 1
    n = calls["inv"]
    c.get("/?view=totais")
    assert calls["inv"] == n                                                      # inventário em cache (mtime)
    inv_file = root / "inventory" / "devices.yaml"
    inv_file.write_text(inv_file.read_text() + "\n")
    c.get("/?view=totais")
    assert calls["inv"] == n + 1 and calls["agg"] == 1             # relê o inventário; tags iguais = mesmo total
    import os
    f = rep / "system_health_20261214_080000.html"
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))
    c.get("/?view=totais")
    assert calls["agg"] == 2                                       # relatório mudou: recalcula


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


def test_totals_background_warmup_and_performance_page(inst, monkeypatch):
    """Muitos relatórios ainda não lidos: Totais lê em segundo plano (com progresso) e a página Desempenho grava."""
    import time
    from datetime import datetime, timedelta

    from noc_toolkit.web import totals as T
    root, app = inst
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()
    for i in range(60):
        ts = now - timedelta(hours=i + 1)
        (rep / f"system_health_{ts.strftime('%Y%m%d_%H%M%S')}.html").write_text(
            '<table><tr class="sev-warning"><td>x</td><td><a href="#device-SW-A" data-jump="SW-A">SW-A</a></td>'
            f'<td class="mono">CPU</td><td>CPU {80 + i % 9}%</td></tr></table>'
            '<details class="device" id="device-SW-A"></details>')
    T.clear_cache()
    c = login(app)
    import threading
    go, real = threading.Event(), T.parse_many                # a leitura só anda depois das duas conferências
    monkeypatch.setattr(T, "parse_many", lambda *a, **kw: (go.wait(30), real(*a, **kw))[1])
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Calculando os totais" in page and 'id="tot-warming"' in page
    r = c.get("/totais.csv?view=totais")
    assert r.status_code == 302
    go.set()
    for _ in range(300):
        if not T.warm_status()["running"]:
            break
        time.sleep(0.1)
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Calculando os totais" not in page and "Evolução — problemas abertos por dia" in page
    # Desempenho
    page = c.get("/desempenho").get_data(as_text=True)
    assert "núcleo" in page and "0 ainda não lido" in page.replace("<b>", "").replace("</b>", "")
    r = post(c, "/desempenho", action="gravar", workers="20", threads="16", totals_workers="3")
    assert "reiniciar o serviço" in c.get(r.headers["Location"]).get_data(as_text=True)
    st = (root / "config/settings.yaml").read_text()
    assert "workers: 20" in st and "threads: 16" in st and "totals_workers: 3" in st
    r = post(c, "/desempenho", action="gravar", workers="0", threads="16", totals_workers="3")
    assert "de 1 a 200" in c.get(r.headers["Location"]).get_data(as_text=True)
    r = post(c, "/desempenho", action="ler", limpar="1")
    assert r.status_code == 302
    for _ in range(300):
        if not T.warm_status()["running"]:
            break
        time.sleep(0.1)
    assert T.warm_status()["total"] == 60
    assert "desempenho" in (root / "logs/web-audit.log").read_text()


def test_web_threads_from_settings(inst, monkeypatch):
    import waitress

    from noc_toolkit.cli import main
    root, app = inst
    got = {}
    monkeypatch.setattr(waitress, "serve", lambda app, **kw: got.update(kw))
    monkeypatch.chdir(root)
    st = root / "config/settings.yaml"
    st.write_text(st.read_text().replace("\nweb:\n", "\nweb:\n  threads: 12\n", 1) if "\nweb:\n" in st.read_text()
                  else st.read_text() + "\nweb:\n  threads: 12\n")
    assert main(["web"]) == 0 and got["threads"] == 12
    assert main(["web", "--threads", "4"]) == 0 and got["threads"] == 4



def test_2fa_toggle_per_user_and_notice(inst):
    root, app = inst
    users = app.extensions["noc"]["users"]
    admin = login(app)
    page = admin.get("/usuarios").get_data(as_text=True)
    assert "Ativar 2FA" in page and "desativado" in page
    # leitor sem 2FA: o aviso recomenda ativar; admin vê quantos estão sem
    leitor = login(app, "leitor", READ_PW)
    home = leitor.get("/").get_data(as_text=True)
    assert "Verificação em duas etapas desativada na sua conta" in home and "/2fa/ativar" in home
    assert "usuário(s)" in admin.get("/").get_data(as_text=True) or "sem verificação" in admin.get("/").get_data(
        as_text=True) or "outro(s)" in admin.get("/").get_data(as_text=True)
    # ativar pelo administrador: pendente; no próximo acesso o leitor vai para o cadastro
    r = post(admin, "/usuarios/2fa-ativar", name="leitor")
    assert "2FA ativado para leitor" in admin.get(r.headers["Location"]).get_data(as_text=True)
    assert users.get("leitor")["mfa_required"] and not users.get("leitor")["totp_enabled"]
    assert leitor.get("/equipamentos").status_code == 302
    c = app.test_client()
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "leitor", "password": READ_PW})
    assert r.headers["Location"].endswith("/2fa/ativar")
    assert "pendente" in admin.get("/usuarios").get_data(as_text=True)
    # o próprio leitor não desliga o 2FA que o administrador exigiu
    enroll(users, "leitor")
    leitor = login(app, "leitor", READ_PW)
    assert "desativada na sua conta" not in leitor.get("/").get_data(as_text=True)
    r = leitor.post("/2fa/desativar", data={"csrf": leitor.csrf, "password": READ_PW,
                                             "code": next_code(users, "leitor")})
    assert r.status_code == 403
    # desativar pelo administrador: volta a só senha e apaga o cadastro
    post(admin, "/usuarios/2fa-desativar", my_password=ADMIN_PW, name="leitor")
    u = users.get("leitor")
    assert not u["mfa_required"] and not u["totp_enabled"]
    c = app.test_client()
    r = c.post("/login", data={"csrf": tok(c.get("/login")), "user": "leitor", "password": READ_PW})
    assert r.status_code == 302 and not r.headers["Location"].endswith(("/2fa", "/2fa/ativar"))
    log = (root / "logs/web-audit.log").read_text()
    assert "usuario-2fa-ativar" in log and "usuario-2fa-desativar" in log


def test_group_requires_2fa(inst):
    root, app = inst
    users = app.extensions["noc"]["users"]
    admin = login(app)
    # grupo com 2FA obrigatório; o leitor entra nele
    post(admin, "/grupos", action="salvar", name="suporte-avancado", desc="Suporte Avançado", mfa="1",
         perm_bgp="ver")
    assert users.groups()["suporte-avancado"]["mfa"] is True
    page = admin.get("/grupos").get_data(as_text=True)
    assert "2FA obrigatório" in page and 'name="mfa" value="1" checked' in page
    leitor = login(app, "leitor", READ_PW)
    assert leitor.get("/equipamentos").status_code == 200          # ainda fora do grupo
    users.set_user_groups("leitor", ["suporte-avancado"])
    r = leitor.get("/equipamentos")
    assert r.status_code == 302 and r.headers["Location"].endswith("/2fa/ativar")
    page = admin.get("/usuarios").get_data(as_text=True)
    assert "pendente" in page and "grupo suporte-avancado" in page
    assert "pendente: leitor" in admin.get("/grupos").get_data(as_text=True)
    # nem o administrador desliga individualmente enquanto o grupo exigir
    r = post(admin, "/usuarios/2fa-desativar", my_password=ADMIN_PW, name="leitor")
    assert "exige 2FA dos membros" in admin.get(r.headers["Location"]).get_data(as_text=True)
    # cadastrou: entra; não consegue desligar o próprio
    enroll(users, "leitor")
    leitor = login(app, "leitor", READ_PW)
    assert leitor.get("/equipamentos").status_code == 200
    r = leitor.post("/2fa/desativar", data={"csrf": leitor.csrf, "password": READ_PW,
                                             "code": next_code(users, "leitor")})
    assert r.status_code == 403
    # desmarcar a exigência no grupo libera
    post(admin, "/grupos", action="salvar", name="suporte-avancado", desc="Suporte Avançado", perm_bgp="ver")
    assert not users.groups()["suporte-avancado"]["mfa"]
    post(admin, "/usuarios/2fa-desativar", my_password=ADMIN_PW, name="leitor")
    assert not users.get("leitor")["totp_enabled"]
    log = (root / "logs/web-audit.log").read_text()
    assert '"exige_2fa": true' in log


def test_manual_page(inst):
    import re
    _, app = inst
    anon = app.test_client()
    assert anon.get("/manual").status_code == 302                       # exige login
    c = login(app, "leitor", READ_PW)
    html = c.get("/manual").get_data(as_text=True)
    assert 'href="/manual"' in html and ">Manual</a>" in html          # link no menu, ao lado de Configurações
    assert "<h1" in html and 'id="sumário"' in html and "<table>" in html and "<pre><code>" in html
    ids = set(re.findall(r'id="([^"]+)"', html))
    links = re.findall(r'href="#([^"]+)"', html)
    assert len(links) >= 15 and not [x for x in links if x not in ids]   # sumário sem âncora quebrada
    assert "<script" not in html.split("<article", 1)[1].split("</article>", 1)[0]


def test_about_page(inst):
    _, app = inst
    anon = app.test_client()
    assert anon.get("/sobre").status_code == 302                        # exige login
    assert 'href="/sobre"' not in anon.get("/login").get_data(as_text=True)
    c = login(app, "leitor", READ_PW)
    assert '<a href="/sobre">Sobre</a>' in c.get("/manual").get_data(as_text=True)
    html = c.get("/sobre").get_data(as_text=True)
    assert '<a href="https://carreira.bernardi.inf.br/" rel="noopener" target="_blank">Lucas José Bernardi</a>' in html
    assert 'href="https://github.com/ljbernardi/noc-toolkit"' in html
    assert 'href="https://github.com/ljbernardi/noc-toolkit/blob/main/LICENSE"' in html and ">Apache-2.0</a>" in html


def test_manual_render_escapes():
    from noc_toolkit.web import manual
    body, heads = manual.render("## 2. Início: X\n\nTexto **b** `<x>` [l](javascript:alert(1)) <script>\n")
    s = str(body)
    assert heads == [(2, "2. Início: X", "2-início-x")]
    assert "<script>" not in s and "&lt;x&gt;" in s and 'href="#"' in s and "<b>b</b>" in s


def test_manual_help_search_pdf(inst, monkeypatch):
    import re
    from noc_toolkit.web import manual
    _, app = inst
    heads = {sid for lvl, _t, sid in manual.load()[1] if lvl == 2}
    for _prefixes, num in manual.HELP:                     # toda tela mapeada aponta para uma seção que existe
        assert any(t.startswith(f"{num}. ") for lvl, t, _s in manual.load()[1] if lvl == 2), num
    c = login(app)
    for url, sec in [("/equipamentos", "8-"), ("/agendas", "11-"), ("/auditoria", "12-"), ("/", "3-")]:
        html = c.get(url).get_data(as_text=True)
        m = re.search(r'class="helpq" href="/manual#([^"]+)"', html)
        assert m and m.group(1) in heads and m.group(1).startswith(sec), url
    page = c.get("/manual").get_data(as_text=True)
    assert 'id="manq"' in page and 'href="/manual.pdf"' in page and 'class="helpq"' not in page
    assert page.count('<section class="msec"') >= 15 and 'id="sumario-sec"' in page

    import noc_toolkit.core.pdf as pdf

    def fake(html, path, s, **kw):
        assert "Manual de operação" in html and "<section" in html and "<script" not in html
        path.write_bytes(b"%PDF-1.4 fake")
        return path
    monkeypatch.setattr(pdf, "html_to_pdf", fake)
    r = c.get("/manual.pdf")
    assert r.status_code == 200 and r.data.startswith(b"%PDF") and "manual-noc-toolkit-v" in r.headers["Content-Disposition"]

    def broken(*a, **k):
        raise pdf.PdfError("sem chromium")
    monkeypatch.setattr(pdf, "html_to_pdf", broken)
    r = c.get("/manual.pdf")
    assert r.status_code == 302 and r.headers["Location"].endswith("/manual")


def test_logs_download_and_export(inst):
    import io
    import zipfile
    tmp, app = inst
    logs = tmp / "logs"
    logs.mkdir(exist_ok=True)
    (logs / "noc-toolkit.log.1").write_text("2026-12-05 10:00:00,000 WARNING noc_toolkit.core.runner: X (192.0.2.6): antigo\n")
    (logs / "noc-toolkit.log").write_text(
        "2026-12-06 10:00:00,000 INFO    noc_toolkit: ok\n"
        "2026-12-06 10:00:01,000 ERROR   noc_toolkit.core.runner: X (192.0.2.6): =falha\nTraceback (x)\n")
    c = login(app)
    page = c.get("/auditoria?aba=logs&nivel=WARNING").get_data(as_text=True)
    assert "Exportar filtrado" in page and "/auditoria/logs/exportar?aba=logs&amp;nivel=WARNING&amp;formato=csv" in page
    r = c.get("/auditoria/logs/baixar?fonte=toolkit")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == ["noc-toolkit.log", "noc-toolkit.log.1"]
    r = c.get("/auditoria/logs/exportar?nivel=WARNING&ip=192.0.2.6&formato=txt")
    txt = r.get_data(as_text=True)
    assert "filtrado" in r.headers["Content-Disposition"]
    assert txt.splitlines() == ["2026-12-05 10:00:00 WARNING noc_toolkit.core.runner: X (192.0.2.6): antigo",
                                "2026-12-06 10:00:01 ERROR   noc_toolkit.core.runner: X (192.0.2.6): =falha",
                                "Traceback (x)"]
    csvt = c.get("/auditoria/logs/exportar?formato=csv").get_data(as_text=True)
    assert csvt.startswith("\ufeffQuando;Nível") and csvt.count("\r\n") == 4 and ";'=falha" not in csvt  # mensagem começa com X
    assert c.get("/auditoria/logs/baixar?fonte=cron").status_code == 302        # sem schedule.log ainda
    r = c.get("/auditoria/baixar")
    assert r.status_code == 200 and b"logs-baixar" in r.data and b"logs-exportar" in r.data
    r = c.get("/auditoria/baixar?formato=csv&q=logs-exportar")
    body = r.get_data(as_text=True)
    assert "filtrada" in r.headers["Content-Disposition"] and body.count("logs-exportar") == 2
    leitor = login(app, "leitor", READ_PW)
    for url in ("/auditoria/logs/baixar", "/auditoria/logs/exportar", "/auditoria/baixar"):
        assert leitor.get(url).status_code in (302, 403)


def test_builtin_default_profile_editable_without_section(inst):
    """Perfil "default" só pelo padrão interno (settings.yaml sem credentials.default): editar não pode dar
    KeyError, e o username_env do padrão não pode voltar a valer depois da troca."""
    import yaml as _y
    from noc_toolkit.core.settings import load_settings
    root, app = inst
    cfgp = root / "config" / "settings.yaml"
    data = _y.safe_load(cfgp.read_text())
    data["credentials"] = {"juniper": {"username": "x", "password_env": "NOC_JUNIPER_PASSWORD"}}
    cfgp.write_text(_y.safe_dump(data, allow_unicode=True))
    c = login(app)
    r = post(c, "/credenciais/default/usuario", username="noc-leitura")
    assert r.status_code == 302 and "Usuário do perfil default alterado" in c.get("/credenciais").get_data(as_text=True)
    s = load_settings(cfgp)
    prof = s["credentials"]["default"]
    assert prof["username"] == "noc-leitura" and prof.get("username_env") is None
    assert prof["password_env"] == "NOC_SSH_PASSWORD" and "juniper" in s["credentials"]
    r = post(c, "/credenciais/default/chave", action="gerar")
    assert r.status_code == 302
    prof = load_settings(cfgp)["credentials"]["default"]
    assert prof["key_file"] and prof["password_env"] == "NOC_SSH_PASSWORD"
    post(c, "/credenciais/default/chave", action="remover")
    assert not load_settings(cfgp)["credentials"]["default"].get("key_file")
    # apagar o padrão interno: recusado com mensagem, sem erro
    r = post(c, "/credenciais/default/apagar")
    assert r.status_code == 302 and "default" in load_settings(cfgp)["credentials"]
    page = c.get("/credenciais").get_data(as_text=True)
    assert "não pode ser apagado" in page or "usado por" in page


def test_backup_tabs_auto_and_remote(inst, monkeypatch):
    import http.server
    import threading as _th
    from noc_toolkit.core.settings import load_settings
    root, app = inst
    c = login(app)
    page = c.get("/backup").get_data(as_text=True)
    assert "Backup automático local" in page and "servidor externo" in page and "Restaurar de um arquivo" not in page
    page = c.get("/backup?aba=restaurar").get_data(as_text=True)
    assert "Restaurar de um arquivo" in page and "Backup automático local" not in page
    # automático: grava no settings.yaml e instala o bloco próprio no crontab
    r = post(c, "/backup/automatico", enabled="1", frequency="weekly", weekday="0", time="03:15", keep="5")
    assert r.status_code == 302
    s = load_settings(root / "config" / "settings.yaml")
    assert s["backup"]["auto"]["enabled"] is True and s["backup"]["auto"]["time"] == "03:15"
    ct = (root / "crontab.txt").read_text()
    assert "15 3 * * 0 cd " in ct and "backup --auto" in ct and "backup automático (painel web)" in ct
    assert "instalado no cron" in c.get("/backup").get_data(as_text=True)
    assert post(c, "/backup/automatico", time="25:00").status_code == 302
    assert load_settings(root / "config" / "settings.yaml")["backup"]["auto"]["time"] == "03:15"   # inválido: não grava
    # servidor externo S3 local: segredos no .env, nunca no YAML nem na página
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    store = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_PUT(self):
            store[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_DELETE(self):
            store.pop(self.path, None)
            self.send_response(204)
            self.end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = post(c, "/backup/externo", enabled="1", protocol="s3", bucket="meu-bkt", region="sa-east-1",
                 endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http="1", path="noc", keep="3",
                 s3_access="AKIAPAINEL", s3_secret="SEGREDO-S3-xyz")
        assert r.status_code == 302
        yml = (root / "config" / "settings.yaml").read_text()
        assert "meu-bkt" in yml and "SEGREDO-S3" not in yml and "AKIAPAINEL" not in yml
        assert "SEGREDO-S3-xyz" in (root / ".env").read_text()
        page = c.get("/backup").get_data(as_text=True)
        assert "SEGREDO-S3" not in page and "gravadas" in page and "S3 s3://meu-bkt/noc/" in page
        r = post(c, "/backup/externo/testar")
        msgs = c.get("/backup").get_data(as_text=True)
        assert "envio e remoção de um arquivo de teste" in msgs and not store
        post(c, "/backup", action="gerar")
        name = sorted(p.name for p in (root / "state" / "backups").glob("*.tar.gz"))[-1]
        post(c, "/backup/enviar", name=name)
        assert f"/meu-bkt/noc/{name}" in store
    finally:
        srv.shutdown()
    audit_txt = (root / "logs" / "web-audit.log").read_text()
    for a in ("backup-automatico-config", "backup-externo-config", "backup-externo-teste", "backup-enviado-externo"):
        assert a in audit_txt
    assert "SEGREDO-S3" not in audit_txt
    # inválidos
    post(c, "/backup/externo", enabled="1", protocol="sftp", host="a b", username="x")
    assert "servidor inválido" in c.get("/backup").get_data(as_text=True)


def test_backup_encryption_remote_restore_and_home_alert(inst, monkeypatch):
    import http.server
    import threading as _th
    from noc_toolkit.core import backup_auto as bauto
    from noc_toolkit.core import backup_crypt as bc
    root, app = inst
    c = login(app)
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    store = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b""):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            store[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self._send(200)

        def do_DELETE(self):
            store.pop(self.path, None)
            self._send(204)

        def do_GET(self):
            if "?" in self.path:
                keys = "".join(f"<Contents><Key>{k[len('/bkt/'):]}</Key><Size>{len(v)}</Size></Contents>"
                               for k, v in store.items())
                self._send(200, f"<ListBucketResult>{keys}<IsTruncated>false</IsTruncated></ListBucketResult>".encode())
            else:
                self._send(200, store[self.path]) if self.path in store else self._send(404)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # senha de criptografia gerada: aparece uma vez, fica só no .env
        post(c, "/backup/externo/senha-cifra", action="gerar", password=ADMIN_PW)
        page = c.get("/backup").get_data(as_text=True)
        pw = re.search(r'<span class="mono" style="user-select:all">([^<]+)</span>', page).group(1)
        assert len(pw) >= 30 and pw in (root / ".env").read_text()
        assert pw not in c.get("/backup").get_data(as_text=True)                    # só uma vez
        assert pw not in (root / "logs" / "web-audit.log").read_text()
        post(c, "/backup/externo", enabled="1", protocol="s3", bucket="bkt", region="sa-east-1", encrypt="1",
             endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http="1", s3_access="AKIA", s3_secret="SEGREDO")
        post(c, "/backup", action="gerar", label="para-enviar")
        name = next((root / "state" / "backups").glob("*_para-enviar.tar.gz")).name
        post(c, "/backup/enviar", name=name)
        key = f"/bkt/noc-toolkit/{name}.enc"
        assert key in store and store[key].startswith(bc.MAGIC)
        # lista do servidor externo na aba Restauração e restauração direta
        page = c.get("/backup?aba=restaurar&remoto=1").get_data(as_text=True)
        assert f"{name}.enc" in page and "cifrado" in page and "Baixar e restaurar" in page
        (root / "state" / "backups" / name).unlink()
        cfgp = root / "config" / "settings.yaml"
        before = cfgp.read_text()
        cfgp.write_text(before + "\n# alterado depois do backup\n")
        r = post(c, "/backup/externo/restaurar", name=name + ".enc", password=ADMIN_PW, confirm="RESTAURAR")
        assert r.status_code == 302
        assert "# alterado depois do backup" not in cfgp.read_text()
        assert (root / "state" / "backups" / name).is_file()
        assert not list((root / "state" / "backups").glob("*.enc"))
        txt = (root / "logs" / "web-audit.log").read_text()
        assert "backup-externo-baixado" in txt and "backup-restaurado" in txt
    finally:
        srv.shutdown()
    # aviso no Início: último backup automático com erro
    post(c, "/backup/automatico", enabled="1", time="02:30", keep="3")
    bauto.save_status(root / "state", {"started": "2026-12-17T02:30:00", "ok": False, "error": "disco cheio"})
    home = c.get("/").get_data(as_text=True)
    assert "Backup:" in home and "disco cheio" in home
    leitor = login(app, "leitor", READ_PW)
    assert "disco cheio" not in leitor.get("/").get_data(as_text=True)


def test_backup_verify_panel_alarm_for_all_admins(inst):
    from noc_toolkit.core import backup_verify as bver
    root, app = inst
    c = login(app)
    # teste manual sem nenhum backup: falha e abre o alarme vermelho, visível em qualquer tela para admin
    r = post(c, "/backup/verificacao/testar")
    assert r.status_code == 302
    for url in ("/", "/equipamentos", "/backup?aba=restaurar"):
        html = c.get(url).get_data(as_text=True)
        assert "ALARME: teste de restauração do backup falhou" in html and "Reconhecer alarme" in html, url
    leitor = login(app, "leitor", READ_PW)
    assert "ALARME" not in leitor.get("/").get_data(as_text=True)
    # outro administrador também vê
    app.extensions["noc"]["users"].add("admin2", "Outro-Admin-pw-123", "admin")
    enroll(app.extensions["noc"]["users"], "admin2")
    c2 = login(app, "admin2", "Outro-Admin-pw-123")
    assert "Reconhecer alarme" in c2.get("/").get_data(as_text=True)
    # reconhecer: sai o vermelho, fica o aviso aguardando validação (para todos os admins)
    r = post(c2, "/backup/verificacao/reconhecer", note="olhando o servidor", next="/equipamentos")
    assert r.status_code == 302 and r.headers["Location"].endswith("/equipamentos")
    html = c.get("/").get_data(as_text=True)
    assert "Reconhecer alarme" not in html and "Alarme de backup reconhecido" in html and "admin2" in html
    assert "olhando o servidor" in html
    # teste com sucesso encerra
    post(c, "/backup", action="gerar")
    post(c, "/backup/verificacao/testar", source="local")
    html = c.get("/backup?aba=restaurar").get_data(as_text=True)
    assert "Alarme de backup reconhecido" not in html and "ALARME" not in html and "Último alarme" in html
    assert bver.alarm(root / "state") is None
    # periódico: grava e instala a linha no bloco do backup
    post(c, "/backup/verificacao", enabled="1", frequency="weekly", weekday="1", time="04:20")
    ct = (root / "crontab.txt").read_text()
    assert "20 4 * * 1 cd " in ct and "backup --verify" in ct
    txt = (root / "logs" / "web-audit.log").read_text()
    for a in ("backup-teste-restauracao", "backup-alarme-reconhecido", "backup-teste-restauracao-config"):
        assert a in txt


def test_remote_restore_refuses_unencrypted_and_keeps_php(inst, monkeypatch):
    """v1.9.1: backup do servidor externo sem criptografia (ou .enc trocado) não é restaurado, e web/config.php
    nunca vem do servidor externo."""
    import http.server
    import threading as _th
    from noc_toolkit.core import backup as bk
    root, app = inst
    c = login(app)
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    store = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = store.get(self.path)
            if "?" in self.path:
                body = ("<ListBucketResult>" + "".join(
                    f"<Contents><Key>{k[len('/bkt/'):]}</Key><Size>{len(v)}</Size></Contents>"
                    for k, v in store.items()) + "<IsTruncated>false</IsTruncated></ListBucketResult>").encode()
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            self.wfile.write(body or b"")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        post(c, "/backup/externo", enabled="1", protocol="s3", bucket="bkt", region="sa-east-1",
             endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http="1", s3_access="AKIA", s3_secret="SEGREDO")
        (root / "web").mkdir(exist_ok=True)
        php = root / "web" / "config.php"
        php.write_text("<?php return ['tv_refresh' => 60];\n")
        post(c, "/backup", action="gerar", label="atacante")
        plain = next((root / "state" / "backups").glob("*_atacante.tar.gz"))
        data = plain.read_bytes()
        plain.unlink()
        php.write_text("<?php return [];  // atual\n")
        cfgp = root / "config" / "settings.yaml"
        marker = "\n# estado atual\n"
        cfgp.write_text(cfgp.read_text() + marker)
        # 1) arquivo com nome .enc mas sem criptografia: recusado sempre
        enc_name = plain.name + ".enc"
        store[f"/bkt/noc-toolkit/{enc_name}"] = data
        r = post(c, "/backup/externo/restaurar", name=enc_name, password=ADMIN_PW, confirm="RESTAURAR",
                 plain_ok="1")
        assert r.status_code == 302 and marker in cfgp.read_text()
        assert not (root / "state" / "backups" / enc_name).exists()
        # 2) sem criptografia e sem senha configurada: exige a confirmação
        store[f"/bkt/noc-toolkit/{plain.name}"] = data
        post(c, "/backup/externo/restaurar", name=plain.name, password=ADMIN_PW, confirm="RESTAURAR")
        assert marker in cfgp.read_text()
        (root / "state" / "backups" / plain.name).unlink(missing_ok=True)
        r = post(c, "/backup/externo/restaurar", name=plain.name, password=ADMIN_PW, confirm="RESTAURAR",
                 plain_ok="1")
        assert r.status_code == 302 and marker not in cfgp.read_text()
        assert "atual" in php.read_text()                         # web/config.php não veio do servidor externo
        # 3) com a senha de criptografia configurada: backup sem criptografia do externo é recusado
        post(c, "/backup/externo/senha-cifra", action="gerar", password=ADMIN_PW)
        cfgp.write_text(cfgp.read_text() + marker)
        (root / "state" / "backups" / plain.name).unlink(missing_ok=True)
        post(c, "/backup/externo/restaurar", name=plain.name, password=ADMIN_PW, confirm="RESTAURAR", plain_ok="1")
        assert marker in cfgp.read_text()
        page = c.get("/backup?aba=restaurar&remoto=1").get_data(as_text=True)
        assert "sem criptografia: recusado" in page
        txt = (root / "logs" / "web-audit.log").read_text()
        assert txt.count("backup-externo-recusado") == 3
        # restauração local: web/config.php só com a opção marcada
        post(c, "/backup", action="gerar", label="local")
        local = next((root / "state" / "backups").glob("*_local.tar.gz*"))
        php.write_text("<?php return [];  // mudou\n")
        post(c, "/backup", action="restaurar", name=local.name, password=ADMIN_PW, confirm="RESTAURAR")
        assert "mudou" in php.read_text()
        post(c, "/backup", action="restaurar", name=local.name, password=ADMIN_PW, confirm="RESTAURAR",
             php_config="1")
        assert "atual" in php.read_text()
        assert bk.PHP_CONFIG == "web/config.php"
    finally:
        srv.shutdown()


def test_backup_ftps_trust_certificate(inst, monkeypatch):
    from noc_toolkit.core import backup_remote as brem
    root, app = inst
    c = login(app)
    post(c, "/backup/externo", enabled="1", protocol="ftp", host="ftp.exemplo", username="bk", tls="1",
         tls_verify="1", password="pw")
    fp = brem.show_fingerprint("ab" * 32)

    def fake_send(*a, **k):
        raise brem.UnknownCert("ftp.exemplo", 21, fp, "self-signed certificate")
    monkeypatch.setattr(brem, "send", fake_send)
    post(c, "/backup/externo/testar")
    page = c.get("/backup").get_data(as_text=True)
    assert "Confiar neste certificado" in page and fp in page
    # certificado mudou entre o teste e a confirmação: nada gravado
    monkeypatch.setattr(brem, "probe_cert", lambda h, p, t=15: "cd" * 32)
    post(c, "/backup/externo/confiar-certificado", fp=fp)
    assert "tls_fingerprint: SHA256" not in (root / "config" / "settings.yaml").read_text()
    post(c, "/backup/externo/testar")
    monkeypatch.setattr(brem, "probe_cert", lambda h, p, t=15: "ab" * 32)
    r = post(c, "/backup/externo/confiar-certificado", fp=fp)
    assert r.status_code == 302 and f"tls_fingerprint: {fp}" in (root / "config" / "settings.yaml").read_text()
    import yaml
    saved = yaml.safe_load((root / "config" / "settings.yaml").read_text())
    assert brem.config(saved)["tls_fingerprint"] == "ab" * 32
    assert "backup-externo-confiar-certificado" in (root / "logs" / "web-audit.log").read_text()
    # campo inválido no formulário: não grava
    post(c, "/backup/externo", enabled="1", protocol="ftp", host="ftp.exemplo", username="bk", tls="1",
         tls_fingerprint="não é fingerprint")
    assert f"tls_fingerprint: {fp}" in (root / "config" / "settings.yaml").read_text()
    # leitura não fixa certificado
    leitor = login(app, "leitor", READ_PW)
    assert post(leitor, "/backup/externo/confiar-certificado", fp=fp).status_code == 403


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


def test_auth_failures_reader_sees_no_profile_and_get_does_not_write(inst):
    import json
    root, app = inst
    st = root / "state" / "auth_failures.json"
    c = login(app)
    devs = c.get("/equipamentos").get_data(as_text=True)
    first = re.search(r"<td><b>([^<]+)</b></td>", devs).group(1)
    st.write_text(json.dumps({"devices": {first: {"count": 2, "first": "2026-12-18T09:00:00", "last": "2026-12-18T10:00:00",
                                      "credential": "perfil-secreto", "jump_host": "bastiao-x", "message": "auth"},
                              "fantasma": {"count": 1, "first": "2026-12-18T09:00:00", "last": "2026-12-18T09:00:00",
                                           "credential": "perfil-secreto", "message": "auth"}}}))
    before = st.read_text()
    leitor = login(app, "leitor", READ_PW)
    page = leitor.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
    assert first in page and "fantasma" not in page
    assert "perfil-secreto" not in page and "bastiao-x" not in page and "Perfil / acesso" not in page
    assert st.read_text() == before                                             # GET não grava
    adm = c.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
    assert "Perfil / acesso" in adm
    # lista e formulário de equipamentos: leitura sem credencial e jump host
    lst = leitor.get("/equipamentos").get_data(as_text=True)
    assert "<th>Credencial</th>" not in lst and "<th>Jump host</th>" not in lst
    assert "<th>Credencial</th>" in c.get("/equipamentos").get_data(as_text=True)
    form = leitor.get(f"/equipamentos/{first}/editar").get_data(as_text=True)
    assert 'name="credential"' not in form and 'name="jump_host"' not in form
    # o Testar (acesso total) limpa quem saiu do inventário
    post(c, "/equipamentos/falhas-autenticacao/testar", name="fantasma")
    assert "fantasma" not in st.read_text()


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
