"""Relatório executivo de quedas a partir de <state_dir>/events.jsonl.

Quedas contadas: caiu · caiu_e_voltou · novas_quedas (soma de count) · desapareceu · inacessivel.
"""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import i18n
from .history import QUEDA_TYPES
from .i18n import N_, gettext as _

TYPE_LABEL = {
    "caiu": N_("Caiu (encontrado fora do ar)"),
    "caiu_e_voltou": N_("Caiu e voltou entre verificações"),
    "novas_quedas": N_("Novas quedas (contador do equipamento)"),
    "desapareceu": N_("Desapareceu"),
    "inacessivel": N_("Equipamento inacessível"),
    "recuperado": N_("Recuperado"),
    "acessivel": N_("Equipamento voltou a responder"),
}
WEEKDAY = [N_("seg"), N_("ter"), N_("qua"), N_("qui"), N_("sex"), N_("sáb"), N_("dom")]


def load_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


@dataclass
class Executive:
    since: date
    until: date
    modules: list[str]
    total_quedas: int = 0
    objetos_afetados: int = 0
    equipamentos_afetados: int = 0
    recuperacoes: int = 0
    inacessivel: int = 0
    execucoes: int = 0
    by_day: list[tuple[str, str, int]] = field(default_factory=list)        # (iso, rótulo, quedas)
    by_category: list[tuple[str, int]] = field(default_factory=list)
    by_type: list[tuple[str, int]] = field(default_factory=list)
    by_device: list[tuple[str, int]] = field(default_factory=list)
    recurrent: list[dict[str, Any]] = field(default_factory=list)
    last_runs: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    previous_total: int | None = None
    trends: list[dict[str, Any]] = field(default_factory=list)   # CPU/memória/disco (módulo system)
    rx_links: list[dict[str, Any]] = field(default_factory=list)  # evolução do Rx por enlace (environment/gpon)
    rx_chart: list[dict[str, Any]] = field(default_factory=list)  # até 5 enlaces que mais degradaram
    sub_trends: list[dict[str, Any]] = field(default_factory=list)   # assinantes online por BNG (bng)
    pool_trends: list[dict[str, Any]] = field(default_factory=list)  # uso de grupos/pools de IP (bng)
    pool_chart: list[dict[str, Any]] = field(default_factory=list)   # até 5 que mais preocupam
    port_fail: list[dict[str, Any]] = field(default_factory=list)    # % de pedidos de porta que falharam (cgnat)
    cgnat: list[dict[str, Any]] = field(default_factory=list)        # resumo por CGNAT: capacidade + falhas
    cpu_peaks: list[dict[str, Any]] = field(default_factory=list)    # picos de CPU por equipamento (system)
    cpu_peak_hours: list[int] = field(default_factory=lambda: [0] * 24)   # picos por hora do dia
    cpu_peak_weekdays: list[int] = field(default_factory=lambda: [0] * 7)
    cpu_peak_limit: float = 90
    cpu_tops: list[dict[str, Any]] = field(default_factory=list)     # consumidores de CPU com uso alto, por equip.
    recurring_bgp: list[dict[str, Any]] = field(default_factory=list)  # peers BGP que caem sempre no mesmo horário
    nodesc: dict[str, Any] = field(default_factory=dict)  # padronização: peers BGP / interfaces sem descrição


TREND_METRICS = (("cpu", "CPU"), ("disk", N_("Disco")))


def _d(ts: str) -> date:
    return datetime.fromisoformat(ts).date()


def build(events: list[dict[str, Any]], since: date, until: date, modules: list[str] | None = None,
          cpu_peak_limit: float = 90) -> Executive:
    mods = set(modules or [])
    in_mod = [e for e in events if not mods or e.get("module") in mods]
    period = [e for e in in_mod if since <= _d(e["ts"]) <= until]
    quedas = [e for e in period if e.get("type") in QUEDA_TYPES]
    ex = Executive(since=since, until=until, modules=sorted(mods) if mods else sorted({e.get("module", "")
                                                                                       for e in period}))
    n = lambda e: int(e.get("count", 1) or 1)  # noqa: E731
    ex.total_quedas = sum(n(e) for e in quedas)
    ex.objetos_afetados = len({(e["device"], e.get("subject", "")) for e in quedas})
    ex.equipamentos_afetados = len({e["device"] for e in quedas})
    ex.recuperacoes = sum(1 for e in period if e.get("type") == "recuperado")
    ex.inacessivel = sum(1 for e in period if e.get("type") == "inacessivel")
    ex.execucoes = sum(1 for e in period if e.get("type") == "execucao")

    per_day: Counter = Counter()
    for e in quedas:
        per_day[_d(e["ts"])] += n(e)
    day = since
    while day <= until:
        ex.by_day.append((day.isoformat(), _day(day), per_day.get(day, 0)))
        day += timedelta(days=1)

    cat, typ, dev = Counter(), Counter(), Counter()
    rec: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {"count": 0, "types": Counter(), "last": ""})
    for e in quedas:
        cat[e.get("category") or "Outros"] += n(e)
        typ[e["type"]] += n(e)
        dev[e["device"]] += n(e)
        r = rec[(e["device"], e.get("subject", ""))]
        r["count"] += n(e)
        r["types"][e["type"]] += n(e)
        r["last"] = max(r["last"], e["ts"])
        r["category"] = e.get("category", "")
    ex.by_category = [(_(k), v) for k, v in cat.most_common()]
    ex.by_type = [(_(TYPE_LABEL.get(t, t)), c) for t, c in typ.most_common()]
    ex.by_device = dev.most_common(10)
    ex.recurrent = sorted(
        ({"device": d, "subject": s, "count": v["count"], "category": v.get("category", ""), "last": v["last"],
          "types": ", ".join(f"{_(TYPE_LABEL.get(t, t)).split(' (')[0]} ×{c}" for t, c in v["types"].most_common())}
         for (d, s), v in rec.items() if v["count"] >= 2),
        key=lambda x: (-x["count"], x["device"]))[:15]

    last: dict[str, dict[str, Any]] = {}
    for e in in_mod:
        if e.get("type") == "execucao" and _d(e["ts"]) <= until:
            if e["module"] not in last or e["ts"] > last[e["module"]]["ts"]:
                last[e["module"]] = e
    ex.last_runs = [last[k] for k in sorted(last)]
    ex.events = sorted((e for e in period if e.get("type") not in ("execucao", "metrica")),
                       key=lambda e: e["ts"], reverse=True)[:300]
    ex.trends = build_trends([e for e in period if e.get("type") == "metrica"], since, until)
    ex.rx_links = build_rx_trends([e for e in period if e.get("type") == "metrica" and e.get("optics")],
                                  since, until)
    ex.rx_chart = [x for x in ex.rx_links if x["status"] != "estável"][:5]
    ex.sub_trends = build_sub_trends([e for e in period if e.get("type") == "metrica"
                                      and (e.get("values") or {}).get("subscribers") is not None], since, until)
    ex.pool_trends = build_pool_trends([e for e in period if e.get("type") == "metrica" and e.get("pools")],
                                       since, until)
    ex.pool_chart = [x for x in ex.pool_trends if x["status"] != "estável"][:5]
    ex.port_fail = build_port_fail([e for e in period if e.get("type") == "metrica" and e.get("port_fail")],
                                   since, until)
    ex.cgnat = build_cgnat_overview(ex.pool_trends, ex.port_fail,
                                    [e for e in period if e.get("type") == "metrica" and e.get("module") == "cgnat"])
    ex.cpu_peak_limit = cpu_peak_limit
    ex.cpu_peaks, ex.cpu_peak_hours, ex.cpu_peak_weekdays = build_cpu_peaks(
        [e for e in events if e.get("type") == "metrica" and e.get("module") == "system"
         and (e.get("cpu_peak") or (e.get("values") or {}).get("cpu") is not None)], since, until, cpu_peak_limit,
        drops=[e for e in events if e.get("type") in QUEDA_TYPES and e.get("device") not in ("*", "")])
    ex.cpu_tops = build_cpu_tops([e for e in period if e.get("type") == "metrica" and e.get("cpu_top")])
    peak_times: dict[str, list[datetime]] = defaultdict(list)
    for r in ex.cpu_peaks:
        peak_times[r["device"]] += [t["at"] for t in r["times"]]
    ex.recurring_bgp = build_recurring_drops(
        [e for e in period if e.get("type") in QUEDA_TYPES and e.get("module") == "bgp"], peak_times)

    ex.nodesc = build_nodesc([e for e in events if e.get("type") == "metrica"
                              and (e.get("values") or {}).get("nodesc") is not None], since, until)

    span = (until - since).days + 1
    prev_since, prev_until = since - timedelta(days=span), since - timedelta(days=1)
    prev = [e for e in in_mod if prev_since <= _d(e["ts"]) <= prev_until and e.get("type") in QUEDA_TYPES]
    has_prev_runs = any(e.get("type") == "execucao" and prev_since <= _d(e["ts"]) <= prev_until for e in in_mod)
    ex.previous_total = sum(n(e) for e in prev) if (prev or has_prev_runs) else None
    return ex


WEEKDAYS = WEEKDAY


def _day(d: Any, with_time: bool = False) -> str:
    """Rótulo curto de dia: "seg 21/12" (pt_BR) / "Mon 12-21" (en), com hora se pedido."""
    return f"{_(WEEKDAY[d.weekday()])} {i18n.fmt_dt(d, 'datetime_short' if with_time else 'date_short')}"


PEAK_MATCH_MIN = 15          # tolerância (min) entre a hora do pico e a hora estimada da queda (relógios diferentes)
PEAK_MAX_WINDOW_H = 2        # queda sem hora estimada: só cruza se a janela entre verificações for até 2h


def _drop_span(e: dict[str, Any]) -> tuple[datetime, datetime, bool] | None:
    """(início, fim, exato) da janela em que a queda ocorreu, ou None se for larga demais para cruzar."""
    try:
        ts = datetime.fromisoformat(e["ts"])
        if e.get("at"):
            at = datetime.fromisoformat(e["at"])
            tol = timedelta(minutes=PEAK_MATCH_MIN)
            return at - tol, at + tol, True
        if e.get("window_from"):
            frm = datetime.fromisoformat(e["window_from"])
            if (ts - frm) <= timedelta(hours=PEAK_MAX_WINDOW_H):
                return frm, ts, False
    except (KeyError, ValueError):
        return None
    return None


def _drop_label(e: dict[str, Any]) -> str:
    kind = {"caiu": N_("caiu"), "caiu_e_voltou": N_("caiu e voltou"), "novas_quedas": N_("nova queda"),
            "desapareceu": N_("desapareceu"), "inacessivel": N_("inacessível")}.get(e.get("type", ""), e.get("type", ""))
    when = ""
    if e.get("at"):
        when = f" ~{datetime.fromisoformat(e['at']):%H:%M}"
    elif e.get("window_from"):
        when = _(" entre {a} e {b}", a=f"{datetime.fromisoformat(e['window_from']):%H:%M}",
                 b=f"{datetime.fromisoformat(e['ts']):%H:%M}")
    subj = f" {e['subject']}" if e.get("subject") else ""
    return f"{_(e.get('category') or e.get('module', ''))}{subj} {_(kind)}{when}".strip()


def build_cpu_peaks(metrics: list[dict[str, Any]], since: date, until: date, limit: float = 90,
                    drops: list[dict[str, Any]] | None = None
                    ) -> tuple[list[dict[str, Any]], list[int], list[int]]:
    """Picos de CPU ≥ limite no período, por equipamento, com os horários — para achar padrões (backup, flap).

    Duas fontes: o pico registrado pelo equipamento (Huawei "Max", com a hora do relógio dele; repetido a cada
    execução até ser superado, por isso contado uma vez) e as medições do próprio toolkit com uso ≥ limite (hora da
    execução). Medição a menos de 15 min de um pico do mesmo equipamento conta como o mesmo evento."""
    per: dict[str, dict[str, Any]] = {}
    for e in metrics:
        dev = e.get("device", "")
        slot = per.setdefault(dev, {"peaks": {}, "samples": []})
        pk = e.get("cpu_peak")
        if pk and pk[0] is not None and float(pk[0]) >= limit:
            try:
                at = datetime.fromisoformat(str(pk[1]))
            except ValueError:
                at = None
            if at and since <= at.date() <= until:
                slot["peaks"][at] = max(float(pk[0]), slot["peaks"].get(at, 0.0))
        v = (e.get("values") or {}).get("cpu")
        if v is not None and float(v) >= limit and since <= _d(e["ts"]) <= until:
            slot["samples"].append((datetime.fromisoformat(e["ts"]), float(v)))
    spans: dict[str, list[tuple[datetime, datetime, bool, dict[str, Any]]]] = defaultdict(list)
    for e in drops or []:
        sp = _drop_span(e)
        if sp:
            spans[e["device"]].append((*sp, e))
    hours, weekdays = [0] * 24, [0] * 7
    rows = []
    for dev, slot in per.items():
        occ = [(at, pct, "pico") for at, pct in slot["peaks"].items()]
        for at, pct in slot["samples"]:
            if not any(abs((at - p).total_seconds()) <= 900 for p in slot["peaks"]):
                occ.append((at, pct, "medição"))
        if not occ:
            continue
        occ.sort(key=lambda x: x[0], reverse=True)
        by_hour = Counter(at.hour for at, _unused, _unused in occ)
        for at, _unused, _unused in occ:
            hours[at.hour] += 1
            weekdays[at.weekday()] += 1
        top_hour, top_n = by_hour.most_common(1)[0]
        rows.append({"device": dev, "count": len(occ), "max": max(p for _unused, p, _unused in occ),
                     "peaks": sum(1 for x in occ if x[2] == "pico"), "samples": sum(1 for x in occ if x[2] == "medição"),
                     "top_hour": f"{top_hour:02d}h", "top_hour_n": top_n,
                     "pattern": top_n >= 3 and top_n / len(occ) >= 0.5,
                     "times": [{"at": at, "label": _day(at, True), "pct": p, "src": s,
                                "related": [(_drop_label(e), exact) for a, b, exact, e in spans.get(dev, [])
                                            if a <= at <= b][:4]}
                               for at, p, s in occ[:12]]})
        rows[-1]["with_drops"] = sum(1 for t in rows[-1]["times"] if t["related"])
    rows.sort(key=lambda r: (-r["count"], -r["max"], r["device"]))
    return rows, hours, weekdays


RECUR_TOL_MIN = 45           # mesma "hora": ocorrências a até ±45 min de um horário central
RECUR_MIN_COUNT = 3


def _drop_time(e: dict[str, Any]) -> tuple[datetime, bool] | None:
    """Hora da queda: a registrada (``at``) ou o meio da janela entre verificações, se ela tiver até 2h."""
    sp = _drop_span(e)
    if not sp:
        return None
    a, b, exact = sp
    return a + (b - a) / 2, exact


def build_recurring_drops(drops: list[dict[str, Any]], peak_times: dict[str, list[datetime]] | None = None
                          ) -> list[dict[str, Any]]:
    """Peers que caem várias vezes sempre no mesmo horário (janela de manutenção do outro lado, rotina...).

    Por peer (equipamento + objeto): o horário do dia com mais quedas a até ±45 min; recorrente com 3+ quedas
    nesse horário e pelo menos metade das quedas do peer. Indica se houve pico de CPU junto (±15 min)."""
    peak_times = peak_times or {}
    per: dict[tuple[str, str], list[tuple[datetime, bool, str]]] = defaultdict(list)
    for e in drops:
        t = _drop_time(e)
        if t:
            per[(e["device"], e.get("subject") or e.get("category", ""))].append((t[0], t[1], e.get("type", "")))
    tol = RECUR_TOL_MIN
    rows = []
    for (dev, subj), occ in per.items():
        if len(occ) < RECUR_MIN_COUNT:
            continue
        mins = [t.hour * 60 + t.minute for t, _unused, _unused in occ]

        def near(c: int, m: int) -> bool:
            d = abs(c - m)
            return min(d, 1440 - d) <= tol
        center = max(mins, key=lambda c: (sum(near(c, m) for m in mins), -c))
        hits = [o for o, m in zip(occ, mins) if near(center, m)]
        if len(hits) < RECUR_MIN_COUNT or len(hits) * 2 < len(occ):
            continue
        # horário típico = mediana das quedas do grupo, medida em torno do centro (atravessa a meia-noite)
        offs = sorted(((m - center + 720) % 1440) - 720 for m in mins if near(center, m))
        center = (center + offs[len(offs) // 2]) % 1440
        hits.sort(key=lambda o: o[0], reverse=True)
        with_cpu = sum(1 for t, _unused, _unused in hits
                       if any(abs((t - p).total_seconds()) <= PEAK_MATCH_MIN * 60 for p in peak_times.get(dev, [])))
        wd = Counter(t.weekday() for t, _unused, _unused in hits)
        rows.append({"device": dev, "subject": subj, "total": len(occ), "count": len(hits),
                     "time": f"~{center // 60:02d}:{center % 60:02d}", "exact": sum(1 for _unused, x, _unused in hits if x),
                     "weekdays": ", ".join(f"{_(WEEKDAYS[d])} {n}×" for d, n in sorted(wd.items())),
                     "with_cpu": with_cpu,
                     "times": [_day(t, True) + ("" if x else _(" (aprox.)"))
                               for t, x, _unused in hits[:8]]})
    rows.sort(key=lambda r: (-r["count"], r["device"], r["subject"]))
    return rows


def build_cpu_tops(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Quem consome CPU quando ela está alta: por equipamento, quantas medições com CPU alta trouxeram os
    consumidores, o serviço que mais aparece (e em 1º lugar) e o uso médio de cada um."""
    per: dict[str, dict[str, Any]] = {}
    for e in metrics:
        slot = per.setdefault(e["device"], {"n": 0, "seen": Counter(), "first": Counter(), "sum": defaultdict(float),
                                            "last": ""})
        top = [(str(n), float(p)) for n, p in e["cpu_top"] if n]
        if not top:
            continue
        slot["n"] += 1
        slot["first"][top[0][0]] += 1
        slot["last"] = max(slot["last"], e["ts"])
        for n, p in top:
            slot["seen"][n] += 1
            slot["sum"][n] += p
    rows = []
    for dev, s in per.items():
        if not s["n"]:
            continue
        services = [{"name": n, "count": c, "avg": s["sum"][n] / c, "first": s["first"].get(n, 0)}
                    for n, c in s["seen"].most_common(5)]
        lead, lead_n = s["first"].most_common(1)[0]
        rows.append({"device": dev, "samples": s["n"], "lead": lead, "lead_n": lead_n, "services": services,
                     "last": datetime.fromisoformat(s["last"])})
    rows.sort(key=lambda r: (-r["samples"], r["device"]))
    return rows


def build_trends(metrics: list[dict[str, Any]], since: date, until: date,
                 limits: dict[str, float] | None = None) -> list[dict[str, Any]]:
    """Por métrica: valor diário (maior do dia por equipamento), média e máximo da rede e ranking."""
    limits = limits or {"cpu": 90, "disk": 90, "memory": 90}
    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)
    out = []
    for key, label in TREND_METRICS:
        per_dev: dict[str, dict[date, float]] = defaultdict(dict)
        for e in metrics:
            v = (e.get("values") or {}).get(key)
            if v is None:
                continue
            day = _d(e["ts"])
            per_dev[e["device"]][day] = max(per_dev[e["device"]].get(day, v), v)
        if not per_dev:
            continue
        series = []
        for day in days:
            vals = [(v[day], dev) for dev, v in per_dev.items() if day in v]
            if vals:
                mx = max(vals)
                series.append({"iso": day.isoformat(), "label": _day(day),
                               "avg": round(sum(v for v, _unused in vals) / len(vals), 1), "max": mx[0],
                               "max_dev": mx[1], "n": len(vals)})
            else:
                series.append({"iso": day.isoformat(), "label": _day(day),
                               "avg": None, "max": None, "max_dev": "", "n": 0})
        lim = float(limits.get(key, 90))
        devs = []
        for dev, v in per_dev.items():
            pts = sorted(v.items())
            first, last = pts[0][1], pts[-1][1]
            slope = None
            if len(pts) >= 3:
                xs = [(p[0] - pts[0][0]).days for p in pts]
                ys = [p[1] for p in pts]
                mx_, my_ = sum(xs) / len(xs), sum(ys) / len(ys)
                den = sum((x - mx_) ** 2 for x in xs)
                slope = sum((x - mx_) * (y - my_) for x, y in zip(xs, ys)) / den if den else None
            eta = None
            if slope and slope > 0.05 and last < lim:
                eta = int((lim - last) / slope)
            devs.append({"device": dev, "first": first, "last": last, "max": max(v.values()),
                         "delta": round(last - first, 1), "slope": round(slope, 2) if slope is not None else None,
                         "eta_days": eta, "spark": [v.get(day) for day in days]})
        devs.sort(key=lambda x: (-x["last"], x["device"]))
        out.append({"key": key, "label": label, "limit": lim,
                    "series": series, "devices": devs[:10]})
    return out


RX_DROP_DB = 1.0          # queda no período que já merece atenção
RX_SLOPE_DB_DAY = -0.10   # tendência de piora (dB/dia)
RX_ETA_DAYS = 30          # chega ao alarme em até N dias
RX_MARGIN_DB = 2.0        # margem para o alarme baixo


def build_rx_trends(metrics: list[dict[str, Any]], since: date, until: date) -> list[dict[str, Any]]:
    """Por enlace (equipamento + interface/PON): pior Rx do dia, variação, tendência e previsão de alarme."""
    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)
    per: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
    low: dict[tuple[str, str], float] = {}
    module: dict[tuple[str, str], str] = {}
    for e in metrics:
        day = _d(e["ts"])
        for link, (rx, lo) in (e.get("optics") or {}).items():
            if rx is None:
                continue
            key = (e["device"], link)
            per[key][day] = min(per[key].get(day, rx), rx)
            module[key] = e.get("module", "")
            if lo is not None:
                low[key] = lo
    out = []
    for key, v in per.items():
        pts = sorted(v.items())
        first, last = pts[0][1], pts[-1][1]
        slope = None
        if len(pts) >= 3:
            xs = [(p[0] - pts[0][0]).days for p in pts]
            ys = [p[1] for p in pts]
            mx_, my_ = sum(xs) / len(xs), sum(ys) / len(ys)
            den = sum((x - mx_) ** 2 for x in xs)
            slope = sum((x - mx_) * (y - my_) for x, y in zip(xs, ys)) / den if den else None
        lo = low.get(key)
        margin = round(last - lo, 2) if lo is not None else None
        eta = None
        if lo is not None and slope is not None and slope < -0.02 and last > lo:
            eta = int((last - lo) / -slope)
        delta = round(last - first, 2)
        if margin is not None and margin <= 0:
            status = "no alarme"
        elif (eta is not None and eta <= RX_ETA_DAYS) or (margin is not None and margin < RX_MARGIN_DB):
            status = "atenção"
        elif delta <= -RX_DROP_DB or (slope is not None and slope <= RX_SLOPE_DB_DAY):
            status = "degradando"
        else:
            status = "estável"
        out.append({"device": key[0], "link": key[1], "module": module[key], "first": first, "last": last,
                    "min": min(v.values()), "delta": delta, "slope": round(slope, 3) if slope is not None else None,
                    "low_alarm": lo, "margin": margin, "eta_days": eta, "status": status,
                    "series": [v.get(day) for day in days],
                    "labels": [_day(day) for day in days]})
    order = {"no alarme": 0, "atenção": 1, "degradando": 2, "estável": 3}
    out.sort(key=lambda x: (order[x["status"]], x["delta"], x["device"], x["link"]))
    return out


POOL_WARNING = 80.0        # uso (%) que já merece atenção
POOL_CRITICAL = 90.0
POOL_ETA_DAYS = 30         # esgota em até N dias no ritmo atual
POOL_GROWTH_DAY = 0.5      # crescimento (pontos percentuais/dia) considerado relevante
POOL_GROWTH_PERIOD = 5.0   # ou crescimento no período (pontos percentuais)


def _slope(pts: list[tuple[date, float]]) -> float | None:
    if len(pts) < 3:
        return None
    xs = [(p[0] - pts[0][0]).days for p in pts]
    ys = [p[1] for p in pts]
    mx_, my_ = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx_) ** 2 for x in xs)
    return sum((x - mx_) * (y - my_) for x, y in zip(xs, ys)) / den if den else None


SUB_DROP_PCT = 10.0        # queda do pico diário no período (%)
SUB_GROWTH_PCT = 5.0       # crescimento do pico diário no período (%)
SUB_STEP_DROP_PCT = 30.0   # queda entre duas leituras seguidas (%) — indica instabilidade (RADIUS, uplink, reboot)
SUB_STEP_MIN = 200         # abaixo disso a queda entre leituras não conta
LIC_WARNING = 80.0         # uso da licença de assinantes (%) que já merece atenção
LIC_ETA_DAYS = 60          # chega ao limite em até N dias (compra de licença costuma levar semanas)


def build_sub_trends(metrics: list[dict[str, Any]], since: date, until: date) -> list[dict[str, Any]]:
    """Por BNG: pico diário de assinantes online, variação no período e maior queda entre leituras seguidas."""
    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)
    reads: dict[str, list[tuple[str, int]]] = defaultdict(list)
    lic: dict[str, tuple[str, int]] = {}
    v6: dict[str, list[tuple[str, float]]] = defaultdict(list)       # % de assinantes com IPv6 por leitura
    for e in metrics:
        reads[e["device"]].append((e["ts"], int(e["values"]["subscribers"])))
        sv6, tot = e["values"].get("subscribers_v6"), e["values"].get("subscribers")
        if sv6 is not None and tot:
            v6[e["device"]].append((e["ts"], 100.0 * float(sv6) / float(tot)))
        li = e["values"].get("sub_license")
        if li and (e["device"] not in lic or e["ts"] >= lic[e["device"]][0]):
            lic[e["device"]] = (e["ts"], int(li))
    out = []
    for dev, rs in reads.items():
        rs.sort()
        peak: dict[date, int] = {}
        for ts, n in rs:
            day = _d(ts)
            peak[day] = max(peak.get(day, n), n)
        pts = sorted(peak.items())
        first, last = pts[0][1], pts[-1][1]
        delta_pct = round(100.0 * (last - first) / first, 1) if first else None
        drop_pct, drop_ts, drop_from, drop_to = 0.0, None, None, None
        for (_unused, a), (ts, b) in zip(rs, rs[1:]):
            if a >= SUB_STEP_MIN and b < a:
                pct = 100.0 * (a - b) / a
                if pct > drop_pct:
                    drop_pct, drop_ts, drop_from, drop_to = pct, ts, a, b
        limit = lic.get(dev, (None, None))[1]
        slope = _slope(pts)
        lic_pct = round(100.0 * last / limit, 1) if limit else None
        lic_eta = None
        if limit and slope is not None and slope > 0.5 and last < limit:
            lic_eta = int((limit - last) / slope)
        if lic_pct is not None and lic_pct >= 100:
            status = "no limite"
        elif delta_pct is not None and delta_pct <= -SUB_DROP_PCT:
            status = "queda"
        elif drop_pct >= SUB_STEP_DROP_PCT:
            status = "instável"
        elif (lic_pct is not None and lic_pct >= LIC_WARNING) or (lic_eta is not None and lic_eta <= LIC_ETA_DAYS):
            status = "licença"
        elif delta_pct is not None and delta_pct >= SUB_GROWTH_PCT:
            status = "crescendo"
        else:
            status = "estável"
        shares = sorted(v6.get(dev, []))
        v6_last = round(shares[-1][1], 1) if shares else None
        v6_delta = round(shares[-1][1] - shares[0][1], 1) if len(shares) > 1 else None
        out.append({"device": dev, "link": "", "first": first, "last": last, "now": rs[-1][1],
                    "v6_share": v6_last, "v6_delta": v6_delta,
                    "peak": max(peak.values()), "low": min(n for _unused, n in rs), "delta": last - first,
                    "delta_pct": delta_pct, "drop_pct": round(drop_pct, 1), "drop_ts": drop_ts,
                    "drop_from": drop_from, "drop_to": drop_to, "status": status,
                    "slope": round(slope, 1) if slope is not None else None, "license": limit,
                    "license_pct": lic_pct, "license_eta": lic_eta,
                    "series": [peak.get(day) for day in days],
                    "labels": [_day(day) for day in days]})
    order = {"no limite": 0, "queda": 1, "instável": 2, "licença": 3, "crescendo": 4, "estável": 5}
    out.sort(key=lambda x: (order[x["status"]], -x["last"], x["device"]))
    return out


def build_pool_trends(metrics: list[dict[str, Any]], since: date, until: date) -> list[dict[str, Any]]:
    """Por grupo de pools (domínio) ou pool fora de grupo: maior uso do dia, crescimento e previsão de esgotamento."""
    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)
    per: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
    last_val: dict[tuple[str, str], tuple[str, int, int, str]] = {}
    for e in sorted(metrics, key=lambda e: e["ts"]):
        day = _d(e["ts"])
        for name, v in (e.get("pools") or {}).items():
            used, avail = v[0], v[1]
            if not avail:
                continue
            kind = v[2] if len(v) > 2 else "pool"
            key = (e["device"], name)
            pct = 100.0 * used / avail
            per[key][day] = max(per[key].get(day, pct), pct)
            last_val[key] = (e["ts"], used, avail, kind)
    out = []
    for key, v in per.items():
        pts = sorted(v.items())
        first, last = pts[0][1], pts[-1][1]
        slope = _slope(pts)
        _unused, used, avail, kind = last_val[key]
        free = max(avail - used, 0)
        eta = None
        if slope is not None and slope > 0.05 and last < 100:
            eta = int((100.0 - last) / slope)
        delta = last - first
        if last >= 100 or free == 0:
            status = "esgotado"
        elif last >= POOL_CRITICAL:
            status = "crítico"
        elif last >= POOL_WARNING or (eta is not None and eta <= POOL_ETA_DAYS):
            status = "atenção"
        elif delta >= POOL_GROWTH_PERIOD or (slope is not None and slope >= POOL_GROWTH_DAY):
            status = "crescendo"
        else:
            status = "estável"
        out.append({"device": key[0], "link": key[1], "kind": kind, "first": round(first, 1), "last": round(last, 1),
                    "delta": round(delta, 1), "slope": round(slope, 2) if slope is not None else None,
                    "used": used, "available": avail, "free": free, "eta_days": eta, "status": status,
                    "series": [round(v[day], 1) if day in v else None for day in days],
                    "labels": [_day(day) for day in days]})
    order = {"esgotado": 0, "crítico": 1, "atenção": 2, "crescendo": 3, "estável": 4}
    out.sort(key=lambda x: (order[x["status"]], x["eta_days"] if x["eta_days"] is not None else 10 ** 6,
                            -x["last"], x["device"], x["link"]))
    return out


PORT_FAIL_WARNING, PORT_FAIL_CRITICAL, PORT_FAIL_RISE = 5.0, 15.0, 3.0   # % de pedidos de porta que falharam


def build_port_fail(metrics: list[dict[str, Any]], since: date, until: date) -> list[dict[str, Any]]:
    """CGNAT: % dos pedidos de porta que falharam (bloco do assinante cheio / pool sem porta), por equipamento,
    NAT e protocolo — maior valor do dia, média e tendência no período."""
    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)
    per: dict[tuple[str, str], dict[date, float]] = defaultdict(dict)
    allv: dict[tuple[str, str], list[float]] = defaultdict(list)
    for e in sorted(metrics, key=lambda e: e["ts"]):
        day = _d(e["ts"])
        for name, v in (e.get("port_fail") or {}).items():
            if v is None:
                continue
            key = (e["device"], name)
            per[key][day] = max(per[key].get(day, v), v)
            allv[key].append(float(v))
    out = []
    for key, v in per.items():
        pts = sorted(v.items())
        first, last = pts[0][1], pts[-1][1]
        delta = last - first
        status = ("crítico" if last >= PORT_FAIL_CRITICAL else "atenção" if last >= PORT_FAIL_WARNING else
                  "subindo" if delta >= PORT_FAIL_RISE else "estável")
        out.append({"device": key[0], "link": key[1], "first": round(first, 2), "last": round(last, 2),
                    "delta": round(delta, 2), "avg": round(sum(allv[key]) / len(allv[key]), 2),
                    "max": round(max(allv[key]), 2), "status": status,
                    "series": [round(v[day], 2) if day in v else None for day in days]})
    order = {"crítico": 0, "atenção": 1, "subindo": 2, "estável": 3}
    out.sort(key=lambda x: (order[x["status"]], -x["last"], x["device"], x["link"]))
    return out


# situações das tabelas de tendência (dado interno em português; o template traduz com _s)
STATUS_WORDS = (N_("atenção"), N_("degradando"), N_("estável"), N_("no alarme"), N_("no limite"), N_("queda"),
                N_("instável"), N_("licença"), N_("crescendo"), N_("esgotado"), N_("crítico"), N_("subindo"),
                N_("caindo"),
                # tipos de pool gravados nas métricas (bng/cgnat)
                N_("grupo"), N_("domínio IPv4"), N_("CGNAT portas"),
                # categorias gravadas nos eventos (history.py e módulos)
                N_("Equipamento"), N_("Métrica"), N_("Adjacência"), N_("Sessão"), N_("Interface"))

NODESC_KINDS = (("bgp", N_("Peers BGP sem descrição"), "BGP"),
                ("environment", N_("Interfaces ativas sem descrição"), "Interfaces"))
NODESC_DEVICES_MAX = 15


def build_nodesc(metrics: list[dict[str, Any]], since: date, until: date) -> dict[str, Any]:
    """Padronização: total de peers BGP e de interfaces ativas sem descrição, dia a dia e semana a semana.

    Cada equipamento conta pelo último valor medido até o dia — quem não rodou naquele dia (execução filtrada
    por tag, equipamento inacessível) mantém o anterior, para não parecer uma queda. A medição anterior ao
    período entra como ponto de partida."""
    days = []
    d = since
    while d <= until:
        days.append(d)
        d += timedelta(days=1)
    kinds: list[dict[str, Any]] = []
    devices: list[dict[str, Any]] = []
    daily: dict[str, list[int | None]] = {}
    for mod, label, short in NODESC_KINDS:
        evs = sorted((e for e in metrics if e.get("module") == mod and _d(e["ts"]) <= until),
                     key=lambda e: e["ts"])
        if not any(_d(e["ts"]) >= since for e in evs):
            continue
        state: dict[str, int] = {}
        per_dev: dict[str, list[int | None]] = {}
        totals: list[int | None] = []
        i = 0
        for idx, day in enumerate(days):
            while i < len(evs) and _d(evs[i]["ts"]) <= day:
                state[evs[i]["device"]] = int(evs[i]["values"]["nodesc"])
                i += 1
            totals.append(sum(state.values()) if state else None)
            for dev in state:
                per_dev.setdefault(dev, [None] * idx)   # quem apareceu depois começa com None
            for dev, series in per_dev.items():
                series.append(state.get(dev))
        vals = [v for v in totals if v is not None]
        first, last = vals[0], vals[-1]
        delta = last - first
        kinds.append({"module": mod, "label": label, "short": short, "first": first, "last": last, "delta": delta,
                      "pct": round(100 * delta / first, 1) if first else None, "series": totals,
                      "status": "caindo" if delta < 0 else "subindo" if delta > 0 else "estável",
                      "zeroed": sum(1 for s in per_dev.values()
                                    if (v := [x for x in s if x is not None]) and v[0] > 0 and v[-1] == 0)})
        daily[mod] = totals
        for dev, series in per_dev.items():
            v = [x for x in series if x is not None]
            if not v or (v[-1] == 0 and v[0] == 0):
                continue
            devices.append({"device": dev, "kind": short, "first": v[0], "last": v[-1], "delta": v[-1] - v[0],
                            "series": series})
    weeks: list[dict[str, Any]] = []
    by_week: dict[date, list[int]] = defaultdict(list)
    for idx, day in enumerate(days):
        by_week[day - timedelta(days=day.weekday())].append(idx)
    prev: dict[str, int | None] = {}
    for monday in sorted(by_week):
        idxs = by_week[monday]
        row: dict[str, Any] = {"label": _("{start} a {end}", start=i18n.fmt_dt(days[idxs[0]], "date_short"),
                                                end=i18n.fmt_dt(days[idxs[-1]], "date_short")),
                               "partial": len(idxs) < 7, "values": {}}
        for mod in daily:
            v = next((daily[mod][i] for i in reversed(idxs) if daily[mod][i] is not None), None)
            p = prev.get(mod)
            row["values"][mod] = {"v": v, "delta": None if v is None or p is None else v - p}
            if v is not None:
                prev[mod] = v
        weeks.append(row)
    devices.sort(key=lambda x: (-x["last"], x["delta"], x["kind"], x["device"]))
    return {"kinds": kinds, "weeks": weeks, "devices": devices[:NODESC_DEVICES_MAX],
            "devices_total": len(devices)} if kinds else {}


_RANK = {"esgotado": 0, "crítico": 0, "atenção": 1, "crescendo": 2, "subindo": 2, "estável": 3}


def build_cgnat_overview(pools: list[dict[str, Any]], port_fail: list[dict[str, Any]],
                         metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Uma linha por CGNAT juntando capacidade (pior pool de portas), falhas de porta (pior protocolo), recusas
    pela cota de sessões e sessões ativas — o quadro de cada caixa num lugar só."""
    devs: dict[str, dict[str, Any]] = {}

    def row(dev: str) -> dict[str, Any]:
        return devs.setdefault(dev, {"device": dev, "pool": None, "fail": None, "quota": None, "sessions": None})

    for x in pools:
        if x["kind"] == "CGNAT portas":
            r = row(x["device"])
            if r["pool"] is None or x["last"] > r["pool"]["last"]:
                r["pool"] = x
    for x in port_fail:
        r = row(x["device"])
        key = "quota" if x["link"].endswith("Sessões") else "fail"
        if r[key] is None or x["last"] > r[key]["last"]:
            r[key] = x
    for e in sorted(metrics, key=lambda e: e["ts"]):
        v = (e.get("values") or {}).get("nat_sessions")
        if v is not None:
            row(e["device"])["sessions"] = int(v)
    out = []
    for r in devs.values():
        sts = [x["status"] for x in (r["pool"], r["fail"], r["quota"]) if x]
        r["status"] = min(sts, key=lambda s: _RANK.get(s, 3)) if sts else "estável"
        r["status"] = {"esgotado": "crítico", "crescendo": "subindo"}.get(r["status"], r["status"])
        out.append(r)
    out.sort(key=lambda r: (_RANK.get(r["status"], 3), r["device"]))
    return out


def _num(v: float, decimals: int) -> str:
    """Número no padrão brasileiro: milhar com ponto quando inteiro (5.610), ponto decimal nos demais."""
    return f"{v:,.0f}".replace(",", ".") if decimals == 0 else f"{v:.{decimals}f}"


def rx_chart(links: list[dict[str, Any]], W: int = 1100, H: int = 260, L: int = 52, R: int = 270, T: int = 14,
             B: int = 34, unit: str = "dBm", decimals: int = 2,
             y_range: tuple[int, int, int] | None = None) -> dict[str, Any] | None:
    """Linhas diárias de até 5 séries com escala comum (Rx em dBm ou uso de pools em %).
    y_range=(mín, máx, passo) fixa o eixo; sem ele a escala acompanha os dados."""
    if not links:
        return None
    vals = [v for x in links for v in x["series"] if v is not None]
    if y_range:
        lo_v, hi_v, step = y_range
    elif unit != "dBm":
        lo_d, hi_d = min(vals), max(vals)
        span = max(hi_d - lo_d, 1)
        step = 1
        while step * 5 < span:
            for m in (2, 5, 10):
                if step * m * 5 >= span or m == 10:
                    step = step * m
                    break
        lo_v = max(0, step * math.floor(lo_d / step) - step)
        hi_v = step * math.ceil(hi_d / step) + step
    else:
        lo_v, hi_v = math.floor(min(vals) - 1), math.ceil(max(vals) + 1)
        step = 1 if hi_v - lo_v <= 8 else 2 if hi_v - lo_v <= 16 else 5
        lo_v = step * math.floor(lo_v / step)
        hi_v = step * math.ceil(hi_v / step)
    n = len(links[0]["series"])
    slot = (W - L - R) / max(n - 1, 1)

    def y(v: float) -> float:
        return round(T + (H - B - T) * (hi_v - v) / (hi_v - lo_v), 1)

    series = []
    for i, x in enumerate(links):
        d, pen, pts = [], False, []
        for j, v in enumerate(x["series"]):
            if v is None:
                pen = False
                continue
            px = round(L + slot * j, 1)
            d.append(f"{'L' if pen else 'M'}{px},{y(v)}")
            pts.append({"x": px, "y": y(v), "v": v})
            pen = True
        series.append({"cls": f"s{i + 1}", "path": " ".join(d), "points": pts, "link": x,
                       "label": f"{x['device']} {x['link']}".strip()})
    # rótulos diretos no fim das linhas, afastados para não colidir
    ends = sorted((s for s in series if s["points"]), key=lambda s: s["points"][-1]["y"])
    last_y = -100.0
    for s in ends:
        ly = max(s["points"][-1]["y"], last_y + 15)
        s["label_y"] = ly
        last_y = ly
    ticks = [(v, y(v)) for v in range(int(lo_v), int(hi_v) + 1, step)]
    xlabels = [(round(L + slot * j, 1), lbl) for j, lbl in enumerate(links[0]["labels"])
               if n <= 16 or j % 2 == 0]
    hits = [{"x": round(L + slot * j, 1), "w": slot,
             "tip": links[0]["labels"][j] + " — " + " · ".join(
                 f"{s['label']}: {_num(x['series'][j], decimals)}{'' if unit == '%' else ' '}{unit}" for s, x in zip(series, links)
                 if x["series"][j] is not None)}
            for j in range(n)]
    return {"W": W, "H": H, "L": L, "R": R, "T": T, "B": B, "series": series, "ticks": ticks, "xlabels": xlabels,
            "hits": hits, "unit": unit, "decimals": decimals}


def trend_chart(series: list[dict[str, Any]], W: int = 1100, H: int = 230, L: int = 44, R: int = 80, T: int = 12,
                B: int = 34, top: float = 100.0) -> dict[str, Any]:
    """Geometria SVG das linhas máximo/média (quebra a linha em dias sem dado)."""
    n = len(series)
    slot = (W - L - R) / max(n - 1, 1)

    def xy(i: int, v: float) -> tuple[float, float]:
        return round(L + slot * i, 1), round(H - B - (H - B - T) * v / top, 1)

    def path(key: str) -> str:
        d, pen = [], False
        for i, p in enumerate(series):
            if p[key] is None:
                pen = False
                continue
            x, y = xy(i, p[key])
            d.append(f"{'L' if pen else 'M'}{x},{y}")
            pen = True
        return " ".join(d)

    pts = []
    for i, p in enumerate(series):
        x = xy(i, 0)[0]
        pts.append({"x": x, "label": p["label"], "avg": p["avg"], "max": p["max"], "max_dev": p["max_dev"],
                    "y_avg": xy(i, p["avg"])[1] if p["avg"] is not None else None,
                    "y_max": xy(i, p["max"])[1] if p["max"] is not None else None,
                    "show_label": n <= 16 or i % 2 == 0})
    last = next((pt for pt in reversed(pts) if pt["max"] is not None), None)
    return {"W": W, "H": H, "L": L, "R": R, "T": T, "B": B, "slot": slot, "path_max": path("max"),
            "path_avg": path("avg"), "points": pts, "last": last,
            "grid": [(v, xy(0, v)[1]) for v in (0, 25, 50, 75, 100)], "y": lambda v: xy(0, v)[1]}


def demo_events(today: date | None = None, days: int = 14) -> list[dict[str, Any]]:
    """Eventos fictícios e reproduzíveis (semente fixa) para `executive-report --demo`."""
    today = today or date.today()
    rnd = random.Random(42)
    mrnd = random.Random(7)
    orx = random.Random(13)
    objs = [
        ("bgp", "BORDA-HW-01", "BGP", "203.0.113.9 AS64500 [ipv4]"),
        ("bgp", "BORDA-HW-01", "BGP", "192.0.2.33 AS64510 [ipv4]"),
        ("bgp", "BORDA-JN-01", "BGP", "192.0.2.77 AS64505 [—]"),
        ("bgp", "PE-XR-01", "BGP", "198.51.100.9 AS64498 [ipv4]"),
        ("ospf-mpls", "CORE-HW-01", "OSPF", "OSPF 10.255.0.21 via GigabitEthernet0/3/1"),
        ("ospf-mpls", "CORE-JN-01", "LDP", "LDP 10.255.0.99"),
        ("ospf-mpls", "PE-XR-01", "IS-IS", "IS-IS AGG-EX-01 via Gi0/0/0/5"),
        ("ospf-mpls", "CORE-JN-01", "VPLS", "VPLS VPLS-CLIENTE-A → 10.255.0.1"),
        ("ospf-mpls", "CORE-HW-01", "VPWS", "VPWS GigabitEthernet0/3/2.100 → 10.255.0.31"),
        ("ospf-mpls", "PE-CSC-01", "VPWS", "VPWS Gi0/0/2.300 → 10.255.0.2"),
        ("ospf-mpls", "CORE-JN-01", "TE", "TE LSP-JN-PECSC"),
        ("ospf-mpls", "PE-XR-01", "EVPN", "EVPN 10.255.0.3"),
        ("ospf-mpls", "AGG-DM-01", "OSPF", "OSPF 10.255.0.1 via l3-UPLINK-CORE"),
    ]
    weights = [6, 3, 5, 2, 4, 2, 3, 4, 5, 3, 2, 2, 3]
    events: list[dict[str, Any]] = []
    for d in range(days - 1, -1, -1):
        day = today - timedelta(days=d)
        for hour, mod in ((8, "bgp"), (8, "ospf-mpls"), (17, "bgp"), (17, "ospf-mpls")):
            ts = datetime(day.year, day.month, day.day, hour, 30).isoformat(timespec="seconds")
            events.append({"ts": ts, "module": mod, "device": "*", "type": "execucao", "category": "", "subject": "",
                           "count": 1, "detail": "", "devices": 8, "critical": rnd.randint(4, 14),
                           "warning": rnd.randint(3, 12), "unreachable": rnd.choice([0, 0, 0, 1])})
            k = rnd.choice([0, 1, 1, 2, 3]) + (2 if d < 7 else 0)
            for _unused in range(k):
                m, dev, cat, subj = rnd.choices(objs, weights=weights)[0]
                if m != mod:
                    continue
                t = rnd.choices(["caiu_e_voltou", "caiu", "novas_quedas", "desapareceu"], [6, 3, 2, 1])[0]
                events.append({"ts": ts, "module": m, "device": dev, "type": t, "category": cat, "subject": subj,
                               "count": rnd.randint(1, 3) if t == "novas_quedas" else 1, "detail": ""})
                if t == "caiu" and rnd.random() < 0.7:
                    events.append({"ts": ts, "module": m, "device": dev, "type": "recuperado", "category": cat,
                                   "subject": subj, "count": 1, "detail": ""})
        for hour in (8, 17):
            ts = datetime(day.year, day.month, day.day, hour, 35).isoformat(timespec="seconds")
            events.append({"ts": ts, "module": "system", "device": "*", "type": "execucao", "category": "",
                           "subject": "", "count": 1, "detail": "System Health Check", "devices": 8,
                           "critical": mrnd.randint(2, 6), "warning": mrnd.randint(4, 12), "unreachable": 0})
            t = days - 1 - d                       # 0 .. days-1
            for dev, cpu0, cpu_slope, disk0, disk_slope in DEMO_METRICS:
                cpu = cpu0 + cpu_slope * t + mrnd.uniform(-4, 4) + (8 if hour == 17 else 0)
                disk = disk0 + disk_slope * t + mrnd.uniform(-0.3, 0.3)
                mem = 45 + (sum(map(ord, dev)) % 30) + mrnd.uniform(-2, 2)
                ev = {"ts": ts, "module": "system", "device": dev, "type": "metrica", "category": "Métrica",
                      "subject": "", "count": 1, "detail": "",
                      "values": {"cpu": round(max(1, min(99, cpu)), 1), "disk": round(min(99, disk), 1),
                                 "memory": round(mem, 1)}}
                peak = DEMO_CPU_PEAKS.get(dev)
                if peak:      # pico registrado pelo equipamento (Huawei "Max"): backup de madrugada, flap à tarde...
                    hh, mm, every, pct = peak
                    if t % every == 0:
                        at = datetime(day.year, day.month, day.day, hh, (mm + 7 * t) % 60)
                        ev["cpu_peak"] = [round(pct + mrnd.uniform(-3, 2), 1), at.isoformat(timespec="seconds")]
                        if dev == "CORE-HW-01" and hour < 12 and t % 2 == 0:
                            # BGP caiu e voltou 3 min depois do pico do backup: o executivo cruza os dois
                            back = at + timedelta(minutes=3)
                            prev_run = datetime.combine(day - timedelta(days=1), datetime.min.time()) \
                                + timedelta(hours=17, minutes=30)
                            events.append({"ts": ts, "module": "bgp", "device": dev, "type": "caiu_e_voltou",
                                           "category": "BGP", "subject": "peer 192.0.2.10 (AS 65010)", "count": 1,
                                           "detail": _("ativo há {n}h", n=6), "at": back.isoformat(timespec="seconds"),
                                           "window_from": prev_run.isoformat(timespec="seconds")})
                if dev == "CORE-JN-01" and hour < 12 and t % 2 == 1:
                    # trânsito que cai toda madrugada ~00:05, sem pico de CPU: janela de manutenção do outro lado
                    down = datetime.combine(day, datetime.min.time()) + timedelta(minutes=2 + 3 * (t % 3))
                    events.append({"ts": ts, "module": "bgp", "device": dev, "type": "caiu_e_voltou",
                                   "category": "BGP", "subject": "peer 203.0.113.1 (AS 64500)", "count": 1,
                                   "detail": _("ativo há {n}h", n=8), "at": (down + timedelta(minutes=9)).isoformat(timespec="seconds"),
                                   "window_from": (datetime.combine(day - timedelta(days=1), datetime.min.time())
                                                   + timedelta(hours=17, minutes=30)).isoformat(timespec="seconds")})
                if cpu >= 70:     # CPU alta: maiores consumidores do momento
                    lead = "BGP" if dev == "PE-XR-01" else "FEA"
                    ev["cpu_top"] = [[lead, round(cpu * 0.45, 1)], ["ROUTE", round(cpu * 0.2, 1)],
                                     ["SYSTEM", round(8 + mrnd.uniform(0, 4), 1)],
                                     [mrnd.choice(["SNMP", "AAA", "FEA"]), round(4 + mrnd.uniform(0, 3), 1)]]
                events.append(ev)
        ts = datetime(day.year, day.month, day.day, 8, 40).isoformat(timespec="seconds")
        t = days - 1 - d
        env_optics: dict[str, dict[str, list[Any]]] = defaultdict(dict)
        gpon_optics: dict[str, dict[str, list[Any]]] = defaultdict(dict)
        for dev, link, start, slope, step_day, step_db, lo in DEMO_RX:
            rx = start + slope * t + (step_db if step_day is not None and t >= step_day else 0) + orx.uniform(-0.12, 0.12)
            target = gpon_optics if link.startswith("PON") else env_optics
            target[dev][link] = [round(rx, 2), lo]
        for mod, data in (("environment", env_optics), ("gpon", gpon_optics)):
            events.append({"ts": ts, "module": mod, "device": "*", "type": "execucao", "category": "", "subject": "",
                           "count": 1, "detail": "Environment Health Check" if mod == "environment" else
                           "GPON Health Check", "devices": len(data), "critical": orx.randint(1, 4),
                           "warning": orx.randint(2, 8), "unreachable": 0})
            for dev, optics in data.items():
                events.append({"ts": ts, "module": mod, "device": dev, "type": "metrica", "category": "Métrica",
                               "subject": "", "count": 1, "detail": "", "optics": optics})
        ts = datetime(day.year, day.month, day.day, 8, 45).isoformat(timespec="seconds")
        bng: dict[str, dict[str, list[Any]]] = defaultdict(dict)   # bng e cgnat (mesma métrica de pools)
        subs: dict[str, int] = {}
        lic = {x[0]: x[5] for x in DEMO_SUBS}
        for dev, n0, per_day, dip_t, dip_pct, _unused in DEMO_SUBS:
            n = n0 + per_day * t + orx.randint(-25, 25)
            subs[dev] = int(n * (1 - dip_pct / 100) if t == dip_t else n)
        for dev, name, kind, avail, used0, per_day in DEMO_POOLS:
            used = min(avail, int(used0 + per_day * t + orx.uniform(-0.004, 0.004) * avail))
            bng[dev][name] = [used, avail, kind]
        events.append({"ts": ts, "module": "bng", "device": "*", "type": "execucao", "category": "", "subject": "",
                       "count": 1, "detail": "BNG Health Check", "devices": len(subs), "critical": orx.randint(1, 3),
                       "warning": orx.randint(1, 5), "unreachable": 0})
        for dev, pools in bng.items():
            ev: dict[str, Any] = {"ts": ts, "module": "bng" if dev in subs else "cgnat", "device": dev,
                                  "type": "metrica", "category": "Métrica", "subject": "", "count": 1, "detail": "",
                                  "pools": pools}
            if dev in subs:
                share = DEMO_V6.get(dev)
                ev["values"] = {"subscribers": subs[dev], "sub_license": lic[dev]}
                if share is not None:
                    pct = share[0] + share[1] * t
                    ev["values"]["subscribers_v6"] = int(subs[dev] * pct / 100)
            events.append(ev)
        for dev, name, base, slope in DEMO_PORT_FAIL:
            events.append({"ts": ts, "module": "cgnat", "device": dev, "type": "metrica", "category": "Métrica",
                           "subject": "", "count": 1, "detail": "",
                           "port_fail": {name: round(max(0.0, base + slope * t + orx.uniform(-0.4, 0.4)), 2)}})
        for dev, sess in (("CGN-A10-01", 655000), ("CGN-A10-02", 493000)):
            events.append({"ts": ts, "module": "cgnat", "device": dev, "type": "metrica", "category": "Métrica",
                           "subject": "", "count": 1, "detail": "",
                           "values": {"nat_sessions": sess + orx.randint(-20000, 20000)}})
        for mod, dev, n0, n1 in DEMO_NODESC:
            n = round(n0 + (n1 - n0) * t / max(days - 1, 1))
            ts = datetime(day.year, day.month, day.day, 8, 30 if mod == "bgp" else 40).isoformat(timespec="seconds")
            events.append({"ts": ts, "module": mod, "device": dev, "type": "metrica", "category": "Métrica",
                           "subject": "", "count": 1, "detail": "", "values": {"nodesc": n}})
        if d in (3, 9):
            ts = datetime(day.year, day.month, day.day, 17, 30).isoformat(timespec="seconds")
            events.append({"ts": ts, "module": "ospf-mpls", "device": "AGG-DM-01", "type": "inacessivel",
                           "category": "Equipamento", "subject": "AGG-DM-01", "count": 1,
                           "detail": _("Timeout — equipamento inalcançável ou porta SSH bloqueada")})
    return events


DEMO_METRICS = (   # equipamento, CPU inicial, CPU/dia, disco inicial, disco/dia
    ("CORE-HW-01", 30, 0.2, 84, 0.12),
    ("AGG-HW-S-01", 55, 0.3, 40, 0.0),
    ("CORE-JN-01", 9, 0.0, 78, 0.95),
    ("PE-XR-01", 52, 2.6, 55, 0.05),
    ("PE-CSC-01", 12, 0.0, 63, 0.02),
    ("DC-NX-01", 7, 0.0, 80, 0.15),
    ("OLT-DM-01", 22, 0.1, 30, 0.0),
)


DEMO_CPU_PEAKS = {   # equipamento: (hora, minuto, a cada N dias, % do pico)
    "CORE-HW-01": (2, 5, 1, 97),        # backup diário às 02h
    "AGG-HW-S-01": (14, 20, 3, 93),     # a cada 3 dias à tarde
}


DEMO_RX = (   # equipamento, enlace, Rx inicial, dB/dia, dia do degrau, degrau (dB), alarme baixo
    ("CORE-JN-01", "xe-0/1/0", -10.9, -0.13, None, 0.0, -14.4),
    ("CORE-HW-01", "GigabitEthernet0/3/1", -16.1, 0.0, 9, -2.8, -20.0),
    ("AGG-EX-01", "50", -12.6, -0.16, None, 0.0, -13.9),
    ("DC-NX-01", "Ethernet1/2", -9.4, -0.10, None, 0.0, -13.97),
    ("PE-XR-01", "TenGigE0/0/0/7", -4.9, 0.0, None, 0.0, -14.4),
    ("CORE-JN-01", "xe-0/1/2", -4.1, 0.0, None, 0.0, -14.4),
    ("CORE-HW-01", "GigabitEthernet0/3/0", -7.8, 0.0, None, 0.0, -20.0),
    ("OLT-HW-01", "PON 0/1/3", -24.6, -0.17, None, 0.0, -26.0),
    ("OLT-ZTE-01", "PON 1/2/1", -21.5, 0.0, None, 0.0, -26.0),
    ("OLT-NOK-01", "PON 1/1/1/2", -20.6, 0.0, 10, -1.6, -26.0),
)


DEMO_SUBS = (   # equipamento, assinantes no início, variação/dia, dia da queda (None = sem), queda (%), licença
    ("BNG-HW-01", 11500, 25, None, 0, 12800),
    ("BNG-HW-02", 6300, 8, None, 0, 16000),
    ("BNG-JN-01", 5600, 2, 10, 42, 16000),
    ("BNG-JN-02", 3600, -60, None, 0, 8000),
)


DEMO_V6 = {"BNG-HW-01": (72.0, 0.2), "BNG-HW-02": (70.0, 0.1), "BNG-JN-01": (61.0, 0.1),   # % IPv6, pontos/dia
           "BNG-JN-02": (88.0, -2.2)}     # JN-02: IPv6 caindo (DHCPv6/PD) com o total estável

DEMO_NODESC = (   # módulo, equipamento, sem descrição no início e no fim do período (padronização em andamento)
    ("bgp", "BORDA-HW-01", 9, 3), ("bgp", "BORDA-JN-01", 4, 4), ("bgp", "PE-CSC-01", 2, 0),
    ("environment", "CORE-HW-01", 38, 14), ("environment", "AGG-DM-01", 12, 12),
    ("environment", "CORE-JN-01", 6, 0), ("environment", "BORDA-HW-01", 5, 7),
)

DEMO_PORT_FAIL = (   # equipamento, NAT e protocolo, % de falhas, pontos por dia
    ("CGN-A10-01", "fixo TCP", 18.0, -0.05), ("CGN-A10-01", "fixo UDP", 2.4, 0.0),
    ("CGN-A10-01", "fixo Sessões", 14.2, 0.0), ("CGN-A10-02", "fixo Sessões", 3.0, -0.1),
    ("CGN-A10-02", "fixo TCP", 4.0, -0.35), ("CGN-A10-02", "fixo UDP", 1.2, 0.0),
)

DEMO_POOLS = (   # equipamento, grupo/pool, tipo, capacidade, em uso no início, crescimento por dia
    ("BNG-HW-01", "pppoe-cgn", "grupo", 32256, 21300, 190),
    ("BNG-HW-01", "ipoe-pub-1", "pool", 1016, 905, 9),
    ("BNG-HW-01", "prefix_ipv6_pd", "IPv6 PD", 65536, 52400, 420),
    ("BNG-HW-02", "pppoe-rede, pppoe-empresas", "grupo", 16761, 7600, 75),
    ("BNG-JN-01", "pool-dhcp", "grupo", 8190, 6150, 45),
    ("BNG-JN-02", "pool-pppoe", "grupo", 8190, 3010, 0),
    ("CGN-A10-01", "pool-cgn-01", "CGNAT portas", 258048, 186000, 1450),
    ("CGN-SRX-01", "cgnat-pba-01", "CGNAT portas", 1032192, 860000, 5200),
)


def y_axis(max_value: int, ticks: int = 4) -> tuple[int, int]:
    """Passo 'redondo' (1-2-5) e topo do eixo Y."""
    raw = max(1, -(-max_value // ticks))
    mag = 1
    while True:
        for m in (1, 2, 5):
            if m * mag >= raw:
                step = m * mag
                return step, max(step, -(-max_value // step) * step)
        mag *= 10


def render(ex: Executive, settings: dict[str, Any], events_path: Path, has_events: bool, demo: bool) -> str:
    import getpass

    from .. import __version__
    from .models import RunResult
    from .report import _env, report_theme
    from .settings import identity

    env = _env()
    now = datetime.now()
    run = RunResult(module="executivo", title=_("Relatório Executivo de Quedas"), started_at=now, finished_at=now,
                    operator=getpass.getuser(),
                    filters={_("período"): [_("{start} a {end}", start=i18n.fmt_dt(ex.since, "date"),
                                               end=i18n.fmt_dt(ex.until, "date"))]})
    step, top = y_axis(max((v for _unused, _unused, v in ex.by_day), default=0))
    return env.get_template("executive.html").render(
        run=run, ex=ex, header=identity(settings)["header"], org=identity(settings, with_logo=True), version=__version__,
        theme_default=report_theme(settings),
        type_label=i18n.lazy_dict(TYPE_LABEL), events_path=str(events_path), has_events=has_events, demo=demo,
        y_step=step, y_top=top, rx=rx_chart(ex.rx_chart),
        poolc=rx_chart(ex.pool_chart, unit="%", decimals=1, y_range=(0, 100, 25)),
        subc=rx_chart(ex.sub_trends[:5], unit=_("assinantes"), decimals=0, R=200), trend_charts=[(t, trend_chart(t["series"], W=560, H=250, R=86)) for t in ex.trends])
