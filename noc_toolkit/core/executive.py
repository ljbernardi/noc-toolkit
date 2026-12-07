"""Relatório executivo de quedas a partir de <state_dir>/events.jsonl.

Quedas contadas: caiu · caiu_e_voltou · novas_quedas (soma de count) · desapareceu · inacessivel.
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .history import QUEDA_TYPES

TYPE_LABEL = {
    "caiu": "Caiu (encontrado fora do ar)",
    "caiu_e_voltou": "Caiu e voltou entre verificações",
    "novas_quedas": "Novas quedas (contador do equipamento)",
    "desapareceu": "Desapareceu",
    "inacessivel": "Equipamento inacessível",
    "recuperado": "Recuperado",
    "acessivel": "Equipamento voltou a responder",
}
WEEKDAY = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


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


def _d(ts: str) -> date:
    return datetime.fromisoformat(ts).date()


def build(events: list[dict[str, Any]], since: date, until: date, modules: list[str] | None = None) -> Executive:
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
        ex.by_day.append((day.isoformat(), f"{WEEKDAY[day.weekday()]} {day:%d/%m}", per_day.get(day, 0)))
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
    ex.by_category = cat.most_common()
    ex.by_type = [(TYPE_LABEL.get(t, t), c) for t, c in typ.most_common()]
    ex.by_device = dev.most_common(10)
    ex.recurrent = sorted(
        ({"device": d, "subject": s, "count": v["count"], "category": v.get("category", ""), "last": v["last"],
          "types": ", ".join(f"{TYPE_LABEL.get(t, t).split(' (')[0]} ×{c}" for t, c in v["types"].most_common())}
         for (d, s), v in rec.items() if v["count"] >= 2),
        key=lambda x: (-x["count"], x["device"]))[:15]

    last: dict[str, dict[str, Any]] = {}
    for e in in_mod:
        if e.get("type") == "execucao" and _d(e["ts"]) <= until:
            if e["module"] not in last or e["ts"] > last[e["module"]]["ts"]:
                last[e["module"]] = e
    ex.last_runs = [last[k] for k in sorted(last)]
    ex.events = sorted((e for e in period if e.get("type") != "execucao"), key=lambda e: e["ts"], reverse=True)[:300]

    span = (until - since).days + 1
    prev_since, prev_until = since - timedelta(days=span), since - timedelta(days=1)
    prev = [e for e in in_mod if prev_since <= _d(e["ts"]) <= prev_until and e.get("type") in QUEDA_TYPES]
    has_prev_runs = any(e.get("type") == "execucao" and prev_since <= _d(e["ts"]) <= prev_until for e in in_mod)
    ex.previous_total = sum(n(e) for e in prev) if (prev or has_prev_runs) else None
    return ex


def demo_events(today: date | None = None, days: int = 14) -> list[dict[str, Any]]:
    """Eventos fictícios e reproduzíveis (semente fixa) para `executive-report --demo`."""
    today = today or date.today()
    rnd = random.Random(42)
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
            for _ in range(k):
                m, dev, cat, subj = rnd.choices(objs, weights=weights)[0]
                if m != mod:
                    continue
                t = rnd.choices(["caiu_e_voltou", "caiu", "novas_quedas", "desapareceu"], [6, 3, 2, 1])[0]
                events.append({"ts": ts, "module": m, "device": dev, "type": t, "category": cat, "subject": subj,
                               "count": rnd.randint(1, 3) if t == "novas_quedas" else 1, "detail": ""})
                if t == "caiu" and rnd.random() < 0.7:
                    events.append({"ts": ts, "module": m, "device": dev, "type": "recuperado", "category": cat,
                                   "subject": subj, "count": 1, "detail": ""})
        if d in (3, 9):
            ts = datetime(day.year, day.month, day.day, 17, 30).isoformat(timespec="seconds")
            events.append({"ts": ts, "module": "ospf-mpls", "device": "AGG-DM-01", "type": "inacessivel",
                           "category": "Equipamento", "subject": "AGG-DM-01", "count": 1,
                           "detail": "Timeout — equipamento inalcançável ou porta SSH bloqueada"})
    return events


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
    from .report import _env

    env = _env()
    now = datetime.now()
    run = RunResult(module="executivo", title="Relatório Executivo de Quedas", started_at=now, finished_at=now,
                    operator=getpass.getuser(),
                    filters={"período": [f"{ex.since:%d/%m/%Y} a {ex.until:%d/%m/%Y}"]})
    step, top = y_axis(max((v for _, _, v in ex.by_day), default=0))
    return env.get_template("executive.html").render(
        run=run, ex=ex, header=settings["general"].get("report_header", ""), version=__version__,
        type_label=TYPE_LABEL, events_path=str(events_path), has_events=has_events, demo=demo,
        y_step=step, y_top=top)
