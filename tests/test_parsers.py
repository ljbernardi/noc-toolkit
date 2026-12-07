from importlib import resources

import pytest

from noc_toolkit.core.connection import UnsafeCommandError, assert_read_only
from noc_toolkit.core.utils import parse_duration
from noc_toolkit.modules.bgp.parsers import (command_error, parse_cisco_summary, parse_huawei_peers,
                                              parse_juniper_summary_xml)

SAMPLES = resources.files("noc_toolkit.modules.bgp") / "samples"


def sample(name):
    return (SAMPLES / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("raw,expected", [
    ("00:05:12", 312), ("0120h15m", 120 * 3600 + 900), ("1d02h", 93600), ("2w3d", 2 * 604800 + 3 * 86400),
    ("16w5d 20:12:00", 10181520), ("5:12", 312), ("never", None), ("", None), ("1y2w", 31536000 + 1209600),
])
def test_parse_duration(raw, expected):
    assert parse_duration(raw) == expected


def test_huawei_ipv4():
    peers, meta = parse_huawei_peers(sample("huawei_bgp_peer.txt"))
    assert meta == {"router_id": "10.255.0.1", "local_as": "65000"}
    assert len(peers) == 6
    transit = next(p for p in peers if p.address == "198.51.100.1")
    assert transit.established and transit.prefixes_received == 1004521 and transit.remote_as == "64496"
    down = next(p for p in peers if p.address == "203.0.113.9")
    assert down.state == "Active" and not down.established and down.prefixes_received is None
    assert next(p for p in peers if p.address == "192.0.2.33").uptime_seconds == 760


def test_huawei_vpnv4_with_vrf():
    peers, _ = parse_huawei_peers(sample("huawei_bgp_vpnv4.txt"), "vpnv4")
    assert [(p.address, p.afi, p.vrf) for p in peers] == [
        ("10.255.0.2", "vpnv4", "default"), ("10.255.0.3", "vpnv4", "default"),
        ("172.16.10.2", "ipv4", "CLIENTE-CORP")]


def test_huawei_ipv6_wrapped_line():
    peers, _ = parse_huawei_peers(sample("huawei_bgp_ipv6.txt"), "ipv6")
    assert len(peers) == 2
    assert peers[0].address == "2001:DB8:FFFF:100::1" and peers[0].prefixes_received == 221345


def test_juniper_xml():
    peers, meta = parse_juniper_summary_xml(sample("juniper_bgp_summary.xml"))
    assert meta["peer_count"] == "5"
    rr = [p for p in peers if p.address == "10.255.0.2"]
    assert {p.afi for p in rr} == {"ipv4", "vpnv4", "vpnv6"}
    assert rr[0].uptime_seconds == 10181520 and rr[0].description == "RR-01"
    ix = next(p for p in peers if p.address == "192.0.2.77")
    assert ix.state == "Connect" and ix.flaps == 37 and ix.afi == "—"
    v6 = next(p for p in peers if p.address.startswith("2001"))
    assert v6.afi == "ipv6" and v6.prefixes_accepted == 221102


def test_juniper_rejects_non_xml():
    from noc_toolkit.modules.bgp.parsers import ParseError
    with pytest.raises(ParseError):
        parse_juniper_summary_xml("Groups: 4 Peers: 5 Down peers: 2")


def test_cisco_xe():
    peers, meta = parse_cisco_summary(sample("cisco_xe_bgp_all_summary.txt"))
    assert meta["local_as"] == "65000"
    assert len(peers) == 8
    admin = next(p for p in peers if p.address == "10.30.0.2")
    assert admin.admin_down and admin.state == "Idle (Admin)"
    pfx = next(p for p in peers if p.address == "10.30.0.6")
    assert pfx.state == "Idle (PfxCt)" and not pfx.established
    assert [p.address for p in peers if p.afi == "vpnv6"] == ["10.255.0.2"]
    vpn = [p for p in peers if p.afi == "vpnv4"]
    assert len(vpn) == 2 and vpn[1].out_queue == 150
    v6 = next(p for p in peers if p.afi == "ipv6")
    assert v6.address == "2001:DB8:10:FFFF:FFFF::2" and v6.prefixes_received == 98


def test_cisco_xr():
    peers, _ = parse_cisco_summary(sample("cisco_xr_bgp_summary.txt"))
    assert len(peers) == 5
    t = next(p for p in peers if p.address == "198.51.100.9")
    assert t.uptime_seconds == 41 * 60 + 12 and t.prefixes_received == 1003311


def test_cisco_nxos_header_and_shut():
    out = """BGP summary information for VRF CLIENTE-X, address family IPv4 Unicast
BGP router identifier 10.9.9.9, local AS number 65000
Neighbor        V    AS MsgRcvd MsgSent   TblVer  InQ OutQ Up/Down  State/PfxRcd
172.20.0.2      4 64600     100     110       10    0    0 2d01h    12
172.20.0.6      4 64601       0       0        0    0    0 1w2d     Shut (Admin)
"""
    peers, _ = parse_cisco_summary(out)
    assert peers[0].vrf == "CLIENTE-X" and peers[0].prefixes_received == 12
    assert peers[1].admin_down


def test_command_error_detection():
    assert command_error("% BGP not active\n")
    assert command_error("              ^\nError: Unrecognized command found at '^' position.")
    assert command_error(sample("huawei_bgp_peer.txt")) is None


@pytest.mark.parametrize("cmd", ["display bgp peer", "show bgp summary | display xml", "show bgp all summary",
                                 "show bgp vrf all summary"])
def test_read_only_allowed(cmd):
    assert_read_only(cmd)


@pytest.mark.parametrize("cmd", ["configure terminal", "show run | redirect flash:x", "reload",
                                 "display bgp peer; reset bgp all", "system-view", "clear bgp all",
                                 "request system reboot", "show bgp summary\nclear bgp"])
def test_read_only_blocked(cmd):
    with pytest.raises(UnsafeCommandError):
        assert_read_only(cmd)


def test_huawei_vpnv6_vrf_peer_is_ipv6():
    peers, _ = parse_huawei_peers(sample("huawei_bgp_vpnv6.txt"), "vpnv6")
    assert [(p.address, p.afi, p.vrf) for p in peers] == [
        ("10.255.0.2", "vpnv6", "default"), ("10.255.0.3", "vpnv6", "default"),
        ("2001:DB8:CAFE::2", "ipv6", "CLIENTE-CORP")]
