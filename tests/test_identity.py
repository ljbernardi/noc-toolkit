"""general.organization / department: cabeçalho de todos os relatórios, painel, comandos sugeridos."""
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from noc_toolkit.core import descsuggest
from noc_toolkit.core.models import Device, DeviceResult, RunResult
from noc_toolkit.core.report import render_html
from noc_toolkit.core.settings import DEFAULT_DEPARTMENT, identity, load_settings
from noc_toolkit.modules.environment.module import EnvironmentHealthModule

ROOT = Path(__file__).resolve().parents[1]
AUTHOR = ('<a href="https://carreira.bernardi.inf.br/" rel="noopener" target="_blank" style="color:inherit">'
          'Lucas José Bernardi</a></footer>')


def test_identity_combinations():
    assert identity({"general": {}})["header"] == DEFAULT_DEPARTMENT
    assert identity({"general": {"organization": "Provedor X"}})["header"] == f"Provedor X · {DEFAULT_DEPARTMENT}"
    assert identity({"general": {"organization": "P", "department": "NOC"}})["header"] == "P · NOC"
    assert identity({"general": {"report_header": "CGR antigo"}})["header"] == "CGR antigo"      # legado = setor
    assert identity({"general": {"organization": "P", "report_header": "X", "department": "Y"}})["department"] == "Y"
    assert load_settings(None)["general"]["organization"] == ""


def test_reports_show_identity():
    s = load_settings(None)
    s["general"].update(organization="Provedor Teste", department="NOC Sul")
    run = RunResult(module="environment", title="Environment Health Check", started_at=datetime(2026, 12, 11, 10),
                    finished_at=datetime(2026, 12, 11, 10),
                    results=[DeviceResult(device=Device("SW", "10.0.0.1", "huawei"),
                                          data={"counters": [], "components": [], "optics": []})])
    html = render_html(EnvironmentHealthModule(), run, s)
    assert '<div class="org">Provedor Teste · NOC Sul</div>' in html
    assert "<title>Environment Health Check — Provedor Teste —" in html
    assert "<footer>Provedor Teste · NOC Sul · NOC Automation Toolkit" in html and "bernardi.inf.br" in html
    assert AUTHOR in html
    txt = descsuggest.build("environment", RunResult(module="environment", title="e", started_at=run.started_at,
                            results=[DeviceResult(device=Device("SW", "1.1.1.1", "huawei"),
                                                  data={"nodesc_ifs": ["GE1"]})]), header="Provedor Teste · NOC Sul")
    assert txt.startswith("# Provedor Teste · NOC Sul\n# Comandos sugeridos")


def test_no_specific_provider_left():
    hits = subprocess.run(["git", "grep", "-Iilw", "vero"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    hits = [h for h in hits if h != "tests/test_identity.py"]
    assert hits == [], hits


@pytest.mark.skipif(shutil.which("php") is None, reason="php-cli não instalado")
def test_panel_reads_identity(tmp_path):
    web = tmp_path / "inst" / "web"
    web.mkdir(parents=True)
    (tmp_path / "inst" / "reports").mkdir()
    (tmp_path / "inst" / "config").mkdir()
    for f in (ROOT / "web" / "index.php", *(ROOT / "web").glob("panel_*.php")):
        shutil.copy2(f, web)
    cfg = tmp_path / "inst" / "config" / "settings.yaml"

    def page(env=None):
        import os
        e = {k: v for k, v in os.environ.items() if k != "NOC_TITLE"}
        e.update(env or {})
        return subprocess.run(["php", str(web / "index.php")], capture_output=True, text=True, env=e, cwd=web).stdout

    cfg.write_text('general:\n  organization: "Provedor X"   # nome\n  department: CGR Sul # setor\nssh:\n'
                   '  department: outro\n')
    out = page()
    assert '<div class="org">Provedor X · CGR Sul' in out and "<title>Relatórios — Provedor X · CGR Sul" in out
    assert "bernardi.inf.br" in out and AUTHOR in out
    cfg.write_text("general:\n  report_header: 'CGR antigo'\n")
    assert '<div class="org">CGR antigo' in page()
    assert '<div class="org">Título fixo' in page({"NOC_TITLE": "Título fixo"})
    cfg.unlink()
    assert '<div class="org">NOC Automation Toolkit' in page()


SETTINGS_TXT = """# comentário do topo
general:
  report_header: "CGR antigo"   # legado
  keep_days: 90                 # mantém
ssh:
  conn_timeout: 15
"""


def _cli(*args, cwd: Path):
    import sys
    return subprocess.run([sys.executable, "-m", "noc_toolkit", *args], cwd=cwd, capture_output=True, text=True,
                          env={**__import__("os").environ, "PYTHONPATH": str(ROOT)}, timeout=60)


def test_identity_command_keeps_owner_and_mode(tmp_path):
    import os
    (tmp_path / "config").mkdir()
    cfg = tmp_path / "config" / "settings.yaml"
    cfg.write_text(SETTINGS_TXT)
    os.chmod(cfg, 0o640)
    owner = (cfg.stat().st_uid, cfg.stat().st_gid)
    r = _cli("identity", "-o", "Provedor Y", "-d", "NOC Oeste", "--dry-run", cwd=tmp_path)
    assert "general.organization  (vazio)  →  Provedor Y" in r.stdout and "report_header" in r.stdout
    assert cfg.read_text() == SETTINGS_TXT
    r = _cli("identity", "-o", "Provedor Y", "-d", "NOC Oeste", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    txt = cfg.read_text()
    assert "organization: Provedor Y" in txt and "department: NOC Oeste" in txt and "report_header" not in txt
    assert "# comentário do topo" in txt and "keep_days: 90                 # mantém" in txt and "conn_timeout: 15" in txt
    assert (cfg.stat().st_uid, cfg.stat().st_gid) == owner and oct(cfg.stat().st_mode)[-3:] == "640"       # ACL: test_atomicwrite.py
    assert list((tmp_path / "config").glob("settings.yaml.bak-*"))
    assert "Cabeçalho: Provedor Y · NOC Oeste" in r.stdout
    r = _cli("identity", cwd=tmp_path)
    assert "Provedor:   Provedor Y" in r.stdout and "Logotipo:   (nenhum" in r.stdout
    assert _cli("identity", "-o", "Provedor Y", cwd=tmp_path).stdout.strip() == "Nada a alterar."


def test_identity_logo(tmp_path):
    (tmp_path / "config").mkdir()
    cfg = tmp_path / "config" / "settings.yaml"
    cfg.write_text(SETTINGS_TXT)
    (tmp_path / "config" / "logo.bmp").write_bytes(b"BM")
    (tmp_path / "config" / "grande.png").write_bytes(b"\x89PNG" + b"0" * (300 * 1024))
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>'
    (tmp_path / "config" / "logo.svg").write_bytes(svg)
    assert "use PNG, JPG, SVG" in _cli("identity", "--logo", "config/logo.bmp", cwd=tmp_path).stderr
    assert "o limite é 256 KB" in _cli("identity", "--logo", "config/grande.png", cwd=tmp_path).stderr
    assert "não existe" in _cli("identity", "--logo", "config/nada.png", cwd=tmp_path).stderr
    assert _cli("identity", "--logo", "config/logo.svg", cwd=tmp_path).returncode == 0
    assert "logo: config/logo.svg" in cfg.read_text()
    s = load_settings(cfg)
    ident = identity(s, with_logo=True)
    import base64
    assert ident["logo"] == "data:image/svg+xml;base64," + base64.b64encode(svg).decode()
    run = RunResult(module="environment", title="Env", started_at=datetime(2026, 12, 11, 10),
                    finished_at=datetime(2026, 12, 11, 10))
    html = render_html(EnvironmentHealthModule(), run, s)
    assert '<img class="logo" src="data:image/svg+xml;base64,' in html
    assert "[OK]  logotipo:" in _cli("check-config", cwd=tmp_path).stdout
    _cli("identity", "--no-logo", cwd=tmp_path)
    assert "logo:" not in cfg.read_text()
    assert 'class="logo"' not in render_html(EnvironmentHealthModule(), run, load_settings(cfg))


@pytest.mark.skipif(shutil.which("php") is None, reason="php-cli não instalado")
def test_panel_logo(tmp_path):
    web = tmp_path / "inst" / "web"
    web.mkdir(parents=True)
    (tmp_path / "inst" / "reports").mkdir()
    (tmp_path / "inst" / "config").mkdir()
    for f in (ROOT / "web" / "index.php", *(ROOT / "web").glob("panel_*.php")):
        shutil.copy2(f, web)
    (tmp_path / "inst" / "config" / "logo.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "inst" / "config" / "settings.yaml").write_text("general:\n  organization: P\n  logo: config/logo.png\n")
    import os
    env = {k: v for k, v in os.environ.items() if k not in ("NOC_TITLE", "NOC_REPORTS_DIR")}
    out = subprocess.run(["php", str(web / "index.php")], capture_output=True, text=True, env=env, cwd=web).stdout
    assert '<img class="logo" src="data:image/png;base64,iVBORw0K"' in out


def test_identity_favicon(tmp_path):
    import base64
    (tmp_path / "config").mkdir()
    cfg = tmp_path / "config" / "settings.yaml"
    cfg.write_text(SETTINGS_TXT)
    logo = b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="4"/>'
    (tmp_path / "config" / "logo.svg").write_bytes(logo)
    ico = b"\x00\x00\x01\x00" + b"0" * 60
    (tmp_path / "config" / "favicon.ico").write_bytes(ico)
    (tmp_path / "config" / "grande.png").write_bytes(b"\x89PNG" + b"0" * (70 * 1024))
    assert _cli("identity", "--logo", "config/logo.svg", cwd=tmp_path).returncode == 0
    s = load_settings(cfg)
    assert identity(s, with_logo=True)["favicon"] == identity(s, with_logo=True)["logo"]   # sem favicon: o logo
    assert "o limite é 64 KB" in _cli("identity", "--favicon", "config/grande.png", cwd=tmp_path).stderr
    assert _cli("identity", "--favicon", "config/favicon.ico", cwd=tmp_path).returncode == 0
    s = load_settings(cfg)
    ident = identity(s, with_logo=True)
    assert ident["favicon"] == "data:image/x-icon;base64," + base64.b64encode(ico).decode()
    assert ident["logo"].startswith("data:image/svg+xml")
    run = RunResult(module="environment", title="Env", started_at=datetime(2026, 12, 11, 10),
                    finished_at=datetime(2026, 12, 11, 10))
    html = render_html(EnvironmentHealthModule(), run, s)
    assert '<link rel="icon" href="data:image/x-icon;base64,' in html and '<img class="logo" src="data:image/svg' in html
    assert "Favicon:    " in _cli("identity", cwd=tmp_path).stdout
    assert "[OK]  favicon:" in _cli("check-config", cwd=tmp_path).stdout
    _cli("identity", "--no-favicon", cwd=tmp_path)
    assert "\n  favicon: config" not in cfg.read_text() and "\n  logo: config" in cfg.read_text()


@pytest.mark.skipif(shutil.which("php") is None, reason="php-cli não instalado")
def test_panel_favicon(tmp_path):
    import os
    web = tmp_path / "inst" / "web"
    web.mkdir(parents=True)
    (tmp_path / "inst" / "reports").mkdir()
    (tmp_path / "inst" / "config").mkdir()
    for f in (ROOT / "web" / "index.php", *(ROOT / "web").glob("panel_*.php")):
        shutil.copy2(f, web)
    (tmp_path / "inst" / "config" / "logo.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "inst" / "config" / "fav.ico").write_bytes(b"\x00\x00\x01\x00")
    st = tmp_path / "inst" / "config" / "settings.yaml"
    env = {k: v for k, v in os.environ.items() if k not in ("NOC_TITLE", "NOC_REPORTS_DIR")}
    st.write_text("general:\n  logo: config/logo.png\n")
    out = subprocess.run(["php", str(web / "index.php")], capture_output=True, text=True, env=env, cwd=web).stdout
    assert '<link rel="icon" href="data:image/png;base64,' in out
    st.write_text("general:\n  logo: config/logo.png\n  favicon: config/fav.ico\n")
    out = subprocess.run(["php", str(web / "index.php")], capture_output=True, text=True, env=env, cwd=web).stdout
    assert '<link rel="icon" href="data:image/x-icon;base64,AAABAA=="' in out and 'class="logo" src="data:image/png' in out


def test_brand_color(tmp_path):
    from noc_toolkit.core.settings import brand_color_check, brand_colors
    assert brand_color_check("E4007C") == ("#e4007c", None)
    assert brand_color_check("#ffff00")[1] and "clara demais" in brand_color_check("#ffff00")[1]
    assert "use #RRGGBB" in brand_color_check("rosa")[1]
    c, _ = brand_colors({"general": {"brand_color": "#e4007c"}})
    assert c == {"color": "#e4007c", "color_dark": "#f073b7"}
    (tmp_path / "config").mkdir()
    cfg = tmp_path / "config" / "settings.yaml"
    cfg.write_text(SETTINGS_TXT)
    assert "clara demais" in _cli("identity", "--color", "#fafafa", cwd=tmp_path).stderr
    assert _cli("identity", "--color", "#E4007C", cwd=tmp_path).returncode == 0
    assert 'brand_color: "#e4007c"' in cfg.read_text() or "brand_color: '#e4007c'" in cfg.read_text()
    assert "Cor:        #e4007c (tema escuro: #f073b7)" in _cli("identity", cwd=tmp_path).stdout
    assert "[OK]  cor da empresa: #e4007c" in _cli("check-config", cwd=tmp_path).stdout
    s = load_settings(cfg)
    run = RunResult(module="environment", title="Env", started_at=datetime(2026, 12, 13, 10),
                    finished_at=datetime(2026, 12, 13, 10))
    html = render_html(EnvironmentHealthModule(), run, s)
    assert "<style id=\"theme-org\">:root{--accent:#e4007c}" in html and "--accent:#f073b7" in html and "@media print" in html
    _cli("identity", "--no-color", cwd=tmp_path)
    assert "brand_color" not in cfg.read_text().split("general:")[1].split("\n\n")[0] or \
        "#e4007c" not in cfg.read_text()
    assert "--accent:#e4007c" not in render_html(EnvironmentHealthModule(), run, load_settings(cfg))


def test_brand_color_wcag_aa(tmp_path):
    """Mínimo de 4,5:1 (WCAG 2.2 AA): cor nova é recusada com sugestão; a já gravada é escurecida, com aviso."""
    from noc_toolkit.core.settings import (BRAND_CONTRAST, COLOR_THEMES, brand_color_check, brand_colors,
                                           darken_to_contrast, white_contrast)
    old = "#e8590c"                                     # 3,6:1 — aceita até a 1.16.0
    assert 3 < white_contrast(old) < BRAND_CONTRAST
    fixed = darken_to_contrast(old)
    assert white_contrast(fixed) >= BRAND_CONTRAST and brand_color_check(fixed) == (fixed, None)
    c, why = brand_color_check(old)
    assert c == "" and "clara demais" in why and fixed in why
    assert darken_to_contrast("#e4007c") == "#e4007c"   # quem já passa não muda
    assert all(white_contrast(darken_to_contrast(x)) >= BRAND_CONTRAST for x in ("#ffffff", "#ffff00", "#00ff00"))
    assert "4.4:1" in brand_color_check("#777777")[1]   # 4,48 não aparece arredondado para 4.5

    colors, warn = brand_colors({"general": {"brand_color": old}})
    assert colors == {"color": fixed, "color_dark": "#f2a479"} and old in warn and fixed in warn
    assert brand_colors({"general": {"brand_color": "#ffff00"}})[0] == {}
    assert all(white_contrast(t["light"]["accent"]) >= BRAND_CONTRAST for t in COLOR_THEMES.values() if t["light"])

    (tmp_path / "config").mkdir()
    cfg = tmp_path / "config" / "settings.yaml"
    cfg.write_text(SETTINGS_TXT)
    r = _cli("identity", "--color", old, cwd=tmp_path)
    assert r.returncode != 0 and fixed in r.stderr and old not in cfg.read_text()
    cfg.write_text(cfg.read_text().replace("general:\n", f"general:\n  brand_color: '{old}'\n", 1))
    out = _cli("identity", cwd=tmp_path).stdout
    assert f"Cor:        {fixed}" in out and "[AVISO] general.brand_color" in out
    out = _cli("check-config", cwd=tmp_path).stdout
    assert f"em uso no tema claro: {fixed}" in out and "usando a cor padrão" not in out


def test_php_primary_button_contrast():
    """Botão principal do painel PHP: texto legível (WCAG 2.2 AA) sobre a cor de destaque, no claro e no escuro."""
    import re

    from noc_toolkit.core.settings import BRAND_CONTRAST, _hex_rgb, _lum
    src = (ROOT / "web" / "panel_style.php").read_text(encoding="utf-8")
    assert re.search(r"button\.primary\{background:var\(--accent\);[^}]*color:var\(--on-accent\)\}", src)
    pairs = re.findall(r"--accent:(#[0-9a-f]{6});\s+--on-accent:(#[0-9a-f]{6});", src)
    assert len(pairs) == 2                              # tema claro e escuro
    for pair in pairs:
        lo, hi = sorted(_lum(_hex_rgb(c)) for c in pair)
        assert (hi + 0.05) / (lo + 0.05) >= BRAND_CONTRAST, pair
