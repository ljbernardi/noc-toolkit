"""PDF de um relatório HTML pelo Chromium/Chrome em modo headless (sem dependências Python extras).

O PDF sai sempre no tema claro (CSS de impressão dos relatórios), em A4 paisagem, com as seções
recolhíveis abertas. Navegador: general.pdf_browser no settings.yaml ou o primeiro encontrado no PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "microsoft-edge")
# no PDF: abre as seções recolhíveis (menos as tabelas "Ver dados" dos gráficos) e esconde o que só faz sentido na tela
_PRINT_PREP = ("<script>document.querySelectorAll('details:not(.data)').forEach(function(d){d.open=true});</script>"
               "<style>.theme-btn,.tip,.toolbar{display:none!important}"
               "@page{size:A4 landscape;margin:10mm} body{zoom:.78} .panel,details.device .body{overflow:visible!important}"
               "pre.raw,details.unparsed pre{max-height:none!important;white-space:pre-wrap}</style>")


class PdfError(RuntimeError):
    pass


def find_browser(settings: dict[str, Any]) -> str | None:
    conf = str((settings.get("general") or {}).get("pdf_browser") or "").strip()
    if conf:
        return shutil.which(conf) or (conf if Path(conf).is_file() else None)
    return next((p for p in map(shutil.which, BROWSERS) if p), None)


def browser_command(browser: str, html: Path, pdf: Path, profile: Path) -> list[str]:
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
           f"--user-data-dir={profile}", "--no-pdf-header-footer", "--virtual-time-budget=3000",
           f"--print-to-pdf={pdf}", html.resolve().as_uri()]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")          # o Chromium não abre o sandbox como root
    return cmd


# --pdf-only-problems: tira do PDF os equipamentos OK/INFO (o resumo e as ocorrências continuam completos)
_ONLY_PROBLEMS = ("<script>(function(){var n=0;document.querySelectorAll('details.device').forEach(function(d){"
                  "var s=d.getAttribute('data-sev');if(s!=='warning'&&s!=='critical'){d.remove();n++}});"
                  "var h=document.querySelector('details.device');var m=document.querySelector('main');"
                  "if(n&&m){var p=document.createElement('div');p.className='banner info';"
                  "p.textContent='PDF só com equipamentos em ALERTA ou CRÍTICO: '+n+' equipamento(s) sem problema "
                  "omitido(s) do detalhe (veja o relatório HTML completo).';"
                  "(h?h.parentNode.insertBefore(p,h):m.appendChild(p))}})();</script>")


def html_to_pdf(html: str, pdf_path: Path, settings: dict[str, Any], timeout: int = 120,
                only_problems: bool = False) -> Path:
    browser = find_browser(settings)
    if not browser:
        raise PdfError("nenhum Chromium/Chrome encontrado para gerar o PDF — instale (Debian: sudo apt install "
                       "chromium) ou indique o executável em general.pdf_browser no settings.yaml")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="noc-pdf-") as tmp:
        src = Path(tmp) / "relatorio.html"
        prep = (_ONLY_PROBLEMS if only_problems else "") + _PRINT_PREP
        src.write_text(html.replace("</body>", prep + "</body>", 1), encoding="utf-8")
        out = Path(tmp) / "relatorio.pdf"
        try:
            r = subprocess.run(browser_command(browser, src, out, Path(tmp) / "perfil"),
                               capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PdfError(f"falha ao executar {browser}: {exc}") from exc
        if not out.is_file() or out.stat().st_size == 0:
            err = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [f"código {r.returncode}"]
            raise PdfError(f"{browser} não gerou o PDF: {err[0]}")
        shutil.copyfile(out, pdf_path)
    os.chmod(pdf_path, 0o640)
    return pdf_path
