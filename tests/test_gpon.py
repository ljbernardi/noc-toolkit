from importlib import resources

import pytest

from noc_toolkit.core.inventory import resolve_platform
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.gpon.module import GponHealthModule, expand, expand_ports, template_regex
from noc_toolkit.modules.gpon.parsers import build_pons, norm_state, parse_output, ports_in

S = resources.files("noc_toolkit.modules.gpon") / "samples"


def sample(name):
    return (S / name).read_text(encoding="utf-8")


def by_key(onus):
    return {o.key: o for o in onus}


def test_state_normalization():
    assert [norm_state(x) for x in ("online", "working", "LOS", "DyingGasp", "dying-gasp", "DGi", "offline", "dn",
                                    "Down", "up", "syncMib", "deactivated", "")] == \
        ["online", "online", "los", "dying_gasp", "dying_gasp", "dying_gasp", "offline", "offline", "offline",
         "online", "offline", "disabled", "unknown"]


def test_huawei():
    allx = by_key(parse_output("huawei", "display ont info 0 all", sample("huawei_ont_info_all.txt")))
    assert len(allx) == 27 and allx["0/1/1:0"].state == "offline" and allx["0/1/0:0"].name == "CLIENTE-0000"
    s1 = by_key(parse_output("huawei", "display ont info summary 0/1/1", sample("huawei_summary_0_1_1.txt")))
    assert s1["0/1/1:3"].state == "los" and s1["0/1/1:3"].last_down.startswith("2026-12-07")
    s0 = by_key(parse_output("huawei", "display ont info summary 0/1/0", sample("huawei_summary_0_1_0.txt")))
    assert s0["0/1/0:3"].state == "dying_gasp" and s0["0/1/0:7"].rx_dbm == -27.62 and s0["0/1/0:0"].tx_dbm == 2.01
    assert ports_in(sample("huawei_ont_info_all.txt"), "huawei") == ["0/1/0", "0/1/1", "0/1/3"]


def test_zte():
    st = by_key(parse_output("zte", "show gpon onu state", sample("zte_c300_onu_state.txt")))
    assert st["1/2/1:9"].state == "los" and st["1/2/2:2"].state == "dying_gasp" and st["1/2/1:1"].state == "online"
    rx = by_key(parse_output("zte", "show pon power onu-rx gpon-olt_1/2/1", sample("zte_c300_onu_rx_1_2_1.txt")))
    assert rx["1/2/1:5"].rx_dbm == -29.31 and rx["1/2/1:9"].rx_dbm is None
    olt = by_key(parse_output("zte", "show pon power olt-rx gpon-olt_1/2/1", sample("zte_c300_olt_rx_1_2_1.txt")))
    assert olt["1/2/1:5"].olt_rx_dbm is not None and olt["1/2/1:5"].rx_dbm is None
    c600 = by_key(parse_output("zte", "show pon power onu-rx gpon_olt-1/1/1", sample("zte_c600_onu_rx_1_1_1.txt")))
    assert len(c600) == 8 and all(o.port == "1/1/1" for o in c600.values())
    assert ports_in(sample("zte_c600_onu_state.txt"), "zte") == ["1/1/1"]


def test_nokia():
    st = by_key(parse_output("nokia", "show equipment ont status pon", sample("nokia_ont_status.txt")))
    assert st["1/1/1/2:1"].state == "offline" and st["1/1/1/2:2"].olt_rx_dbm is not None
    assert st["1/1/1/1:1"].sn.startswith("ALCLB") and st["1/1/1/1:1"].name == "CLI-101"
    op = by_key(parse_output("nokia", "show equipment ont optics", sample("nokia_ont_optics.txt")))
    assert op["1/1/1/1:2"].rx_dbm == -6.42 and op["1/1/1/2:1"].rx_dbm is None


def test_fiberhome_datacom_generic():
    fh = by_key(parse_output("fiberhome", "show authorization slot all link all", sample("fiberhome_authorization.txt")))
    assert fh["11/1:3"].state == "dying_gasp" and fh["11/2:1"].state == "los" and fh["11/1:1"].sn == "FHTT11110001"
    fo = by_key(parse_output("fiberhome", "x", sample("fiberhome_optical_11_1.txt"), "11/1"))
    assert fo["11/1:6"].rx_dbm == -26.8 and fo["11/1:1"].olt_rx_dbm is not None
    dm = by_key(parse_output("datacom", "x", sample("datacom_onu_1_1_2.txt"), "1/1/2"))
    assert dm["1/1/2:2"].state == "offline" and dm["1/1/2:1"].sn == "DACM1120001" and dm["1/1/2:1"].name
    do = by_key(parse_output("datacom", "x", sample("datacom_optical_1_1_1.txt"), "1/1/1"))
    assert do["1/1/1:4"].rx_dbm == -27.9
    assert ports_in(sample("datacom_gpon_brief.txt"), "datacom") == ["1/1/1", "1/1/2"]


def test_templates_and_ports():
    assert expand("show onu optical-info slot {slot} link {pon}", "11/2") == "show onu optical-info slot 11 link 2"
    assert expand("display ont info summary {port}", "0/1/3") == "display ont info summary 0/1/3"
    m = template_regex("show pon power onu-rx gpon-olt_{port}").match("show pon power onu-rx gpon-olt_1/2/1")
    assert m["port"] == "1/2/1"
    assert expand_ports(["0/1/0-2", "0/2/1", "0/1/1"]) == ["0/1/0", "0/1/1", "0/1/2", "0/2/1"]


def test_platform_aliases():
    assert resolve_platform("huawei_olt") == ("huawei", "olt")
    assert resolve_platform("zte_c600") == ("zte", "c600")
    assert resolve_platform("fiberhome_an5000") == ("fiberhome", "an5000")
    assert resolve_platform("isam") == ("nokia", "")


def test_supports():
    from noc_toolkit.modules import REGISTRY
    olt = Device("O", "1", "huawei", series="olt")
    assert REGISTRY["gpon"].supports(olt) and not REGISTRY["system"].supports(olt)
    assert not REGISTRY["gpon"].supports(Device("R", "1", "huawei", series="ne"))
    assert REGISTRY["gpon"].supports(Device("Z", "1", "zte")) and not REGISTRY["bgp"].supports(Device("Z", "1", "zte"))
    assert not REGISTRY["gpon"].supports(Device("SW", "1", "datacom")) and REGISTRY["gpon"].supports(Device("O", "1", "datacom", series="olt"))


def test_commands_two_rounds():
    m = GponHealthModule()
    s = load_settings(None)
    hw = Device("O", "1", "huawei", series="olt")
    assert m.commands_for(hw, s) == ["display ont info 0 all"]
    fu = m.followup_commands(hw, {"display ont info 0 all": sample("huawei_ont_info_all.txt")}, s)
    assert fu == [f"display ont info summary 0/1/{p}" for p in (0, 1, 3)]
    s["modules"] = {"gpon": {"max_ports": 1}}
    assert len(m.followup_commands(hw, {"display ont info 0 all": sample("huawei_ont_info_all.txt")}, s)) == 1
    dm = Device("D", "1", "datacom", series="olt", vars={"gpon": {"ports": ["1/1/1-2"]}})
    s["modules"] = {}
    cmds = m.commands_for(dm, s)
    assert "show interface gpon 1/1/2 onu | nomore" in cmds and "show interface gpon brief | nomore" not in cmds
    assert m.followup_commands(dm, {}, s) == []
    s["modules"] = {"gpon": {"checks": ["signal"]}}
    assert m.commands_for(Device("N", "1", "nokia"), s) == ["show equipment ont optics"]


def _demo():
    m = GponHealthModule()
    s = load_settings(None)
    devices, outputs, _ = m.demo()
    res = {}
    for d in devices:
        if d.name in outputs:
            cmds = m.commands_for(d, s)
            cmds += m.followup_commands(d, {c: outputs[d.name][c] for c in cmds}, s)
            data = m.parse(d, {c: outputs[d.name][c] for c in cmds})
            res[d.name] = (data, m.evaluate(d, data, s))
    return m, res


def test_demo_rules():
    _, res = _demo()
    f = {(n, x.subject): x for n, (_, fs) in res.items() for x in fs}
    cut = [x for (n, sub), x in f.items() if n == "OLT-HW-01" and sub == "PON 0/1/1"]
    assert cut[0].severity == Severity.CRITICAL and "nenhuma ONU online" in cut[0].message
    assert "generalizado" in f[("OLT-HW-01", "PON 0/1/3")].message
    zte = [x for (n, sub), x in f.items() if n == "OLT-ZTE-01" and sub == "PON 1/2/2"]
    msgs = " ".join(x.message for (n, sub), x in f.items() if n == "OLT-ZTE-01")
    assert "falta de energia" in msgs or zte
    assert "saturação" in " ".join(o.issues[0][1] for o in res["OLT-NOK-01"][0]["onus"] if o.issues)
    assert not res["OLT-ZTE-02"][1]                                   # OLT saudável
    assert f[("OLT-FH-01", "PON 11/2")].severity == Severity.CRITICAL
    assert ("OLT-DM-01", "PON 1/1/1") in f


def test_thresholds_ignore_and_metrics():
    m = GponHealthModule()
    s = load_settings(None)
    d = Device("O", "1", "huawei", series="olt", vars={"gpon": {"ignore_ports": ["0/1/1"], "onu_rx_warning": -30,
                                                                "onu_rx_critical": -32}})
    out = {"display ont info 0 all": sample("huawei_ont_info_all.txt"),
           "display ont info summary 0/1/3": sample("huawei_summary_0_1_3.txt")}
    data = m.parse(d, out)
    fs = m.evaluate(d, data, s)
    assert not any("0/1/1" in x.subject for x in fs) and not any("0/1/3" in x.subject for x in fs)
    from noc_toolkit.core.models import DeviceResult
    dr = DeviceResult(d, reachable=True)
    dr.data = data
    met = m.metrics(dr)
    assert "PON 0/1/3" in met["optics"] and met["onus_total"] == len(data["onus"])


def test_build_pons():
    onus = parse_output("zte", "show gpon onu state", sample("zte_c300_onu_state.txt"))
    pons = {p.port: p for p in build_pons(onus)}
    assert pons["1/2/2"].dying_gasp == 6 and pons["1/2/2"].online == 4 and pons["1/2/2"].offline_pct == 60


@pytest.mark.parametrize("cmd", ["display ont info 0 all", "display ont info summary 0/1/0",
                                 "show pon power onu-rx gpon-olt_1/2/1", "show pon power onu-rx gpon_olt-1/1/1",
                                 "show equipment ont status pon", "show authorization slot all link all",
                                 "show onu optical-info slot 11 link 1", "show interface gpon 1/1/1 onu | nomore"])
def test_gpon_commands_allowed(cmd):
    from noc_toolkit.core.connection import assert_read_only
    assert_read_only(cmd)


def test_gpon_cli_demo(tmp_path):
    from noc_toolkit.cli import main
    assert main(["gpon", "--demo", "-q", "-o", str(tmp_path)]) == 2
    html = next(tmp_path.glob("gpon_health_*_DEMO.html")).read_text()
    assert "PONs sem ONU online" in html and "OLT-FH-01" in html and "dying-gasp" in html
