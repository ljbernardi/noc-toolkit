import argparse
from datetime import datetime
from importlib import resources

import pytest

from noc_toolkit.core.connection import UnsafeCommandError, assert_read_only
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.system.module import SystemHealthModule
from noc_toolkit.modules.system.parsers import (command_error, kinds_of, parse_alarms, parse_cpu, parse_disk,
                                                parse_logs, parse_memory)

S = resources.files("noc_toolkit.modules.system") / "samples"
REF = datetime(2026, 12, 6, 10, 0)


def sample(name):
    return (S / name).read_text(encoding="utf-8")


def test_cpu_parsers():
    assert parse_cpu("huawei", sample("huawei_cpu.txt"))[0].used_pct == 34
    assert parse_cpu("cisco_xe", sample("cisco_xe_cpu.txt"))[0].used_pct == 12
    assert parse_cpu("cisco_xr", sample("cisco_xr_cpu.txt"))[0].used_pct == 92
    assert parse_cpu("cisco_nxos", sample("nxos_resources.txt"))[0].used_pct == 6.5
    assert parse_cpu("datacom", sample("datacom_cpu.txt"))[0].used_pct == 23.1
    junos = parse_cpu("juniper", sample("juniper_re.xml"))
    assert [(r.component, r.used_pct) for r in junos] == [("RE0 (master)", 8), ("RE1 (backup)", 1)]


def test_memory_parsers():
    assert parse_memory("huawei", sample("huawei_memory.txt"))[0].used_pct == 62
    assert parse_memory("cisco_xe", sample("cisco_xe_memory.txt"))[0].used_pct == 21
    xr = parse_memory("cisco_xr", sample("cisco_xr_memory.txt"))[0]
    assert xr.component == "0/RSP0/CPU0" and xr.used_pct == pytest.approx(73.9, abs=0.1)
    assert parse_memory("cisco_nxos", sample("nxos_resources.txt"))[0].used_pct == 56
    assert parse_memory("datacom", sample("datacom_memory.txt"))[0].used_pct == 81
    assert parse_memory("juniper", sample("juniper_re.xml"))[0].used_pct == 58


def test_disk_parsers():
    assert [(r.component, r.used_pct) for r in parse_disk("huawei", sample("huawei_dir.txt"))] == [("cfcard:", 86)]
    assert parse_disk("huawei", sample("huawei_s_dir.txt"))[0].used_pct == 40
    junos = {r.component: r.used_pct for r in parse_disk("juniper", sample("juniper_storage.xml"))}
    assert junos == {"/.mount": 30, "/.mount/var": 91, "/.mount/tmp": 0}      # pacotes read-only fora
    xe = {r.component: r.used_pct for r in parse_disk("cisco_xe", sample("cisco_xe_filesystems.txt"))}
    assert xe["bootflash:"] == 63 and "nvram:" not in xe
    assert parse_disk("cisco_xr", sample("cisco_xr_filesystem.txt"))[0].component == "disk0:"
    assert parse_disk("cisco_nxos", sample("nxos_dir.txt"))[0].used_pct == pytest.approx(81.8, abs=0.1)


def test_log_parsers():
    hw = parse_logs("huawei", sample("huawei_logbuffer.txt"), REF)
    power = next(e for e in hw if "hwPowerRemove" in e.tag)
    assert power.severity == 2 and power.timestamp == datetime(2026, 12, 6, 3, 2, 18)
    xe = parse_logs("cisco_xe", sample("cisco_xe_logging.txt"), REF)
    assert xe[0].tag == "SYS-RESTART" and xe[0].severity == 5
    xr = parse_logs("cisco_xr", sample("cisco_xr_logging.txt"), REF)
    assert sum(1 for e in xr if e.tag == "PKT_INFRA-LINK-UPDOWN") == 24
    jn = parse_logs("juniper", sample("juniper_messages.txt"), REF)
    fan = next(e for e in jn if e.tag == "CHASSISD_FAN_FAILED")
    assert fan.severity == 2 and fan.heuristic
    assert next(e for e in jn if e.tag == "RPD_OSPF_NBRDOWN").severity == 3
    dm = parse_logs("datacom", sample("datacom_log.txt"), REF)
    assert [e.severity for e in dm][:3] == [5, 4, 3] and dm[1].tag == "gpon" and not dm[1].heuristic
    nx = parse_logs("cisco_nxos", sample("nxos_logging.txt"), REF)
    assert nx[2].tag == "PLATFORM-PFM_FAN_SPEED_HIGH" and nx[2].timestamp.year == 2026


def test_log_year_rollover():
    e = parse_logs("juniper", "Dec 31 23:59:00  R1 rpd[1]: RPD_X: neighbor down\n", datetime(2027, 1, 1, 0, 5))
    assert e[0].timestamp.year == 2026


def test_alarm_parsers():
    hw, ok = parse_alarms(sample("huawei_alarm.txt"))
    assert ok and [a.severity_text for a in hw] == ["Major", "Minor"]
    assert hw[0].description.startswith("The power module was removed") and hw[0].level == Severity.CRITICAL
    xr, _ = parse_alarms(sample("cisco_xr_alarms.txt"))
    assert xr[0].description == "Power Module Error (PM_VIN_VOLT_OOR)"
    xe, _ = parse_alarms(sample("cisco_xe_alarms.txt"))
    assert len(xe) == 1 and xe[0].level == Severity.WARNING
    jn, _ = parse_alarms(sample("juniper_chassis_alarms.txt"))
    assert jn[0].description == "Fan Tray 1 Fan 2 Failure"
    for empty in ("No alarms currently active\n", "Info: No alarm.\n"):
        a, ok = parse_alarms(empty)
        assert a == [] and ok


def test_kinds_and_errors():
    assert kinds_of("show chassis routing-engine | display xml") == {"cpu", "memory"}
    assert kinds_of("show log messages | last 300") == {"logs"}
    assert kinds_of("show chassis alarms") == {"alarms"}
    assert kinds_of("dir bootflash:") == {"disk"}
    assert command_error("              ^\n% Invalid input detected at '^' marker.")
    assert command_error(sample("cisco_xe_logging.txt")) is None


@pytest.mark.parametrize("cmd", ["display cpu-usage", "dir", "dir bootflash:", "show log messages | last 300",
                                 "show log messages | last 300 | no-more",
                                 "show processes cpu | include CPU utilization", "show log | nomore"])
def test_system_commands_allowed(cmd):
    assert_read_only(cmd)


@pytest.mark.parametrize("cmd", ["show run | redirect flash:x", "show log | save /tmp/x", "show x | tee y",
                                 "dir; delete flash:x", "delete flash:x", "show x | include a | append b"])
def test_pipes_blocked(cmd):
    with pytest.raises(UnsafeCommandError):
        assert_read_only(cmd)


def _demo():
    m = SystemHealthModule()
    s = load_settings(None)
    m.configure(argparse.Namespace(check=None, hours=None, demo=True), s)
    devices, outputs, _ = m.demo()
    res = {}
    for d in devices:
        if d.name in outputs:
            data = m.parse(d, outputs[d.name])
            res[d.name] = (data, m.evaluate(d, data, s))
    return m, s, res


def test_demo_evaluation():
    _, _, res = _demo()
    msgs = {n: {(f.severity, f.subject) for f in fs} for n, (_, fs) in res.items()}
    assert (Severity.WARNING, "Disco cfcard:") in msgs["CORE-HW-01"]
    assert (Severity.CRITICAL, "Alarme Major") in msgs["CORE-HW-01"]
    assert (Severity.WARNING, "CPU") in msgs["AGG-HW-S-01"]                 # limite por equipamento (60%)
    assert (Severity.CRITICAL, "Disco /.mount/var") in msgs["CORE-JN-01"]
    assert (Severity.CRITICAL, "CPU") in msgs["PE-XR-01"]
    assert (Severity.WARNING, "Log") in msgs["PE-XR-01"]                    # 24 erros >= 20
    assert (Severity.WARNING, "Reinício") in msgs["PE-CSC-01"]
    assert (Severity.WARNING, "Memória") in msgs["OLT-DM-01"]
    rescue = [a for a in res["CORE-JN-01"][0]["alarms"] if "Rescue" in a.description][0]
    assert rescue.ignored


def test_window_and_checks():
    m = SystemHealthModule()
    s = load_settings(None)
    m.configure(argparse.Namespace(check=["cpu", "logs"], hours=2, demo=True), s)
    dev = Device("R", "1.1.1.1", "juniper")
    assert m.commands_for(dev, s) == ["show chassis routing-engine | display xml", "show log messages | last 300 | no-more"]
    data = m.parse(dev, {"show log messages | last 300 | no-more": sample("juniper_messages.txt")})
    m.evaluate(dev, data, s)
    assert all(e.timestamp >= datetime(2026, 12, 6, 7, 30) for e in data["log_window"])


def test_unrecognized_and_unsupported():
    m = SystemHealthModule()
    s = load_settings(None)
    dev = Device("R", "1.1.1.1", "datacom")
    data = m.parse(dev, {"show system cpu": "algo totalmente diferente sem números\n",
                         "show system memory": "% Invalid input detected\n"})
    sev = {(f.severity, f.subject) for f in m.evaluate(dev, data, s)}
    assert (Severity.WARNING, "show system cpu") in sev and (Severity.INFO, "show system memory") in sev


def test_system_cli_demo(tmp_path):
    from noc_toolkit.cli import main
    rc = main(["system", "--demo", "-q", "-o", str(tmp_path)])
    assert rc == 2
    html = next(tmp_path.glob("system_health_*_DEMO.html")).read_text()
    assert "Uso de recursos" in html and "PE-XR-01" in html and "Power Module Error" in html


# ---- pico de CPU (Huawei "Max") pela idade ---------------------------------------------------------------------

def test_huawei_cpu_v8_reads_current_not_max():
    """VRP8 (NE40E): 'Max CPU Usage : 96%' era lido como uso atual."""
    r = parse_cpu("huawei", sample("huawei_ne_v8_cpu.txt"))
    assert len(r) == 1 and r[0].used_pct == 23 and r[0].peak_pct == 96
    assert r[0].peak_time == datetime(2026, 12, 6, 0, 12, 44) and r[0].ref_time == datetime(2026, 12, 6, 9, 41, 12)
    v5 = parse_cpu("huawei", sample("huawei_cpu.txt"))[0]
    assert (v5.used_pct, v5.peak_pct) == (34, 71) and v5.peak_time == datetime(2026, 12, 6, 2, 10, 44)
    assert v5.ref_time == datetime(2026, 12, 6, 9, 41, 12)


def _cpu_out(cur, peak, ref, peak_at):
    return (f"CPU utilization statistics at {ref} 100 ms\nSystem CPU Using Percentage :  {cur}%\n"
            f"Max CPU Usage :  {peak}%\nMax CPU Usage Stat. Time : {peak_at} 657 ms\n")


@pytest.mark.parametrize("peak_at,sev,text", [
    ("2026-12-10 09:00:00", Severity.CRITICAL, "nas últimas 4h"),        # há 2h
    ("2026-12-10 07:00:01", Severity.CRITICAL, "nas últimas 4h"),        # há 3h59
    ("2026-12-10 06:59:00", Severity.WARNING, "nas últimas 24h"),        # há 4h01
    ("2026-12-09 11:00:00", Severity.WARNING, "nas últimas 24h"),        # há 24h
    ("2026-12-08 03:12:45", Severity.INFO, "há mais de 24h"),
])
def test_cpu_peak_by_age(peak_at, sev, text):
    m = SystemHealthModule()
    s = load_settings(None)
    d = Device("RTPE-01", "10.0.0.1", "huawei", series="ne")
    data = m.parse(d, {"display cpu-usage": _cpu_out(12, 98, "2026-12-10 11:00:00", peak_at)})
    fs = [f for f in m.evaluate(d, data, s) if f.subject == "CPU"]
    assert [f.severity for f in fs] == [sev], [f.message for f in fs]
    assert "pico de 98%" in fs[0].message and text in fs[0].message and "relógio do equipamento" in fs[0].message
    assert data["resources"][0].used_pct == 12                              # a barra mostra o uso atual


def test_cpu_peak_below_threshold_and_custom_windows():
    m = SystemHealthModule()
    s = load_settings(None)
    d = Device("RTPE-01", "10.0.0.1", "huawei", series="ne")
    out = _cpu_out(12, 85, "2026-12-10 11:00:00", "2026-12-10 10:00:00")
    assert not [f for f in m.evaluate(d, m.parse(d, {"display cpu-usage": out}), s) if f.subject == "CPU"]
    d2 = Device("RTPE-02", "10.0.0.2", "huawei", series="ne",
                vars={"system": {"cpu_peak_threshold": 80, "cpu_peak_critical_hours": 0.5}})
    fs = [f for f in m.evaluate(d2, m.parse(d2, {"display cpu-usage": out}), s) if f.subject == "CPU"]
    assert [f.severity for f in fs] == [Severity.WARNING]                   # 85% ≥ 80%, há 1h > 0,5h


def test_cpu_current_still_uses_thresholds_and_peak_without_time():
    m = SystemHealthModule()
    s = load_settings(None)
    d = Device("SW-01", "10.0.0.1", "huawei", series="s")
    data = m.parse(d, {"display cpu-usage": "CPU Usage : 93% Max: 99%\n"})
    fs = sorted((f.severity, f.message[:20]) for f in m.evaluate(d, data, s) if f.subject == "CPU")
    assert fs[0][0] == Severity.INFO and "pico de 99%" in fs[0][1]           # sem horário do pico: só INFO
    assert fs[1][0] == Severity.CRITICAL and fs[1][1].startswith("93%")      # uso atual ≥ 90%


def test_demo_peak_shown_in_report(tmp_path):
    _, _, res = _demo()
    fs = [f for f in res["CORE-HW-01"][1] if f.subject == "CPU"]
    assert [f.severity for f in fs] == [Severity.WARNING] and "há 9h28" in fs[0].message
    from noc_toolkit.cli import main
    main(["system", "--demo", "-q", "-o", str(tmp_path)])
    html = next(tmp_path.glob("system_health_*.html")).read_text(encoding="utf-8")
    assert "CPU · pico 96% há 9h28" in html


# ---- maiores consumidores de CPU ----------------------------------------------------------------------------------

V8_HIGH = """CPU utilization statistics at 2026-12-10 11:00:00 316 ms
System CPU Using Percentage :  93%
CPU utilization for five seconds: 93%, one minute: 92%, five minutes: 90%
Max CPU Usage :  97%
Max CPU Usage Stat. Time : 2026-12-10 10:58:01 657 ms
--------------------------------------------------------------
ServiceName  UseRate
--------------------------------------------------------------
SYSTEM           12%
BGP              41%
FEA               9%
ROUTE            18%
AAA               3%
SNMP              7%
"""


def test_top_consumers_parsed_and_shown_when_high(tmp_path):
    from noc_toolkit.modules.system.parsers import parse_huawei_cpu_top
    assert parse_huawei_cpu_top(V8_HIGH) == [("BGP", 41), ("ROUTE", 18), ("SYSTEM", 12), ("FEA", 9), ("SNMP", 7)]
    assert parse_huawei_cpu_top(sample("huawei_ne_v8_cpu.txt"))[0] == ("SYSTEM", 9)
    v5 = "CPU Usage : 80% Max: 85%\nTaskName  CPU  Runtime(CPU Tick High/Tick Low)  Task Explanation\n" \
         "VIDL      20%  0/1234  DEFAULT\nFTPS      55%  0/99  FTP server\nSOCK       5%  0/12  socket\n"
    assert parse_huawei_cpu_top(v5) == [("FTPS", 55), ("SOCK", 5)]                 # sem a tarefa ociosa
    m = SystemHealthModule()
    s = load_settings(None)
    d = Device("RTPE-01", "10.0.0.1", "huawei", series="ne")
    data = m.parse(d, {"display cpu-usage": V8_HIGH})
    fs = [f for f in m.evaluate(d, data, s) if f.subject == "CPU"]
    cur = [f for f in fs if f.message.startswith("93%")][0]
    assert cur.severity == Severity.CRITICAL and "maiores consumidores agora: BGP 41% · ROUTE 18%" in cur.message
    low = m.parse(d, {"display cpu-usage": sample("huawei_ne_v8_cpu.txt")})          # 23%: não mostra
    m.evaluate(d, low, s)
    assert not low["resources"][0].high and low["resources"][0].top


def test_metrics_carry_cpu_peak():
    m = SystemHealthModule()
    s = load_settings(None)
    d = Device("RTPE-01", "10.0.0.1", "huawei", series="ne")
    from noc_toolkit.core.models import DeviceResult
    dr = DeviceResult(device=d)
    dr.data = m.parse(d, {"display cpu-usage": V8_HIGH})
    m.evaluate(d, dr.data, s)
    assert m.metrics(dr)["cpu_peak"] == (97, "2026-12-10T10:58:01") and m.metrics(dr)["cpu"] == 93


def test_report_shows_top_consumers():
    from noc_toolkit.core.models import DeviceResult, RunResult
    from noc_toolkit.core.report import render_html
    m = SystemHealthModule()
    s = load_settings(None)
    d = Device("RTPE-01", "10.0.0.1", "huawei", series="ne")
    dr = DeviceResult(device=d, reachable=True)
    dr.data = m.parse(d, {"display cpu-usage": V8_HIGH})
    dr.findings = m.evaluate(d, dr.data, s)
    run = RunResult("system", "System Health Check", started_at=datetime(2026, 12, 10, 11, 0), results=[dr])
    html = render_html(m, run, s)
    assert "<b>Maiores consumidores agora:</b>" in html and '<span class="mono">BGP</span> 41%' in html


def test_huawei_alarm_active_level_columns_wrapped():
    from pathlib import Path
    from noc_toolkit.modules.system.parsers import parse_alarms
    p = Path(__file__).resolve().parents[1] / "noc_toolkit/modules/system/samples/huawei_alarm_level.txt"
    for text in (p.read_text(), "\n".join(ln.rstrip() for ln in p.read_text().splitlines())):   # com e sem espaços no fim
        alarms, ok = parse_alarms(text)
        assert ok and [a.severity_text for a in alarms] == ["Critical", "Critical", "Minor"]
        assert alarms[0].description.startswith(
            "The optical module was not authorized by Huawei.(InterfaceIndex=7,InterfaceName=100GE0/6/1)")
        from datetime import datetime
        assert alarms[0].since == datetime(2024, 4, 1, 15, 48, 49) and alarms[2].since == datetime(2026, 12, 6, 7, 45, 4)
        assert "EntityPhysicalIndex=16777216, EntPhysicalIndex=16777216" in alarms[1].description
        assert "Reason=IPU in the chassis is not full)" in alarms[1].description
        assert "ifName=GigabitEthernet0/3/1)" in alarms[2].description


def test_alarm_age_expected_and_ignore_per_device():
    from datetime import datetime, timedelta
    from noc_toolkit.core.models import Device
    from noc_toolkit.modules.system.module import SystemHealthModule as SystemModule
    from noc_toolkit.modules.system.parsers import Alarm
    mod = SystemModule()
    now = datetime.now()
    data = {"resources": [], "logs": [], "log_window": [], "alarms": [
        Alarm("Critical", "The chassis failed partially. Reason=IPU in the chassis is not full", "8 0x81 1",
              since=now - timedelta(days=400)),
        Alarm("Major", "The power module was removed.(PWR2)", "9 0x82 2", since=now - timedelta(hours=3)),
        Alarm("Minor", "Rescue configuration is not set", "10 0x83 3"),
        Alarm("Critical", "The optical module was not authorized", "11 0x84 1", since=now - timedelta(days=10))]}
    dev = Device("PE-1", "10.0.0.1", "huawei", vars={"system": {"expected_alarms": ["IPU in the chassis"],
                                                                "alarm_ignore": ["optical module was not authorized"]}})
    settings = {"modules": {"system": {"alarm_ignore": ["Rescue configuration is not set"]}}}
    msgs = [x.message for x in mod.evaluate(dev, data, settings) if x.subject.startswith("Alarme")]
    a = data["alarms"]
    assert a[0].expected and not a[0].ignored and int(a[0].age_days) == 400
    assert a[2].ignored and a[3].ignored                                   # global + do equipamento
    assert msgs == ["The power module was removed.(PWR2) — NOVO (menos de 24 h)"]
    dev2 = Device("PE-2", "10.0.0.2", "huawei")
    data["alarms"][0].expected = False
    msgs = [x.message for x in mod.evaluate(dev2, data, settings) if x.subject.startswith("Alarme")]
    assert any("ativo há 400 dia(s)" in m for m in msgs) and any("ativo há 10 dia(s)" in m for m in msgs)


def test_report_alarm_age_and_sample_download():
    from datetime import datetime, timedelta
    from urllib.parse import unquote
    import re
    from noc_toolkit.core.models import Device, DeviceResult, RunResult
    from noc_toolkit.core.report import render_html
    from noc_toolkit.core.settings import load_settings
    from noc_toolkit.modules.system.module import SystemHealthModule
    from noc_toolkit.modules.system.parsers import Alarm
    m = SystemHealthModule()
    run = RunResult("system", "System Health Check", started_at=datetime(2026, 12, 14, 10, 0))
    dr = DeviceResult(Device("PE-1", "10.0.0.1", "huawei", series="ne"), reachable=True)
    now = datetime.now()
    dr.data = {"kinds": ["alarms"], "resources": [], "log_window": [], "notes": [],
               "alarms": [Alarm("Major", "power removed", "x", since=now - timedelta(hours=2), age_days=2 / 24),
                          Alarm("Critical", "IPU not full", "y", since=now - timedelta(days=40), age_days=40,
                                expected=True)],
               "unparsed": {"display alarm active": "1:Critical  2:Major\nlinha estranha & <tag>"}}
    run.results.append(dr)
    html = render_html(m, run, load_settings(None))
    assert "<th>Desde</th>" in html and "<b>novo</b> — há 2 h" in html and "há 40 dia(s)" in html
    assert ">ESPERADO</span>" in html
    link = re.search(r'<a class="sample-dl" download="([^"]+)" href="data:text/plain;charset=utf-8,([^"]+)"', html)
    assert link and link[1] == "amostra_system_PE-1_display-alarm-active.txt"
    txt = unquote(link[2].replace("&amp;", "&"))
    assert "# equipamento: PE-1 (huawei / ne)" in txt and "# comando: display alarm active" in txt
    assert txt.endswith("linha estranha & <tag>")
