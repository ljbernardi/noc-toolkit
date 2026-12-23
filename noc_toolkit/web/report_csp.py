"""CSP dos relatórios abertos pelo painel sem 'unsafe-inline': só rodam os scripts inline que vieram dos modelos do
toolkit (autorizados pelo SHA-256 do conteúdo).

Os relatórios são HTML estáticos gerados pelos modelos em noc_toolkit/templates (os <script> deles não têm nada
de equipamento dentro). A lista de hashes autorizados é a união dos scripts dos modelos atuais com
report_script_hashes.txt, que guarda os de versões anteriores (relatórios antigos continuam funcionando). Um
<script> injetado num relatório (por um escape esquecido no futuro, com texto vindo de equipamento) não bate com
nenhum hash e não roda. Ao mudar um <script> de modelo: python3 scripts/report_script_hashes.py (acrescenta).
"""
from __future__ import annotations

import base64
import hashlib
import re
from functools import lru_cache
from pathlib import Path

from jinja2.utils import htmlsafe_json_dumps

from ..core import i18n

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
HISTORY = Path(__file__).with_name("report_script_hashes.txt")
_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)


# {{ _s("Automático")|tojson }} e {{ _s("Tema: {name}...", name="%s")|tojson }}
LABEL = re.compile(r'\{\{ _s\("([^"]*)"(?:, (\w+)="([^"]*)")?\)\|tojson \}\}')


def _label(m: re.Match[str], lang: str) -> str:
    kw = {m[2]: m[3]} if m[2] else {}
    return str(htmlsafe_json_dumps(i18n.translate(m[1], lang, **kw)))


def script_hash(body: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode()


def template_hashes() -> set[str]:
    out = set()
    for f in sorted(TEMPLATES.glob("*.html")):
        for body in _SCRIPT.findall(f.read_text(encoding="utf-8")):
            if "{%" in body or "{{" in LABEL.sub("", body):
                continue
            for lang in i18n.available():         # rótulos do script do tema: um texto (e um hash) por idioma
                out.add(script_hash(LABEL.sub(lambda m: _label(m, lang), body)))
    return out


@lru_cache(maxsize=1)
def allowed() -> tuple[str, ...]:
    hist = set()
    try:
        hist = {x.strip() for x in HISTORY.read_text(encoding="utf-8").split() if x.strip().startswith("sha256-")}
    except OSError:
        pass
    return tuple(sorted(hist | template_hashes()))


def script_src() -> str:
    return " ".join(f"'{h}'" for h in allowed())
