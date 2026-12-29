"""O que o chat com IA recebe dos relatórios, quando o cadastro da IA permite (``AIStore.reports``).

Parte da matriz da tela Rede já montada para quem pergunta, então só entra módulo que essa pessoa pode ver. O texto tem
tamanho limitado e segue a pergunta: primeiro os equipamentos, sites, #tags e assuntos citados, depois os críticos do
resto da rede. Saídas brutas de comando (``<pre>``) ficam de fora.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..core import executive
from ..core.history import QUEDA_TYPES
from ..core.i18n import gettext as _
from .matrix import COLUMNS, column

MAX_CHARS = 26000                      # uns 9 mil tokens por pergunta
MAX_SECTION = 6000                     # tabelas de um equipamento em um relatório
MAX_SECTIONS = 4
MAX_OVERVIEW = 8000
MAX_HISTORY = 9000                     # com pergunta sobre quedas ou período; sem ela, MAX_HISTORY_IDLE
MAX_HISTORY_IDLE = 2500
HISTORY_DAYS, MAX_HISTORY_DAYS = 7, 90

TOPICS = {"bgp": r"bgp|peers?|tr[âa]nsito|transit", "igp": r"igp|ospf|is-?is|adjac[êe]ncias?|adjacenc(?:y|ies)", "ldp": r"ldp|mpls",   # i18n: ok
          "te": r"te|sr|rsvp|t[úu]ne(?:l|is)|tunnels?", "l2vpn": r"l2vpn|evpn|vpls|vpws|pseudowires?|pw", "gpon": r"gpon|olts?|onus?|onts?|pon",   # i18n: ok
          "bng": r"bng|pppoe|assinantes?|subscribers?|radius", "cgnat": r"cgnat|nat",   # i18n: ok
          "system": r"cpu|mem[óo]ria|memory|discos?|disk|logs?", "environment": r"fontes?|power|ventilador(?:es)?|fans?|temperaturas?|temperature|"   # i18n: ok
          r"[óo]pticos?|optics?|sensor(?:es)?|sensors?"}   # i18n: ok


def _has(word: str, text: str) -> bool:
    return bool(word) and re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text, re.I) is not None


def _plain(s: str) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def lines(src: str) -> str:
    """Texto de um trecho do relatório: uma linha por linha de tabela, células separadas por ``|``."""
    src = re.sub(r"</t[dh]>\s*<t[dh][^>]*>", " | ", " ".join(src.split()))
    src = re.sub(r"</?(?:tr|table|div|details|summary|p|li|h[1-6]|section)\b[^>]*>", "\n", src)
    return "\n".join(x for x in (_plain(ln) for ln in src.split("\n")) if x.strip(" |"))


def close(body: str) -> int:
    """Posição em que termina o ``<details>`` que abre ``body``."""
    depth = 0
    for m in re.finditer(r"<(/?)details\b", body):
        depth += -1 if m.group(1) else 1
        if not depth:
            return m.start()
    return len(body)


def section(doc: str, device: str) -> str:
    """Tabelas do equipamento no relatório, uma linha de texto por linha da tabela."""
    start = doc.find(f'<details class="device" id="device-{_html.escape(device)}"')
    if start < 0:
        return ""
    end = doc.find('<details class="device"', start + 10)
    body = doc[start:end if end > 0 else len(doc)]
    if end < 0:                                        # último equipamento: para no fim do bloco dele
        body = body[:close(body)]
    body = re.sub(r"<(pre|script|style)\b.*?</\1>", " ", body, flags=re.S)
    text = lines(body)
    if len(text) > MAX_SECTION:                        # não coube: saem as linhas normais
        text = lines(re.sub(r'<tr class="sev-ok".*?</tr>', " ", body, flags=re.S))
        note = "\n" + _("(linhas normais omitidas por tamanho)")
        text = (text if len(text) <= MAX_SECTION else text[:MAX_SECTION].rsplit("\n", 1)[0]) + note
    return text


def context(net: dict[str, Any], questions: list[str], rdir: Path, retr: Callable[[str, str], str],
            recent: list[str] | None = None) -> str:
    """Resumo da última leitura e detalhes ligados às perguntas (a mais recente por último)."""
    devs = [d for g in net["groups"] for d in g["rows"]]
    if not devs:
        return _("Não há leitura de relatórios que este usuário possa ver.")
    asked = "\n".join(questions[-3:])
    named = [d for d in devs if _has(d["name"], asked)]
    named.sort(key=lambda d: not _has(d["name"], questions[-1] if questions else ""))
    topics = {c for c, rx in TOPICS.items() if re.search(rf"(?<![\w-])(?:{rx})(?![\w-])", asked, re.I)}
    tags = {t.lower() for t in re.findall(r"#([\w.-]+)", asked)}
    about = {d["name"] for d in named} | {d["name"] for d in devs if _has(d["site"], asked) or tags & set(d["tags"])}

    out = [_("Última leitura: {when}. {devices} equipamento(s), {bad} com problema: {critical} crítico(s) e {warning} alerta(s).",
             when=net["last"].strftime("%Y-%m-%d %H:%M"), devices=net["devices"], bad=net["with_problem"], critical=net["critical"], warning=net["warning"])]
    if net["demo"]:
        out.append(_("São dados de demonstração, não da rede real."))
    if net["errors"]:
        out.append(_("Sem leitura: {names}", names=", ".join(net["errors"])))
    if recent:
        out += ["", "## " + _("Relatórios mais recentes de cada módulo"), *recent]

    out += ["", "## " + _("Equipamentos (críticos/alertas por assunto)")]
    size, left = 0, 0
    for d in sorted(devs, key=lambda d: (d["name"] not in about, -d["critical"], -d["warning"], d["name"])):
        cells = []
        for c, (title, _mod) in COLUMNS.items():
            x = d["cells"].get(c)
            if x:
                crit = sum(p["severity"] == "critical" for p in x["problems"])
                val = _("sem leitura") if x["error"] else f"{crit}/{len(x['problems']) - crit}"
                frac = f" ({_('{a} de {b} ativas', a=x['frac'][0], b=x['frac'][1])})" if x["frac"] else ""
                cells.append(f"{_(title)} {val}{frac}")
        line = f"- {d['name']}{' [' + d['site'] + ']' if d['site'] else ''}: {', '.join(cells)}"
        size += len(line) + 1
        if size > MAX_OVERVIEW:
            left += 1
        else:
            out.append(line)
    if left:
        out.append(_("(mais {n} equipamento(s) omitido(s) por tamanho)", n=left))

    room = MAX_CHARS - sum(len(x) + 1 for x in out)
    done = set()
    for d in named:
        for c, x in d["cells"].items():
            if len(done) >= MAX_SECTIONS or (d["name"], x["report"]) in done or (topics and c not in topics):
                continue
            done.add((d["name"], x["report"]))
            try:
                text = section((rdir / x["report"]).read_text(encoding="utf-8", errors="replace"), d["name"])
            except OSError:
                continue
            if text and len(text) + 200 < room - 4000:                     # sobra espaço para os problemas
                head = "## " + _("Detalhes de {name}, leitura de {when} ({report})", name=d["name"], when=x["ts"].strftime("%Y-%m-%d %H:%M"), report=x["report"])
                out += ["", head, text]
                room -= len(text) + len(head) + 3

    rows, seen = [], set()
    for d in devs:
        for c, x in d["cells"].items():
            for p in x["problems"]:
                if (d["name"], p["key"]) in seen:
                    continue
                seen.add((d["name"], p["key"]))
                near = (d["name"] in about) + (c in topics)
                crit = p["severity"] == "critical"
                mark = f" [{_('em tratamento')}]" if p["mark"] else ""
                rows.append(((-near, not crit), f"- {_('CRÍTICO') if crit else _('ALERTA')} | {d['name']} | {_(COLUMNS[c][0])} | "
                             f"{retr(p['subject'], x['lang'])} | {retr(p['message'], x['lang'])}{mark}"))
    rows.sort(key=lambda r: r[0])
    out += ["", "## " + _("Problemas da última leitura")]
    for i, (_rank, line) in enumerate(rows):
        room -= len(line) + 1
        if room < 200:
            out.append(_("(mais {n} problema(s) omitido(s) por tamanho)", n=len(rows) - i))
            break
        out.append(line)
    if not rows:
        out.append(_("nenhum"))
    return "\n".join(out)


# ---------------------------------------------------------------- histórico de quedas
ABOUT_HISTORY = re.compile(r"\b(ca[ií]\w*|qued\w*|flap\w*|hist[óo]ri\w*|histor\w*|oscil\w*|inst[áa]ve\w*|instabil\w*|volt(?:ou|aram)|recuper\w*|reincid\w*|"   # i18n: ok
                           r"desaparec\w*|inacess\w*|indispon\w*|drop\w*|down|outage\w*|unstable|unreachable|recover\w*|went|fell)\b", re.I)   # i18n: ok
_UNITS = (("semana|week", 7), ("m[êe]s|month", 30), ("dia|day", 1))   # i18n: ok
_PERIODS = ((r"trimestre|quarter", 90), (r"(?:m[êe]s|month) (?:passado|retrasado|anterior)|last month", 62), (r"m[êe]s|mensa\w+|month\w*", 31),   # i18n: ok
            (r"quinzena|fortnight|semana (?:passada|anterior)|last week", 14), (r"semana\w*|week\w*", 7))   # i18n: ok


def period(questions: list[str], today: date) -> tuple[int, set[date], bool]:
    """(dias a olhar, datas citadas, falou de período). Vale a pergunta mais recente que cita um período."""
    for q in reversed(questions[-3:]):
        q, days, span = q.lower(), set(), 0
        for word, back in (("anteontem|day before yesterday", 2), ("ontem|yesterday", 1), ("hoje|today", 0)):   # i18n: ok
            if re.search(rf"\b(?:{word})\b", q):
                days.add(today - timedelta(days=back))
                break
        for y, m, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", q):
            days |= _day(int(y), int(m), int(d))
        for d, m, y in re.findall(r"(?<![\d./-])(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\d./])", q):
            hit = _day(int(y or today.year), int(m), int(d))
            days |= hit if y or not hit or min(hit) <= today else _day(today.year - 1, int(m), int(d))
        for unit, size in _UNITS:
            for n in re.findall(rf"\b(\d{{1,3}}) (?:{unit})\w*", q):
                span = max(span, int(n) * size)
        if not span:
            span = next((n for rx, n in _PERIODS if re.search(rf"\b(?:{rx})\b", q)), 0)
        days = {d for d in days if d <= today}
        if days or span:
            need = max([span, HISTORY_DAYS, *((today - d).days + 1 for d in days)])
            return min(need, MAX_HISTORY_DAYS), days, True
    return HISTORY_DAYS, set(), False


def _day(y: int, m: int, d: int) -> set[date]:
    try:
        return {date(y, m, d)}
    except ValueError:
        return set()


def load_events(path: Path, since: date) -> tuple[list[dict[str, Any]], bool]:
    """(eventos de ``since`` em diante, sem as métricas; há registro mais antigo). Lê do fim: o arquivo só cresce."""
    try:
        fh = path.open("rb")
    except FileNotFoundError:
        return [], False
    limit = (since - timedelta(days=1)).isoformat().encode()      # um dia de folga: coletas simultâneas gravam fora de ordem
    with fh:
        size, chunk = fh.seek(0, os.SEEK_END), 4 << 20
        while True:
            start = max(0, size - chunk)
            fh.seek(start)
            if start:
                fh.readline()                                     # linha cortada no meio
            pos = fh.tell()
            m = re.match(rb'\{"ts": "(\d{4}-\d\d-\d\d)', fh.readline())
            if not start or (m and m.group(1) < limit):
                break
            chunk *= 4
        fh.seek(pos)
        out, older = [], bool(start)
        for raw in fh:
            if b'"type": "metrica"' in raw:
                continue
            try:
                e = json.loads(raw)
                if datetime.fromisoformat(e["ts"]).date() < since:
                    older = True
                elif isinstance(e["device"], str) and e["type"]:
                    out.append(e)
            except (ValueError, KeyError, TypeError):
                continue
    return out, older


def history(path: Path, questions: list[str], can_view: Callable[[str], bool], retr: Callable[[str, str], str],
            names: dict[str, tuple[str, list[str]]] | None = None, today: date | None = None) -> str:
    """Quedas e flaps do período perguntado (padrão: 7 dias), só dos módulos que a pessoa pode ver.

    ``names``: equipamento -> (site, tags) do inventário, para a pergunta por site ou #tag."""
    today = today or date.today()
    days, dates, asked_period = period(questions, today)
    since = today - timedelta(days=days - 1)
    prev = since - timedelta(days=days)                            # período anterior, para comparar
    events, older = load_events(path, prev)
    events = [e for e in events if can_view(e.get("module", "")) and (e["type"] in executive.TYPE_LABEL or e["type"] == "execucao")]
    ex = executive.build(events, since, today)
    title = "## " + _("Histórico de quedas e flaps, de {a} a {b}", a=since.isoformat(), b=today.isoformat())
    if not ex.execucoes and not ex.events:
        return title + "\n" + _("Nenhuma coleta registrada no histórico neste período.")
    out = [title, _("{runs} coleta(s), {total} queda(s), {objs} objeto(s) em {devs} equipamento(s), {rec} recuperação(ões).",
                    runs=ex.execucoes, total=ex.total_quedas, objs=ex.objetos_afetados, devs=ex.equipamentos_afetados, rec=ex.recuperacoes)]
    if ex.previous_total is not None:
        out.append(_("Período anterior de mesmo tamanho: {n} queda(s).", n=ex.previous_total))
    if not older and not any(datetime.fromisoformat(e["ts"]).date() <= since for e in events):
        out.append(_("O histórico começa em {day}.", day=min(e["ts"] for e in events)[:10]))
    runs = {datetime.fromisoformat(e["ts"]).date().isoformat() for e in events if e["type"] == "execucao"}
    empty = [iso for iso, _label, _n in ex.by_day if iso not in runs]
    if empty:
        out.append(_("Dias sem coleta: {days}", days=", ".join(empty[:15]) + (" …" if len(empty) > 15 else "")))
    if ex.total_quedas:
        out.append(_("Por dia: {x}", x=", ".join(f"{iso} {n}" for iso, _label, n in ex.by_day if n)))
        out.append(_("Por assunto: {x}", x=", ".join(f"{k} {n}" for k, n in ex.by_category[:12])))
        out.append(_("Por equipamento: {x}", x=", ".join(f"{k} {n}" for k, n in ex.by_device)))

    asked = "\n".join(questions[-3:])
    names = names or {}
    tags = {t.lower() for t in re.findall(r"#([\w.-]+)", asked)}
    topics = {c for c, rx in TOPICS.items() if re.search(rf"(?<![\w-])(?:{rx})(?![\w-])", asked, re.I)}
    about = {d for d in {e["device"] for e in events} | set(names) if _has(d, asked)
             or (d in names and (_has(names[d][0], asked) or tags & {t.lower() for t in names[d][1]}))}

    def rank(e: dict[str, Any]) -> tuple[int, bool]:
        near = (e["device"] in about) + (column(e.get("module", ""), str(e.get("subject", ""))) in topics)
        return -near - 2 * (datetime.fromisoformat(e["ts"]).date() in dates), e["type"] not in QUEDA_TYPES
    room = (MAX_HISTORY if asked_period or ABOUT_HISTORY.search(asked) else MAX_HISTORY_IDLE) - sum(len(x) + 1 for x in out)
    if ex.recurrent:
        rec = sorted(ex.recurrent, key=lambda r: r["device"] not in about)
        lines = [_("Mais reincidentes:")] + [f"- {r['device']} | {r['subject']} | {r['types']} | {_('última: {when}', when=r['last'][:16].replace('T', ' '))}" for r in rec[:8]]
        out += lines
        room -= sum(len(x) + 1 for x in lines)
    rows = sorted((e for e in events if e["type"] != "execucao" and datetime.fromisoformat(e["ts"]).date() >= since),
                  key=lambda e: e["ts"], reverse=True)
    rows.sort(key=rank)
    if rows:
        out.append(_("Ocorrências (verificação | equipamento | objeto | o que houve | quando):"))
    for i, e in enumerate(rows):
        n = f" ×{e['count']}" if int(e.get("count", 1) or 1) > 1 else ""
        when = ""
        if e.get("at"):
            when = "~" + str(e["at"])[:16].replace("T", " ")
        elif e.get("window_from"):
            when = _("entre {a} e {b}", a=str(e["window_from"])[:16].replace("T", " "), b=e["ts"][:16].replace("T", " "))
        line = " | ".join(x for x in (f"- {e['ts'][:16].replace('T', ' ')}", e["device"], str(e.get("subject", "")),
                                      _(executive.TYPE_LABEL[e["type"]]) + n, when, retr(str(e.get("detail", "")), "")[:120]) if x)
        room -= len(line) + 1
        if room < 100:
            out.append(_("(mais {n} ocorrência(s) omitida(s) por tamanho)", n=len(rows) - i))
            break
        out.append(line)
    return "\n".join(out)
