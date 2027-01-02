from datetime import datetime
from importlib import resources

from noc_toolkit.core.inventory import load_inventory
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.yamledit import MergeReport, edit_inventory
from noc_toolkit.modules.ospf_mpls.discovery import apply_to_device, discover
from noc_toolkit.modules.ospf_mpls.module import OspfMplsHealthModule
from noc_toolkit.modules.ospf_mpls.srte_evpn import parse_evpn, parse_srte

SAMPLES = resources.files("noc_toolkit.modules.ospf_mpls") / "samples"
NOW = datetime(2026, 12, 6, 22, 0, 0)


def sample(name):
    return OspfMplsHealthModule.render_sample((SAMPLES / name).read_text(encoding="utf-8"), NOW)


def test_srte_formats():
    xr = parse_srte("cisco_xr", sample("cisco_xr_srte_policy.txt"))
    assert [(p.key, p.color, p.endpoint, p.state, p.active_preference, p.best_preference) for p in xr] == [
        ("srte_c_100_ep_10.255.0.1", "100", "10.255.0.1", "UP", 100, 200),
        ("srte_c_200_ep_10.255.0.2", "200", "10.255.0.2", "UP", 100, 100)]
    assert xr[0].uptime_seconds == 3 * 604800 + 2 * 86400
    xe = parse_srte("cisco_xe", sample("cisco_ios_srte_policy.txt"))
    assert [(p.key, p.color, p.endpoint, p.state, p.active_preference) for p in xe] == [
        ("POL-CSC-PEXR", "100", "10.255.0.31", "UP", 10)]
    down = parse_srte("cisco_xe", "Name: X (Color: 10 End-point: 6.6.6.6)\n Status:\n  Admin: up, Operational: down "
                                  "for 04:40:59 (since 07-19 02:03:51.590)\n")
    assert down[0].state == "DOWN" and down[0].uptime_seconds is None
    hw = parse_srte("huawei", sample("huawei_srte_policy.txt"))
    assert [(p.key, p.endpoint, p.color, p.state) for p in hw] == [("POL-PEXR-GOLD", "10.255.0.31", "100", "UP"),
                                                                  ("POL-PECSC-GOLD", "10.255.0.21", "100", "DOWN")]
    jn = parse_srte("juniper", sample("juniper_srte_lsp.txt"))
    assert [(p.key, p.endpoint, p.color, p.state) for p in jn] == [("SRTE-JN-PEXR", "10.255.0.31", "100", "UP"),
                                                                  ("SRTE-JN-PECSC", "10.255.0.21", "100", "DOWN")]


def test_evpn_formats():
    jn = parse_evpn("juniper", sample("juniper_evpn_instance.txt"))
    e = jn[0]
    assert (e.name, e.state, e.intf_total, e.intf_up, e.macs_local, e.macs_remote, e.down_interfaces) == (
        "EVPN-CLIENTE-X", "DEGRADED", 2, 1, 12, 31, ["ae2.700"])
    assert parse_evpn("juniper", sample("juniper_qfx_evpn_instance.txt"))[0].state == "UP"
    xr = parse_evpn("cisco_xr", sample("cisco_xr_bgp_evpn_summary.txt"))
    assert [(i.kind, i.name, i.state) for i in xr] == [("bgp", "10.255.0.2", "UP"), ("bgp", "10.255.0.3", "DOWN")]
    hw = parse_evpn("huawei", sample("huawei_bgp_evpn_peer.txt"))
    assert [i.state for i in hw] == ["UP", "UP"]


def _demo_data(name):
    from noc_toolkit.commands.common import _demo_session_factory
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.runner import run_module
    from noc_toolkit.core.settings import load_settings
    m = OspfMplsHealthModule()
    devices, outputs, unreachable = m.demo()
    devices = [d for d in devices if d.name == name]
    run = run_module(m, devices, {"default": Credential("default", "demo")}, load_settings(None),
                     _demo_session_factory(outputs, unreachable), 1, quiet=True)
    return m, run.results[0]


def test_srte_evpn_rules_in_demo():
    _, r = _demo_data("PE-XR-01")
    msgs = [(f.severity, f.subject, f.message) for f in r.findings]
    assert any(s == Severity.WARNING and "srte_c_100" in subj and "maior preferência" in m for s, subj, m in msgs)
    assert any(s == Severity.CRITICAL and subj == "EVPN BGP 10.255.0.3" for s, subj, m in msgs)
    _, r = _demo_data("CORE-JN-01")
    assert any("degradada" in f.message and "ae2.700" in f.message for f in r.findings)


INVENTORY = """# inventário
devices:
  - name: PE-XR-01
    host: 10.255.0.31
    platform: cisco_xr
    ospf:
      expected_neighbors:
        - router_id: 10.255.0.2
          description: CORE-JN-01     # manual
          interface: TenGigE0/0/0/0
        - router_id: 10.255.0.200    # removido da rede
    te:
      expected_lsps: [tunnel-te100]
"""


def test_discover_write_and_reuse(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text(INVENTORY)
    m, r = _demo_data("PE-XR-01")
    found = discover(r.data, 30, today="2026-12-06")
    assert {e["router_id"] for e in found["ospf"]} == {"10.255.0.2", "10.255.0.61"}
    assert {e["system_id"] for e in found["isis"]} == {"CORE-JN-01", "AGG-EX-01"}
    assert {e["name"] for e in found["srte"]} == {"srte_c_100_ep_10.255.0.1", "srte_c_200_ep_10.255.0.2"}
    assert {e["name"] for e in found["l2vpn"]} == {"CLIENTES/VPLS-CLIENTE-A", "CLIENTES/CLI-100", "CLIENTES/CLI-301"}

    def mutate(data):
        rep = MergeReport("PE-XR-01")
        apply_to_device(data["devices"][0], found, rep)
        return rep

    rep, backup, text = edit_inventory(inv, mutate)
    assert backup.exists() and "# manual" in text and "# removido da rede" in text
    assert "OSPF 10.255.0.200" in rep.not_found
    assert text.count("router_id: 10.255.0.2\n") == 1                      # não duplica
    dev = load_inventory(inv)[0]
    exp = {e["router_id"]: e for e in dev.vars["ospf"]["expected_neighbors"]}
    assert exp["10.255.0.2"]["description"] == "CORE-JN-01"                # manual preservado
    assert exp["10.255.0.61"]["status"] == "enabled"
    assert [e if isinstance(e, str) else e["name"] for e in dev.vars["te"]["expected_lsps"]] == \
        ["tunnel-te100", "tunnel-te101"]

    # health check com as listas descobertas: nada "esperado ausente", exceto o que realmente sumiu
    m.commands_for(dev, {})
    findings = m.evaluate(dev, m.parse(dev, r.raw_outputs), {})
    missing = [f.subject for f in findings if "esperad" in f.message]
    assert missing == ["OSPF 10.255.0.200"]

    # segunda execução: idempotente
    rep2, _, _ = edit_inventory(inv, mutate, backup=False)
    assert rep2.added == []


def test_disabled_entries_do_not_alarm():
    m = OspfMplsHealthModule()
    dev = Device("x", "1.1.1.1", "cisco_xr", vars={"features": ["srte", "evpn", "rsvp"],
                                                    "srte": {"expected_policies": [{"name": "GONE", "status": "disabled"}]},
                                                    "evpn": {"expected_instances": ["EVI-GONE"]},
                                                    "te": {"expected_lsps": [{"name": "T9", "status": "disabled"}]}})
    m.commands_for(dev, {})
    f = m.evaluate(dev, m.parse(dev, {}), {})
    assert [x.subject for x in f] == ["EVPN EVI-GONE"]
