"""Painel web (web/index.php): roda com o PHP de linha de comando, se disponível."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from noc_toolkit import __version__

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "web" / "index.php"
PARTS = sorted((ROOT / "web").glob("panel_*.php"))
pytestmark = pytest.mark.skipif(shutil.which("php") is None, reason="php não instalado")


def php(code: str, reports: Path, bare: bool = False) -> str:
    """bare=True: PHP sem php.ini/extensões (-n) — como um php-fpm do Debian sem php-mbstring."""
    # NOC_TOOLKIT_DIR fixo na pasta do teste: sem isso o painel acha o .venv/bin/noc-toolkit real quando o
    # checkout é a própria instalação (ex.: /opt/noc-toolkit) e ignora o toolkit falso de _fake_toolkit()
    env = dict(os.environ, NOC_REPORTS_DIR=str(reports), NOC_TITLE="Teste <CGR>", NOC_TIMEZONE="America/Sao_Paulo",
               NOC_TOOLKIT_DIR=str(reports.parent))
    env.setdefault("NOC_PDF_GENERATE", "1")       # desligados por padrão (modo sem login): os testes ligam
    env.setdefault("NOC_EXEC_GENERATE", "1")
    r = subprocess.run(["php"] + (["-n"] if bare else []) + ["-r", code], cwd=ROOT, env=env, capture_output=True,
                       text=True, timeout=30)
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


def _install(tmp_path: Path, with_reports: bool) -> Path:
    """Cópia do painel numa instalação falsa (o padrão de reports_dir é <instalação>/reports)."""
    web = tmp_path / "inst" / "web"
    web.mkdir(parents=True)
    for f in (INDEX, *PARTS):
        shutil.copy2(f, web)
    if with_reports:
        (tmp_path / "inst" / "reports").mkdir()
        make_reports(tmp_path / "inst" / "reports")
    return web / "index.php"


def test_missing_dir(tmp_path):
    idx = _install(tmp_path, False)
    out = php(f'include "{idx}";', tmp_path / "nao-existe")
    assert "Pasta de relatórios não encontrada" in out


def test_reports_dir_falls_back_to_install(tmp_path):
    idx = _install(tmp_path, True)
    out = php(f'include "{idx}";', Path("/opt/nao-existe/reports"))
    assert "/opt/nao-existe/reports</span> (reports_dir do" in out and "usando" in out
    assert "bgp_health_20261206_083000.html" in out and "Pasta de relatórios não encontrada" not in out


@pytest.mark.parametrize("f", [INDEX, *PARTS], ids=lambda f: f.name)
def test_php_lint(f):
    r = subprocess.run(["php", "-l", str(f)], capture_output=True, text=True)
    assert "No syntax errors" in r.stdout


def test_parts_list_matches_files():
    """Arquivo novo fora da lista não seria conferido pelo check_panel.sh; na lista e sem arquivo, o painel não abre."""
    line = re.search(r"^const PANEL_PARTS = \[(.*)\];$", INDEX.read_text(encoding="utf-8"), re.M)[1]
    assert sorted(re.findall(r"'(\w+)'", line)) == [f.stem.removeprefix("panel_") for f in PARTS]


def test_missing_part_is_explained(tmp_path):
    """Só o index.php copiado: diz o que falta, em vez de uma página em branco."""
    idx = _install(tmp_path, True)
    (idx.parent / "panel_pdf.php").unlink()
    (idx.parent / "panel_style.php").unlink()
    out = php(f'include "{idx}";', tmp_path)
    assert "falta (ou o PHP não lê) web/panel_pdf.php, web/panel_style.php" in out and "<html" not in out


@pytest.mark.parametrize("f", PARTS, ids=lambda f: f.name)
def test_part_opened_directly_shows_nothing(f, tmp_path):
    """O nginx do exemplo já nega; num servidor configurado à mão, a parte sozinha responde 404 vazio."""
    assert php(f'register_shutdown_function(fn() => print(http_response_code())); include "{f}";', tmp_path) == "404"


def test_theme_toggle(tmp_path):
    """Botão de tema (automático → claro → escuro), guardado em localStorage 'noc-theme' — igual aos relatórios."""
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    assert 'id="theme-btn"' in out and "localStorage.getItem('noc-theme')" in out
    assert ":root[data-theme=dark]{color-scheme:dark; --bg:#17191a" in out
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


def _fake_chrome(d: Path) -> Path:
    exe = d / "fake-chrome"
    exe.write_text('#!/bin/sh\nfor a in "$@"; do case "$a" in --print-to-pdf=*) f="${a#--print-to-pdf=}";; '
                   'file://*) s="${a#file://}";; esac; done\n'
                   'grep -q "pdf-title" "$s" && grep -q "details.device" "$s" && printf "%%PDF-1.4 ok" > "$f"\n')
    exe.chmod(0o755)
    return exe


def test_pdf_generate_popup_and_endpoint(tmp_path):
    rep = tmp_path / "r"
    rep.mkdir()
    make_reports(rep)
    exe = _fake_chrome(tmp_path)
    env = f'putenv("NOC_PDF_BROWSER={exe}");'
    out = php(env + 'include "web/index.php";', rep)
    assert 'data-pdfgen="bgp_health_20261206_083000.html"' in out and 'id="pdfdlg"' in out
    assert 'maxlength="50"' in out and "connect-src 'self'" not in out       # CSP vai no header, não no corpo
    # sem navegador: sem botão
    none = php('putenv("NOC_PDF_BROWSER=/nao/existe"); include "web/index.php";', rep)
    assert "data-pdfgen" not in none and 'id="pdfdlg"' not in none
    post = ('$_SERVER["REQUEST_METHOD"]="POST"; $_SERVER["HTTP_X_NOC_PDF"]="1"; '
            '$_GET["pdfgen"]="bgp_health_20261206_083000.html"; ')
    ok = php(env + post + '$_POST["name"]="Chamado 12345: Operadora/X"; include "web/index.php";', rep)
    assert ok.startswith("%PDF")
    assert not list(Path("/tmp").glob("noc-pdf-*"))                         # temporários apagados
    assert sorted(p.name for p in rep.iterdir()) == sorted(p.name for p in rep.iterdir() if not p.suffix == ".pdf")
    bad = php(env + post + '$_POST["name"]="CON"; include "web/index.php";', rep)
    assert "Nome inválido" in bad
    get = php(env + '$_GET["pdfgen"]="bgp_health_20261206_083000.html"; include "web/index.php";', rep)
    assert "Use o botão" in get
    trav = php(env + post.replace("bgp_health_20261206_083000.html", "../x.html") + '$_POST["name"]="a"; '
               'include "web/index.php";', rep)
    assert "não encontrado" in trav


def test_pdf_name_rule_same_in_php_and_python(tmp_path):
    from noc_toolkit.core.pdf import PdfError, safe_pdf_name
    cases = ["Chamado 12345 - Operadora X", 'a<b>c:d"e/f\\g|h?i*j', "  x.. ", "CON", "con.txt", "LPT9", "é" * 60,
             "ok\ttab", "..", "Relatório ção"]
    code = "ob_start(); include 'web/index.php'; ob_end_clean(); foreach (json_decode($argv[1] ?? getenv('C'), true) " \
           "as $c) { echo json_encode(safe_pdf_name($c), JSON_UNESCAPED_UNICODE), \"\\n\"; }"
    import json
    env = dict(os.environ, NOC_REPORTS_DIR=str(tmp_path), C=json.dumps(cases))
    r = subprocess.run(["php", "-r", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    got = [json.loads(x) for x in r.stdout.splitlines()]
    want = []
    for c in cases:
        try:
            want.append(safe_pdf_name(c))
        except PdfError:
            want.append(None)
    assert got == want


def test_panel_and_pdf_without_extensions(tmp_path):
    """Regressão: 'Gerar PDF' dava HTTP 500 sem php-mbstring (mb_substr indefinida)."""
    rep = tmp_path / "r"
    rep.mkdir()
    make_reports(rep)
    exe = _fake_chrome(tmp_path)
    env = f'putenv("NOC_PDF_BROWSER={exe}");'
    assert 'data-pdfgen="bgp_health_20261206_083000.html"' in php(env + 'include "web/index.php";', rep, bare=True)
    post = ('$_SERVER["REQUEST_METHOD"]="POST"; $_SERVER["HTTP_X_NOC_PDF"]="1"; '
            '$_GET["pdfgen"]="bgp_health_20261206_083000.html"; ')
    ok = php(env + post + '$_POST["name"]="Relatório é ção ' + "x" * 60 + '"; include "web/index.php";', rep, bare=True)
    assert ok.startswith("%PDF")
    # falha do navegador: mensagem legível, não 500 vazio
    broken = tmp_path / "broken"
    broken.write_text("#!/bin/sh\necho 'Fontconfig error: No writable cache directories' >&2\nexit 1\n")
    broken.chmod(0o755)
    err = php(f'putenv("NOC_PDF_BROWSER={broken}");' + post + '$_POST["name"]="x"; include "web/index.php";', rep,
              bare=True)
    assert "O navegador não gerou o PDF: Fontconfig error" in err
    assert not list(Path("/tmp").glob("noc-pdf-*"))                         # falha também limpa o temporário
    # o lock foi liberado: um novo pedido funciona logo em seguida
    assert php(env + post + '$_POST["name"]="y"; include "web/index.php";', rep, bare=True).startswith("%PDF")


def test_no_mbstring_dependency():
    import re
    assert not re.search(r"\bmb_[a-z_]+\(", INDEX.read_text(encoding="utf-8"))


def test_tag_filter_from_report_meta(tmp_path):
    """Relatórios rodados com -t/-c: etiquetas no resumo e o seletor "marcação" no painel."""
    from noc_toolkit.cli import main
    main(["bgp", "--demo", "-q", "-o", str(tmp_path), "-t", "transito", "-t", "Borda"])
    html = next(tmp_path.glob("bgp_health_*.html")).read_text(encoding="utf-8")
    assert '<meta name="noc-filters" content="tag=transito,Borda">' in html
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    assert '<select id="tag"' in out and '<option value="borda">#Borda</option>' in out
    assert '<option value="transito">#transito</option>' in out and '<option value="-">Sem filtro de marcação</option>' in out
    assert 'data-tags="transito,borda"' in out and 'data-tags=""' in out
    assert '<span class="fchip" title="filtro da execução: tag">#transito</span>' in out
    assert "r.dataset.tags.split(',')" in out


def test_no_tag_select_without_tagged_reports(tmp_path):
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    assert '<select id="tag"' not in out and "document.getElementById('tag') ||" in out


def test_search_by_device_tag(tmp_path):
    """Busca do painel também nas tags dos equipamentos do relatório (meta noc-tags); "#tag" = tag exata."""
    from noc_toolkit.cli import main
    main(["bgp", "--demo", "-q", "-o", str(tmp_path)])
    html = next(tmp_path.glob("bgp_health_*.html")).read_text(encoding="utf-8")
    assert '<meta name="noc-tags" content="borda,' in html and "transito" in html.split('name="noc-tags"')[1][:200]
    make_reports(tmp_path)
    out = php('include "web/index.php";', tmp_path)
    row = next(ln for ln in out.splitlines() if "bgp_health_" in ln and "data-row" in ln and "_DEMO" in ln
               or ("data-row" in ln and 'data-dtags="borda' in ln))
    assert 'data-dtags="borda,' in row and "transito" in row
    assert 'data-dtags=""' in out                                     # relatórios antigos, sem a meta
    assert "#tag = exata" in out and "t.charAt(0) === '#'" in out and "tags.some(function(x)" in out


def _fake_toolkit(base: Path, fail: bool = False) -> Path:
    """<base>/.venv/bin/noc-toolkit falso: grava um executivo em -o e registra os argumentos e a pasta."""
    exe = base / ".venv" / "bin" / "noc-toolkit"
    exe.parent.mkdir(parents=True)
    body = ('echo "Traceback..." >&2; echo "PermissionError: [Errno 13] Permission denied: \'/opt/noc-toolkit/logs/noc-toolkit.log\'" >&2; '
            'exit 1' if fail else
            'echo "$@" > "$out/args.txt"; pwd > "$out/cwd.txt"; '
            'printf "<h1>Relatório Executivo de Quedas</h1>%s" "$*" > "$out/executivo_quedas_20261204-20261210_20261210_140000.html"')
    exe.write_text('#!/bin/sh\nout=""; prev=""; for a in "$@"; do [ "$prev" = "-o" ] && out="$a"; prev="$a"; done\n'
                   + body + "\n")
    exe.chmod(0o755)
    return exe


def test_exec_generate_button_and_endpoint(tmp_path):
    rep = tmp_path / "reports"
    rep.mkdir()
    make_reports(rep)
    assert 'id="exec-btn"' not in php('include "web/index.php";', rep)        # sem toolkit: sem botão
    _fake_toolkit(tmp_path)
    page = php('include "web/index.php";', rep)
    assert 'id="exec-btn"' in page and 'id="execdlg"' in page and "fetch('?execgen=1'" in page
    assert '<option value="cgnat">' in page
    post = '$_SERVER["REQUEST_METHOD"]="POST"; $_SERVER["HTTP_X_NOC_EXEC"]="1"; $_GET["execgen"]="1"; '
    out = php(post + '$_POST["days"]="30"; $_POST["module"]="bgp"; include "web/index.php";', rep)
    assert out.startswith("<h1>Relatório Executivo de Quedas</h1>executive-report --days 30 -o ")
    assert out.rstrip().endswith("-m bgp")
    saved = rep / "executivo_quedas_20261204-20261210_20261210_140000.html"
    assert saved.exists()                                                       # entra na lista do painel
    assert not list(Path("/tmp").glob("noc-exec-*"))                            # temporário apagado
    assert "Período inválido" in php(post + '$_POST["days"]="0"; include "web/index.php";', rep)
    assert "Módulo inválido" in php(post + '$_POST["module"]="x;rm"; include "web/index.php";', rep)
    assert "Use o botão" in php('$_GET["execgen"]="1"; include "web/index.php";', rep)   # GET recusado
    off = php('putenv("NOC_EXEC_GENERATE=0"); include "web/index.php";', rep)
    assert 'id="exec-btn"' not in off


def test_exec_generate_failure_explains_permission(tmp_path):
    rep = tmp_path / "reports"
    rep.mkdir()
    _fake_toolkit(tmp_path, fail=True)
    post = '$_SERVER["REQUEST_METHOD"]="POST"; $_SERVER["HTTP_X_NOC_EXEC"]="1"; $_GET["execgen"]="1"; '
    out = php(post + 'include "web/index.php";', rep)
    assert out.startswith("O toolkit não gerou o relatório: o PHP (usuário ")
    assert "não tem permissão em /opt/noc-toolkit/logs/noc-toolkit.log" in out


def test_generate_buttons_off_by_default(tmp_path, monkeypatch):
    """Modo sem autenticação: gerar PDF e o executivo (processos no servidor) vêm desligados."""
    monkeypatch.setenv("NOC_PDF_GENERATE", "")
    monkeypatch.setenv("NOC_EXEC_GENERATE", "")
    d = tmp_path / "reports"
    d.mkdir()
    make_reports(d)
    out = php("$_GET=[]; include 'web/index.php';", d)
    assert "Gerar PDF" not in out and "Gerar relatório executivo" not in out


def test_release_install_finds_fonts_and_language_in_venv(tmp_path):
    """Instalação pela release: não há noc_toolkit/ ao lado de web/, o pacote está no .venv."""
    (tmp_path / "web").mkdir()
    (tmp_path / "reports").mkdir()
    for f in (INDEX, *PARTS):
        shutil.copy2(f, tmp_path / "web")
    pkg = tmp_path / ".venv" / "lib" / "python3.12" / "site-packages" / "noc_toolkit"
    for sub in ("fonts", "i18n"):
        shutil.copytree(ROOT / "noc_toolkit" / sub, pkg / sub)
    env = dict(os.environ, NOC_REPORTS_DIR=str(tmp_path / "reports"), NOC_LANG="en")

    def run(code):
        return subprocess.run(["php", "-r", code + f'include "{tmp_path}/web/index.php";'], env=env,
                              capture_output=True, timeout=30).stdout
    font = run('$_GET["font"]="ibm-plex-mono-400"; ')
    assert font == (ROOT / "noc_toolkit/fonts/ibm-plex-mono-400.woff2").read_bytes()
    assert run('$_GET["font"]="../i18n/en"; ') == b""
    assert b"Reports" in run("")


def test_status_is_read_past_embedded_logo_and_fonts(tmp_path):
    rep = tmp_path / "reports"
    rep.mkdir()
    (rep / "bgp_health_20261223_120000.html").write_text(
        f"<style>/*{'x' * 200_000}*/</style><h1>BGP</h1>"
        '<div class="banner critical">Status geral: X — resumo longe</div><h2>y</h2>', encoding="utf-8")
    assert "resumo longe" in php('include "web/index.php";', rep)


def test_no_php_deprecations(tmp_path):
    """Nenhuma descontinuação do PHP instalado nos caminhos do painel: as de hoje viram erro numa versão futura."""
    rep = tmp_path / "r"
    rep.mkdir()
    make_reports(rep)
    exe = _fake_chrome(tmp_path)
    tk = tmp_path / "fake-toolkit"
    tk.write_text('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done\n'
                  'echo "<h1>Executivo</h1>" > "$o/executivo_quedas_20261201-20261207_20261207_080000.html"\n')
    tk.chmod(0o755)
    rel = "bgp_health_20261206_083000"
    post = '$_SERVER["REQUEST_METHOD"]="POST"; $_SERVER["HTTP_HOST"]="p"; $_SERVER["HTTP_ORIGIN"]="http://p"; '
    cases = {
        "lista": ("", "bgp_health"),
        "tv": ('$_GET["tv"]="1";', "Últimos relatórios"),
        "en": ('putenv("NOC_LANG=en");', "bgp_health"),
        "view": (f'$_GET["view"]="{rel}.html";', "BGP Health Check"),
        "json": (f'$_GET["json"]="{rel}.json";', "{}"),
        "nul": (f'$_GET["view"]="{rel}\\0.html";', "não encontrado"),
        "font": ('$_GET["font"]="open-runde-400";', ""),
        "pdf": (post + f'$_SERVER["HTTP_X_NOC_PDF"]="1"; $_GET["pdfgen"]="{rel}.html"; $_POST["name"]="x";', "%PDF"),
        "exec": (post + '$_SERVER["HTTP_X_NOC_EXEC"]="1"; $_GET["execgen"]="1";', "Executivo"),
    }
    env = dict(os.environ, NOC_REPORTS_DIR=str(rep), NOC_PDF_GENERATE="1", NOC_EXEC_GENERATE="1", NOC_LANG="",
               NOC_PDF_BROWSER=str(exe), NOC_TOOLKIT_DIR=str(tmp_path), NOC_TOOLKIT_BIN=str(tk))
    for name, (code, want) in cases.items():
        r = subprocess.run(["php", "-n", "-d", "error_reporting=-1", "-d", "display_errors=stderr", "-r",
                            code + 'include "web/index.php";'], cwd=ROOT, env=env, capture_output=True, timeout=30)
        err = r.stderr.decode()
        assert r.returncode == 0 and not err.strip(), f"{name}: {err}"
        assert want in r.stdout.decode(errors="replace"), name


def test_deprecation_does_not_abort_generation(tmp_path):
    """Descontinuação de um PHP mais novo só vai para o log; os outros avisos continuam interrompendo a geração."""
    code = ('ob_start(); include "web/index.php"; ob_end_clean(); set_error_handler("gen_error_handler"); '
            'trigger_error("antiga", E_USER_DEPRECATED); echo "seguiu;"; '
            'try { trigger_error("grave", E_USER_WARNING); } catch (ErrorException $e) { echo $e->getMessage(); }')
    r = subprocess.run(["php", "-n", "-d", "error_reporting=-1", "-r", code], cwd=ROOT, capture_output=True, text=True,
                       env=dict(os.environ, NOC_REPORTS_DIR=str(tmp_path)), timeout=30)
    assert r.stdout == "seguiu;grave", r.stdout + r.stderr
    assert "noc-toolkit: antiga" in r.stderr


def test_report_csp_only_allows_toolkit_scripts(tmp_path):
    """Relatório aberto pelo painel PHP: só os scripts dos modelos (mesma lista do painel Python), nunca 'unsafe-inline'."""
    from noc_toolkit.web.report_csp import allowed
    src = INDEX.read_text(encoding="utf-8")
    assert 'script-src " . report_script_src() . "' in src
    out = php('ob_start(); include "web/index.php"; ob_end_clean(); echo report_script_src();', tmp_path)
    assert set(out.split()) == {f"'{h}'" for h in allowed()}
