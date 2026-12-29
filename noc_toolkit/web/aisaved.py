"""Relatórios gravados que o chat com IA lê quando a pergunta cita o nome do arquivo, uma data ou o relatório anterior.

O texto da pergunta nunca vira caminho: o nome citado só é procurado na lista de relatórios que a pessoa pode ver
(``rows``, já filtrada pelo painel). Meses arquivados entram pelo resumo de ocorrências, sem abrir o ``.tar.gz``.
"""
from __future__ import annotations

import html as _html
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable

from ..core.i18n import gettext as _
from .aireports import ABOUT_HISTORY, TOPICS, _has, close, lines, period
from .matrix import COLUMNS

MAX_SAVED = {"nvidia": 24000}          # caracteres por pergunta; os modelos da NVIDIA variam no que aceitam
MAX_SAVED_DEFAULT = 45000              # uns 15 mil tokens
MAX_REPORTS = 6
MAX_LIST = 60

NAME = re.compile(r"(?<![\w.-])([A-Za-z][\w-]*_\d{8}_\d{6}(?:_DEMO)?)(?![\w-])")
WORDS = re.compile(r"\b(?:relat[óo]rios?|reports?|leituras?|readings?|coletas?|collections?|arquivos?|files?|como (?:estava|estavam|era|eram)|compar\w*)\b", re.I)   # i18n: ok
PREVIOUS = re.compile(r"\b(?:(?:relat[óo]rio|leitura|coleta)s? (?:(?!semana|m[êe]s|dia|ano|trimestre)\S+ ){0,6}?anterior(?:es)?|pen[úu]ltim[oa]s?|(?:previous|second to last) (?:\S+ )?(?:report|reading|collection)s?)\b", re.I)   # i18n: ok
TIME = re.compile(r"(?<![\d:/-])([01]?\d|2[0-3])(?:h([0-5]\d)?|:([0-5]\d))(?![\d:])", re.I)
MODULES = {"environment": r"environment|ambiente", "system": r"system|sistema", "ospf-mpls": r"ospf-mpls", "executivo": r"executiv[oe]",   # i18n: ok
           "config-nao-salva": r"n[ãa]o salvas?|unsaved"}   # i18n: ok

Row = dict[str, Any]                   # name, module, ts, demo e, se arquivado, archived (mês) e rows (ocorrências)


def _modules(q: str) -> set[str]:
    out = {COLUMNS[c][1] for c, rx in TOPICS.items() if re.search(rf"(?<![\w-])(?:{rx})(?![\w-])", q, re.I)}
    return out | {m for m, rx in MODULES.items() if re.search(rf"(?<![\w-])(?:{rx})(?![\w-])", q, re.I)}


def pick(rows: list[Row], questions: list[str], today: date) -> tuple[list[Row], list[Row], list[str]]:
    """(relatórios a ler, relatórios a listar, nomes citados que não estão na lista). Vale a pergunta mais recente que cita algum."""
    by_name = {r["name"][:-5]: r for r in rows}
    real = [r for r in rows if not r["demo"]] or rows
    for q in reversed(questions[-6:]):
        names = list(dict.fromkeys(NAME.findall(q)))
        if names:
            return [by_name[n] for n in names if n in by_name], [], [n for n in names if n not in by_name]
        mods = _modules(q)
        near = sorted((r for r in real if (r["module"] in mods if mods else r["module"] != "executivo")),
                      key=lambda r: r["ts"], reverse=True)
        if PREVIOUS.search(q):
            seen: dict[str, int] = {}
            read = []
            for r in near:
                seen[r["module"]] = seen.get(r["module"], 0) + 1
                if seen[r["module"]] == 2:
                    read.append(r)
            return read, [], []
        days, dates, asked = period([q], today)
        clock = TIME.search(q)
        if not asked or not (WORDS.search(q) or clock or (mods and dates != {today} and not ABOUT_HISTORY.search(q))):
            continue
        if not dates:                                              # só período: a lista, com o último de cada dia e módulo
            since, last = today - timedelta(days=days - 1), {}
            for r in near:
                if r["ts"].date() >= since:
                    last.setdefault((r["ts"].date(), r["module"]), r)
            return [], list(last.values()), []
        read = []
        for day in sorted(dates, reverse=True):
            by_mod: dict[str, list[Row]] = {}
            for r in near:
                if r["ts"].date() == day:
                    by_mod.setdefault(r["module"], []).append(r)
            for items in by_mod.values():
                if clock:
                    at = datetime(day.year, day.month, day.day, int(clock.group(1)), int(clock.group(2) or clock.group(3) or 0))
                    items.sort(key=lambda r: abs((r["ts"] - at).total_seconds()))
                read.append(items[0])
        return read, [r for r in near if r["ts"].date() in dates], []
    return [], [], []


def text_of(doc: str, room: int, about: Callable[[str], bool] = lambda name: False) -> tuple[str, str]:
    """(texto do relatório, aviso do que ficou de fora). Sem saída bruta de comando; o IP vai ao lado do nome do equipamento."""
    doc = doc[max(doc.find("<main"), 0):]
    doc = re.sub(r"<(pre|script|style|svg|button|label)\b.*?</\1>", " ", doc, flags=re.S)
    doc = re.sub(r'<section class="ssh-algos">.*?</section>', " ", doc, flags=re.S)
    parts = re.split(r'(?=<details class="device")', doc)
    head, devs, tail = parts[0], parts[1:], ""
    if devs:
        end = close(devs[-1])
        devs[-1], tail = devs[-1][:end], devs[-1][end:]
    ips = {}
    for d in devs:
        m = re.match(r'<details class="device" id="device-([^"]*)".*?<span class="muted mono">([^<]*)</span>', d[:d.find("</summary>")], re.S)
        if m:
            ips[m.group(1)] = m.group(2)
    head = re.sub(r'data-jump="([^"]*)">([^<]*)</a>', lambda m: f">{m.group(2)}{' (' + ips[m.group(1)] + ')' if m.group(1) in ips else ''}</a>", head)

    def name(d: str) -> str:
        m = re.match(r'<details class="device" id="device-([^"]*)"', d)
        return _html.unescape(m.group(1)) if m else ""
    devs.sort(key=lambda d: not about(name(d)))
    full = "\n".join(lines(x) for x in (head, tail, *devs))
    if len(full) <= room:
        return full, ""

    def bad(x: str) -> str:
        return lines(re.sub(r'<tr class="sev-ok".*?</tr>', " ", x, flags=re.S))
    first, blocks = bad(head) + "\n" + bad(tail), [bad(d) for d in devs]
    if len(first) + sum(len(b) + 1 for b in blocks) <= room:
        return "\n".join([first, *blocks]), _("As linhas normais foram omitidas por tamanho; os problemas estão todos aqui.")
    if len(first) > room:
        return first[:room].rsplit("\n", 1)[0], _("RELATÓRIO INCOMPLETO: não coube inteiro. O texto para antes do fim, e o que vem depois não está aqui.")
    out, left = [first], room - len(first)
    for b in blocks:
        if len(b) + 1 > left:
            break
        out.append(b)
        left -= len(b) + 1
    return "\n".join(out), _("RELATÓRIO INCOMPLETO: a lista de ocorrências está inteira, mas só coube o detalhe de {n} de {total} equipamentos.",
                             n=len(out) - 1, total=len(blocks))


def _archived(r: Row, room: int, hosts: dict[str, str]) -> tuple[str, str]:
    label = {"critical": _("CRÍTICO"), "warning": _("ALERTA")}
    out = []
    for n, (sev, dev, subject, message) in enumerate(r["rows"]):
        line = f"{label.get(sev, sev)} | {dev}{' (' + hosts[dev] + ')' if dev in hosts else ''} | {subject} | {message}"
        room -= len(line) + 1
        if room < 0:
            return "\n".join(out), _("RELATÓRIO INCOMPLETO: couberam {n} de {total} ocorrências.", n=n, total=len(r["rows"]))
        out.append(line)
    return "\n".join(out) or _("nenhuma ocorrência"), ""


def saved(rows: list[Row], questions: list[str], load: Callable[[str], str], summary: Callable[[Row], str],
          hosts: dict[str, str], today: date | None = None, limit: int = MAX_SAVED_DEFAULT) -> str:
    """Relatórios gravados ligados à pergunta. ``load`` lê um nome de ``rows``; ``hosts``: equipamento -> IP do inventário."""
    title = "## " + _("Relatórios gravados")
    if not rows:
        return title + "\n" + _("nenhum")
    read, listed, missing = pick(rows, questions, today or date.today())
    when = [r["ts"] for r in rows]
    out = [title, _("{n} relatório(s), de {a} a {b}. Só vem para cá o conteúdo dos que a pergunta cita pelo nome do arquivo ou pela data.",
                    n=len(rows), a=min(when).strftime("%Y-%m-%d"), b=max(when).strftime("%Y-%m-%d"))]
    out += [_("Não encontrado entre os relatórios que esta pessoa pode ver: {name}", name=n) for n in missing[:MAX_REPORTS]]
    if listed:
        out.append(_("Relatórios do período (arquivo | módulo | hora | resumo):"))
        out += [f"- {r['name']} | {r['module']} | {r['ts']:%Y-%m-%d %H:%M} | {summary(r)}" for r in listed[:MAX_LIST]]
        if len(listed) > MAX_LIST:
            out.append(_("(mais {n} relatório(s) fora da lista por tamanho)", n=len(listed) - MAX_LIST))
    if len(read) > MAX_REPORTS:
        out.append(_("Não couberam nesta pergunta: {names}", names=", ".join(r["name"] for r in read[MAX_REPORTS:][:20])))
        read = read[:MAX_REPORTS]
    asked = "\n".join(questions[-3:])
    room = limit - sum(len(x) + 1 for x in out)
    for i, r in enumerate(read):
        share = max(1500, room // (len(read) - i) - 400)           # o que um não usa fica para os seguintes
        extra = _("Relatório arquivado: aqui só há as ocorrências. O arquivo completo está no .tar.gz de {month}, na tela Relatórios.",
                  month=r["archived"]) if r.get("archived") else ""
        try:
            text, note = _archived(r, share, hosts) if r.get("archived") else text_of(load(r["name"]), share, lambda d: _has(d, asked))
        except OSError:
            text, note = _("não pôde ser lido agora"), ""
        block = ["", "### " + _("Conteúdo de {name}, leitura de {when}", name=r["name"], when=r["ts"].strftime("%Y-%m-%d %H:%M"))]
        block += [x for x in (_("São dados de demonstração, não da rede real.") if r["demo"] else "", extra, note, text) if x]
        out += block
        room -= sum(len(x) + 1 for x in block)
    return "\n".join(out)
