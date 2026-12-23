"""Tradução, na hora de exibir, de textos que já foram gravados num idioma (relatórios e descrições dos problemas).

Os relatórios são gerados uma vez, no ``general.language``; cada usuário do painel escolhe o seu idioma. Aqui o texto
pronto ("Sessão em Idle há 52d 02h40m") é comparado com os modelos do catálogo ("Sessão em {state} há {t}") e os
valores são recolocados na tradução. O arquivo gravado não muda.

Uma descrição costuma ser a soma de vários modelos ("... — 37 flaps; ..."): quando nenhum cobre o texto inteiro, ele é
dividido na pontuação e fica a combinação que traduz mais letras. O que não casa com nada (nomes, logs do equipamento)
aparece como está.
"""
from __future__ import annotations

import html as _html
import json
import re
from functools import lru_cache
from typing import Callable, NamedTuple

from jinja2.utils import htmlsafe_json_dumps

from . import i18n
from .i18n import N_

FIELD = re.compile(r"\{\{|\}\}|\{(\w*)[^{}]*\}")
TAG = re.compile(r"""<!--.*?-->|<(?:[^<>"']|"[^"]*"|'[^']*')*>""", re.S)
WORD = re.compile(r"[^\W\d_]+")
EDGE = " \n\t—·;,.:()[]+/"
JOINT = (r"\s+[—·|/]\s+|[;,:.]\s+|\s*[(\[]|[)\]]\s*|\s+[×~]|=|/(?=[^\W\d_]{4})|\n+")
ATTR = re.compile(r'(\s(?:title|placeholder|aria-label|alt|data-tip|label)=)("[^"]*"|\'[^\']*\')')
TEXT_ATTR = re.compile(r'\s(?:title|placeholder|aria-label|alt|label)="[^"]*"')
# complementos que entram no meio da frase sem pontuação (" em 1h00min", " há 2d", " com dying-gasp")
TAILS = {"pt_BR": "em|há|com|vs\\.", "en": "over|for(?= \\d)|in(?= LOS)|with(?= dying)|vs\\."}      # i18n: ok
WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom", "mon", "tue", "wed", "thu", "fri", "sat", "sun")    # i18n: ok
CUT = 0.01               # no empate, vale a combinação com menos divisões
# estados que os equipamentos imprimem em inglês: num relatório em inglês não dá para saber se o texto é nosso
STATES = ("active", "backup", "failed", "static", "new", "port", "master", "deterministic", "online", "offline",
          "down", "up", "empty", "normal", "fan", "module", "peer")
SIMPLE = re.compile(r"(?=.*\d)[\w:./ -]{1,40}")       # "2d 03h00m", "23/12 10:00"
SHORT = 5                # modelo com menos letras que isso ("{x} e {y}") só vale com valores curtos
MAX_TEXT = 1000          # texto maior que isso só por igualdade com o catálogo
MAX_PIECES = 20
# rótulos do botão de tema nos relatórios gerados até a v1.17: seguem no catálogo para traduzir esses relatórios
OLD_LABELS = (N_("◐ Automático"), N_("Automático"), N_("Claro"), N_("Escuro"), N_("Tema: {name} — clique para trocar"))


class _Model(NamedTuple):
    pattern: re.Pattern[str]
    names: tuple[str, ...]
    target: str
    letters: int
    tail: bool            # começa com espaço e termina no único valor


class _Table(NamedTuple):
    joint: re.Pattern[str]
    exact: dict[str, str]
    lower: dict[str, str]
    tiny: dict[str, str]
    by_word: dict[str, list[_Model]]
    other: list[_Model]


def _split_edges(a: str, b: str) -> tuple[str, str]:
    """Tira a pontuação igual do começo e do fim dos dois lados (" — {n} flaps" vira "{n} flaps")."""
    while a and b and a[0] == b[0] and a[0] in EDGE:
        a, b = a[1:], b[1:]
    while a and b and a[-1] == b[-1] and a[-1] in EDGE:
        a, b = a[:-1], b[:-1]
    return a.strip(), b.strip()


def _pairs(a: str, b: str) -> list[tuple[str, str]]:
    """O par inteiro ou, quando tem HTML, os trechos entre as tags (se as tags dos dois lados forem as mesmas)."""
    if "<" not in a:
        return [(a, b)]
    if [TEXT_ATTR.sub("", x) for x in TAG.findall(a)] != [TEXT_ATTR.sub("", x) for x in TAG.findall(b)]:
        return []
    pairs = [(x[2][1:-1], y[2][1:-1]) for p, q in zip(TAG.findall(a), TAG.findall(b))
             for x, y in zip(ATTR.finditer(p), ATTR.finditer(q))]
    pairs += list(zip((_html.unescape(x) for x in TAG.split(a)), (_html.unescape(x) for x in TAG.split(b))))
    return pairs if all(_fields(x) == _fields(y) for x, y in pairs) else []


def _fields(text: str) -> list[str]:
    return sorted(m[1] for m in FIELD.finditer(text) if m[1] is not None)


def _literal(text: str) -> str:
    return text.replace("{{", "{").replace("}}", "}")


def _model(src: str, dst: str) -> tuple[_Model, str] | None:
    body, names, literals, pos = "", [], [], 0
    for m in FIELD.finditer(src):
        if m[1] is None:
            continue
        lit = _literal(src[pos:m.start()])
        literals.append(lit)
        body += re.escape(lit)
        if m[1] in names:
            body += f"(?P=g{names.index(m[1])})"
        else:
            # dois valores colados ("{sev}{kind}"): o primeiro fica com a palavra inteira
            glued = FIELD.match(src, m.end())
            body += f"(?P<g{len(names)}>" + (r"\S+)" if glued and glued[1] else ".*?)")
            names.append(m[1])
        pos = m.end()
    literals.append(_literal(src[pos:]))
    body += re.escape(literals[-1])
    found = [len(w) for lit in literals for w in WORD.findall(lit)]
    letters = sum(n for n in found if n > 1) or len(found)        # o "h" de "{h}h{m}" não conta
    if not letters:
        return None
    # palavra que tem de aparecer inteira no texto: só com ela o modelo é testado
    whole = []
    for i, lit in enumerate(literals):
        for w in WORD.finditer(lit):
            if (w.start() or not i) and (w.end() < len(lit) or i == len(literals) - 1):
                whole.append(w[0].lower())
    return _Model(re.compile(body, re.S), tuple(names), dst, letters,
                  src[0] == dst[0] == " " and src[-1] == dst[-1] == "}" and len(names) == 1), max(whole, key=len, default="")


@lru_cache(maxsize=None)
def _table(src: str, dst: str) -> _Table:
    ca, cb = i18n._catalog(src), i18n._catalog(dst)
    tail = rf"(?= (?:{TAILS.get(src, '(?!)')}) \S)"
    t = _Table(re.compile(rf"[)\]]{tail}|{JOINT}|{tail}"), {}, {}, {}, {}, [])
    for key in ca or cb:
        for a, b in _pairs(ca.get(key, key), cb.get(key, key)):
            for a, b in dict.fromkeys(((a, b), (a.strip(), b.strip()), _split_edges(a, b))):
                if not a or not b or not WORD.search(a):
                    continue
                if not _fields(a):
                    a, b = _literal(a), _literal(b)
                    if len(a.strip()) < 3:         # "a", "e", "em": só quando é o texto todo
                        t.tiny.setdefault(a.strip(), b.strip())
                        continue
                    t.exact.setdefault(a, b)
                    if a[0].islower():
                        t.exact.setdefault(a[0].upper() + a[1:], b[0].upper() + b[1:])
                    group = re.match(r"([^()]{4,40}) \([^()]+\)$", a)      # o executivo mostra o rótulo sem os parênteses
                    if group and " (" in b:
                        t.exact.setdefault(group[1], b.split(" (")[0])
                    if a.count(" ") < 3:
                        t.lower.setdefault(a.lower(), b.lower())
                    continue
                made = _model(a, b)
                if made:
                    (t.by_word.setdefault(made[1], []) if made[1] else t.other).append(made[0])
    return t


DATE_KINDS = ("datetime_s", "datetime", "date", "datetime_short_s", "datetime_short")


def _dates(text: str, src: str, dst: str, kinds: tuple[str, ...] = DATE_KINDS) -> str:
    """Data com ano no formato do outro idioma. Só no texto do toolkit: a data de um log do equipamento não muda."""
    from datetime import datetime
    if re.search(r"(?<!\d)\d(?!\d)|[^\d/: -]", text):       # "11/2" é porta, não data
        return text
    for kind in kinds:
        try:
            return datetime.strptime("2000 " + text if "short" in kind else text,
                                     ("%Y " if "short" in kind else "") + i18n.date_format(kind, src)).strftime(i18n.date_format(kind, dst))
        except ValueError:
            continue
    return text


@lru_cache(maxsize=50_000)
def _best(text: str, src: str, dst: str) -> tuple[str, float]:
    """(tradução, letras cobertas pelos modelos)."""
    core = text.strip()
    if not core:
        return text, 0
    t = _table(src, dst)
    if core != text:
        if text[0] == " ":                    # complemento gravado com o espaço (" em {since}")
            tails = t.by_word.get(core.split(" ", 1)[0].lower(), ())
            when = re.search(r"\d[/-]\d", core)     # " em 23/12" x " em 1h00min": duração vem do campo "since"
            for m in sorted(tails, key=lambda m: (m.names[-1:] == ("since",)) == bool(when)):
                hit = m.pattern.fullmatch(text) if m.tail else None
                if hit and SIMPLE.fullmatch(hit[1]):
                    return m.target.replace(m.target[m.target.index("{"):], "") + hit[1], m.letters
        i = text.index(core)
        out, n = _best(core, src, dst)
        whole = text[:i] + out + text[i + len(core):], n
        if text[0] == " " and any(m.tail for m in tails):      # " em 1h00min — só o IPv6 caiu"
            return max(_join(text, src, dst), whole, key=lambda r: r[1])
        return whole
    letters = sum(map(len, WORD.findall(text)))
    if src != i18n.SOURCE and text.lower() in STATES:
        return text, 0
    if text in t.exact:
        return t.exact[text], letters
    if text in t.lower:
        return t.lower[text], letters
    if not letters:
        return _dates(text, src, dst), 0
    if len(text) > MAX_TEXT:
        return text, 0
    best = (text, 0)
    words = {w.lower() for w in WORD.findall(text)}
    models = [m for w in words for m in t.by_word.get(w, ())] + t.other
    for m in sorted(models, key=lambda m: -m.letters):
        if best[1] >= letters:
            break
        hit = m.pattern.fullmatch(text)
        if not hit:
            continue
        if m.letters < SHORT and len(m.names) == 1 and " " in hit[1] and not SIMPLE.fullmatch(hit[1]):
            continue
        score, values, sure = float(m.letters), {}, True
        for name, value in zip(m.names, hit.groups()):
            values[name], n = _best(value, src, dst)
            score += n
            sure = sure and (n >= sum(map(len, WORD.findall(value))) or bool(re.fullmatch(r"(?=.*\d)[^—·;,(%]*", value)))
        if m.letters < SHORT and len(m.names) > 1:
            if not sure:                      # "Centro de Gerência" não é "{n} de {total}"
                continue
            score -= 0.5
        if score > best[1]:
            best = (FIELD.sub(lambda f: f[0][0] if f[1] is None else values.get(f[1], f[0]), m.target), score)
    if best[1] < letters:
        inner = text.strip(EDGE)
        if inner and inner != text:
            i = text.index(inner)
            out, n = _best(inner, src, dst)
            best = max(best, (text[:i] + out + text[i + len(inner):], n), key=lambda r: r[1])
        best = max(best, _join(text, src, dst), key=lambda r: r[1])
    return best if best[1] > 0 else _label(text, t, src, dst)


def _label(text: str, t: _Table, src: str, dst: str) -> tuple[str, float]:
    """"Fonte PSU2", "grupo 0", "qui 17/12": rótulo do catálogo seguido de um nome."""
    words = text.split(" ")
    for n in range(min(4, len(words) - 1), 0, -1):
        label, rest = " ".join(words[:n]), " ".join(words[n:])
        if not rest or label not in t.exact and label not in t.lower or \
                src != i18n.SOURCE and label.lower() in STATES:
            continue
        if src != i18n.SOURCE and label.lower() not in WEEKDAYS and \
                (len(label) < 4 or " " in rest and not re.match(r"\S*\d", rest)):       # log em inglês ("The power module...")
            continue
        if label.lower() in WEEKDAYS:
            rest = _dates(rest, src, dst, ("date_short", "datetime_short"))
        elif rest in t.exact:
            rest = t.exact[rest]
        elif i18n.OBJECT.match(rest):
            rest = _label(rest, t, src, dst)[0]
        elif (rest[0].islower() and label[0].islower()) or (" " in rest and not re.search(r"\d", rest)):
            continue                          # frase, não nome de objeto
        return f"{t.exact.get(label) or t.lower[label]} {rest}", len(label.replace(" ", ""))
    out = i18n.OBJECT.sub(lambda o: t.exact.get(o[1], o[1]) + " ", text, count=1)
    return out, 1 if out != text else 0


def _join(text: str, src: str, dst: str) -> tuple[str, float]:
    """Divide na pontuação e fica com a combinação de trechos que cobre mais letras."""
    cuts = [(m.start(), m.end()) for m in _table(src, dst).joint.finditer(text) if m.end()]
    if not cuts:
        return text, 0
    starts = [0] + [b for _a, b in cuts]
    ends = [a for a, _b in cuts] + [len(text)]
    n = len(starts)
    span = n - 1 if n <= MAX_PIECES else 1
    done: list[tuple[str, float]] = [("", 0)] * (n + 1)
    for i in range(n - 1, -1, -1):
        options = []
        for j in reversed(range(i, min(n, i + span))):
            if ends[j] < starts[i]:
                continue
            piece = text[starts[i]:ends[j]]
            if src != i18n.SOURCE and piece.isalpha() and piece.islower():     # palavra de um log em inglês
                out, score = piece, 0.0
            else:
                out, score = _best(piece, src, dst)
            sep = text[ends[j]:starts[j + 1]] if j + 1 < n else ""
            options.append((out + sep + done[j + 1][0], score + done[j + 1][1] - (CUT if j + 1 < n else 0)))
        done[i] = max(options, key=lambda r: r[1])
    return done[0]


def text(value: str, src: str, dst: str | None = None) -> str:
    """``value``, gravado no idioma ``src``, no idioma ``dst`` (padrão: o da requisição)."""
    dst = dst or i18n.get()
    if not value or src == dst:
        return value
    tiny = _table(src, dst).tiny
    return tiny[value.strip()] if value.strip() in tiny else _best(str(value), src, dst)[0]


# ------------------------------------------------------------------ relatório inteiro
SKIP = re.compile(r"<(script|style|pre|textarea)\b", re.I)
LANG = re.compile(r'<html\b[^>]*\blang="([^"]+)"')
ISSUE = re.compile(r'<tr\b[^>]*(?:\bdata-k=|class="(?:sev-|[^"]*\bsup\b))')


def doc_lang(head: str) -> str:
    """Idioma em que o relatório foi gerado (<html lang>); relatórios antigos, sem ele, são em português."""
    m = LANG.search(head)
    return (i18n.normalize(m[1]) if m else "") or i18n.SOURCE


def document(doc: str, dst: str | None = None, script_ok: Callable[[str], bool] = lambda _s: False) -> str:
    """O relatório no idioma pedido: textos e atributos visíveis. Saídas de equipamento (<pre>) ficam como estão.

    Os scripts têm o conteúdo autorizado por hash: só trocam os textos quando o resultado também é autorizado
    (``script_ok``). Nas linhas de ocorrência, a célula traduzida guarda o texto gravado em ``data-orig``, que é o que
    identifica a tratativa."""
    dst = dst or i18n.get()
    src = doc_lang(doc[:4000])
    if src == dst:
        return doc
    out: list[str] = []
    pos, skip, issue, cell = 0, "", False, -1
    raw: list[str] = []

    # empresa e setor são configurados: não se traduzem
    org = re.search(r'<meta name="noc-org" content="([^"]*)"', doc[:200_000])
    names = [re.escape(x) for x in (_html.unescape(org[1]).split(" · ") if org else []) if len(x) > 2]
    keep = re.compile("(" + "|".join(names) + ")") if names else None

    def plain(s: str) -> str:
        parts = keep.split(_html.unescape(s)) if keep else [_html.unescape(s)]
        new = "".join(x if i % 2 else text(x, src, dst) for i, x in enumerate(parts))
        return s if new == _html.unescape(s) else _html.escape(new, quote=False)

    def attr(m: re.Match[str]) -> str:
        old = _html.unescape(m[2][1:-1])
        new = text(old, src, dst)
        return m[0] if new == old else f'{m[1]}"{_html.escape(new, quote=True)}"'

    for m in TAG.finditer(doc):
        body, tag = doc[pos:m.start()], m[0]
        pos = m.end()
        if skip:
            if not re.match(rf"</{skip}\s*>", tag, re.I):
                out += [body, tag]
                continue
            if skip == "script":
                body = _script(body, src, dst, script_ok)
            out += [body, tag]
            skip = ""
            continue
        if body.strip():
            if cell >= 0:
                raw.append(body)
            body = plain(body)
        out.append(body)
        low = tag[:4].lower()
        if low == "<tr " or low == "<tr>":
            issue = bool(ISSUE.match(tag))
        elif issue and low.startswith("<td"):
            cell, raw = len(out), []
        elif low == "</td" and cell >= 0:
            orig = " ".join(_html.unescape("".join(raw)).split())
            now = " ".join(_html.unescape(TAG.sub("", "".join(out[cell + 1:]))).split())
            if orig != now:
                out[cell] = out[cell][:-1] + f' data-orig="{_html.escape(orig, quote=True)}">'
            cell = -1
        s = SKIP.match(tag)
        if s:
            skip = s[1].lower()
        elif "=" in tag:
            tag = ATTR.sub(attr, tag)
        out.append(tag)
    out.append(doc[pos:])
    return LANG.sub(lambda m: m[0].replace(f'"{m[1]}"', f'"{i18n.html_lang(dst)}"'), "".join(out), count=1)


def _script(body: str, src: str, dst: str, ok: Callable[[str], bool]) -> str:
    def swap(m: re.Match[str]) -> str:
        try:
            old = json.loads(m[0])
        except ValueError:
            return m[0]
        new = _best(old, src, dst)[0]
        return m[0] if new == old else str(htmlsafe_json_dumps(new))

    new = re.sub(r'"(?:[^"\\\n]|\\.)*"', swap, body)
    return new if new != body and ok(new) else body


def reload() -> None:
    _table.cache_clear()
    _best.cache_clear()
