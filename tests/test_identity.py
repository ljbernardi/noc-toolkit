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
    shutil.copy2(ROOT / "web" / "index.php", web / "index.php")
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
    assert "bernardi.inf.br" in out
    cfg.write_text("general:\n  report_header: 'CGR antigo'\n")
    assert '<div class="org">CGR antigo' in page()
    assert '<div class="org">Título fixo' in page({"NOC_TITLE": "Título fixo"})
    cfg.unlink()
    assert '<div class="org">NOC Automation Toolkit' in page()
