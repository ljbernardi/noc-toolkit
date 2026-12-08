"""Painel web (web/index.php): roda com o PHP de linha de comando, se disponível."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from noc_toolkit import __version__

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "web" / "index.php"
pytestmark = pytest.mark.skipif(shutil.which("php") is None, reason="php não instalado")


def php(code: str, reports: Path) -> str:
    env = dict(os.environ, NOC_REPORTS_DIR=str(reports), NOC_TITLE="Teste <CGR>", NOC_TIMEZONE="America/Sao_Paulo")
    r = subprocess.run(["php", "-r", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout


def make_reports(d: Path) -> None:
    banner = '<header class="top"><h1>{t}</h1></header><div class="banner {s}">Status geral: {lbl} — {m}</div>'
    (d / "bgp_health_20261206_083000.html").write_text(banner.format(t="BGP Health Check", s="critical",
                                                                     lbl="CRÍTICO", m="3 ocorrência(s)"))
    (d / "bgp_health_20261206_083000.json").write_text("{}")
    (d / "gpon_health_20261207_071826_DEMO.html").write_text(banner.format(t="GPON", s="ok", lbl="OK", m="tudo ok"))
    (d / "executivo_quedas_20261201-20261207_20261207_080000.html").write_text(
        '<h1>Relatório Executivo de Quedas</h1><div class="v">46</div>\n    <div class="l">Quedas no período</div>')
    (d / "<script>.html").write_text("x")
    (d / "notas.txt").write_text("não listar")


def test_list(tmp_path):
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    assert "bgp_health_20261206_083000.html" in out and "gpon_health_20261207_071826_DEMO.html" in out
    table = out.split('id="list"')[1]
    assert table.index("executivo_quedas") < table.index("bgp_health")      # mais recente primeiro
    assert "?json=bgp_health_20261206_083000.json" in out
    assert "3 ocorrência(s)" in out and "46 quedas no período" in out and "Período 01/12 a 07/12/2026" in out
    assert "notas.txt" not in out
    assert "<script>.html" not in out and "&lt;script&gt;.html" in out    # nome escapado
    assert "Teste &lt;CGR&gt;" in out
    assert f"v{__version__}" in out


def test_view_and_traversal(tmp_path):
    make_reports(tmp_path)
    ok = php('$_GET=["view"=>"bgp_health_20261206_083000.html"]; include "web/index.php";', tmp_path)
    assert "BGP Health Check" in ok
    for bad in ("../web/index.php", "/etc/passwd", "notas.txt", "x.html", "..", "bgp_health_20261206_083000.json"):
        out = php(f'$_GET=["view"=>{bad!r}]; include "web/index.php";', tmp_path)
        assert "não encontrado" in out
    js = php('$_GET=["json"=>"bgp_health_20261206_083000.json"]; include "web/index.php";', tmp_path)
    assert js.strip() == "{}"


def test_missing_dir(tmp_path):
    out = php('include "web/index.php";', tmp_path / "nao-existe")
    assert "Pasta de relatórios não encontrada" in out


def test_php_lint():
    r = subprocess.run(["php", "-l", str(INDEX)], capture_output=True, text=True)
    assert "No syntax errors" in r.stdout


def test_theme_toggle(tmp_path):
    """Botão de tema (automático → claro → escuro), guardado em localStorage 'noc-theme' — igual aos relatórios."""
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    assert 'id="theme-btn"' in out and "localStorage.getItem('noc-theme')" in out
    assert ":root[data-theme=dark]{color-scheme:dark; --bg:#0f141b" in out
    assert ":root:not([data-theme=light])" in out and "<?" not in out


def test_theme_default_and_tv_mode(tmp_path):
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    assert 'def="auto"' in out and "modo TV" in out
    # padrão do painel (config 'theme') e repasse aos relatórios pelo localStorage
    env_out = php('putenv("NOC_THEME=dark"); include "web/index.php";', tmp_path)
    assert "def=\"dark\"" in env_out and "noc-theme-default" in env_out
    # modo TV: escuro, sem filtros/lista completa, recarga automática
    tv = php('$_GET["tv"] = "1"; $_GET["refresh"] = "5"; include "web/index.php";', tmp_path)
    assert 'class="tv"' in tv and 'data-refresh="30"' in tv               # mínimo de 30 s
    assert "setAttribute('data-theme', \"dark\")" in tv and 'id="theme-btn"' not in tv
    assert "Últimos relatórios" in tv and 'id="list"' not in tv and "sair do modo TV" in tv
    light = php('$_GET["tv"] = "1"; $_GET["theme"] = "light"; include "web/index.php";', tmp_path)
    assert "setAttribute('data-theme', \"light\")" in light


def test_pdf_link_and_delivery(tmp_path):
    make_reports(tmp_path)
    (tmp_path / "bgp_health_20261206_083000.pdf").write_bytes(b"%PDF-1.4 teste")
    out = php('include "web/index.php";', tmp_path)
    assert "?pdf=bgp_health_20261206_083000.pdf" in out and out.count(">PDF</a>") == 1
    got = php('$_GET["pdf"] = "bgp_health_20261206_083000.pdf"; include "web/index.php";', tmp_path)
    assert got.startswith("%PDF")
    bad = php('$_GET["pdf"] = "../web/index.pdf"; include "web/index.php";', tmp_path)
    assert "não encontrado" in bad
