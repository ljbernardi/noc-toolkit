"""Peers BGP sem descrição (INFO) e interfaces ativas sem descrição (ALERTA): coleta, avaliação, relatório e painel."""
import os
from datetime import datetime

import pytest

from noc_toolkit.core.connection import assert_read_only
from noc_toolkit.core.models import Device, DeviceResult, RunResult, Severity
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.bgp.module import DESC_COMMANDS, BgpHealthModule
from noc_toolkit.modules.bgp.parsers import parse_peer_descriptions
from noc_toolkit.modules.environment.module import EnvironmentHealthModule
from noc_toolkit.modules.environment.parsers import parse_cisco_huawei_interfaces, parse_junos_counters

HW_PEERS = """  Peer            V          AS  MsgRcvd  MsgSent  OutQ  Up/Down       State  PrefRcv
  10.0.0.1        4       65000      100      100     0 0010h00m Established       10
  10.0.0.2        4       65001      100      100     0 0010h00m Established       10
  10.0.0.3        4       65002      100      100     0 0010h00m Established       10
"""
HW_PEERS6 = """  Peer            V          AS  MsgRcvd  MsgSent  OutQ  Up/Down       State  PrefRcv
  2001:DB8::1     4       65000      100      100     0 0010h00m Established       10
"""


def _bgp(dev, outs, settings=None):
    m = BgpHealthModule()
    s = settings or load_settings(None)
    data = m.parse(dev, outs)
    return m, data, m.evaluate(dev, data, s)


def test_commands_and_read_only():
    m, s = BgpHealthModule(), load_settings(None)
    hw = m.commands_for(Device("R", "1.1.1.1", "huawei"), s)
    assert hw[-1] == DESC_COMMANDS["huawei"] and "show running-config | include description" in \
        m.commands_for(Device("C", "1.1.1.2", "cisco_xe"), s)
    assert not any("description" in c for c in m.commands_for(Device("X", "1.1.1.3", "cisco_xr"), s))
    for c in DESC_COMMANDS.values():
        assert_read_only(c)
    s["modules"]["bgp"] = {"check_descriptions": False}
    assert DESC_COMMANDS["huawei"] not in m.commands_for(Device("R", "1.1.1.1", "huawei"), s)


def test_parse_descriptions():
    d = parse_peer_descriptions(" peer 10.0.0.1 description RR 01\n  peer 2001:DB8::1 description \"V6 A\"\n"
                                " neighbor 10.9.9.9 description CLIENTE\n description UPLINK\n")
    assert d == {"10.0.0.1": "RR 01", "2001:db8::1": "V6 A", "10.9.9.9": "CLIENTE"}


def test_bgp_nodesc_info_counts_v4_v6_and_inventory():
    dev = Device("R", "1.1.1.1", "huawei", vars={"bgp": {"expected_peers": [{"address": "10.0.0.3", "description": "INV"}]}})
    _, data, fs = _bgp(dev, {"display bgp peer": HW_PEERS, "display bgp ipv6 peer": HW_PEERS6,
                             DESC_COMMANDS["huawei"]: " peer 10.0.0.1 description RR-01\n"})
    nd = [f for f in fs if f.subject == "Peers sem descrição"]
    assert len(nd) == 1 and nd[0].severity == Severity.INFO
    assert nd[0].message.startswith("2 peer(s) sem descrição (IPv4: 1 · IPv6: 1): 10.0.0.2 AS65001, 2001:DB8::1")
    assert [p.address for p in data["nodesc"]] == ["10.0.0.2", "2001:DB8::1"]       # 10.0.0.3 tem no inventário


def test_bgp_desc_unknown_is_not_evaluated():
    _, data, fs = _bgp(Device("R", "1.1.1.1", "huawei"), {"display bgp peer": HW_PEERS,
                                                         DESC_COMMANDS["huawei"]: "Error: Unrecognized command"})
    assert not data["desc_known"] and not [f for f in fs if f.subject == "Peers sem descrição"]


def test_bgp_summary_meta_and_report(tmp_path):
    from noc_toolkit.cli import main
    main(["bgp", "--demo", "-q", "-o", str(tmp_path)])
    html = next(tmp_path.glob("bgp_health_*.html")).read_text(encoding="utf-8")
    assert '<meta name="noc-counts" content="bgp_nodesc=7;bgp_nodesc_v4=4;bgp_nodesc_v6=3;bgp_nodesc_devices=2">' in html
    assert 'id="sem-descricao">Peers sem descrição' in html and "IPv4 4 · IPv6 3" in html
    assert "Sem verificação de descrição" in html and "PE-XR-01" in html


HW_IF = """GigabitEthernet0/0/1 current state : UP
Line protocol current state : UP
Description:HUAWEI, Quidway Series, GigabitEthernet0/0/1 Interface
    Input: 10 packets, 100 bytes
    Output: 10 packets, 100 bytes
GigabitEthernet0/0/2 current state : UP
Description:UPLINK-CORE
    Input: 10 packets, 100 bytes
    Output: 10 packets, 100 bytes
GigabitEthernet0/0/3 current state : DOWN
Description:
    Input: 0 packets, 0 bytes
    Output: 0 packets, 0 bytes
GigabitEthernet0/0/4 current state : Administratively DOWN
Description:
    Input: 0 packets, 0 bytes
    Output: 0 packets, 0 bytes
Eth-Trunk1 current state : UP
Description:
    Input: 10 packets, 100 bytes
    Output: 10 packets, 100 bytes
Vlanif100 current state : UP
Description:
    Input: 10 packets, 100 bytes
    Output: 10 packets, 100 bytes
GigabitEthernet0/0/2.100 current state : UP
Description:
    Input: 10 packets, 100 bytes
    Output: 10 packets, 100 bytes
"""


def test_parse_interface_descriptions():
    d = {c.interface: (c.oper, c.description) for c in parse_cisco_huawei_interfaces(HW_IF)}
    assert d["GigabitEthernet0/0/1"] == ("up", "") and d["GigabitEthernet0/0/2"] == ("up", "UPLINK-CORE")
    cisco = ("Gi0/1 is up, line protocol is up\n  Description: CLIENTE\n  10 packets input\n  10 packets output\n"
             "Gi0/2 is up, line protocol is up\n  10 packets input\n  10 packets output\n")
    assert [c.description for c in parse_cisco_huawei_interfaces(cisco)] == ["CLIENTE", ""]
    xml = ("<rpc-reply><interface-information><physical-interface><name>xe-0/0/0</name><admin-status>up</admin-status>"
           "<oper-status>up</oper-status><description>CORE</description><traffic-statistics><input-packets>1"
           "</input-packets><output-packets>1</output-packets></traffic-statistics></physical-interface>"
           "<physical-interface><name>xe-0/0/1</name><admin-status>up</admin-status><oper-status>up</oper-status>"
           "<traffic-statistics><input-packets>1</input-packets></traffic-statistics></physical-interface>"
           "</interface-information></rpc-reply>")
    assert [(c.interface, c.description) for c in parse_junos_counters(xml)] == [("xe-0/0/0", "CORE"), ("xe-0/0/1", "")]


def test_env_nodesc_warning_only_active_physical_and_aggregates():
    m, s = EnvironmentHealthModule(), load_settings(None)
    dev = Device("SW", "1.1.1.1", "huawei", series="ne")
    data = m.parse(dev, {"display interface": HW_IF})
    fs = [f for f in m.evaluate(dev, data, s) if f.subject == "Interfaces sem descrição"]
    assert data["nodesc_ifs"] == ["GigabitEthernet0/0/1", "Eth-Trunk1"]           # down, Vlanif e subinterface fora
    assert len(fs) == 1 and fs[0].severity == Severity.WARNING and fs[0].message.startswith("2 interface(s)")
    s["modules"]["environment"] = {"check_descriptions": False}
    data = m.parse(dev, {"display interface": HW_IF})
    assert not [f for f in m.evaluate(dev, data, s) if f.subject == "Interfaces sem descrição"]


def test_env_report_meta(tmp_path):
    from noc_toolkit.cli import main
    main(["environment", "--demo", "-q", "-o", str(tmp_path)])
    html = next(tmp_path.glob("environment_health_*.html")).read_text(encoding="utf-8")
    assert '<meta name="noc-counts" content="if_nodesc=' in html and 'id="sem-descricao">Interfaces ativas sem' in html


def test_panel_cards(tmp_path):
    import subprocess
    from pathlib import Path
    from noc_toolkit.cli import main
    main(["bgp", "--demo", "-q", "-o", str(tmp_path)])
    main(["environment", "--demo", "-q", "-o", str(tmp_path)])
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(["php", "-r", 'include "web/index.php";'], cwd=root, capture_output=True, text=True,
                         env={"NOC_REPORTS_DIR": str(tmp_path), "PATH": os.environ["PATH"]}).stdout
    assert 'data-card="bgp_nodesc"' in out and "Peers BGP sem descrição" in out and "IPv4 4 · IPv6 3" in out
    assert 'data-card="if_nodesc"' in out and "Interfaces ativas sem descrição" in out
    assert '#sem-descricao"' in out and '<span class="pill info">INFO</span>' in out
