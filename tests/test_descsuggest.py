"""Sem descrição: evolução semanal no relatório executivo e arquivo de comandos sugeridos por fabricante."""
from datetime import date, datetime
from pathlib import Path

from noc_toolkit.core import descsuggest, executive
from noc_toolkit.core.history import HistoryStore
from noc_toolkit.core.models import Device, DeviceResult, RunResult
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.bgp.module import BgpHealthModule
from noc_toolkit.modules.bgp.parsers import BgpPeer
from noc_toolkit.modules.environment.module import EnvironmentHealthModule

T0 = datetime(2026, 12, 11, 10, 0)


def _run(module, *results):
    return RunResult(module=module, title=module, started_at=T0, finished_at=T0, results=list(results))


def _dr(name, platform, data, host="10.0.0.1"):
    return DeviceResult(device=Device(name, host, platform), data=data)


# ---------------------------------------------------------------------------- comandos sugeridos
def test_huawei_bgp_groups_vrf_and_family():
    peers = [BgpPeer("10.0.0.2", "65001", "Established"),
             BgpPeer("2001:DB8::2", "65002", "Idle", afi="ipv6"),
             BgpPeer("172.16.0.2", "65003", "Established", vrf="CLI-A")]
    txt = "\n".join(descsuggest.bgp_commands("huawei", peers, "65000"))
    assert txt.startswith("system-view\nbgp 65000\n")
    assert " peer 10.0.0.2 description <DESCRICAO>" in txt and " peer 2001:DB8::2 description <DESCRICAO>" in txt
    assert " ipv4-family vpn-instance CLI-A\n# 172.16.0.2 · AS65003 · ipv4 · VRF CLI-A · Established\n" \
           "  peer 172.16.0.2 description <DESCRICAO>\n  quit" in txt
    assert txt.index("peer 10.0.0.2") < txt.index("vpn-instance")          # global antes das VRFs
    assert txt.endswith("return\nsave")


def test_cisco_juniper_bgp_and_missing_as():
    p = [BgpPeer("10.1.1.1", "64500", "Established"), BgpPeer("10.2.2.2", "64501", "Active", vrf="V1")]
    xe = "\n".join(descsuggest.bgp_commands("cisco_xe", p, None))
    assert "router bgp <AS-LOCAL>" in xe and " neighbor 10.1.1.1 description <DESCRICAO>" in xe
    assert " address-family ipv4 vrf V1\n# 10.2.2.2 · AS64501 · ipv4 · VRF V1 · Active\n" \
           "  neighbor 10.2.2.2 description <DESCRICAO>\n exit-address-family" in xe
    jn = descsuggest.bgp_commands("juniper", p, "65000")
    assert 'set protocols bgp group <GRUPO> neighbor 10.1.1.1 description "<DESCRICAO>"' in jn
    assert 'set routing-instances V1 protocols bgp group <GRUPO> neighbor 10.2.2.2 description "<DESCRICAO>"' in jn
    assert jn[-3:] == ["commit check", "commit", "exit"]


def test_interface_commands_per_vendor():
    assert descsuggest.interface_commands("huawei_s", ["GE0/0/1"])[:4] == [
        "system-view", "interface GE0/0/1", " description <DESCRICAO>", " quit"]
    assert descsuggest.interface_commands("cisco_nxos", ["Ethernet1/1"])[-1] == "copy running-config startup-config"
    assert descsuggest.interface_commands("cisco_ios", ["Gi0/1"])[-1] == "write memory"
    assert descsuggest.interface_commands("cisco_xr", ["Te0/0/0/1"])[-2:] == ["commit", "end"]
    assert descsuggest.interface_commands("juniper", ["ae1"])[1] == 'set interfaces ae1 description "<DESCRICAO>"'
    assert descsuggest.interface_commands("extreme_exos", ["1:1"])[0] == \
        'configure ports 1:1 description-string "<DESCRICAO>"'
    assert "commit" in descsuggest.interface_commands("datacom", ["gigabit-ethernet-1/1/1"])
    assert descsuggest.interface_commands("mikrotik", ["ether1"])[0].startswith("# plataforma 'mikrotik'")


def test_build_file_text_and_none():
    run = _run("environment",
               _dr("SW-B", "huawei", {"nodesc_ifs": ["GE0/0/1", "Eth-Trunk1"]}),
               _dr("SW-A", "juniper", {"nodesc_ifs": ["xe-0/0/1"]}, host="10.0.0.2"),
               _dr("SW-C", "huawei", {"nodesc_ifs": []}))
    txt = descsuggest.build("environment", run)
    assert "3 item(ns) em 2 equipamento(s)" in txt and "O noc-toolkit NÃO aplica nada" in txt
    assert txt.index("# SW-A (10.0.0.2) · Juniper Junos") < txt.index("# SW-B (10.0.0.1) · Huawei VRP")
    assert "SW-C" not in txt and "interface Eth-Trunk1" in txt
    assert descsuggest.build("environment", run, enabled=False) is None
    assert descsuggest.build("system", run) is None
    assert descsuggest.build("environment", _run("environment", _dr("X", "huawei", {"nodesc_ifs": []}))) is None


def test_write_next_to_report_and_setting(tmp_path):
    run = _run("bgp", _dr("R1", "huawei", {"nodesc": [BgpPeer("10.0.0.2", "65001", "Established")],
                                           "meta": {"local_as": "65000"}}))
    html = tmp_path / "bgp_health_20261211_100000.html"
    path = descsuggest.write(BgpHealthModule(), run, load_settings(None), html)
    assert path == tmp_path / "bgp_health_20261211_100000.descricoes.txt"
    assert "bgp 65000" in path.read_text(encoding="utf-8") and oct(path.stat().st_mode)[-3:] == "640"
    s = load_settings(None)
    s["modules"]["bgp"] = {"description_commands": False}
    assert descsuggest.write(BgpHealthModule(), run, s, tmp_path / "b.html") is None


def test_report_links_the_file():
    from noc_toolkit.core.report import render_html
    m = EnvironmentHealthModule()
    run = _run("environment", _dr("SW", "huawei", {"nodesc_ifs": ["GE0/0/1"], "counters": [], "components": [],
                                                   "optics": []}))
    s = load_settings(None)
    html = render_html(m, run, s, extra={"desc_file": "environment_health_x.descricoes.txt"})
    assert 'data-file="environment_health_x.descricoes.txt"' in html and "?txt=" in html
    assert "desc-cmds" not in render_html(m, run, s)


# ---------------------------------------------------------------------------- histórico e executivo
def test_metrics_only_when_checked():
    b, e = BgpHealthModule(), EnvironmentHealthModule()
    peers = [BgpPeer("10.0.0.2", "1", "Established"), BgpPeer("2001:DB8::2", "1", "Established")]
    assert b.metrics(_dr("R", "huawei", {"nodesc": peers, "nodesc_checked": True})) == {"nodesc": 2, "nodesc_v6": 1}
    assert b.metrics(_dr("R", "cisco_xr", {"nodesc": []})) == {}
    assert e.metrics(_dr("S", "huawei", {"nodesc_ifs": ["GE1"], "nodesc_checked": True})) == {"nodesc": 1}
    assert e.metrics(_dr("S", "huawei", {"nodesc_ifs": [], "nodesc_checked": False})) == {}


def test_history_records_nodesc(tmp_path: Path):
    store = HistoryStore(tmp_path / "history.json")
    run = _run("environment", _dr("S", "huawei", {"nodesc_ifs": ["GE1", "GE2"], "nodesc_checked": True}))
    store.record_metrics(EnvironmentHealthModule(), run)
    assert store.events[0]["values"] == {"nodesc": 2.0}


def _m(day, dev, mod, n):
    return {"ts": f"2026-12-{day:02d}T08:00:00", "module": mod, "device": dev, "type": "metrica",
            "values": {"nodesc": n}}


def test_build_nodesc_carry_forward_and_weeks():
    ev = [_m(1, "A", "environment", 10),           # antes do período: ponto de partida
          _m(3, "B", "environment", 4),
          _m(5, "A", "environment", 6),            # dia 4 sem A: mantém 10 (não "cai" para 4)
          _m(9, "A", "environment", 0), _m(9, "B", "environment", 5),
          _m(8, "R", "bgp", 3)]
    nd = executive.build_nodesc(ev, date(2026, 12, 2), date(2026, 12, 9))
    env = next(k for k in nd["kinds"] if k["module"] == "environment")
    assert env["series"] == [10, 14, 14, 10, 10, 10, 10, 5]
    assert (env["first"], env["last"], env["delta"], env["status"], env["zeroed"]) == (10, 5, -5, "caindo", 1)
    bgp = next(k for k in nd["kinds"] if k["module"] == "bgp")
    assert bgp["series"][:6] == [None] * 6 and bgp["status"] == "estável"
    assert [w["label"] for w in nd["weeks"]] == ["02/12 a 06/12", "07/12 a 09/12"]
    assert nd["weeks"][0]["values"]["environment"] == {"v": 10, "delta": None}
    assert nd["weeks"][1]["values"]["environment"] == {"v": 5, "delta": -5}
    assert nd["weeks"][0]["values"]["bgp"]["v"] is None and nd["weeks"][1]["values"]["bgp"] == {"v": 3, "delta": None}
    assert [(x["device"], x["first"], x["last"]) for x in nd["devices"]] == [("B", 4, 5), ("R", 3, 3), ("A", 10, 0)]
    assert executive.build_nodesc([_m(1, "A", "bgp", 3)], date(2026, 12, 2), date(2026, 12, 9)) == {}


def test_executive_demo_section():
    ev = executive.demo_events(date(2026, 12, 11))
    ex = executive.build(ev, date(2026, 11, 28), date(2026, 12, 11))
    assert [k["status"] for k in ex.nodesc["kinds"]] == ["caindo", "caindo"]
    html = executive.render(ex, load_settings(None), Path("events.jsonl"), True, True)
    assert 'id="padronizacao"' in html and "Interfaces ativas sem descrição" in html and "(parcial)" in html
