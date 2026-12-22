"""PDF de um relatório HTML pelo Chromium/Chrome em modo headless (sem dependências Python extras).

O PDF sai sempre no tema claro (CSS de impressão dos relatórios), em A4 paisagem, com as seções
recolhíveis abertas. Navegador: general.pdf_browser no settings.yaml ou o primeiro encontrado no PATH.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from .i18n import msg as _

BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "microsoft-edge")
# no PDF: abre as seções recolhíveis (menos as tabelas "Ver dados" dos gráficos) e esconde o que só faz sentido na tela
_PRINT_PREP = ("<script>document.querySelectorAll('details:not(.data)').forEach(function(d){d.open=true});</script>"
               "<style>.theme-btn,.tip,.toolbar{display:none!important}"
               "@page{size:A4 landscape;margin:10mm} body{zoom:.78} .panel,details.device .body{overflow:visible!important}"
               "pre.raw,details.unparsed pre{max-height:none!important;white-space:pre-wrap}</style>")


class PdfError(RuntimeError):
    pass


# Nome/título do PDF: no máximo 50 caracteres, sem os caracteres proibidos no Windows (< > : " / \ | ? *) e no
# Linux (/ e NUL), sem controle, sem ponto/espaço no fim e sem nomes reservados do Windows (CON, NUL, COM1...).
# A mesma regra está no painel (web/index.php: pop-up e servidor).
PDF_NAME_MAX = 50
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\..*)?$", re.I)


def safe_pdf_name(text: str) -> str:
    """Limpa um nome de arquivo/título; levanta PdfError se nada aproveitável sobrar."""
    s = _INVALID.sub("", text or "")
    s = re.sub(r"\s+", " ", s).strip()[:PDF_NAME_MAX].rstrip(". ")
    if not s or s in (".", "..") or _RESERVED.match(s):
        raise PdfError(_("nome inválido para arquivo: {text_!r} (até {pdf_name_max} caracteres, sem < > : \" / \\ | ? * e sem nomes reservados como CON, NUL, COM1)", text_=text, pdf_name_max=PDF_NAME_MAX))
    return s


EXTRA_PATHS = ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/opt/google/chrome/chrome",
               "/usr/bin/chromium", "/usr/lib/chromium/chromium", "/snap/bin/chromium")


def find_browser(settings: dict[str, Any]) -> str | None:
    """Chrome/Chromium para o PDF: o pacote .deb primeiro, o snap por último.

    Com general.pdf_browser apontando para um snap e um .deb instalado, usa o .deb (o snap falha em serviço:
    "cannot track application process", "Fontconfig error", ERR_FILE_NOT_FOUND)."""
    conf = str((settings.get("general") or {}).get("pdf_browser") or "").strip()
    found: list[str] = []
    for p in map(shutil.which, BROWSERS):           # o which já confere que existe e é executável
        if p and p not in found:
            found.append(p)
    for p in EXTRA_PATHS:                            # fora do PATH do serviço (ex.: /opt/google/chrome)
        if os.path.isfile(p) and os.access(p, os.X_OK) and p not in found:
            found.append(p)
    deb = next((p for p in found if not is_snap(p)), None)
    if conf:
        c = shutil.which(conf) or (conf if Path(conf).is_file() else None)
        if c and is_snap(c) and deb:
            import logging
            logging.getLogger(__name__).warning("general.pdf_browser (%s) é o Chromium snap; usando %s", c, deb)
            return deb
        return c
    return deb or (found[0] if found else None)


def is_snap(path: str) -> bool:
    """Chromium snap — inclusive o /usr/bin/chromium-browser do Ubuntu, um script que só chama o snap. Fica por
    último na escolha automática: o confinamento do snap falha fora da sessão do usuário (PHP-FPM, cron)."""
    try:
        real = os.path.realpath(path)
        if path.startswith("/snap/") or real.startswith("/snap/") or os.path.basename(real) == "snap":
            return True                         # /snap/bin/chromium é um link para /usr/bin/snap
        if os.path.getsize(path) < 65536:
            with open(path, "rb") as fh:
                head = fh.read(4096)
            return head.startswith(b"#!") and b"/snap/" in head
    except OSError:
        pass
    return False


def browser_command(browser: str, html: Path, pdf: Path, profile: Path) -> list[str]:
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
           f"--user-data-dir={profile}", "--no-pdf-header-footer", "--virtual-time-budget=3000",
           f"--print-to-pdf={pdf}", html.resolve().as_uri()]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")          # o Chromium não abre o sandbox como root
    return cmd


# --pdf-only-problems: tira do PDF os equipamentos OK/INFO (o resumo e as ocorrências continuam completos)
_ONLY_PROBLEMS = ("<script>(function(){var n=0;document.querySelectorAll('details.device').forEach(function(d){var s=d.getAttribute('data-sev');if(s!=='warning'&&s!=='critical'){d.remove();n++}});var h=document.querySelector('details.device');var m=document.querySelector('main');if(n&&m){var p=document.createElement('div');p.className='banner info';p.textContent=__MSG__.replace('{n}',n);(h?h.parentNode.insertBefore(p,h):m.appendChild(p))}})();</script>")


def title_banner(title: str) -> str:
    """Faixa com o título no topo do PDF (ex.: "Chamado 12345 - Operadora X")."""
    t = _html.escape(title)
    return ("<script>(function(){var m=document.querySelector('main');if(!m)return;var d=document.createElement('div');"
            f"d.className='banner info pdf-title';d.style.fontSize='16px';d.innerHTML='{t}';"
            f"m.insertBefore(d,m.firstChild);document.title='{t}'}})();</script>")


def html_to_pdf(html: str, pdf_path: Path, settings: dict[str, Any], timeout: int = 120,
                only_problems: bool = False, title: str | None = None, portrait: bool = False) -> Path:
    if hasattr(os, "geteuid") and os.geteuid() == 0 and \
            not (settings.get("general") or {}).get("pdf_allow_root", False):
        raise PdfError(_("o PDF não é gerado como root: o Chromium só abre como root sem o sandbox (--no-sandbox), e o relatório tem texto vindo dos equipamentos. Rode o painel/CLI com o usuário da instalação (ou, por sua conta, general.pdf_allow_root: true)"))
    browser = find_browser(settings)
    if not browser:
        raise PdfError(_("nenhum Chromium/Chrome encontrado para gerar o PDF — instale (Debian: sudo apt install chromium) ou indique o executável em general.pdf_browser no settings.yaml"))
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_base = None
    if is_snap(browser):                        # o snap não enxerga o /tmp do sistema: usa a pasta dele no $HOME
        tmp_base = Path.home() / "snap" / "chromium" / "common"
        try:
            tmp_base.mkdir(parents=True, exist_ok=True)
        except OSError:
            tmp_base = None
    with tempfile.TemporaryDirectory(prefix="noc-pdf-", dir=tmp_base) as tmp:
        src = Path(tmp) / "relatorio.html"
        only = _ONLY_PROBLEMS.replace("__MSG__", json.dumps(str(_(
            "PDF só com equipamentos em ALERTA ou CRÍTICO: {n} equipamento(s) sem problema omitido(s) do detalhe "
            "(veja o relatório HTML completo).", n="{n}")), ensure_ascii=False).replace("</", "<\\/"))
        prep = (only if only_problems else "") + (title_banner(title) if title else "") + _PRINT_PREP
        if portrait:                            # documento de texto (ex.: manual): A4 retrato, sem o zoom dos relatórios
            prep += "<style>@page{size:A4 portrait;margin:14mm 12mm} body{zoom:1}</style>"
        src.write_text(html.replace("</body>", prep + "</body>", 1), encoding="utf-8")
        out = Path(tmp) / "relatorio.pdf"
        try:
            r = subprocess.run(browser_command(browser, src, out, Path(tmp) / "perfil"),
                               capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PdfError(_("falha ao executar {browser}: {exc}", browser=browser, exc=exc)) from exc
        if not out.is_file() or out.stat().st_size == 0:
            err = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [_("código {n}", n=r.returncode)]
            raise PdfError(_("{browser} não gerou o PDF: {err}", browser=browser, err=err[0]))
        shutil.copyfile(out, pdf_path)
    os.chmod(pdf_path, 0o640)
    return pdf_path
