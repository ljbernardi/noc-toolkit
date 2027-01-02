from importlib import resources

import pytest

from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.utils import parse_duration
from noc_toolkit.modules.ospf_mpls.evaluator import evaluate
from noc_toolkit.modules.ospf_mpls.module import COMMANDS, OspfMplsHealthModule
from noc_toolkit.modules.ospf_mpls.parsers import (LdpSession, OspfNeighbor, norm_ldp_state, norm_ospf_state,
                                                   parse_ldp, parse_ospf, parse_table_ospf)

SAMPLES = resources.files("noc_toolkit.modules.ospf_mpls") / "samples"
CFG = OspfMplsHealthModule.default_settings


def sample(name):
    return (SAMPLES / name).read_text(encoding="utf-8")


def ids(nbrs):
    return [(n.router_id, n.state) for n in nbrs]


@pytest.mark.parametrize("raw,state", [("FULL/DR", "FULL"), ("2-Way", "2WAY"), ("ExStart", "EXSTART"),
                                       ("INIT,38", "INIT"), ("FULL/  -", "FULL"), ("Full", "FULL")])
def test_norm_ospf_state(raw, state):
    assert norm_ospf_state(raw) == state


@pytest.mark.parametrize("raw,state", [("Oper", "OPERATIONAL"), ("Operational", "OPERATIONAL"),
                                       ("OPR", "OPERATIONAL"), ("Nonexistent", "NONEXISTENT")])
def test_norm_ldp_state(raw, state):
    assert norm_ldp_state(raw) == state


def test_durations_extreme_and_huawei():
    assert parse_duration("09:02:15:44") == 9 * 86400 + 2 * 3600 + 15 * 60 + 44
    assert parse_duration("9d:2h:15m:30s") == 9 * 86400 + 2 * 3600 + 15 * 60 + 30


def test_huawei():
    nbrs, meta = parse_ospf("huawei", sample("huawei_ospf_peer.txt"))
    assert meta["router_id"] == "10.255.0.1"
    assert ids(nbrs) == [("10.255.0.2", "FULL"), ("10.255.0.21", "FULL"), ("10.255.0.51", "EXSTART")]
    assert nbrs[0].interface == "Eth-Trunk1" and nbrs[0].area == "0.0.0.0"
    assert nbrs[1].uptime_seconds == 25 * 60 + 10
    ldp = parse_ldp("huawei", sample("huawei_mpls_ldp_session.txt"))
    assert [(s.peer, s.state) for s in ldp] == [("10.255.0.2", "OPERATIONAL"), ("10.255.0.31", "OPERATIONAL")]
    assert ldp[0].uptime_seconds == 117 * 86400 + 22 * 3600 + 11 * 60     # SsnAge DDDD:HH:MM


def test_juniper():
    nbrs, _ = parse_ospf("juniper", sample("juniper_ospf_neighbor.xml"))
    assert ids(nbrs) == [("10.255.0.1", "FULL"), ("10.255.0.31", "FULL")]
    assert nbrs[0].uptime_seconds == 10191880 and nbrs[0].interface == "ae0.0"   # adjacency-time
    ldp = parse_ldp("juniper", sample("juniper_ldp_session.xml"))
    assert [(s.peer, s.state) for s in ldp][-1] == ("10.255.0.99", "NONEXISTENT")
    assert ldp[0].uptime_seconds == 10187460


def test_cisco_ios_and_xr():
    nbrs, _ = parse_ospf("cisco_xe", sample("cisco_ios_ospf_neighbor_detail.txt"))
    assert ids(nbrs) == [("10.255.0.1", "FULL")] and nbrs[0].interface == "GigabitEthernet0/0/1"
    xr, _ = parse_ospf("cisco_xr", sample("cisco_xr_ospf_neighbor_detail.txt"))   # 1ª linha é a data
    assert ids(xr) == [("10.255.0.2", "FULL"), ("10.255.0.61", "FULL")]
    assert xr[0].interface == "TenGigE0/0/0/0" and xr[1].uptime_seconds == 9 * 86400
    ios_ldp = parse_ldp("cisco_xe", sample("cisco_ios_mpls_ldp_neighbor.txt"))
    assert [(s.peer, s.state) for s in ios_ldp] == [("10.255.0.31", "OPERATIONAL")]
    xr_ldp = parse_ldp("cisco_xr", sample("cisco_xr_mpls_ldp_neighbor.txt"))
    assert [s.peer for s in xr_ldp] == ["10.255.0.2", "10.255.0.61", "10.255.0.21"]


def test_nxos_detail():
    out = """ OSPF Process ID 1 VRF default
 Neighbor 10.255.0.9, interface address 10.0.9.2
    Process ID 1 VRF default, in area 0.0.0.0 via interface Ethernet1/1
    State is FULL, 5 state changes, last change 1w2d
"""
    n = parse_ospf("cisco_nxos", out)[0][0]
    assert (n.router_id, n.state, n.interface, n.area) == ("10.255.0.9", "FULL", "Ethernet1/1", "0.0.0.0")
    assert n.uptime_seconds == 9 * 86400


def test_datacom():
    nbrs, _ = parse_ospf("datacom", sample("datacom_ospf_neighbor.txt"))
    assert ids(nbrs) == [("10.255.0.1", "EXSTART"), ("10.255.0.53", "FULL")]
    assert nbrs[1].interface == "l3-ANEL-NORTE" and nbrs[1].uptime_seconds == 5 * 86400 + 3 * 3600
    assert nbrs[1].address == "10.0.153.2"
    ldp = parse_ldp("datacom", sample("datacom_mpls_ldp_neighbor.txt"))
    assert [(s.peer, s.state) for s in ldp] == [("10.255.0.53", "OPERATIONAL")]
    assert ldp[0].interfaces == ["l3-ANEL-NORTE"]


def test_extreme():
    nbrs, _ = parse_ospf("extreme_exos", sample("extreme_ospf_neighbor_detail.txt"))
    assert ids(nbrs) == [("10.255.0.31", "FULL"), ("10.255.0.62", "2WAY")]
    assert nbrs[0].interface == "core-xr" and nbrs[0].uptime_seconds == 9 * 86400 + 2 * 3600 + 15 * 60 + 44
    ldp = parse_ldp("extreme_exos", sample("extreme_mpls_ldp_peer.txt"))
    assert [(s.peer, s.state) for s in ldp] == [("10.255.0.31", "OPERATIONAL")]


def test_table_without_uptime_column_and_exos_table():
    cisco_brief = """Neighbor ID     Pri   State           Dead Time   Address         Interface
10.255.0.2        0   FULL/  -        00:00:35    10.0.0.2        GigabitEthernet0/0/1
"""
    n = parse_table_ospf(cisco_brief)[0][0]
    assert (n.state, n.address, n.interface, n.uptime_seconds) == ("FULL", "10.0.0.2", "GigabitEthernet0/0/1", None)
    exos = """Neighbor ID     Pri State              Up/Dead Time             Address        Interface
=========================================================================================
10.0.3.2          1 FULL      /BDR     00:11:13:06/00:00:00:04  12.0.2.2        v2
            Active
"""
    n = parse_table_ospf(exos)[0][0]
    assert (n.state, n.role, n.interface, n.uptime_seconds) == ("FULL", "BDR", "v2", 11 * 3600 + 13 * 60 + 6)


def test_rules():
    dev = Device("R1", "10.0.0.1", "huawei", vars={
        "ospf": {"expected_neighbors": [{"router_id": "10.0.0.9", "description": "R9"},
                                        {"router_id": "10.0.0.8", "status": "disabled"},
                                        {"router_id": "10.0.0.2", "interface": "ge-1"}],
                 "min_neighbors": 4, "ignore_neighbors": ["10.0.0.7"]},
        "ldp": {"expected_peers": [{"lsr_id": "10.0.0.66"}], "sync_exclude": ["10.0.0.5"]}})
    nbrs = [
        OspfNeighbor("10.0.0.2", "FULL", interface="ge-2", uptime_seconds=86400),   # interface diferente
        OspfNeighbor("10.0.0.3", "FULL", uptime_seconds=60),                        # flap + sem LDP
        OspfNeighbor("10.0.0.4", "EXSTART", state_raw="ExStart"),
        OspfNeighbor("10.0.0.5", "FULL", uptime_seconds=86400),                     # sem LDP mas excluído
        OspfNeighbor("10.0.0.6", "2WAY"),
        OspfNeighbor("10.0.0.7", "DOWN"),                                           # ignorado
    ]
    sess = [LdpSession("10.0.0.2", "OPERATIONAL", uptime_seconds=86400),
            LdpSession("10.0.0.4", "INITIALIZED", state_raw="Initialized"),
            LdpSession("10.0.0.10", "OPERATIONAL", uptime_seconds=30)]
    f = evaluate(dev, nbrs, sess, CFG)
    msgs = {(x.subject.split(" via")[0], x.severity, x.message.split(" (")[0].split(" —")[0]) for x in f}
    full = {(x.subject.split(" via")[0], x.message) for x in f}
    assert ("OSPF 10.0.0.2", Severity.WARNING, "Vizinho em ge-2, esperado em ge-1") in msgs
    assert any(s == "OSPF 10.0.0.3" and "blackhole" in m for s, m in full)
    assert any(s == "OSPF 10.0.0.3" and "flap" in m for s, m in full)
    assert ("OSPF 10.0.0.4", Severity.CRITICAL, "Adjacência OSPF em ExStart") in msgs
    assert not any(s == "OSPF 10.0.0.5" for s, _, _ in msgs)                   # sync_exclude
    assert ("OSPF 10.0.0.6", Severity.INFO, "2-Way") in msgs
    assert not any("10.0.0.7" in s for s, _, _ in msgs)                         # ignorado
    assert ("OSPF 10.0.0.9", Severity.CRITICAL, "Vizinho OSPF esperado não encontrado") not in msgs  # tem descrição
    assert any(s.startswith("OSPF 10.0.0.9") and sev == Severity.CRITICAL for s, sev, _ in msgs)
    assert not any("10.0.0.8" in s for s, _, _ in msgs)                         # disabled
    assert ("OSPF", Severity.CRITICAL, "3 vizinho") not in msgs
    assert any(s == "OSPF" and "mínimo esperado 4" in m for s, _, m in msgs)
    assert ("LDP 10.0.0.4", Severity.CRITICAL, "Sessão LDP em Initialized") in msgs
    assert any(s == "LDP 10.0.0.10" and "flap" in m for s, m in full)
    assert any(s.startswith("LDP 10.0.0.66") and sev == Severity.CRITICAL for s, sev, _ in msgs)
    assert nbrs[4].ldp_peer is None                                             # 2WAY: sem sincronismo


def test_sync_skipped_when_router_has_no_ldp():
    dev = Device("R1", "10.0.0.1", "cisco_ios")
    nbrs = [OspfNeighbor("10.0.0.2", "FULL", uptime_seconds=86400)]
    assert evaluate(dev, nbrs, [], CFG) == []                                   # roteador só OSPF
    f = evaluate(Device("R1", "1.1.1.1", "cisco_ios", vars={"ldp": {"required": True}}), nbrs, [], CFG)
    assert any("Nenhuma sessão LDP" in x.message for x in f) and any("blackhole" in x.message for x in f)


def test_two_way_can_be_critical():
    f = evaluate(Device("R1", "1.1.1.1", "huawei"), [OspfNeighbor("10.0.0.6", "2WAY")], [],
                 dict(CFG, two_way_is_ok=False))
    assert f[0].severity == Severity.CRITICAL


def test_commands_override_and_platforms():
    m = OspfMplsHealthModule()
    assert m.supports(Device("x", "1.1.1.1", "datacom")) and set(COMMANDS) == m.platforms
    settings = {"modules": {"ospf-mpls": {"commands": {"datacom": {"ospf": ["show ip ospf neighbor"]}}}}}
    dev = Device("x", "1.1.1.1", "datacom", vars={"features": ["ospf", "ldp"],
                                                   "ldp": {"commands": ["show mpls ldp neighbor detail"]}})
    assert m.commands_for(dev, settings) == ["show ip ospf neighbor", "show mpls ldp neighbor detail"]


def test_demo_end_to_end():
    from noc_toolkit.commands.common import _demo_session_factory
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.runner import run_module
    from noc_toolkit.core.settings import load_settings
    m = OspfMplsHealthModule()
    devices, outputs, unreachable = m.demo()
    run = run_module(m, devices, {"default": Credential("default", "demo")}, load_settings(None),
                     _demo_session_factory(outputs, unreachable), 4, quiet=True)
    s = m.summarize(run)
    assert (s["igp_up"], s["igp_total"], s["ldp_operational"], s["ldp_total"]) == (15, 20, 12, 13)
    assert (s["te_up"], s["te_total"], s["sr_prefixes"], s["pw_up"], s["pw_total"], s["sync_gaps"]) == \
        (5, 8, 12, 14, 24, 3)
    assert all(not r.error for r in run.results)


def test_datacom_uses_own_driver(monkeypatch):
    from noc_toolkit.core import drivers
    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import Credential
    seen = {}

    class Fake:
        def __init__(self, **kw):
            seen.update(kw)

        def disconnect(self):
            pass

    monkeypatch.setattr(drivers, "DatacomDmosSSH", Fake)
    with SSHSession(Device("d", "10.0.0.1", "datacom"), Credential("p", "u", "x"), {}):
        pass
    assert seen["host"] == "10.0.0.1" and seen["device_type"] == "datacom_dmos" and seen["session_log"] is None


def test_nomore_pipe_allowed():
    from noc_toolkit.core.connection import UnsafeCommandError, assert_read_only
    assert_read_only("show ip ospf neighbor | nomore")
    with pytest.raises(UnsafeCommandError):
        assert_read_only("show ip ospf neighbor | save /tmp/x")


def test_huawei_ldp_adjacency_source_addr_format():
    from pathlib import Path
    from noc_toolkit.core.models import Device
    from noc_toolkit.modules.ospf_mpls.evaluator import _evaluate_ldp
    from noc_toolkit.modules.ospf_mpls.parsers import LdpSession, OspfNeighbor, parse_ldp_adjacency
    p = Path(__file__).resolve().parents[1] / "noc_toolkit/modules/ospf_mpls/samples/huawei_ldp_adjacency_source.txt"
    adj = parse_ldp_adjacency("huawei", p.read_text())
    assert [(a.peer, a.address) for a in adj] == [("198.51.100.76", "192.0.2.249"), ("198.51.100.89", "192.0.2.254")]
    nb = [OspfNeighbor("198.51.100.76", "FULL", address="192.0.2.249", interface="Vlanif10"),
          OspfNeighbor("198.51.100.89", "FULL", address="192.0.2.250", interface="Vlanif20"),   # outro enlace
          OspfNeighbor("198.51.100.90", "FULL", address="192.0.2.241", interface="Vlanif30")]   # "*" sendo removida
    sess = [LdpSession(peer=x, state="OPERATIONAL") for x in ("198.51.100.76", "198.51.100.89", "198.51.100.90")]
    findings = []
    _evaluate_ldp(Device("PE", "10.0.0.1", "huawei"), nb, sess, adj, {}, findings, True, True)
    assert [n.ldp_adjacency for n in nb] == [True, False, False]
