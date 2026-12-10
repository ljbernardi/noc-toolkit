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
    # janela da queda (cruzamento com picos de CPU): verificação anterior → esta; "caiu e voltou" com a hora da volta
    cv = next(e for e in ev if e["type"] == "caiu_e_voltou" and e["subject"] == "VPWS pw1")
    assert cv["window_from"] == "2026-12-01T08:00:00" and cv["at"] == "2026-12-02T07:59:00"
    assert next(e for e in ev if e["type"] == "novas_quedas")["window_from"] == "2026-12-01T08:00:00"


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


# ---- picos de CPU ---------------------------------------------------------------------------------------------

def test_record_metrics_cpu_peak(tmp_path):
    class M:
        name = "system"

        def metrics(self, dr):
            return {"cpu": 30.0, "cpu_peak": (97.4, "2026-12-08T02:05:11")}
    s = HistoryStore(tmp_path / "history.json")
    run = RunResult(module="system", title="t", started_at=datetime(2026, 12, 8, 8, 35))
    run.results.append(DeviceResult(device=Device(name="R1", host="1.1.1.1", platform="huawei")))
    s.record_metrics(M(), run)
    assert s.events[0]["cpu_peak"] == [97.4, "2026-12-08T02:05:11"] and s.events[0]["values"] == {"cpu": 30.0}


def _m(ts, dev, cpu, peak=None):
    e = {"ts": ts, "module": "system", "device": dev, "type": "metrica", "values": {"cpu": cpu}}
    if peak:
        e["cpu_peak"] = list(peak)
    return e


def test_build_cpu_peaks_dedupe_pattern_and_limit():
    ev = []
    for day in range(4, 11):                                  # mesmo pico repetido em 2 execuções/dia
        at = f"2026-12-{day:02d}T02:{day:02d}:00"
        ev += [_m(f"2026-12-{day:02d}T08:35:00", "CORE", 20, (96, at)), _m(f"2026-12-{day:02d}T17:35:00", "CORE", 25, (96, at))]
    ev += [_m("2026-12-09T17:35:00", "PE", 93), _m("2026-12-09T17:35:00", "SW", 85, (88, "2026-12-09T10:00:00")),
           _m("2026-12-10T08:35:00", "AGG", 91, (95, "2026-12-10T08:30:00")),        # medição colada no pico
           _m("2026-12-01T08:35:00", "OLD", 99, (99, "2026-12-01T03:00:00"))]        # fora do período
    ex = build(ev, date(2026, 12, 4), date(2026, 12, 10), cpu_peak_limit=90)
    by = {r["device"]: r for r in ex.cpu_peaks}
    assert set(by) == {"CORE", "PE", "AGG"}                                  # SW < 90%, OLD fora do período
    assert by["CORE"]["count"] == 7 and by["CORE"]["peaks"] == 7 and by["CORE"]["pattern"]
    assert by["CORE"]["top_hour"] == "02h" and by["CORE"]["times"][0]["label"] == "qui 10/12 02:10"
    assert by["PE"]["samples"] == 1 and by["PE"]["times"][0]["src"] == "medição"
    assert by["AGG"]["count"] == 1 and by["AGG"]["peaks"] == 1                # medição a 5 min do pico = 1 evento
    assert ex.cpu_peak_hours[2] == 7 and sum(ex.cpu_peak_weekdays) == 9
    assert [r["device"] for r in ex.cpu_peaks][0] == "CORE"
    assert {r["device"] for r in build(ev, date(2026, 12, 4), date(2026, 12, 10), cpu_peak_limit=80).cpu_peaks} \
        == {"CORE", "PE", "AGG", "SW"}


def test_render_cpu_peaks_section(tmp_path):
    ev = demo_events(date(2026, 12, 10))
    ex = build(ev, date(2026, 12, 4), date(2026, 12, 10))
    html = render(ex, load_settings(None), tmp_path / "events.jsonl", True, True)
    assert "Picos de CPU (≥ 90%)" in html and 'class="pkbars"' in html and "CORE-HW-01" in html
    assert '<span class="pill warning" title="Metade ou mais das ocorrências na mesma hora">padrão</span>' in html


# ---- picos × quedas e consumidores de CPU ----------------------------------------------------------------------

def _drop(dev, ts, etype="caiu_e_voltou", at=None, frm=None, subj="peer 192.0.2.10"):
    e = {"ts": ts, "module": "bgp", "device": dev, "type": etype, "category": "BGP", "subject": subj, "count": 1}
    if at:
        e["at"] = at
    if frm:
        e["window_from"] = frm
    return e


def test_cpu_peaks_cross_drops():
    ev = [_m("2026-12-09T08:35:00", "CORE", 20, (97, "2026-12-09T02:10:00")),
          _m("2026-12-10T08:35:00", "CORE", 20, (98, "2026-12-10T14:00:00")),
          _m("2026-12-10T16:00:00", "PE", 95),
          _drop("CORE", "2026-12-09T08:35:00", at="2026-12-09T02:21:00", frm="2026-12-08T17:35:00"),     # 11 min
          _drop("CORE", "2026-12-09T08:35:00", at="2026-12-09T03:00:00", subj="peer X"),                  # 50 min: não
          _drop("CORE", "2026-12-10T15:00:00", "novas_quedas", frm="2026-12-10T13:30:00", subj="OSPF"),    # janela 1h30
          _drop("PE", "2026-12-10T17:35:00", "caiu", frm="2026-12-10T08:35:00")]                          # janela 9h: não
    ex = build(ev + [{"ts": "2026-12-10T08:35:00", "module": "x", "device": "*", "type": "caiu"}],
               date(2026, 12, 4), date(2026, 12, 10), cpu_peak_limit=90)
    by = {r["device"]: r for r in ex.cpu_peaks}
    t = {x["label"]: x["related"] for x in by["CORE"]["times"]}
    assert t["qua 09/12 02:10"] == [("BGP peer 192.0.2.10 caiu e voltou ~02:21", True)]
    assert t["qui 10/12 14:00"] == [("BGP OSPF nova queda entre 13:30 e 15:00", False)]
    assert by["CORE"]["with_drops"] == 2 and by["PE"]["with_drops"] == 0


def test_history_records_drop_window_and_cpu_top(tmp_path):
    from noc_toolkit.modules.system.module import SystemHealthModule
    from noc_toolkit.modules.system.parsers import Resource
    r = Resource("cpu", "CPU", 93.0)
    r.top, r.high = [("BGP", 41.0), ("ROUTE", 18.0)], True
    dr = DeviceResult(Device("R1", "1.1.1.1", "huawei"), reachable=True)
    dr.data = {"resources": [r]}
    run = RunResult("system", "x", started_at=datetime(2026, 12, 10, 8, 35), results=[dr])
    s = HistoryStore(tmp_path / "history.json")
    s.record_metrics(SystemHealthModule(), run)
    assert s.events[0]["cpu_top"] == [["BGP", 41.0], ["ROUTE", 18.0]]
    r.high = False
    s2 = HistoryStore(tmp_path / "h2.json")
    s2.record_metrics(SystemHealthModule(), run)
    assert "cpu_top" not in s2.events[0]                                     # CPU normal: não grava


def test_build_cpu_tops():
    ev = [{"ts": f"2026-12-0{d}T17:35:00", "module": "system", "device": "PE", "type": "metrica",
           "cpu_top": [["BGP", 40 + d], ["ROUTE", 15]]} for d in range(4, 9)]
    ev.append({"ts": "2026-12-09T17:35:00", "module": "system", "device": "PE", "type": "metrica",
               "cpu_top": [["SNMP", 50], ["BGP", 20]]})
    ex = build(ev, date(2026, 12, 4), date(2026, 12, 10))
    (row,) = ex.cpu_tops
    assert row["samples"] == 6 and row["lead"] == "BGP" and row["lead_n"] == 5
    assert [(s["name"], s["count"], s["first"]) for s in row["services"]][:2] == [("BGP", 6, 5), ("ROUTE", 5, 0)]
    assert row["last"] == datetime(2026, 12, 9, 17, 35)


def test_render_cross_and_tops(tmp_path):
    ex = build(demo_events(date(2026, 12, 10)), date(2026, 12, 4), date(2026, 12, 10))
    html = render(ex, load_settings(None), tmp_path / "events.jsonl", True, True)
    assert "com queda</span>" in html and '<span class="drop-tag" title="Queda com hora estimada' in html
    assert "Quem consome CPU quando ela está alta" in html and "<b class=\"mono\">BGP</b>" in html


# ---- hora real da queda do BGP e peers que caem no mesmo horário ------------------------------------------------

class _BgpMod(_Mod):
    name, title = "bgp", "BGP Health Check"

    def history_objects(self, result):
        return {k: (f"BGP {k}", o) for k, o in self.objs.items()}


def test_bgp_down_session_records_real_down_time(tmp_path):
    t0 = datetime(2026, 12, 9, 17, 30)
    s = HistoryStore(tmp_path / "h.json")
    s.apply(_BgpMod({"p1": _Obj(uptime=86400), "p2": _Obj(uptime=86400)}), _run(t0))
    s.save()
    s = HistoryStore(tmp_path / "h.json")
    # p1 caída há 6h17 (Up/Down da sessão em Idle/Active) → caiu às 02:13; p2 com Up/Down maior que a janela: sem hora
    s.apply(_BgpMod({"p1": _Obj(up=False, uptime=6 * 3600 + 17 * 60), "p2": _Obj(up=False, uptime=10 ** 7)}),
            _run(datetime(2026, 12, 10, 8, 30)))
    by = {e["subject"]: e for e in s.events if e["type"] == "caiu"}
    assert by["BGP p1"]["at"] == "2026-12-10T02:13:00" and by["BGP p1"]["window_from"] == "2026-12-09T17:30:00"
    assert "at" not in by["BGP p2"]
    # outros módulos: o "uptime" de objeto caído não é a hora da queda
    s2 = HistoryStore(tmp_path / "o.json")
    s2.apply(_Mod({"ldp1": _Obj(uptime=100)}), _run(t0))
    s2.apply(_Mod({"ldp1": _Obj(up=False, uptime=100)}), _run(t0 + timedelta(hours=1)))
    assert "at" not in next(e for e in s2.events if e["type"] == "caiu")


def test_recurring_bgp_drops():
    ev = []
    for d, hhmm in ((4, "23:52"), (5, "00:08"), (6, "00:15"), (8, "23:58"), (9, "14:00")):   # 4 de 5 ~00h
        day = d + 1 if hhmm.startswith("23") else d
        ev.append(_drop("BORDA", f"2026-12-{day:02d}T08:35:00", "caiu", at=f"2026-12-{d:02d}T{hhmm}:00",
                        subj="peer 203.0.113.1"))
    ev += [_drop("BORDA", "2026-12-06T08:35:00", "caiu", at="2026-12-06T03:00:00", subj="peer Y"),
           _drop("BORDA", "2026-12-07T08:35:00", "caiu", at="2026-12-07T09:00:00", subj="peer Y"),
           _drop("BORDA", "2026-12-08T08:35:00", "caiu", at="2026-12-08T15:00:00", subj="peer Y"),   # espalhado
           _drop("CORE", "2026-12-09T08:35:00", at="2026-12-09T02:12:00", subj="peer Z"),
           _drop("CORE", "2026-12-08T08:35:00", at="2026-12-08T02:20:00", subj="peer Z"),
           _drop("CORE", "2026-12-07T08:35:00", "caiu", frm="2026-12-07T01:30:00", subj="peer Z"),    # janela 7h: fora
           _drop("CORE", "2026-12-06T03:00:00", "caiu", frm="2026-12-06T01:30:00", subj="peer Z"),    # meio = 02:15
           _m("2026-12-09T08:35:00", "CORE", 20, (97, "2026-12-09T02:05:00")),
           {**_drop("CORE", "2026-12-08T08:35:00", at="2026-12-08T02:30:00", subj="ospf"), "module": "ospf-mpls"}]
    for e in ev:
        e.setdefault("module", "bgp")
    rows = {r["subject"]: r for r in build(ev, date(2026, 12, 4), date(2026, 12, 10)).recurring_bgp}
    assert set(rows) == {"peer 203.0.113.1", "peer Z"}
    a = rows["peer 203.0.113.1"]
    assert (a["count"], a["total"], a["with_cpu"]) == (4, 5, 0) and a["time"] in ("~23:58", "~00:08")
    z = rows["peer Z"]
    assert (z["count"], z["exact"], z["with_cpu"]) == (3, 2, 1) and z["times"][-1].endswith("(aprox.)")


def test_render_recurring_section(tmp_path):
    ex = build(demo_events(date(2026, 12, 10)), date(2026, 12, 4), date(2026, 12, 10))
    html = render(ex, load_settings(None), tmp_path / "e.jsonl", True, True)
    assert "Peers BGP que caem sempre no mesmo horário" in html and "peer 203.0.113.1 (AS 64500)" in html
    assert 'title="Sem pico de CPU no equipamento' in html and "sim, 3×" in html
