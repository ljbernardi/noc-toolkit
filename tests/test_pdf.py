"""PDF do relatório pelo Chromium headless (subprocess simulado — sem navegador nos testes)."""
from pathlib import Path

import pytest

from noc_toolkit.core import pdf


@pytest.fixture(autouse=True)
def _not_root(monkeypatch, request):
    """Os testes rodam como usuário comum (como no CI); o caso root tem teste próprio."""
    if "as_root" not in request.node.name:
        monkeypatch.setattr(pdf.os, "geteuid", lambda: 1000)


def test_find_browser(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf, "EXTRA_PATHS", ())
    monkeypatch.setattr(pdf.shutil, "which", lambda n: f"/usr/bin/{n}" if n == "google-chrome" else None)
    assert pdf.find_browser({}) == "/usr/bin/google-chrome"
    exe = tmp_path / "chrome"
    exe.write_text("")
    assert pdf.find_browser({"general": {"pdf_browser": str(exe)}}) == str(exe)
    monkeypatch.setattr(pdf.shutil, "which", lambda n: None)
    assert pdf.find_browser({}) is None
    with pytest.raises(pdf.PdfError, match="apt install chromium"):
        pdf.html_to_pdf("<html></html>", tmp_path / "x.pdf", {})


def test_command_and_generation(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        src = Path(cmd[-1].replace("file://", ""))
        seen["html"] = src.read_text(encoding="utf-8")
        out = next(c.split("=", 1)[1] for c in cmd if c.startswith("--print-to-pdf="))
        Path(out).write_bytes(b"%PDF-1.4 teste")
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(pdf, "find_browser", lambda s: "/usr/bin/chromium")
    monkeypatch.setattr(pdf.subprocess, "run", fake_run)
    out = pdf.html_to_pdf("<html><body><details class='data'></details></body></html>", tmp_path / "r.pdf", {})
    assert out.read_bytes().startswith(b"%PDF") and oct(out.stat().st_mode & 0o777) == "0o640"
    assert "--headless=new" in seen["cmd"] and "--no-pdf-header-footer" in seen["cmd"]
    assert "details:not(.data)" in seen["html"] and ".theme-btn" in seen["html"]


def test_browser_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf, "find_browser", lambda s: "/usr/bin/chromium")
    monkeypatch.setattr(pdf.subprocess, "run",
                        lambda cmd, **kw: type("R", (), {"returncode": 1, "stderr": "boom: sem display", "stdout": ""})())
    with pytest.raises(pdf.PdfError, match="boom: sem display"):
        pdf.html_to_pdf("<html></html>", tmp_path / "x.pdf", {})


def test_module_pdf_option(monkeypatch, tmp_path):
    from noc_toolkit import cli
    from noc_toolkit.commands.common import EXIT_CRITICAL, EXIT_ERROR  # noqa: F401
    p = cli.build_parser()
    for m in ("bgp", "bng", "environment", "system", "ospf-mpls", "gpon", "cgnat"):
        assert p.parse_args([m, "--pdf"]).pdf is True
        assert p.parse_args([m, "--pdf-only-problems"]).pdf_only_problems is True
    made = []

    def fake(html, path, settings, timeout=120, only_problems=False, title=None):
        made.append(path)
        path.write_bytes(b"%PDF")
        return path

    monkeypatch.setattr(pdf, "html_to_pdf", fake)
    rc = cli.main(["system", "--demo", "--pdf", "-q", "-o", str(tmp_path)])
    assert rc in (0, 1, 2) and made and made[0].suffix == ".pdf" and made[0].with_suffix(".html").exists()
    # falha no PDF: o relatório HTML continua; código de erro só se não houver problema mais grave
    monkeypatch.setattr(pdf, "html_to_pdf", lambda *a, **k: (_ for _ in ()).throw(pdf.PdfError("sem chromium")))
    assert cli.main(["system", "--demo", "--pdf", "-q", "-o", str(tmp_path)]) == EXIT_CRITICAL

    made.clear()
    seen = {}

    def fake2(html, path, settings, timeout=120, only_problems=False, title=None):
        seen["only"] = only_problems
        path.write_bytes(b"%PDF")
        return path

    monkeypatch.setattr(pdf, "html_to_pdf", fake2)
    cli.main(["gpon", "--demo", "--pdf-only-problems", "-q", "-o", str(tmp_path)])
    assert seen["only"] is True


def test_only_problems_script(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen["html"] = Path(cmd[-1].replace("file://", "")).read_text(encoding="utf-8")
        out = next(c.split("=", 1)[1] for c in cmd if c.startswith("--print-to-pdf="))
        Path(out).write_bytes(b"%PDF")
        return type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    monkeypatch.setattr(pdf, "find_browser", lambda s: "/usr/bin/chromium")
    monkeypatch.setattr(pdf.subprocess, "run", fake_run)
    pdf.html_to_pdf("<html><body></body></html>", tmp_path / "a.pdf", {})
    assert "data-sev" not in seen["html"]
    pdf.html_to_pdf("<html><body></body></html>", tmp_path / "b.pdf", {}, only_problems=True)
    assert "s!=='warning'&&s!=='critical'" in seen["html"] and "omitido(s)" in seen["html"]


def test_safe_pdf_name_and_title(monkeypatch, tmp_path):
    assert pdf.safe_pdf_name('Chamado 12345: Operadora/X?') == "Chamado 12345 OperadoraX"
    assert len(pdf.safe_pdf_name("x" * 80)) == 50
    for bad in ("CON", "nul.txt", "COM1", "...", "<>"):
        with pytest.raises(pdf.PdfError):
            pdf.safe_pdf_name(bad)
    assert "Chamado &amp; X" in pdf.title_banner("Chamado & X")
    from noc_toolkit import cli
    from noc_toolkit.commands.common import EXIT_CRITICAL, EXIT_ERROR  # noqa: F401
    seen = {}

    def fake(html, path, settings, timeout=120, only_problems=False, title=None):
        seen["title"] = title
        path.write_bytes(b"%PDF")
        return path

    monkeypatch.setattr(pdf, "html_to_pdf", fake)
    cli.main(["bgp", "--demo", "-q", "--pdf-title", "Chamado 9: Op/X", "-o", str(tmp_path)])
    assert seen["title"] == "Chamado 9 OpX"
    assert cli.main(["executive-report", "--demo", "--pdf-title", "CON", "-o", str(tmp_path)]) == EXIT_ERROR


def test_refuses_as_root(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf.os, "geteuid", lambda: 0)
    with pytest.raises(pdf.PdfError, match="não é gerado como root"):
        pdf.html_to_pdf("<html></html>", tmp_path / "x.pdf", {"general": {}})


def test_allowed_as_root_when_configured(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf.os, "geteuid", lambda: 0)
    monkeypatch.setattr(pdf, "find_browser", lambda s: None)
    with pytest.raises(pdf.PdfError, match="nenhum Chromium"):       # passou da recusa de root
        pdf.html_to_pdf("<html></html>", tmp_path / "x.pdf", {"general": {"pdf_allow_root": True}})
    cmd = pdf.browser_command("/usr/bin/chromium", tmp_path / "a.html", tmp_path / "a.pdf", tmp_path / "p")
    assert "--no-sandbox" in cmd
