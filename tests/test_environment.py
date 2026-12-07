from datetime import datetime
from importlib import resources

import pytest

from noc_toolkit.core.history import HistoryStore
from noc_toolkit.core.models import Device, DeviceResult, RunResult, Severity
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.environment.module import EnvironmentHealthModule
from noc_toolkit.modules.environment.parsers import (kinds_of, norm_status, parse_components,
                                                     parse_counters, parse_optics)

S = resources.files("noc_toolkit.modules.environment") / "samples"


def sample(name):
    return (S / name).read_text(encoding="utf-8")


def comps(platform, name, kinds):
    return {(c.kind, c.name): c for c in parse_components(platform, sample(name), kinds)}


ENV = {"power", "fans", "temperature"}


def test_status_normalization():
    assert [norm_status(x) for x in ("Normal", "Abnormal", "Absent", "NOT PRESENT", "Powered On", "Empty",
                                     "FAULTY", "Minor", "Supply", "Failed", "")] == \
        ["ok", "fail", "absent", "absent", "ok", "absent", "fail", "warning", "ok", "fail", "unknown"]


def test_huawei_components():
    p = comps("huawei", "huawei_ne_power.txt", {"power"})
    assert p[("power", "PWR2")].status == "absent" and p[("power", "PWR1 AC")].status == "ok"
    f = comps("huawei", "huawei_ne_fan.txt", {"fans"})
    assert f[("fans", "FAN slot 18 [2]")].status == "fail" and len(f) == 6
    t = comps("huawei", "huawei_ne_temperature.txt", {"temperature"})
    mpu = t[("temperature", "MPU9")]
    assert (mpu.celsius, mpu.warn_c, mpu.crit_c, mpu.status) == (67, 65, 90, "warning")
    s = comps("huawei", "huawei_s_temperature.txt", {"temperature"})
    assert s[("temperature", "Slot 0 · Sensor 2")].celsius == 44 and s[("temperature", "Slot 0 · Sensor 2")].warn_c == 75
    assert comps("huawei", "huawei_s_fan.txt", {"fans"})[("fans", "0 FAN1")].status == "ok"


def test_juniper_cisco_components():
    j = comps("juniper", "juniper_environment.xml", ENV)
    assert j[("fans", "Fan Tray 1 Fan 2")].status == "fail" and j[("temperature", "FPC 0 XL 0 TSen")].celsius == 61
    assert j[("power", "PEM 1")].status == "ok"
    xr_p = comps("cisco_xr", "cisco_xr_env_power.txt", {"power"})
    assert xr_p[("power", "0/PM1 NCS-1100W-ACFW")].status == "fail" and len(xr_p) == 2
    assert all(c.status == "ok" for c in comps("cisco_xr", "cisco_xr_env_fan.txt", {"fans"}).values())
    xr_t = comps("cisco_xr", "cisco_xr_env_temp.txt", {"temperature"})
    npu = xr_t[("temperature", "0/RP0/CPU0 SENSOR_ASIC_NPU")]
    assert (npu.celsius, npu.warn_c, npu.crit_c) == (97, 95, 110)
    xe = comps("cisco_xe", "cisco_xe_environment.txt", ENV)
    assert xe[("power", "Power Supply 1")].status == "fail"
    assert xe[("temperature", "R0 Temp: CPU Die")].celsius == 87 and not any("Vin" in n for _, n in xe)
    nx = comps("cisco_nxos", "nxos_environment.txt", ENV)
    front = nx[("temperature", "Module 1 · FRONT")]
    assert (front.celsius, front.warn_c, front.crit_c) == (29, 70, 80)
    assert sum(1 for k, _ in nx if k == "power") == 2


def test_datacom_extreme_components():
    dm = comps("datacom", "datacom_environment.txt", ENV)
    assert dm[("power", "PSU2")].status == "fail" and dm[("temperature", "Chassis/slot 1/1 · CPU")].celsius == 52
    ep = comps("extreme_exos", "exos_power.txt", {"power"})
    assert ep[("power", "PowerSupply 2")].status == "absent" and len(ep) == 2
    ef = comps("extreme_exos", "exos_fans.txt", {"fans"})
    assert ef[("fans", "Fan-3")].status == "fail"
    et = comps("extreme_exos", "exos_temperature.txt", {"temperature"})
    sw = next(iter(et.values()))
    assert sw.celsius == 38.5 and sw.crit_c == 67


def test_optics_parsers():
    hw = {o.interface: o for o in parse_optics("huawei", sample("huawei_transceiver_verbose.txt"))}
    assert hw["GigabitEthernet0/3/1"].rx_dbm == -18.92 and hw["GigabitEthernet0/3/1"].th["rx_low_alarm"] == -20
    assert hw["GigabitEthernet0/3/2"].temp_c == 83
    s = {o.interface: o for o in parse_optics("huawei", sample("huawei_s_transceiver.txt"))}
    assert s["GigabitEthernet0/0/26"].no_light
    jn = {o.interface: o for o in parse_optics("juniper", sample("juniper_optics.xml"))}
    assert jn["xe-0/1/1"].no_light and jn["et-0/0/0"].lanes == 4 and jn["et-0/0/0"].rx_dbm == -9.95
    assert jn["xe-0/1/0"].th["rx_low_warn"] == -12 and jn["xe-0/1/0"].th["temp_high_alarm"] == 90
    xe = {o.interface: o for o in parse_optics("cisco_xe", sample("cisco_xe_transceiver.txt"))}
    assert xe["Gi0/0/1"].flags == {"rx": "--"} and xe["Te0/1/0"].temp_c == 45.1
    nx = {o.interface: o for o in parse_optics("cisco_nxos", sample("nxos_transceiver.txt"))}
    assert set(nx) == {"Ethernet1/1", "Ethernet1/2"} and nx["Ethernet1/2"].th["rx_low_warn"] == -9.91
    dm = {o.interface: o for o in parse_optics("datacom", sample("datacom_transceivers.txt"))}
    assert dm["gigabit-ethernet-1/1/2"].rx_dbm == -21.7 and dm["gigabit-ethernet-1/1/2"].temp_c == 40.1
    ex = {o.interface: o for o in parse_optics("extreme_exos", sample("exos_transceiver.txt"))}
    assert ex["50"].flags["rx"] == "LOW ALARM" and ex["50"].th["rx_low_alarm"] == -13.9
    assert ex["49"].th["tx_high_warn"] == -1.0


def test_counter_parsers():
    hw = {c.interface: c for c in parse_counters("huawei", {"x": sample("huawei_ne_interface.txt")})}
    assert hw["GigabitEthernet0/3/1"].crc == 48211 and hw["GigabitEthernet0/3/1"].out_errors == 0
    jn = {c.interface: c for c in parse_counters("juniper", {"x": sample("juniper_counters.xml")})}
    assert jn["xe-0/1/0"].crc == 15230 and jn["xe-0/1/1"].oper == "down"
    xe = {c.interface: c for c in parse_counters("cisco_xe", {"x": sample("cisco_xe_interfaces.txt")})}
    assert xe["GigabitEthernet0/0/1"].crc == 410 and xe["GigabitEthernet0/0/2"].oper == "admin-down"
    assert xe["GigabitEthernet0/0/0"].out_errors == 0                     # zero não cai em outro padrão
    nx = {c.interface: c for c in parse_counters("cisco_nxos", {"x": sample("nxos_interfaces.txt")})}
    assert nx["Ethernet1/2"].crc == 2311 and nx["Ethernet1/2"].in_pkts == 1213402480
    dm = {c.interface: c for c in parse_counters("datacom", {"x": sample("datacom_counters.txt")})}
    assert dm["gigabit-ethernet-1/1/2"].crc == 913 and dm["gigabit-ethernet-1/1/2"].in_errors == 913
    ex = {c.interface: c for c in parse_counters("extreme_exos", {
        "show ports rxerrors no-refresh": sample("exos_rxerrors.txt"),
        "show ports statistics no-refresh": sample("exos_statistics.txt")})}
    assert ex["50"].crc == 5130 and ex["50"].in_errors == 5142 and ex["50"].in_pkts == 312345001


def test_kinds_of():
    assert kinds_of("show environment power") == {"power"}
    assert kinds_of("show environment") == ENV
    assert kinds_of("show chassis environment | display xml") == ENV
    assert kinds_of("display interface transceiver verbose") == {"optics"}
    assert kinds_of("show interfaces diagnostics optics | display xml") == {"optics"}
    assert kinds_of("display interface") == {"errors"}
    assert kinds_of("show ports rxerrors no-refresh") == {"errors"}


def _demo_run(state):
    m = EnvironmentHealthModule()
    s = load_settings(None)
    devices, outputs, _ = m.demo()
    run = RunResult("environment", "x", started_at=datetime(2026, 12, 7, 8, 0))
    for d in devices:
        if d.name in outputs:
            dr = DeviceResult(d, reachable=True)
            dr.data = m.parse(d, outputs[d.name])
            dr.findings = m.evaluate(d, dr.data, s)
            run.results.append(dr)
    m.post_run(run, s, state)
    return m, run


def test_demo_rules():
    m, run = _demo_run(EnvironmentHealthModule().demo_state(datetime(2026, 12, 7, 8, 0)))
    f = {(x.device, x.subject): x for x in run.findings}
    assert f[("CORE-HW-01", "Ventilador FAN slot 18 [2]")].severity == Severity.CRITICAL
    assert f[("CORE-HW-01", "Fonte PWR2")].severity == Severity.WARNING
    assert f[("CORE-HW-01", "Óptico GigabitEthernet0/3/2")].severity == Severity.CRITICAL      # temperatura
    assert "margem" in f[("CORE-HW-01", "Óptico GigabitEthernet0/3/1")].message
    assert f[("CORE-HW-01", "Interface GigabitEthernet0/3/1")].severity == Severity.CRITICAL   # 1.211 CRCs
    assert f[("PE-XR-01", "Fonte 0/PM1 NCS-1100W-ACFW")].severity == Severity.CRITICAL
    assert f[("PE-XR-01", "Temperatura 0/RP0/CPU0 SENSOR_ASIC_NPU")].severity == Severity.WARNING
    xr = f[("PE-XR-01", "Interface TenGigE0/0/0/7")]
    assert "6.000 CRCs" in xr.message and "taxa de erros" in xr.message
    assert f[("PE-CSC-01", "Óptico Gi0/0/1")].severity == Severity.CRITICAL
    assert f[("PE-CSC-01", "Interface GigabitEthernet0/0/1")].severity == Severity.INFO        # só acumulado
    assert f[("AGG-HW-S-01", "Interface GigabitEthernet0/0/25")].severity == Severity.INFO     # contador zerado
    assert f[("AGG-EX-01", "Óptico 50")].severity == Severity.CRITICAL
    assert not any("Bundle-Ether" in x.subject or "ae1" in x.subject for x in run.findings)    # agregados fora
    assert ("DC-NX-01", "Interface Ethernet1/2") not in f                                      # CRC parado


def test_counter_state_roundtrip(tmp_path):
    state = {}
    _demo_run(state)                                     # 1ª execução: só acumulado, grava base
    assert "CORE-JN-01" in state["counters"]
    state["counters"]["CORE-JN-01"]["ts"] = "2026-12-07T07:00:00"
    state["counters"]["CORE-JN-01"]["ifs"]["xe-0/1/2"]["crc"] = 0
    m, run = _demo_run(state)
    jn = next(r for r in run.results if r.device.name == "CORE-JN-01")
    xe = next(c for c in jn.data["counters"] if c.interface == "xe-0/1/2")
    assert not xe.cumulative and xe.d_crc == 0 and xe.interval_s == 3600
    store = HistoryStore(tmp_path / "history.json")
    store.module_state("environment").update(state)
    store.save()
    assert HistoryStore(tmp_path / "history.json").module_state("environment")["counters"]


def test_thresholds_and_ignores():
    m = EnvironmentHealthModule()
    s = load_settings(None)
    s.setdefault("modules", {})["environment"] = {"ignore_components": ["PWR2"], "absent_severity": "info",
                                                  "no_light_severity": "critical"}
    dev = Device("R", "1.1.1.1", "huawei", series="s", vars={"environment": {"rx_margin_db": 0}})
    data = m.parse(dev, {"display power": sample("huawei_ne_power.txt"),
                         "display transceiver verbose": sample("huawei_s_transceiver.txt")})
    found = {(x.subject, x.severity) for x in m.evaluate(dev, data, s)}
    assert not any("PWR2" in sub for sub, _ in found)
    assert ("Óptico GigabitEthernet0/0/26", Severity.CRITICAL) in found


def test_commands_by_series_and_checks():
    m = EnvironmentHealthModule()
    s = load_settings(None)
    s.setdefault("modules", {})["environment"] = {"checks": ["optics"]}
    assert m.commands_for(Device("S", "1", "huawei", series="s"), s) == ["display transceiver verbose"]
    assert m.commands_for(Device("N", "1", "huawei", series="ne"), s) == ["display interface transceiver verbose"]
    s["modules"]["environment"] = {"checks": ["power", "fans"]}
    assert m.commands_for(Device("J", "1", "juniper"), s) == ["show chassis environment | display xml"]
    assert m.commands_for(Device("X", "1", "cisco_xr"), s) == ["show environment power", "show environment fan"]


@pytest.mark.parametrize("cmd", ["show interfaces diagnostics optics | display xml", "display temperature all",
                                 "show ports rxerrors no-refresh", "show interface transceiver details",
                                 "show environment | nomore"])
def test_environment_commands_allowed(cmd):
    from noc_toolkit.core.connection import assert_read_only
    assert_read_only(cmd)


def test_environment_cli_demo(tmp_path):
    from noc_toolkit.cli import main
    assert main(["environment", "--demo", "-q", "-o", str(tmp_path)]) == 2
    html = next(tmp_path.glob("environment_health_*_DEMO.html")).read_text()
    assert "Ópticos fora da faixa" in html and "Interfaces com erros e CRC" in html and "AGG-EX-01" in html
