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
    # cada seção de nível 2 vira <section class="msec"> (busca do manual esconde as que não casam)
    out, open_ = [], False
    for h in html:
        if h.startswith("<h2 "):
            if open_:
                out.append("</section>")
            out.append('<section class="msec" id="sumario-sec">' if 'id="sumário"' in h else '<section class="msec">')
            open_ = True
        out.append(h)
    if open_:
        out.append("</section>")
    return Markup("\n".join(out)), heads  # todo texto passou por escape() em _inline/render  # nosec B704


# tela do painel (prefixo do endpoint) → número da seção do manual; a âncora sai do título atual da seção
HELP: list[tuple[tuple[str, ...], int]] = [
    (("account", "mfa"), 1),
    (("index",), 3),
    (("report",), 4),
    (("marks",), 5),
    (("run",), 6),
    (("executive",), 7),
    (("host", "tags"), 8),
    (("credential", "jump"), 9),
    (("ssh_keys", "auth_failures"), 10),
    (("schedule",), 11),
    (("users", "groups", "identity", "backup", "firewall", "performance", "system_settings", "audit"), 12),
    (("ai_",), 16),
]


def help_anchor(endpoint: str | None) -> str | None:
    """Âncora da seção do manual que explica a tela (None se não houver)."""
    if not endpoint:
        return None
    for prefixes, num in HELP:
        if endpoint.startswith(prefixes):
            try:
                heads = load()[1]
            except OSError:
                return None
            for lvl, title, sid in heads:
                if lvl == 2 and title.startswith(f"{num}. "):
                    return sid
            return None
    return None


def path_for(lang: str | None = None) -> Path:
    """Manual no idioma (MANUAL.<código>.md, ex.: MANUAL.en.md); sem tradução, o original em português."""
    from ..core import i18n
    lang = lang or i18n.get()
    if lang and lang != i18n.SOURCE:
        p = PATH.with_name(f"MANUAL.{lang}.md")
        if p.exists():
            return p
    return PATH


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> tuple[Markup, list[tuple[int, str, str]]]:
    return render(Path(path).read_text(encoding="utf-8"))


def load(lang: str | None = None) -> tuple[Markup, list[tuple[int, str, str]]]:
    p = path_for(lang)
    return _load(str(p), p.stat().st_mtime)
