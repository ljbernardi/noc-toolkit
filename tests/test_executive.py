import json
from datetime import date, datetime, timedelta

from noc_toolkit.core.executive import build, demo_events, load_events, render, y_axis
from noc_toolkit.core.history import HistoryStore
from noc_toolkit.core.models import Device, DeviceResult, RunResult
from noc_toolkit.core.settings import load_settings


class _Obj:
    def __init__(self, up=True, uptime=None, flaps=None):
        self.is_up, self.uptime_seconds, self.flaps, self.issues, self.state = up, uptime, flaps, [], "x"

    def flag(self, sev, msg):
        self.issues.append((sev, msg))


class _Mod:
    name, title = "ospf-mpls", "IGP & MPLS Health Check"

    def __init__(self, objs):
        self.objs = objs

    def history_objects(self, result):
        return {k: (f"VPWS {k}" if k.startswith("pw") else f"LDP {k}", o) for k, o in self.objs.items()}

    def summarize(self, run):
        return {"critical": 2, "warning": 1}


def _run(ts, error=None):
    dr = DeviceResult(Device("R1", "1.1.1.1", "huawei"), reachable=error is None)
    dr.error = error
    return RunResult("ospf-mpls", "x", started_at=ts, results=[dr])


def test_history_writes_events(tmp_path):
    path = tmp_path / "history.json"
    t0 = datetime(2026, 12, 1, 8, 0)
    s = HistoryStore(path)
    s.apply(_Mod({"pw1": _Obj(uptime=86400), "pw2": _Obj(), "ldp1": _Obj(flaps=2), "gone": _Obj()}), _run(t0))
    s.save()
    s = HistoryStore(path)
    r = _run(t0 + timedelta(days=1))
    mod = _Mod({"pw1": _Obj(uptime=60), "pw2": _Obj(up=False), "ldp1": _Obj(flaps=5)})
    s.apply(mod, r)
    s.record_run(mod, r, mod.summarize(r))
    s.save()
    s = HistoryStore(path)
    s.apply(_Mod({}), _run(t0 + timedelta(days=2), error="Timeout"))
    s.save()
    s = HistoryStore(path)
    s.apply(_Mod({"pw1": _Obj(uptime=10)}), _run(t0 + timedelta(days=3)))
    s.save()

    ev = load_events(tmp_path / "events.jsonl")
    types = [(e["type"], e.get("subject"), e.get("count")) for e in ev]
    assert ("caiu_e_voltou", "VPWS pw1", 1) in types
    assert ("caiu", "VPWS pw2", 1) in types
    assert ("novas_quedas", "LDP ldp1", 3) in types
    assert ("desapareceu", "LDP gone", 1) in types
    assert ("inacessivel", "R1", 1) in types and ("acessivel", "R1", 1) in types
    assert any(e["type"] == "execucao" and e["critical"] == 2 for e in ev)
    assert oct((tmp_path / "events.jsonl").stat().st_mode & 0o777) == "0o600"
    assert {e["category"] for e in ev if e["type"] == "caiu"} == {"VPWS"}


def test_build_aggregations():
    today = date(2026, 12, 6)
    ev = demo_events(today)
    ex = build(ev, today - timedelta(days=6), today)
    assert len(ex.by_day) == 7 and sum(v for _, _, v in ex.by_day) == ex.total_quedas
    assert sum(c for _, c in ex.by_category) == ex.total_quedas
    assert ex.previous_total is not None and ex.execucoes == 63      # bgp + ospf-mpls + system + environment + gpon + bng
    assert ex.recurrent and all(r["count"] >= 2 for r in ex.recurrent)
    assert ex.by_device[0][1] >= ex.by_device[-1][1]
    only_bgp = build(ev, today - timedelta(days=6), today, ["bgp"])
    assert {c for c, _ in only_bgp.by_category} == {"BGP"}
    empty = build([], today, today)
    assert empty.total_quedas == 0 and empty.previous_total is None


def test_render_and_axis(tmp_path):
    today = date(2026, 12, 6)
    ex = build(demo_events(today), today - timedelta(days=6), today)
    html = render(ex, load_settings(None), tmp_path / "events.jsonl", True, True)
    assert "Relatório Executivo de Quedas" in html and "Quedas por dia" in html and "<script>alert" not in html
    assert y_axis(0) == (1, 1) and y_axis(13) == (5, 15) and y_axis(410)[1] >= 410


def test_executive_cli(tmp_path, monkeypatch):
    from noc_toolkit.cli import main
    monkeypatch.chdir(tmp_path)
    assert main(["executive-report", "--demo", "--json", "-o", str(tmp_path / "out")]) == 0
    files = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert any(f.endswith("_DEMO.html") for f in files) and any(f.endswith("_DEMO.json") for f in files)
    data = json.loads(next((tmp_path / "out").glob("*.json")).read_text())
    assert data["total_quedas"] > 0
    assert main(["executive-report", "--since", "2026-12-10", "--until", "2026-12-01"]) == 3


def test_trends_and_metrics(tmp_path):
    from noc_toolkit.core.executive import build_trends
    today = date(2026, 12, 6)
    ex = build(demo_events(today), today - timedelta(days=6), today)
    keys = [t["key"] for t in ex.trends]
    assert keys == ["cpu", "disk"]
    disk = ex.trends[1]
    assert len(disk["series"]) == 7 and disk["devices"][0]["device"] == "CORE-JN-01"
    assert all(e["type"] != "metrica" for e in ex.events)
    growing = next(d for d in disk["devices"] if d["device"] == "DC-NX-01")
    assert growing["eta_days"] and growing["slope"] > 0
    # dia sem coleta vira lacuna, não zero
    ev = [{"ts": "2026-12-01T08:00:00", "module": "system", "device": "R1", "type": "metrica",
           "values": {"cpu": 50, "disk": 70}},
          {"ts": "2026-12-03T08:00:00", "module": "system", "device": "R1", "type": "metrica",
           "values": {"cpu": 60, "disk": 72}}]
    t = build_trends(ev, date(2026, 12, 1), date(2026, 12, 3))
    assert [p["max"] for p in t[0]["series"]] == [50, None, 60]
    assert build_trends([], date(2026, 12, 1), date(2026, 12, 3)) == []


def test_record_metrics(tmp_path):
    from noc_toolkit.modules.system.module import SystemHealthModule
    from noc_toolkit.modules.system.parsers import Resource
    m = SystemHealthModule()
    dr = DeviceResult(Device("R1", "1.1.1.1", "huawei"), reachable=True)
    dr.data = {"resources": [Resource("cpu", "CPU", 41.0), Resource("disk", "cfcard:", 80.0),
                             Resource("disk", "flash:", 92.5)]}
    run = RunResult("system", "x", started_at=datetime(2026, 12, 7, 8, 0), results=[dr])
    s = HistoryStore(tmp_path / "history.json")
    s.record_metrics(m, run)
    s.save()
    ev = load_events(tmp_path / "events.jsonl")
    assert ev[0]["type"] == "metrica" and ev[0]["values"] == {"cpu": 41.0, "disk": 92.5}


def test_rx_trends():
    from noc_toolkit.core.executive import build_rx_trends, rx_chart
    today = date(2026, 12, 7)
    ex = build(demo_events(today), today - timedelta(days=6), today)
    by = {(x["device"], x["link"]): x for x in ex.rx_links}
    assert by[("OLT-HW-01", "PON 0/1/3")]["status"] == "no alarme"
    assert by[("CORE-JN-01", "xe-0/1/0")]["status"] == "atenção" and by[("CORE-JN-01", "xe-0/1/0")]["eta_days"]
    assert by[("PE-XR-01", "TenGigE0/0/0/7")]["status"] == "estável"
    assert 0 < len(ex.rx_chart) <= 5 and all(x["status"] != "estável" for x in ex.rx_chart)
    g = rx_chart(ex.rx_chart)
    assert len(g["series"]) == len(ex.rx_chart) and g["ticks"]
    ev = [{"ts": f"2026-12-0{d}T08:00:00", "module": "environment", "device": "R1", "type": "metrica",
           "optics": {"xe-0/0/0": [-5.0 - 0.5 * d, -14.0]}} for d in range(1, 6)]
    x = build_rx_trends(ev, date(2026, 12, 1), date(2026, 12, 5))[0]
    assert x["delta"] == -2.0 and x["slope"] == -0.5 and x["status"] == "atenção" and x["eta_days"] == 13
    assert rx_chart([]) is None


def test_record_metrics_optics(tmp_path):
    from noc_toolkit.modules.environment.module import EnvironmentHealthModule
    from noc_toolkit.modules.environment.parsers import Optic
    dr = DeviceResult(Device("R1", "1.1.1.1", "juniper"), reachable=True)
    dr.data = {"optics": [Optic("xe-0/0/0", rx_dbm=-7.123, th={"rx_low_alarm": -14.4}), Optic("xe-0/0/1", rx_dbm=-40.0)]}
    run = RunResult("environment", "x", started_at=datetime(2026, 12, 7, 8, 0), results=[dr])
    s = HistoryStore(tmp_path / "history.json")
    s.record_metrics(EnvironmentHealthModule(), run)
    s.save()
    ev = load_events(tmp_path / "events.jsonl")
    assert ev[0]["optics"] == {"xe-0/0/0": [-7.12, -14.4]} and "values" not in ev[0]   # sem luz fica de fora


def test_sub_trends_status_and_drop():
    from noc_toolkit.core.executive import build_sub_trends, rx_chart
    def ev(dev, day, hh, n):
        return {"ts": f"2026-12-0{day}T{hh}:00:00", "device": dev, "module": "bng", "type": "metrica",
                "values": {"subscribers": n}}
    evs = []
    for d in range(1, 8):
        evs += [ev("A", d, "08", 5000 - 120 * d), ev("A", d, "17", 5050 - 120 * d)]      # cai ~16%
        evs += [ev("B", d, "08", 3000), ev("B", d, "17", 1500 if d == 4 else 3010)]     # derruba 50% uma vez
        evs += [ev("C", d, "08", 1000 + 20 * d)]                                        # cresce ~12%
        evs += [ev("D", d, "08", 800)]
    t = {x["device"]: x for x in build_sub_trends(evs, date(2026, 12, 1), date(2026, 12, 7))}
    assert t["A"]["status"] == "queda" and t["A"]["delta_pct"] <= -10
    assert t["B"]["status"] == "instável" and t["B"]["drop_pct"] == 50.0 and t["B"]["drop_to"] == 1500
    assert t["B"]["series"][3] == 3000                       # pico do dia não esconde a queda: ela vai na coluna
    assert t["C"]["status"] == "crescendo" and t["D"]["status"] == "estável"
    c = rx_chart(list(t.values()), unit="assinantes", decimals=0)
    assert c["ticks"][0][0] == 0 and c["ticks"][-1][0] >= 5000 and "4.930 assinantes" in c["hits"][0]["tip"]


def test_sub_trends_license():
    from noc_toolkit.core.executive import build_sub_trends
    def ev(dev, day, n, lic):
        return {"ts": f"2026-12-0{day}T08:00:00", "device": dev, "module": "bng", "type": "metrica",
                "values": {"subscribers": n, "sub_license": lic}}
    evs = [ev("A", d, 9000 + 100 * d, 12000) for d in range(1, 8)]     # +100/dia, 9.700 de 12.000
    evs += [ev("B", d, 5000, 5000) for d in range(1, 8)]               # já no limite
    evs += [ev("C", d, 1000 + 2 * d, 16000) for d in range(1, 8)]      # longe
    t = {x["device"]: x for x in build_sub_trends(evs, date(2026, 12, 1), date(2026, 12, 7))}
    assert t["A"]["status"] == "licença" and t["A"]["license_pct"] == 80.8 and t["A"]["license_eta"] == 23
    assert t["B"]["status"] == "no limite" and t["B"]["license_pct"] == 100
    assert t["C"]["status"] == "estável" and t["C"]["license_eta"] > 365
