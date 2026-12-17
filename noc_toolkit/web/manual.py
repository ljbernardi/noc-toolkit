"""Manual de operação (noc_toolkit/web/MANUAL.md) convertido em HTML para o painel.

Conversor pequeno de Markdown, só para o que o manual usa: títulos (com âncoras no formato do GitHub), parágrafos,
listas (- e 1.), tabelas, blocos de código, `código`, **negrito**, *itálico* e [links](...). Todo texto é escapado.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from markupsafe import Markup, escape

PATH = Path(__file__).with_name("MANUAL.md")


def slug(title: str) -> str:
    """Âncora no formato do GitHub: minúsculas, sem pontuação, espaços viram hífens (acentos ficam)."""
    t = re.sub(r"[`*_]", "", title).strip().lower()
    t = re.sub(r"[^\w\- ]", "", t)
    return t.replace(" ", "-")


def _inline(text: str) -> str:
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 1:
            out.append("<code>" + str(escape(p[1:-1])) + "</code>")
            continue
        s = str(escape(p))
        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)",
                   lambda m: '<a href="' + (m.group(2) if re.match(r"^(#|https?://)", m.group(2)) else "#")
                   + '">' + m.group(1) + "</a>", s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", s)
        out.append(s)
    return "".join(out)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def render(md: str) -> tuple[Markup, list[tuple[int, str, str]]]:
    """HTML e a lista de títulos (nível, texto, âncora)."""
    lines = md.splitlines()
    html: list[str] = []
    heads: list[tuple[int, str, str]] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("```"):
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].startswith("```"):
                buf.append(lines[j])
                j += 1
            html.append("<pre><code>" + str(escape("\n".join(buf))) + "</code></pre>")
            i = j + 1
            continue
        m = re.match(r"^(#{1,4}) (.+)$", ln)
        if m:
            lvl, title = len(m.group(1)), m.group(2).strip()
            sid = slug(title)
            heads.append((lvl, title, sid))
            html.append(f'<h{lvl} id="{escape(sid)}">{_inline(title)}</h{lvl}>')
            i += 1
            continue
        if ln.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            head = _cells(ln)
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append(_cells(lines[j]))
                j += 1
            t = ["<div class=\"tbl\"><table><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr>"]
            for r in rows:
                t.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
            html.append("".join(t) + "</table></div>")
            i = j
            continue
        lm = re.match(r"^(\s*)(-|\d+\.) (.+)$", ln)
        if lm:
            ordered = lm.group(2) != "-"
            tag = "ol" if ordered else "ul"
            items = []
            j = i
            while j < len(lines):
                mm = re.match(r"^(\s*)(-|\d+\.) (.+)$", lines[j])
                if mm and (mm.group(2) != "-") == ordered:
                    items.append(mm.group(3))
                    j += 1
                elif items and lines[j].startswith("   ") and lines[j].strip():
                    items[-1] += " " + lines[j].strip()
                    j += 1
                else:
                    break
            html.append(f"<{tag}>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + f"</{tag}>")
            i = j
            continue
        buf = [ln.strip()]
        j = i + 1
        while j < len(lines) and lines[j].strip() and not re.match(r"^(#{1,4} |```|\s*\||\s*(-|\d+\.) )", lines[j]):
            buf.append(lines[j].strip())
            j += 1
        html.append("<p>" + _inline(" ".join(buf)) + "</p>")
        i = j
    return Markup("\n".join(html)), heads


@lru_cache(maxsize=2)
def _load(mtime: float) -> tuple[Markup, list[tuple[int, str, str]]]:
    return render(PATH.read_text(encoding="utf-8"))


def load() -> tuple[Markup, list[tuple[int, str, str]]]:
    return _load(PATH.stat().st_mtime)
