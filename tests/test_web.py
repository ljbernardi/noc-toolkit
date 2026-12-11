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
    app = create_app(tmp_path, Path("config/settings.yaml"), Path("inventory/devices.yaml"))
    app.config["TESTING"] = True
    users = app.extensions["noc"]["users"]
    users.add("admin", ADMIN_PW, "admin")
    users.add("leitor", READ_PW, "leitura")
    return tmp_path, app


def tok(r) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', r.get_data(as_text=True)).group(1)


def login(app, user="admin", pw=ADMIN_PW):
    c = app.test_client()
    r = c.get("/login")
    r = c.post("/login", data={"csrf": tok(r), "user": user, "password": pw})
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
    _, app = inst
    c = app.test_client()
    t = tok(c.get("/login"))
    for _ in range(auth.MAX_FAILS):
        r = c.post("/login", data={"csrf": t, "user": "admin", "password": "errada-errada"})
        assert r.status_code == 401
    r = c.post("/login", data={"csrf": t, "user": "admin", "password": ADMIN_PW})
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
    t1 = replace_block(base, "1 1 * * * job")
    assert t1 == f"A=1\n* * * * * x\n\n{BEGIN}\n1 1 * * * job\n{END}\n"
    assert replace_block(t1, "2 2 * * * novo").count(BEGIN) == 1 and "1 1 * * *" not in replace_block(t1, "2 2 * * * n")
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
    assert post(c, "/usuarios/novo", name="joao", role="leitura", password="curta", confirm="curta").status_code == 302
    assert "joao" not in [u["name"] for u in app.extensions["noc"]["users"].list()]
    post(c, "/usuarios/novo", name="joao", role="leitura", password="Segura-Pw-123x", confirm="Segura-Pw-123x")
    j = login(app, "joao", "Segura-Pw-123x")
    assert j.get("/equipamentos").status_code == 200
    post(c, "/usuarios/senha", name="joao", password="Pw-nova-segura", confirm="Pw-nova-segura")
    assert j.get("/equipamentos").status_code == 302                  # sessão antiga derrubada
    post(c, "/usuarios/perfil", name="admin", role="leitura")         # último admin: recusado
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
    assert r.status_code == 200 and "script-src 'unsafe-inline'" in r.headers["Content-Security-Policy"]
    assert c.get("/relatorios/..%2Fconfig%2Fsettings.yaml").status_code == 404
    assert c.get("/relatorios/.env").status_code == 404
