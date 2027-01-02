"""Painel web — Configurações: identificação, cores, atualização e servidor."""
import re

import pytest

pytest.importorskip("flask")

from webfake import READ_PW, inst, login, post  # noqa: E402,F401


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
