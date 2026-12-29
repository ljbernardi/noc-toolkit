"""O que o chat com IA recebe dos relatórios, quando o cadastro da IA permite (``AIStore.reports``).

Parte da matriz da tela Rede já montada para quem pergunta, então só entra módulo que essa pessoa pode ver. O texto tem
tamanho limitado e segue a pergunta: primeiro os equipamentos, sites, #tags e assuntos citados, depois os críticos do
resto da rede. Saídas brutas de comando (``<pre>``) ficam de fora.
"""
from __future__ import annotations

import html as _html
import re
from pathlib import Path
from typing import Any, Callable

from ..core.i18n import gettext as _
from .matrix import COLUMNS

MAX_CHARS = 26000                      # uns 9 mil tokens por pergunta
MAX_SECTION = 6000                     # tabelas de um equipamento em um relatório
MAX_SECTIONS = 4
MAX_OVERVIEW = 8000

TOPICS = {"bgp": r"bgp|peers?|tr[âa]nsito|transit", "igp": r"igp|ospf|is-?is|adjac[êe]ncias?|adjacenc(?:y|ies)", "ldp": r"ldp|mpls",   # i18n: ok
          "te": r"te|sr|rsvp|t[úu]ne(?:l|is)|tunnels?", "l2vpn": r"l2vpn|evpn|vpls|vpws|pseudowires?|pw", "gpon": r"gpon|olts?|onus?|onts?|pon",   # i18n: ok
          "bng": r"bng|pppoe|assinantes?|subscribers?|radius", "cgnat": r"cgnat|nat",   # i18n: ok
          "system": r"cpu|mem[óo]ria|memory|discos?|disk|logs?", "environment": r"fontes?|power|ventilador(?:es)?|fans?|temperaturas?|temperature|"   # i18n: ok
          r"[óo]pticos?|optics?|sensor(?:es)?|sensors?"}   # i18n: ok


def _has(word: str, text: str) -> bool:
    return bool(word) and re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text, re.I) is not None


def _plain(s: str) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def section(doc: str, device: str) -> str:
    """Tabelas do equipamento no relatório, uma linha de texto por linha da tabela."""
    start = doc.find(f'<details class="device" id="device-{_html.escape(device)}"')
    if start < 0:
        return ""
    end = doc.find('<details class="device"', start + 10)
    body = doc[start:end if end > 0 else len(doc)]
    if end < 0:                                        # último equipamento: para no fim do bloco dele
        depth = 0
        for m in re.finditer(r"<(/?)details\b", body):
            depth += -1 if m.group(1) else 1
            if not depth:
                body = body[:m.start()]
                break
    body = re.sub(r"<(pre|script|style)\b.*?</\1>", " ", body, flags=re.S)

    def lines(src: str) -> str:
        src = re.sub(r"</t[dh]>\s*<t[dh][^>]*>", " | ", " ".join(src.split()))
        src = re.sub(r"</?(?:tr|table|div|details|summary|p|li)\b[^>]*>", "\n", src)
        return "\n".join(x for x in (_plain(ln) for ln in src.split("\n")) if x.strip(" |"))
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
