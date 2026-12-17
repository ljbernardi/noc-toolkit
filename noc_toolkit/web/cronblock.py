"""Bloco gerenciado no crontab do usuário do serviço: só as linhas entre os marcadores são trocadas."""
from __future__ import annotations

import subprocess

BEGIN = "# >>> noc-toolkit (painel web) — não edite entre estes marcadores >>>"
END = "# <<< noc-toolkit (painel web) <<<"
# bloco separado do backup automático (instalar as agendas não mexe nele, e vice-versa)
BACKUP = ("# >>> noc-toolkit backup automático (painel web) — não edite entre estes marcadores >>>",
          "# <<< noc-toolkit backup automático (painel web) <<<")


def read_crontab() -> str:
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        if "no crontab" in (r.stderr or "").lower():
            return ""
        raise RuntimeError((r.stderr or "crontab -l falhou").strip())
    return r.stdout


def current_block(text: str, marks: tuple[str, str] = (BEGIN, END)) -> str | None:
    begin, end = marks
    if begin not in text or end not in text:
        return None
    return text.split(begin, 1)[1].split(end, 1)[0].strip("\n")


def replace_block(text: str, block: str | None, marks: tuple[str, str] = (BEGIN, END)) -> str:
    """Texto do crontab com o bloco novo (None remove). O resto do crontab do usuário fica como está."""
    begin, end = marks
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
        out += [begin, *block.strip("\n").splitlines(), end]
    return "\n".join(out) + "\n" if out else ""


def install(block: str | None, marks: tuple[str, str] = (BEGIN, END)) -> str:
    new = replace_block(read_crontab(), block, marks)
    r = subprocess.run(["crontab", "-"], input=new, capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "crontab - falhou").strip())
    return new
