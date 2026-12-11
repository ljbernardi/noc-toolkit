"""Plano de gerência (system): Telnet/HTTP/HTTPS = CRÍTICO, SSH/SNMP sem ACL = ALERTA; ajuste por equipamento."""
from noc_toolkit.core import mgmtplane, overrides
from noc_toolkit.core.connection import assert_read_only
from noc_toolkit.core.models import Device, Finding, Severity

HW = Device("SW", "10.0.0.1", "huawei")
CS = Device("RT", "10.0.0.2", "cisco_xe")
JN = Device("MX", "10.0.0.3", "juniper")


def _out(dev, *texts):
    return dict(zip(mgmtplane.commands(dev), texts))


def test_commands_are_read_only():
    for cmds in mgmtplane.COMMANDS.values():
        for c in cmds:
            assert_read_only(c)


def test_huawei_bad_box():
    info = mgmtplane.parse(HW, _out(HW, "user-interface vty 0 4\n protocol inbound all\n", "", " telnet server enable\n",
                                    " http server enable\n http secure-server enable\n",
                                    "snmp-agent\nsnmp-agent community read cipher %^%#SEGREDO%^%#\n"))
    assert info["telnet"] and info["http"] and info["https"] and info["ssh_acl"] is False and info["snmp_acl"] is False
    f = {x.code: x for x in mgmtplane.findings(HW, info)}
    assert f["mgmt.telnet"].severity is Severity.CRITICAL and f["mgmt.http"].severity is Severity.CRITICAL
    assert f["mgmt.https"].severity is Severity.CRITICAL
    assert f["mgmt.ssh_acl"].severity is Severity.WARNING and f["mgmt.snmp_acl"].severity is Severity.WARNING
    assert "SEGREDO" not in str(info)


def test_huawei_good_box():
    info = mgmtplane.parse(HW, _out(HW, "user-interface vty 0 4\n acl 2000 inbound\n protocol inbound ssh\n",
                                    " ssh server acl 2000\n", " undo telnet server enable\n", " undo http server enable\n",
                                    "snmp-agent\nsnmp-agent community read cipher %^%#X%^%# acl 2001\n"))
    assert mgmtplane.findings(HW, info) == []


def test_cisco():
    info = mgmtplane.parse(CS, _out(CS, "line vty 0 4\n access-class 10 in\n transport input ssh telnet\nline vty 5 15\n"
                                        " transport input ssh\n", "no ip http server\nip http secure-server\n",
                                    "snmp-server community publica RO\nsnmp-server community priv RW 20\n"))
    assert info["telnet"] and not info["http"] and info["https"]
    assert info["ssh_acl"] is False                      # vty 5 15 sem access-class
    assert info["snmp_acl"] is False and "publica" not in str(info) and "priv" not in str(info)
    codes = {x.code for x in mgmtplane.findings(CS, info)}
    assert codes == {"mgmt.telnet", "mgmt.https", "mgmt.ssh_acl", "mgmt.snmp_acl"}
    info2 = mgmtplane.parse(CS, _out(CS, "line vty 0 4\n access-class 10 in\n", "", "snmp-server community x RO 10\n"))
    f = mgmtplane.findings(CS, info2)
    assert [(x.code, x.severity) for x in f] == [("mgmt.telnet", Severity.WARNING)]   # sem transport input


def test_juniper():
    info = mgmtplane.parse(JN, _out(JN, "set system services ssh\nset system services telnet\n"
                                        "set system services web-management http\n", "",
                                    "set snmp community segredo authorization read-only\n"))
    assert info["telnet"] and info["http"] and not info["https"] and info["ssh_acl"] is False
    assert info["snmp_acl"] is False and "segredo" not in str(info)
    info = mgmtplane.parse(JN, _out(JN, "set system services ssh\n",
                                    "set interfaces lo0 unit 0 family inet filter input PROTEGE\n", ""))
    assert mgmtplane.findings(JN, info) == []


def test_unknown_and_applies():
    info = mgmtplane.parse(HW, {c: "Error: Unrecognized command" for c in mgmtplane.commands(HW)})
    assert info["status"] == "unknown" and mgmtplane.findings(HW, info)[0].severity is Severity.INFO
    s = {"modules": {"system": {}}}
    assert mgmtplane.applies(HW, s, "system") and not mgmtplane.applies(HW, s, "bgp")
    assert not mgmtplane.applies(Device("X", "1", "datacom"), s, "system")
    assert not mgmtplane.applies(HW, {"modules": {"system": {"check_management": False}}}, "system")


def test_overrides_by_code_and_subject():
    f = [Finding(Severity.CRITICAL, "SW", "HTTPS", "https ligado", code="mgmt.https"),
         Finding(Severity.WARNING, "SW", "GE0/0/1", "erros"),
         Finding(Severity.WARNING, "SW", "ACL de SNMP", "sem acl", code="mgmt.snmp_acl")]
    overrides.apply(f, {"severity_overrides": {"mgmt.https": "warning", "GE0/0/1": "critical",
                                               "mgmt.snmp_acl": "ok", "x": "invalido"}})
    assert [x.severity for x in f] == [Severity.WARNING, Severity.CRITICAL, Severity.OK]
    assert "ajustada no inventário: CRÍTICO → ALERTA" in f[0].message


def test_runner_keeps_mgmt_out_of_raw(monkeypatch):
    from noc_toolkit.core import runner
    from noc_toolkit.modules.system.module import SystemHealthModule

    class S:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return None

        def run(self, cmd):
            if cmd.endswith("include snmp-agent"):
                return "snmp-agent community read cipher %^%#SEGREDO%^%#\n"
            if cmd.endswith("include telnet"):
                return " telnet server enable\n"
            return ""
    dev = Device("SW", "10.0.0.1", "huawei", vars={"severity_overrides": {"mgmt.telnet": "info"}})
    settings = {"general": {"check_saved_config": False}, "modules": {"system": {"checks": ["cpu"]}}, "ssh": {}}
    dr = runner.run_device(SystemHealthModule(), dev, type("C", (), {"profile": "default"})(), settings, S)
    assert not any("snmp-agent" in c for c in dr.raw_outputs) and "SEGREDO" not in str(dr.raw_outputs)
    t = [x for x in dr.findings if x.code == "mgmt.telnet"][0]
    assert t.severity is Severity.INFO and "CRÍTICO → INFO" in t.message
