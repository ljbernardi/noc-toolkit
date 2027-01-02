"""Painel web — Minha conta: segundo fator (TOTP) e tema do usuário."""
import os
import re
import time

import pytest

pytest.importorskip("flask")

from webfake import ADMIN_PW, READ_PW, ROOT, enroll, inst, login, next_code, post, tok  # noqa: E402,F401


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
