"""OSPFv3, IS-IS, adjacências LDP, RSVP-TE, SR-MPLS, VPLS/VPWS, séries de equipamento e histórico."""
from datetime import datetime, timedelta
from importlib import resources

import pytest

from noc_toolkit.core.history import HistoryStore
from noc_toolkit.core.inventory import InventoryError, filter_devices, load_inventory
from noc_toolkit.core.models import Device, DeviceResult, RunResult, Severity
from noc_toolkit.modules.ospf_mpls.common import junos_error, looks_unparsed, norm_if, seconds_since
from noc_toolkit.modules.ospf_mpls.l2vpn import parse_table_l2, parse_vpls, parse_vpws
from noc_toolkit.modules.ospf_mpls.module import FEATURES, OspfMplsHealthModule
from noc_toolkit.modules.ospf_mpls.parsers import (parse_block_ldp, parse_isis, parse_ldp, parse_ldp_adjacency,
                                                   parse_ospf)
from noc_toolkit.modules.ospf_mpls.te_sr import parse_sr, parse_te

SAMPLES = resources.files("noc_toolkit.modules.ospf_mpls") / "samples"
NOW = datetime(2026, 12, 6, 22, 0, 0)


def sample(name):
    return OspfMplsHealthModule.render_sample((SAMPLES / name).read_text(encoding="utf-8"), NOW)


# ------------------------------------------------------------------ utilitários
@pytest.mark.parametrize("a,b", [("GigabitEthernet0/3/1", "GE0/3/1"), ("Gi0/3/1", "ge0/3/1"),
                                 ("TenGigE0/0/0/0", "Te0/0/0/0"), ("TenGigabitEthernet1/1", "Te1/1"),
                                 ("XGigabitEthernet0/0/1", "XGE0/0/1"), ("Ethernet1/1", "Eth1/1"),
                                 ("Bundle-Ether10", "BE10"), ("ae0.0", "AE0.0")])
def test_norm_if(a, b):
    assert norm_if(a) == norm_if(b)


def test_seconds_since_formats():
    assert seconds_since("2026/12/06 21:40:00", NOW) == 1200
    assert seconds_since("2026-12-06 21:00:00", NOW) == 3600
    assert seconds_since("Dec  6 21:45:00 2026", NOW) == 900
    assert seconds_since("never", NOW) is None


def test_looks_unparsed_and_junos_error():
    assert looks_unparsed("PEER 10.0.0.1 something weird", 0)
    assert not looks_unparsed("PEER 10.0.0.1 ok", 1)
    assert not looks_unparsed("OSPF Process 1 with Router ID 10.0.0.1\n", 0)
    assert junos_error('<rpc-reply><xnm:error><message>\nOSPF instance is not running\n</message></xnm:error>'
                       '</rpc-reply>') == "OSPF instance is not running"


# ------------------------------------------------------------------ OSPFv3
def test_ospfv3_all_formats():
    hw, _ = parse_ospf("huawei", sample("huawei_ospfv3_peer.txt"), "ospfv3")
    assert [(n.router_id, n.state, n.interface, n.protocol) for n in hw] == [("10.255.0.2", "FULL", "Eth-Trunk1",
                                                                              "ospfv3")]
    jn, _ = parse_ospf("juniper", sample("juniper_ospf3_neighbor.xml"), "ospfv3")
    assert jn[0].protocol == "ospfv3" and jn[0].address.startswith("fe80") and jn[0].uptime_seconds == 10191880
    ex, _ = parse_ospf("extreme_exos", sample("extreme_ospfv3_neighbor_detail.txt"), "ospfv3")
    assert ex[0].interface == "core-xr" and ex[0].address.startswith("fe80") and ex[0].full
    ios = """ Neighbor 10.255.0.2
    In the area 0 via interface GigabitEthernet0/0/1
    Neighbor: interface-id 7, link-local address FE80::2
    Neighbor priority is 1, State is FULL, 6 state changes
    Neighbor is up for 00:12:11
"""
    n = parse_ospf("cisco_xe", ios, "ospfv3")[0][0]
    assert (n.router_id, n.address, n.interface, n.uptime_seconds) == ("10.255.0.2", "FE80::2",
                                                                        "GigabitEthernet0/0/1", 731)


# ------------------------------------------------------------------ IS-IS
def test_isis_formats():
    xr = parse_isis("cisco_xr", sample("cisco_xr_isis_adjacency.txt"))
    assert [(a.router_id, a.interface, a.state) for a in xr] == [("CORE-JN-01", "Te0/0/0/0", "UP"),
                                                                 ("AGG-EX-01", "Gi0/0/0/5", "INIT")]
    assert xr[0].uptime_seconds == 3 * 604800 + 3 * 86400 and xr[1].uptime_seconds == 12
    qfx = parse_isis("juniper", sample("juniper_qfx_isis.xml"))
    assert [(a.router_id, a.state, a.area) for a in qfx] == [("CORE-JN-01", "UP", "L2"),
                                                             ("SPINE-02", "INITIALIZING", "L2")]
    huawei = """                          Peer information for ISIS(1)
  System Id     Interface          Circuit Id       State HoldTime Type     PRI
--------------------------------------------------------------------------------
  0102.5500.0002 Eth-Trunk1        0000000001        Up   26s      L2       --
  0102.5500.0021 GE0/3/1           0000000002        Init 9s       L2       --
Total Peer(s): 2
"""
    hw = parse_isis("huawei", huawei)
    assert [(a.router_id, a.interface, a.state, a.area, a.uptime_seconds) for a in hw] == [
        ("0102.5500.0002", "Eth-Trunk1", "UP", "L2", None), ("0102.5500.0021", "GE0/3/1", "INIT", "L2", None)]
    clns = """Tag CORE:
System Id       Interface     SNPA                State  Holdtime  Type Protocol
CORE-HW-01      Gi0/0/1       0050.56a4.1234      Up     26        L2   M-ISIS
  Area Address(es): 49.0001
  IP Address(es):  10.0.121.1*
  Uptime: 2d03h
"""
    c = parse_isis("cisco_xe", clns)[0]
    assert (c.router_id, c.interface, c.address, c.uptime_seconds) == ("CORE-HW-01", "Gi0/0/1", "10.0.121.1", 183600)
    nxos = """IS-IS process: CORE VRF: default
System ID       SNPA            Level  State  Hold Time  Interface
CORE-HW-01      N/A             2      UP     00:00:26   Ethernet1/1
"""
    n = parse_isis("cisco_nxos", nxos)[0]
    assert (n.router_id, n.interface, n.state, n.area, n.uptime_seconds) == ("CORE-HW-01", "Ethernet1/1", "UP", "L2",
                                                                            None)


# ------------------------------------------------------------------ LDP adjacências
def test_ldp_adjacencies():
    hw = parse_ldp_adjacency("huawei", sample("huawei_mpls_ldp_adjacency.txt"))
    assert [(a.peer, a.interface) for a in hw] == [("10.255.0.2", "Eth-Trunk1")]       # remota (R) ignorada
    jn = parse_ldp_adjacency("juniper", sample("juniper_ldp_neighbor.xml"))
    assert [(a.peer, a.interface) for a in jn] == [("10.255.0.1", "ae0.0"), ("10.255.0.31", "lo0.0")]
    xr = parse_block_ldp(sample("cisco_xr_mpls_ldp_neighbor.txt"))
    assert [s.interfaces for s in xr] == [["TenGigE0/0/0/0"], ["GigabitEthernet0/0/0/5"], []]
    dm = parse_ldp("datacom", sample("datacom_mpls_ldp_neighbor.txt"))
    assert dm[0].interfaces == ["l3-ANEL-NORTE"]


# ------------------------------------------------------------------ RSVP-TE
def test_te_formats():
    hw = parse_te("huawei", sample("huawei_te_tunnel.txt"))
    assert [(t.name, t.state, t.destination, t.on_secondary) for t in hw] == [
        ("Tunnel1", "UP", "10.255.0.31", False), ("Tunnel2", "UP", "10.255.0.21", True)]
    jn = parse_te("juniper", sample("juniper_mpls_lsp.xml"))
    assert [(t.name, t.state, t.on_secondary) for t in jn] == [("LSP-JN-PEXR", "UP", False),
                                                              ("LSP-JN-PECSC", "DOWN", False)]
    ios = parse_te("cisco_xe", sample("cisco_ios_te_brief.txt"))
    assert [(t.name, t.state) for t in ios] == [("PE-CSC-01_t100", "UP"), ("PE-CSC-01_t101", "DOWN")]  # sem midpoint
    xr = parse_te("cisco_xr", sample("cisco_xr_te_brief.txt"))
    assert [(t.name, t.state) for t in xr] == [("tunnel-te100", "UP"), ("tunnel-te101", "DOWN")]
    admin = parse_te("cisco_xe", "TUNNEL NAME  DESTINATION  UP IF  DOWN IF  STATE/PROT\nT1  10.0.0.9  -  -  admin-down/down\n")
    assert admin[0].state == "ADMINDOWN"


# ------------------------------------------------------------------ SR-MPLS
def test_sr_formats():
    assert [(p.prefix, p.label) for p in parse_sr("huawei", sample("huawei_sr_prefix.txt"))] == [
        ("10.255.0.1/32", 16001), ("10.255.0.2/32", 16002), ("10.255.0.21/32", 16021)]
    jn = parse_sr("juniper", sample("juniper_inet3.txt"))
    assert [(p.prefix, p.label) for p in jn] == [("10.255.0.1/32", None), ("10.255.0.21/32", 16021),
                                                 ("10.255.0.31/32", None)]          # rota só LDP fica de fora
    ios = parse_sr("cisco_xe", sample("cisco_ios_mpls_forwarding.txt"))
    assert [p.prefix for p in ios] == ["10.255.0.1/32", "10.255.0.2/32", "10.255.0.31/32"]  # 24xxx = LDP
    xr = parse_sr("cisco_xr", sample("cisco_xr_sr_label_table.txt"))
    assert [p.prefix for p in xr] == ["10.255.0.1/32", "10.255.0.2/32", "10.255.0.61/32"]
    assert parse_sr("cisco_xe", sample("cisco_ios_mpls_forwarding.txt"), (24000, 24999))[0].prefix == "10.20.0.0/24"


# ------------------------------------------------------------------ L2VPN
def test_vpws_formats():
    hw = parse_vpws("huawei", sample("huawei_l2vc.txt"), NOW)
    assert [(p.interface, p.peer, p.pw_id, p.state, p.uptime_seconds) for p in hw] == [
        ("GigabitEthernet0/3/2.100", "10.255.0.31", "100", "UP", 1200),
        ("GigabitEthernet0/3/2.101", "10.255.0.21", "101", "DOWN", None)]
    jn = parse_vpws("juniper", sample("juniper_l2circuit.xml"), NOW)
    assert [(p.interface, p.peer, p.pw_id, p.state, p.uptime_seconds, p.flaps) for p in jn] == [
        ("ge-0/0/2.300", "10.255.0.21", "300", "UP", 900, 2),
        ("xe-0/0/5.301", "10.255.0.31", "301", "STANDBY", None, 0)]
    ios = parse_vpws("cisco_xe", sample("cisco_ios_l2transport_detail.txt"))
    assert [(p.service_type, p.service, p.peer, p.state, p.uptime_seconds) for p in ios] == [
        ("vpws", "Gi0/0/2.101", "10.255.0.1", "DOWN", None), ("vpws", "Gi0/0/2.300", "10.255.0.2", "UP", 900),
        ("vpls", "VPLS-CLIENTE-B", "10.255.0.1", "DOWN", None)]
    xr = parse_vpws("cisco_xr", sample("cisco_xr_xconnect.txt"))
    assert [(p.service, p.peer, p.pw_id, p.state) for p in xr] == [("CLIENTES/CLI-100", "10.255.0.1", "100", "UP"),
                                                                   ("CLIENTES/CLI-301", "10.255.0.2", "301", "STANDBY")]
    ex = parse_vpws("extreme_exos", sample("extreme_l2vpn_vpws.txt"))
    assert [(p.service, p.peer, p.pw_id, p.state) for p in ex] == [("VPWS-SUL-01", "10.255.0.31", "500", "UP")]
    dm = parse_vpws("datacom", sample("datacom_l2vpn_vpws.txt"))
    assert [(p.service, p.peer, p.pw_id, p.state) for p in dm] == [("CLI-NORTE-01", "10.255.0.53", "400", "DOWN")]


def test_vpls_formats():
    svc, pws = parse_vpls("huawei", sample("huawei_vsi_verbose.txt"), NOW)
    assert [(s.name, s.state) for s in svc] == [("VPLS-CLIENTE-A", "UP"), ("VPLS-CLIENTE-B", "DOWN")]
    assert [(p.service, p.peer, p.pw_id, p.state, p.uptime_seconds) for p in pws] == [
        ("VPLS-CLIENTE-A", "10.255.0.31", "200", "UP", 259200), ("VPLS-CLIENTE-A", "10.255.0.61", "200", "DOWN", None),
        ("VPLS-CLIENTE-B", "10.255.0.21", "210", "DOWN", None)]
    svc, pws = parse_vpls("juniper", sample("juniper_vpls.xml"), NOW)
    assert svc[0].name == "VPLS-CLIENTE-A"
    assert [(p.peer, p.state, p.flaps) for p in pws] == [("10.255.0.1", "UP", 7), ("10.255.0.61", "DOWN", 1)]
    svc, pws = parse_vpls("cisco_xr", sample("cisco_xr_bridge_domain.txt"))
    assert svc[0].name == "CLIENTES/VPLS-CLIENTE-A" and [p.peer for p in pws] == ["10.255.0.1", "10.255.0.61"]
    svc, _ = parse_vpls("cisco_xe", sample("cisco_ios_l2vpn_vfi.txt"))
    assert [(s.name, s.state) for s in svc] == [("VPLS-CLIENTE-B", "DOWN")]
    pws = parse_table_l2(sample("extreme_l2vpn_vpls.txt"), "vpls")
    assert [(p.peer, p.pw_id, p.state, p.state_raw) for p in pws] == [("10.255.0.1", "200", "UP", "UP"),
                                                                     ("10.255.0.2", "200", "DOWN", "Sgnl")]


# ------------------------------------------------------------------ séries e features
def test_inventory_series(tmp_path):
    f = tmp_path / "inv.yaml"
    f.write_text("""devices:
  - {name: NE, host: 10.0.0.1, platform: huawei_ne}
  - {name: S, host: 10.0.0.2, platform: huawei, series: s}
  - {name: MX, host: 10.0.0.3, platform: juniper_mx}
  - {name: QFX, host: 10.0.0.4, platform: juniper_qfx}
  - {name: GEN, host: 10.0.0.5, platform: huawei}
""")
    devs = {d.name: d for d in load_inventory(f)}
    assert (devs["NE"].platform, devs["NE"].series) == ("huawei", "ne")
    assert (devs["S"].platform, devs["S"].series, devs["S"].platform_label) == ("huawei", "s", "huawei S")
    assert devs["QFX"].series == "qfx" and devs["GEN"].series == ""
    names = lambda ds: [d.name for d in ds]  # noqa: E731
    assert names(filter_devices(list(devs.values()), platforms=["huawei_s"])) == ["S"]
    assert names(filter_devices(list(devs.values()), platforms=["huawei"])) == ["NE", "S", "GEN"]
    assert names(filter_devices(list(devs.values()), platforms=["juniper_qfx", "juniper_mx"])) == ["MX", "QFX"]


def test_inventory_rejects_bad_series(tmp_path):
    f = tmp_path / "inv.yaml"
    f.write_text("devices:\n  - {name: X, host: 10.0.0.1, platform: huawei, series: mx}\n")
    with pytest.raises(InventoryError):
        load_inventory(f)


def test_default_features_by_series():
    m = OspfMplsHealthModule()
    f = lambda p, s="": m.features_for(Device("x", "1.1.1.1", p, series=s), {})  # noqa: E731
    assert f("huawei", "ne") == list(FEATURES)
    assert "sr" not in f("huawei", "s") and "vpls" in f("huawei", "s")
    assert f("juniper", "mx") == list(FEATURES)
    assert "vpls" not in f("juniper", "qfx") and "vpws" in f("juniper", "qfx")
    assert f("juniper", "ex") == ["ospf", "ospfv3", "isis"]
    assert f("datacom") == ["ospf", "ldp", "vpls", "vpws"]
    settings = {"modules": {"ospf-mpls": {"features": {"huawei_s": ["ospf"], "datacom": ["ospf", "isis"]}}}}
    assert m.features_for(Device("x", "1.1.1.1", "huawei", series="s"), settings) == ["ospf"]
    assert m.features_for(Device("x", "1.1.1.1", "datacom"), settings) == ["ospf", "isis"]
    m._only = {"ldp"}
    assert m.features_for(Device("x", "1.1.1.1", "huawei", series="ne"), {}) == ["ldp"]


def test_commands_follow_features():
    m = OspfMplsHealthModule()
    cmds = m.commands_for(Device("x", "1.1.1.1", "huawei", series="s"), {})
    assert "display isis peer" in cmds and not any("segment-routing" in c for c in cmds)
    cmds = m.commands_for(Device("x", "1.1.1.1", "juniper", series="qfx"), {})
    assert "show l2circuit connections | display xml" in cmds and "show vpls connections | display xml" not in cmds
    dev = Device("x", "1.1.1.1", "datacom", vars={"features": ["vpws"],
                                                   "commands": {"vpws": ["show mpls l2vpn vpws-group brief"]}})
    assert m.commands_for(dev, {}) == ["show mpls l2vpn vpws-group brief"]


def test_unrecognized_output_is_flagged():
    m = OspfMplsHealthModule()
    dev = Device("x", "1.1.1.1", "datacom", vars={"features": ["vpls"]})
    m.commands_for(dev, {})
    data = m.parse(dev, {"show mpls l2vpn vpls-group | nomore": "VPLS-X  10.0.0.9  ???  xyz"})
    f = m.evaluate(dev, data, {})
    assert any(x.subject == "parser" and x.severity == Severity.WARNING for x in f)


def test_junos_not_running_is_info():
    m = OspfMplsHealthModule()
    dev = Device("x", "1.1.1.1", "juniper", vars={"features": ["isis"]})
    m.commands_for(dev, {})
    out = "<rpc-reply><xnm:error><message>IS-IS instance is not running</message></xnm:error></rpc-reply>"
    f = m.evaluate(dev, m.parse(dev, {"show isis adjacency extensive | display xml": out}), {})
    assert [(x.severity, x.subject) for x in f] == [(Severity.INFO, "comando")]


# ------------------------------------------------------------------ histórico entre execuções
class _Obj:
    def __init__(self, up=True, uptime=None, flaps=None):
        self.is_up, self.uptime_seconds, self.flaps, self.issues = up, uptime, flaps, []

    def flag(self, sev, msg):
        self.issues.append((sev, msg))


class _Mod:
    name = "x"

    def __init__(self, objs):
        self.objs = objs

    def history_objects(self, result):
        return {k: (k, o) for k, o in self.objs.items()}


def _run(ts):
    return RunResult("x", "x", started_at=ts, results=[DeviceResult(Device("R1", "1.1.1.1", "huawei"),
                                                                    reachable=True)])


def test_history_detects_changes(tmp_path):
    path = tmp_path / "h.json"
    t0 = datetime(2026, 12, 1, 8, 0)
    s = HistoryStore(path)
    assert s.apply(_Mod({"pw": _Obj(uptime=86400), "ldp": _Obj(flaps=3), "te": _Obj(), "old": _Obj(up=False),
                         "gone": _Obj()}), _run(t0)) == 0
    s.save()
    assert oct(path.stat().st_mode & 0o777) == "0o600"

    s = HistoryStore(path)
    run = _run(t0 + timedelta(days=1))
    objs = {"pw": _Obj(uptime=3600), "ldp": _Obj(flaps=5), "te": _Obj(), "old": _Obj(up=True)}
    n = s.apply(_Mod(objs), run)
    msgs = {(f.subject, f.severity): f.message for f in run.results[0].findings}
    assert n == 4
    assert "Caiu e voltou" in msgs[("pw", Severity.WARNING)]
    assert "2 nova(s) queda(s)" in msgs[("ldp", Severity.WARNING)]
    assert "Recuperado" in msgs[("old", Severity.INFO)]
    assert "Desapareceu" in msgs[("gone", Severity.WARNING)]
    assert ("te", Severity.WARNING) not in msgs                       # sem mudança


def test_history_skips_unreachable(tmp_path):
    path = tmp_path / "h.json"
    t0 = datetime(2026, 12, 1, 8, 0)
    s = HistoryStore(path)
    s.apply(_Mod({"pw": _Obj(uptime=10)}), _run(t0))
    run = _run(t0 + timedelta(hours=1))
    run.results[0].error = "Timeout"
    s.apply(_Mod({}), run)
    assert s.data["x"]["R1"]["_ts"] == t0.isoformat(timespec="seconds")   # histórico preservado


def test_demo_full_scenario():
    from noc_toolkit.commands.common import _demo_session_factory
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.runner import run_module
    from noc_toolkit.core.settings import load_settings
    m = OspfMplsHealthModule()
    devices, outputs, unreachable = m.demo()
    run = run_module(m, devices, {"default": Credential("default", "demo")}, load_settings(None),
                     _demo_session_factory(outputs, unreachable), 4, quiet=True)
    by = {r.device.name: r for r in run.results}
    assert {r.device.platform_label for r in run.results} >= {"huawei NE", "huawei S", "juniper MX", "juniper QFX"}
    assert all(not r.error for r in run.results)
    assert not [f for r in run.results for f in r.findings if f.subject == "parser"]    # tudo reconhecido
    jn = [f.message for f in by["CORE-JN-01"].findings]
    assert any("sem adjacência LDP no enlace" in x for x in jn)
    assert any("7 transições" in x for x in jn)
    assert by["SW-HW-S-01"].severity == Severity.OK
