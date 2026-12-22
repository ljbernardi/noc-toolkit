"""Tradução das linhas do log de execução para exibição no painel (Auditoria → Logs de execução).

O arquivo ``logs/noc-toolkit.log`` continua sendo gravado em português, sempre no mesmo formato. A chave de cada
mensagem é o próprio modelo usado na chamada do logger (``log.warning("Falha em %s: %s", host, exc)``): o
``scripts/i18n_check.py`` recolhe esses modelos do código e o catálogo de cada idioma guarda as traduções na seção
``"_log"`` (``{"Falha em %s: %s": "Failure on %s: %s"}``). Na hora de mostrar, a linha é comparada com os modelos e os
valores são recolocados na tradução, na mesma ordem.

Linhas que não casam com nenhum modelo (mensagens de bibliotecas, como paramiko e netmiko, e registros gravados por
versões antigas) aparecem como estão.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from . import i18n

# %s, %r, %d, %i, %f, %.1f, %5.1f, %-8s ... (o %% literal não é placeholder)
PLACEHOLDER = re.compile(r"%(?!%)[-+ #0]*\d*(?:\.\d+)?[sdirfgx]")


def placeholders(template: str) -> list[str]:
    """Placeholders na ordem em que aparecem (o tipo, sem largura e precisão)."""
    return [p[-1] for p in PLACEHOLDER.findall(template)]


def _pattern(template: str) -> re.Pattern[str] | None:
    parts = PLACEHOLDER.split(template)
    literal = "".join(parts)
    if len(re.findall(r"[A-Za-zÀ-ÿ]", literal)) < 4:      # "%s", "%s: %s": casaria com qualquer linha
        return None
    body = "(.*?)".join(re.escape(p.replace("%%", "%")) for p in parts)
    return re.compile(rf"^{body}$", re.S)


@lru_cache(maxsize=None)
def _table(lang: str) -> tuple[tuple[re.Pattern[str], str, str], ...]:
    if lang == i18n.SOURCE:
        return ()
    try:
        data = json.loads((i18n.DIR / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    out = []
    for src, dst in (data.get("_log") or {}).items():
        if not (isinstance(dst, str) and dst) or placeholders(src) != placeholders(dst):
            continue
        pat = _pattern(src)
        if pat is not None:
            out.append((pat, dst, src))
    # modelos mais longos primeiro: o mais específico ganha quando dois casam
    out.sort(key=lambda t: -len(PLACEHOLDER.sub("", t[2])))
    return tuple(out)


def translate(text: str, lang: str | None = None) -> str:
    """A linha no idioma pedido (padrão: o da requisição/processo); sem modelo conhecido, o texto original."""
    lang = (i18n.normalize(lang) or i18n.SOURCE) if lang else i18n.get()
    table = _table(lang)
    if not table or not text:
        return text
    for pat, dst, _src in table:
        m = pat.match(text)
        if m:
            values = iter(m.groups())
            return PLACEHOLDER.sub(lambda _m: next(values, ""), dst.replace("%%", "\x00")).replace("\x00", "%")
    return text


def reload() -> None:
    _table.cache_clear()
