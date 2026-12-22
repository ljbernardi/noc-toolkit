"""Idiomas do sistema.

O texto-fonte é o português do Brasil (pt_BR): cada texto da interface passa por ``_("Texto em português")`` e os
outros idiomas são catálogos JSON em ``noc_toolkit/i18n/<código>.json`` que mapeiam o texto em português para a
tradução. Para acrescentar um idioma, basta criar o arquivo (copie ``en.json``, troque os valores e preencha
``"_meta": {"name": "Español"}``); ``scripts/i18n_check.py`` lista o que falta traduzir.

Placeholders usam ``str.format`` com nomes: ``_("Backup {name} gerado.", name=x)``. O idioma vale por contexto
(contextvars): no painel, o do usuário (Minha conta) ou, sem login, o do navegador; fora dele (relatórios, CLI,
agendas), ``general.language`` do settings.yaml.
"""
from __future__ import annotations

import contextvars
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

SOURCE = "pt_BR"
DIR = Path(__file__).resolve().parent.parent / "i18n"
_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("noc_lang", default=None)
_default = [SOURCE]


def normalize(code: str | None) -> str:
    """'pt-br', 'pt_BR', 'PT' → 'pt_BR'; 'en-US', 'en' → 'en'. Desconhecido → ''."""
    c = (code or "").strip().replace("-", "_")
    if not c:
        return ""
    if not re.fullmatch(r"[A-Za-z]{2,3}(_[A-Za-z0-9]{2,8})?", c):
        return ""
    langs = available()
    for cand in (c, c.split("_")[0]):
        for k in langs:
            if k.lower() == cand.lower() or k.split("_")[0].lower() == cand.lower():
                return k
    return ""


@lru_cache(maxsize=None)
def _catalog(lang: str) -> dict[str, str]:
    if lang == SOURCE:
        return {}
    try:
        data = json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and v and not k.startswith("_")}


@lru_cache(maxsize=1)
def available() -> dict[str, str]:
    """Código → nome do idioma (no próprio idioma). pt_BR sempre existe."""
    out = {SOURCE: "Português (Brasil)"}
    for f in sorted(DIR.glob("*.json")):
        if not re.fullmatch(r"[A-Za-z]{2,3}(_[A-Za-z0-9]{2,8})?", f.stem):
            continue
        try:
            meta = json.loads(f.read_text(encoding="utf-8")).get("_meta") or {}
        except (OSError, ValueError):
            continue
        out[f.stem] = str(meta.get("name") or f.stem)
    return out


def set_default(lang: str | None) -> str:
    """Idioma padrão do processo (general.language). Devolve o código efetivo."""
    _default[0] = normalize(lang) or SOURCE
    return _default[0]


def default() -> str:
    return _default[0]


def configure(settings: dict[str, Any]) -> str:
    return set_default(str((settings.get("general") or {}).get("language") or ""))


def set_lang(lang: str | None) -> contextvars.Token:
    return _current.set(normalize(lang) or _default[0])


def reset(token: contextvars.Token | None = None) -> None:
    """Volta ao padrão do processo (fim da requisição)."""
    if token is not None:
        _current.reset(token)
    else:
        _current.set(None)


def get() -> str:
    """Idioma em vigor agora: o do contexto (requisição do painel) ou o padrão do processo (general.language)."""
    return _current.get() or _default[0]


def translate(text: str, lang: str | None = None, /, **kw: Any) -> str:
    """Tradução num idioma dado (None = o atual)."""
    lang = lang or get()
    out = _catalog(lang).get(text, text) if lang != SOURCE else text
    if kw:
        try:
            return out.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text.format(**kw)
    return out


def gettext(text: str, /, **kw: Any) -> str:
    """Texto no idioma atual; os placeholders podem ter qualquer nome (inclusive text e lang)."""
    return translate(text, None, **kw)


_ = gettext


def N_(text: str) -> str:
    """Marca o texto para tradução sem traduzir agora (constantes de módulo): traduza com _() na hora de exibir."""
    return text


def lazy_dict(d: dict[str, str]) -> dict[str, str]:
    """Cópia do dicionário com os valores traduzidos no idioma atual (rótulos de status, módulos etc.)."""
    return {k: gettext(v) for k, v in d.items()}


def best_match(accept_language: str | None, choices: Iterable[str] | None = None) -> str:
    """Melhor idioma para o cabeçalho Accept-Language ('' se nenhum servir)."""
    langs = list(choices or available())
    items = []
    for part in (accept_language or "").split(","):
        bits = part.strip().split(";")
        if not bits[0]:
            continue
        q = 1.0
        for b in bits[1:]:
            if b.strip().startswith("q="):
                try:
                    q = float(b.strip()[2:])
                except ValueError:
                    q = 0.0
        items.append((q, bits[0].strip()))
    for _q, code in sorted(items, key=lambda x: -x[0]):
        n = normalize(code)
        if n and n in langs:
            return n
    return ""


def html_lang(lang: str | None = None) -> str:
    """Código para <html lang>: pt-BR, en."""
    return (lang or get()).replace("_", "-")


def reload() -> None:
    """Relê os catálogos (testes e depois de atualizar arquivos)."""
    _catalog.cache_clear()
    available.cache_clear()


_JS_RE = re.compile(r"_t\('((?:[^'\\\n]|\\.)*)'\)")


def js_msgids(js: str) -> list[str]:
    """Textos marcados com _t('...') num script."""
    return [m.encode().decode("unicode_escape") if "\\" in m else m for m in _JS_RE.findall(js)]


def js_prelude(js: str, lang: str | None = None) -> str:
    """Cabeçalho do script: a tabela de traduções só dos textos dele e a função _t (texto-fonte se faltar)."""
    lang = lang or get()
    cat = _catalog(lang) if lang != SOURCE else {}
    table = {k: cat[k] for k in js_msgids(js) if k in cat}
    return ("var __T = " + json.dumps(table, ensure_ascii=False).replace("</", "<\\/") + ";\n"
            "function _t(s) { return Object.prototype.hasOwnProperty.call(__T, s) ? __T[s] : s; }\n")
