"""PDF do relatório pelo Chromium headless (subprocess simulado — sem navegador nos testes)."""
from pathlib import Path

import pytest

from noc_toolkit.core import pdf


def test_find_browser(monkeypatch, tmp_path):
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
