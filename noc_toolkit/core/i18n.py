"""Idiomas do sistema.

O texto-fonte é o português do Brasil (pt_BR): cada texto da interface passa por ``_("Texto em português")`` e os
outros idiomas são catálogos JSON em ``noc_toolkit/i18n/<código>.json`` que mapeiam o texto em português para a
tradução. Para acrescentar um idioma, basta criar o arquivo (copie ``en.json``, troque os valores e preencha
``"_meta": {"name": "Español"}``); ``scripts/i18n_check.py`` lista o que falta traduzir.

Placeholders usam ``str.format`` com nomes: ``_("Backup {name} gerado.", name=x)``. O idioma vale por contexto
(contextvars): no painel, o do usuário (Minha conta) ou, sem login, o do navegador; fora dele (relatórios, CLI,
agendas), ``general.language`` do settings.yaml.

Mensagens dos relatórios (ocorrências) usam ``msg()``: o texto sai no idioma atual, mas o objeto guarda também
o texto em português (``source``). A identidade de um problema (tratativas, comparação entre execuções) é
calculada sobre o português, então trocar o idioma não perde marcações.

Datas: ``fmt_dt(d, "datetime")`` usa os formatos de ``"_meta": {"formats": {...}}`` do catálogo
(pt_BR: 31/12/2026 23:59; en: 2026-12-31 23:59).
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


class Msg(str):
    """Texto já traduzido que lembra o texto em português (``source``), usado na chave das ocorrências."""
    __slots__ = ("source",)

    def __new__(cls, text: str, source: str | None = None) -> "Msg":
        obj = super().__new__(cls, text)
        obj.source = str(text) if source is None else str(source)
        return obj

    def __add__(self, other: Any) -> "Msg":
        if not isinstance(other, str):
            return NotImplemented
        return Msg(str(self) + str(other), self.source + source(other))

    def __radd__(self, other: Any) -> "Msg":
        if not isinstance(other, str):
            return NotImplemented
        return Msg(str(other) + str(self), source(other) + self.source)

    def __reduce__(self):
        return (Msg, (str(self), self.source))

    def strip(self, chars: str | None = None) -> "Msg":      # type: ignore[override]
        return Msg(str(self).strip(chars), self.source.strip(chars))

    def rstrip(self, chars: str | None = None) -> "Msg":     # type: ignore[override]
        return Msg(str(self).rstrip(chars), self.source.rstrip(chars))

    def lower(self) -> "Msg":                                  # type: ignore[override]
        return Msg(str(self).lower(), self.source.lower())

    def upper(self) -> "Msg":                                  # type: ignore[override]
        return Msg(str(self).upper(), self.source.upper())


def _yaml_support() -> None:
    """Msg é texto comum para o YAML (PyYAML e ruamel): sem isso, gravar uma mensagem num .yaml falharia."""
    try:
        import yaml
        for dumper in (yaml.SafeDumper, yaml.Dumper):
            dumper.add_representer(Msg, lambda d, v: d.represent_str(str(v)))
    except ImportError:          # pragma: no cover
        pass
    try:
        from ruamel.yaml import representer as rr
        for cls in (rr.SafeRepresenter, rr.Representer, rr.RoundTripRepresenter):
            cls.add_representer(Msg, lambda d, v: d.represent_str(str(v)))
    except ImportError:          # pragma: no cover
        pass


_yaml_support()


def source(text: Any) -> str:
    """O texto em português de uma mensagem (o próprio texto se não for Msg)."""
    return text.source if isinstance(text, Msg) else str(text)


def msg(text: str, /, **kw: Any) -> Msg:
    """Como gettext, mas devolve Msg (tradução + texto em português). Use nas mensagens das ocorrências."""
    src_kw = {k: source(v) if isinstance(v, Msg) else v for k, v in kw.items()}
    src = text.format(**src_kw) if kw else text
    return Msg(translate(text, None, **kw), src)


def has_text(haystack: Any, text: str) -> bool:
    """O texto (em português ou no idioma atual) aparece em ``haystack``? Para reconhecer mensagens de erro do
    próprio sistema independentemente do idioma em que foram geradas."""
    h = str(haystack or "")
    return text in h or gettext(text) in h or source(haystack).find(text) >= 0


def mjoin(sep: str, items: Iterable[Any]) -> Msg:
    """sep.join(items) preservando o texto em português das partes."""
    items = list(items)
    return Msg(sep.join(str(i) for i in items), source(sep).join(source(i) for i in items))


FORMATS_SOURCE = {"date": "%d/%m/%Y", "datetime": "%d/%m/%Y %H:%M", "datetime_s": "%d/%m/%Y %H:%M:%S",
                  "date_short": "%d/%m", "datetime_short": "%d/%m %H:%M", "datetime_short_s": "%d/%m %H:%M:%S"}


@lru_cache(maxsize=None)
def formats(lang: str) -> dict[str, str]:
    """Formatos de data do idioma (``_meta.formats`` do catálogo); o que faltar vem do pt_BR."""
    out = dict(FORMATS_SOURCE)
    if lang != SOURCE:
        try:
            meta = json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8")).get("_meta") or {}
        except (OSError, ValueError):
            meta = {}
        out.update({k: v for k, v in (meta.get("formats") or {}).items() if k in out and isinstance(v, str)})
    return out


def date_format(kind: str = "datetime", lang: str | None = None) -> str:
    return formats(lang or get()).get(kind, FORMATS_SOURCE["datetime"])


def fmt_dt(value: Any, kind: str = "datetime", lang: str | None = None, empty: str = "—") -> str:
    """Data/hora no formato do idioma; aceita datetime/date ou texto ISO. Vazio/inválido → ``empty``."""
    if not value:
        return empty
    if isinstance(value, str):
        from datetime import datetime as _dtm
        try:
            value = _dtm.fromisoformat(value)
        except ValueError:
            return value
    try:
        return value.strftime(date_format(kind, lang))
    except (AttributeError, ValueError):
        return empty


def jinja_gettext(text: str, /, **kw: Any):
    """``_()`` nos templates: texto do sistema traduzido como Markup (pode ter <b>, <span>...); os valores dos
    placeholders vêm de fora e são escapados, como no {{ }} normal."""
    from markupsafe import Markup
    t = Markup(gettext(text))  # texto do próprio sistema (telas/catálogo); valores escapados no format  # nosec B704
    if not kw:
        return t
    try:
        return t.format(**kw)
    except (KeyError, IndexError, ValueError):
        return Markup(text).format(**kw)  # texto-fonte dos templates; valores escapados pelo format  # nosec B704


def jinja_gettext_s(text: str, /, **kw: Any) -> str:
    """``_s()`` nos templates: texto simples para atributos (title, data-confirm...), escapado pelo Jinja."""
    return gettext(text, **kw)


def install_jinja(env: Any) -> None:
    """Registra _(), _s(), html_lang(), LANGS() e os filtros de data (dt, d, dts) num ambiente Jinja."""
    env.globals.update(_=jinja_gettext, _s=jinja_gettext_s, html_lang=html_lang, LANGS=available)
    env.filters["dt"] = lambda v, kind="datetime": fmt_dt(v, kind)
    env.filters["objname"] = lambda v: str(object_name(v)) if v else v
    env.filters["d"] = lambda v: fmt_dt(v, "date")
    env.filters["dts"] = lambda v: fmt_dt(v, "datetime_s")


def mdt(value: Any, kind: str = "datetime") -> Msg:
    """Data para dentro de uma mensagem de ocorrência: no formato do idioma, lembrando o formato pt_BR (chave)."""
    return Msg(fmt_dt(value, kind), fmt_dt(value, kind, SOURCE))


def N_(text: str) -> str:
    """Marca o texto para tradução sem traduzir agora (constantes de módulo): traduza com _() na hora de exibir."""
    return text


OBJECT = re.compile(r"(?:(?<=^)|(?<=[ /]))(regra|grupo|lista|domínio) (?=\S)")
OBJECT_WORDS = (N_("regra"), N_("grupo"), N_("lista"), N_("domínio"))


def object_name(name: Any) -> Msg:
    """Nome de objeto montado pelo toolkit ("regra 1", "HA grupo 0", "domínio x") no idioma atual. O histórico e as
    métricas guardam sempre o português: traduza só ao exibir."""
    src = source(name)
    return Msg(OBJECT.sub(lambda m: gettext(m[1]) + " ", src, count=1), src)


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
    formats.cache_clear()
    from . import logmsg, retranslate
    logmsg.reload()
    retranslate.reload()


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
