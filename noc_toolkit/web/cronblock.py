"""Bloco gerenciado no crontab do usuário do serviço: só as linhas entre os marcadores são trocadas."""
from __future__ import annotations

import re
import subprocess
from contextlib import nullcontext
from pathlib import Path

from ..core.filelock import locked
from ..core.i18n import gettext as _

BEGIN = "# >>> noc-toolkit (painel web) — não edite entre estes marcadores >>>"
END = "# <<< noc-toolkit (painel web) <<<"
# bloco separado do backup automático (instalar as agendas não mexe nele, e vice-versa)
BACKUP = ("# >>> noc-toolkit backup automático (painel web) — não edite entre estes marcadores >>>",
          "# <<< noc-toolkit backup automático (painel web) <<<")


# o que o painel aceita gravar no bloco: comentário, linha vazia ou "5 campos de horário + cd <instalação> && ..."
_CTRL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]")
_ENTRY = re.compile(r"^[\d*/,\-]+( [\d*/,\-]+){4} cd \S")


def check_block(block: str) -> None:
    """Recusa o bloco se alguma linha não for comentário, vazia ou uma entrada gerada pelo toolkit. Última barreira
    contra texto do usuário (descrição de agenda, destino de backup) virar comando no cron."""
    if _CTRL.search(block):
        raise RuntimeError(_("bloco do crontab recusado: caractere de controle no texto (\\r, tabulação vertical...)"))
    for line in block.split("\n"):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if not _ENTRY.match(s):
            raise RuntimeError(_("bloco do crontab recusado: linha inesperada {line!r}", line=s[:80]))


def read_crontab() -> str:
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        if "no crontab" in (r.stderr or "").lower():
            return ""
        raise RuntimeError((r.stderr or _("crontab -l falhou")).strip())
    return r.stdout


def current_block(text: str, marks: tuple[str, str] = (BEGIN, END)) -> str | None:
    begin, end = marks
    if begin not in text or end not in text:
        return None
    return text.split(begin, 1)[1].split(end, 1)[0].strip("\n")


def replace_block(text: str, block: str | None, marks: tuple[str, str] = (BEGIN, END)) -> str:
    """Texto do crontab com o bloco novo (None remove). O resto do crontab do usuário fica como está."""
    begin, end = marks
    if block is not None:
        check_block(block)
    lines = text.splitlines()
    out, inside = [], False
    for line in lines:
        if line.strip() == begin:
            inside = True
            continue
        if line.strip() == end:
            inside = False
            continue
        if not inside:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    if block is not None:
        if out:
            out.append("")
        out += [begin, *block.strip("\n").split("\n"), end]
    return "\n".join(out) + "\n" if out else ""


def install(block: str | None, marks: tuple[str, str] = (BEGIN, END), lock_dir: Path | None = None) -> str:
    """Troca o bloco no crontab. Com lock_dir (o painel usa state/locks), ler e gravar ficam sob a mesma trava: as
    agendas e o backup automático gravados juntos não apagam a linha um do outro."""
    with locked(Path(lock_dir) / "crontab") if lock_dir else nullcontext():
        new = replace_block(read_crontab(), block, marks)
        r = subprocess.run(["crontab", "-"], input=new, capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or _("crontab - falhou")).strip())
    return new
