"""Módulo cgnat: A10, Juniper SRX, Hillstone e F5 — NAT dinâmico e fixo."""
from datetime import datetime
from importlib import resources

from pathlib import Path

import pytest

from noc_toolkit.core.connection import assert_read_only
from noc_toolkit.core.models import Device, DeviceResult, RunResult, Severity
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules import REGISTRY
from noc_toolkit.modules.cgnat.module import PROFILES, CgnatHealthModule
from noc_toolkit.modules.cgnat.parsers import (DYNAMIC, FIXED, Counter, a10_counters, a10_fixed_in_use, a10_ha,
                                               a10_pools, a10_sessions, classify, f5_failure_causes, f5_ha,
                                               f5_pool_config, f5_pools, hillstone_ha, hillstone_pools,
                                               hillstone_sessions, srx_ha, srx_pools, srx_rule_failures,
                                               srx_sessions)

NOW = datetime(2026, 12, 7, 13, 0)


def sample(name: str) -> str:
    return (resources.files("noc_toolkit.modules.cgnat") / "samples" / name).read_text(encoding="utf-8")


def _run(state=None, settings=None):
    m = CgnatHealthModule()
    s = settings or load_settings(None)
    devices, outputs, _ = m.demo()
    run = RunResult("cgnat", "x", started_at=NOW)
    for d in devices:
        if d.name in outputs:
            cmds = m.commands_for(d, s)
            assert all(c in outputs[d.name] for c in cmds), d.name
            fu = m.followup_commands(d, {c: outputs[d.name][c] for c in cmds}, s)   # 2ª rodada (partições A10)
            assert all(c in outputs[d.name] for c in fu), (d.name, [c for c in fu if c not in outputs[d.name]])
            cmds = cmds + fu
            dr = DeviceResult(d, reachable=True)
            dr.data = m.parse(d, {c: outputs[d.name][c] for c in cmds})
            dr.findings = m.evaluate(d, dr.data, s)
            run.results.append(dr)
    m.post_run(run, s, state)
    return m, run


# --------------------------------------------------------------------------- plataformas e comandos
def test_registry_supports_and_read_only():
    m = REGISTRY["cgnat"]
    assert m.supports(Device("a", "1", "a10")) and m.supports(Device("h", "1", "hillstone"))
    assert m.supports(Device("f", "1", "f5")) and m.supports(Device("s", "1", "juniper", series="srx"))
    assert not m.supports(Device("mx", "1", "juniper", series="mx"))
    assert not m.supports(Device("hw", "1", "huawei", series="ne"))
    # SRX não cai no bng (que atende só MX), nem com função cgnat
    assert not REGISTRY["bng"].supports(Device("s", "1", "juniper", series="srx", role="cgnat"))
    for prof in PROFILES.values():
        for cmds in prof.values():
            for c in cmds:
                assert_read_only(c)


def test_checks_filter_commands():
    m = CgnatHealthModule()
    s = load_settings(None)
    s.setdefault("modules", {})["cgnat"] = {"checks": ["ha"]}
    assert m.commands_for(Device("s", "1", "juniper", series="srx"), s) == ["show chassis cluster status"]
    s["modules"]["cgnat"] = {"commands": {"a10": {"sessions": ["show session"]}}}
    assert "show session" in m.commands_for(Device("a", "1", "a10"), s)


def test_inventory_platform_aliases():
    from noc_toolkit.core.inventory import PLATFORMS, resolve_platform
    assert resolve_platform("juniper_srx") == ("juniper", "srx")
    assert resolve_platform("bigip")[0] == "f5" and resolve_platform("stoneos")[0] == "hillstone"
    assert PLATFORMS["a10"] == "a10" and PLATFORMS["f5"] == "f5_tmsh"
    assert PLATFORMS["hillstone"] == "hillstone_stoneos"


# --------------------------------------------------------------------------- parsers
def test_classify_counters():
    assert classify("TCP NAT Port Unavailable") == ("falha", False)
    assert classify("TCP User-Quota Exceeded") == ("limite", False)
    assert classify("Active Clients Reached Limit") == ("limite", True)
    assert classify("Backup Member Translations") == ("reserva", False)
    assert classify("Total TCP Ports Allocated") is None and classify("Data Session Created") is None


def test_a10():
    pools = {p.name: p for p in a10_pools(sample("a10_nat_pool_statistics.txt"))}
    p1 = pools["pool-cgn-01"]
    assert (p1.ips_used, p1.ips_total, p1.users, p1.nat) == (4, 4, 7994, DYNAMIC)
    assert p1.ports_total == 4 * 64512 and p1.ports_used == 50211 + 52430 + 51877 + 53004 and p1.port_pct == 80.4
    assert pools["pool-cgn-02"].ips_used == 1                  # IP sem uso não conta
    dyn = {c.label: c for c in a10_counters(sample("a10_lsn_statistics.txt"), DYNAMIC)}
    assert dyn["TCP NAT Port Unavailable"].value == 4890 and dyn["TCP User-Quota Exceeded"].kind == "limite"
    assert "Total TCP Ports Allocated" not in dyn
    fix = a10_counters(sample("a10_fixed_nat_statistics.txt"), FIXED)
    assert all(c.nat == FIXED and c.key.startswith("a10-fixed|") for c in fix)
    assert a10_fixed_in_use(sample("a10_fixed_nat_statistics.txt")) == 64
    s = a10_sessions(sample("a10_session_brief.txt"))
    assert (s.active, s.maximum, s.pct) == (3871204, 16000000, 24.2)
    assert [(g.local, g.peer) for g in a10_ha(sample("a10_vrrp_a.txt"))] == [("active", "standby")]
    assert [(g.local, g.peer) for g in a10_ha(sample("a10_2_vrrp_a.txt"))] == [("active", "")]


def test_srx_dynamic_and_deterministic():
    pools = {p.name: p for p in srx_pools(sample("srx_nat_source_pool_all.txt"))}
    pba, det = pools["cgnat-pba-01"], pools["cgnat-detnat-01"]
    assert (pba.nat, pba.mode, pba.ips_total) == (DYNAMIC, "PBA", 16)
    assert pba.ports_total == 16 * 64512 and pba.ports_used == 921344 and pba.port_pct == 89.3
    assert (det.nat, det.mode) == (FIXED, "determinístico") and "2016 portas" in det.detail
    rules = {c.pool: c for c in srx_rule_failures(sample("srx_nat_source_rule_all.txt"))}
    assert rules["cgnat-pba-01"].value == 14519 and rules["cgnat-detnat-01"].value == 221
    s = srx_sessions(sample("srx_flow_session_summary.txt"))
    assert (s.active, s.maximum, s.failed) == (1854500, 6291456, 120)       # node com mais sessões
    ha = {g.name: g for g in srx_ha(sample("srx_chassis_cluster_status.txt"))}
    assert (ha["RG 1"].local, ha["RG 1"].peer, ha["RG 1"].failovers, ha["RG 1"].monitor) == \
        ("primary", "secondary", 4, "IF")
    assert srx_ha("Chassis cluster is not enabled.") == []
    # PAT puro (sem bloco)
    pat = srx_pools("Pool name : p1\nPort : [1024, 65535]\nTotal addresses : 2\nTotal used ports : 100 0\n")
    assert pat[0].mode == "PAT" and pat[0].ports_total == 2 * 64512


def test_hillstone():
    pools = {p.name: p for p in hillstone_pools(sample("hillstone_snat_resource.txt"))}
    assert pools["regra 1"].nat == DYNAMIC and pools["regra 1"].port_pct == 84.0
    assert pools["regra 2"].nat == FIXED and pools["regra 2"].mode == "estático"
    s = hillstone_sessions(sample("hillstone_session_generic.txt"))
    assert (s.active, s.maximum, s.failed) == (1203345, 4000000, 12)
    assert [(g.name, g.local, g.peer) for g in hillstone_ha(sample("hillstone_ha_group.txt"))] == \
        [("grupo 0", "master", "backup")]


def test_f5_modes_capacity_and_causes():
    pools, counters = f5_pools(sample("f5_lsn_pool_raw.txt"))
    assert {p.name for p in pools} == {"pool_cgnat_pba", "pool_cgnat_det"}
    c = {(x.pool, x.label): x for x in counters}
    assert c[("pool_cgnat_pba", "Active Clients Reached Limit")].gauge
    assert c[("pool_cgnat_det", "Backup Member Translations")].kind == "reserva"
    cfg = f5_pool_config(sample("f5_lsn_pool_config.txt"))
    assert cfg["pool_cgnat_det"] == {"mode": "deterministic", "ips": 32, "block": None, "backup": True}
    assert cfg["pool_cgnat_pba"]["ips"] == 1024 and cfg["pool_cgnat_pba"]["block"] == 256
    causes = f5_failure_causes(sample("f5_lsn_pool_failure_cause.txt"))
    assert ("No free port blocks available", 881) in causes["pool_cgnat_pba"]
    assert all("total" not in x[0].lower() for v in causes.values() for x in v)
    assert [(g.local) for g in f5_ha(sample("f5_sys_failover.txt"))] == ["active"]
    assert f5_ha("Failover forced offline")[0].local == "forced offline"
    m = CgnatHealthModule()
    data = m.parse(Device("f", "1", "f5"), {
        "show ltm lsn-pool raw": sample("f5_lsn_pool_raw.txt"),
        "show running-config ltm lsn-pool one-line": sample("f5_lsn_pool_config.txt"),
        "show ltm lsn-pool failure-cause": sample("f5_lsn_pool_failure_cause.txt")})
    p = {x.name: x for x in data["pools"]}
    assert (p["pool_cgnat_det"].nat, p["pool_cgnat_det"].mode) == (FIXED, "determinístico")
    assert p["pool_cgnat_pba"].ports_total == 1024 * (64512 // 256) and p["pool_cgnat_pba"].ports_used == 63210
    # contadores do pool determinístico herdam o NAT fixo
    assert all(x.nat == FIXED for x in data["counters"] if x.pool == "pool_cgnat_det")


def test_unparsed_and_missing_fixed_nat():
    m = CgnatHealthModule()
    d = Device("a", "1", "a10")
    data = m.parse(d, {"show cgnv6 nat pool statistics": "formato novo 1 2 3\n" * 5,
                       "show cgnv6 fixed-nat statistics": "    ^\n% Unrecognized command.\n"})
    assert "show cgnv6 nat pool statistics" in data["unparsed"]
    notes = {cmd: (sev, msg) for sev, cmd, msg in data["notes"]}
    assert notes["show cgnv6 fixed-nat statistics"] == (Severity.INFO, "NAT fixo não configurado")
    assert "show cgnv6 fixed-nat statistics" not in data["unparsed"]


# --------------------------------------------------------------------------- regras
def test_demo_rules():
    m, run = _run(CgnatHealthModule().demo_state(NOW))
    f = {(x.device, x.subject): x for x in run.findings}
    assert f[("CGN-SRX-01", "Pool cgnat-pba-01")].severity == Severity.WARNING
    crit = f[("CGN-SRX-01", "Falhas de tradução (regra r-pba) (pool cgnat-pba-01)")]
    assert crit.severity == Severity.CRITICAL and "+2210" in crit.message
    # A10, TCP/UDP: falha de porta avaliada pela % (> port_fail_pct_critical), não pelo aumento absoluto —
    # na demonstração a % é mínima: sem alarme
    assert ("CGN-A10-01", "TCP NAT Port Unavailable (NAT fixo)") not in f
    assert ("CGN-A10-01", "TCP NAT Port Unavailable (NAT dinâmico)") not in f
    assert not [k for k in f if k[1].startswith("Falha de porta")]
    assert "quota" in f[("CGN-A10-01", "TCP User-Quota Exceeded (NAT dinâmico)")].message
    reserve = f[("CGN-F5-01", "Backup Member Translations (pool pool_cgnat_det)")]
    assert reserve.severity == Severity.WARNING and "pool reserva" in reserve.message
    pba = f[("CGN-F5-01", "Port Block Allocation Failures (pool pool_cgnat_pba)")]
    assert "LSN pick took too long" in pba.message                        # causa do failure-cause
    assert f[("CGN-F5-01", "Active Clients Reached Limit (pool pool_cgnat_pba)")].severity == Severity.WARNING
    assert "sem redundância" in f[("CGN-A10-02", "HA vrid 0")].message
    assert "failover" in f[("CGN-HS-01", "HA grupo 0")].message
    srx_ha_msgs = [x.message for x in run.findings if x.device == "CGN-SRX-01" and x.subject == "HA RG 1"]
    assert any("1 failover" in x for x in srx_ha_msgs) and any("monitoramento: IF" in x for x in srx_ha_msgs)
    # pools de NAT fixo não alarmam por uso (Hillstone estático a 100%)
    assert ("CGN-HS-01", "Pool regra 2") not in f
    hs = next(r for r in run.results if r.device.name == "CGN-HS-01")
    assert next(p for p in hs.data["pools"] if p.name == "regra 2").severity == Severity.INFO


def test_first_run_and_counter_reset():
    m, run = _run({})                                        # sem leitura anterior
    assert not any(x for x in run.findings if "em " in x.message and x.message.startswith("+"))
    a10 = next(r for r in run.results if r.device.name == "CGN-A10-01")
    assert all(c.delta is None for c in a10.data["counters"] if not c.gauge)
    # contador menor que o anterior (zerado/reinício) conta a partir do zero
    st = CgnatHealthModule().demo_state(NOW)
    st["devices"]["CGN-SRX-01"]["counters"]["srx-rule|r-pba"] = 10 ** 9
    m, run = _run(st)
    srx = next(r for r in run.results if r.device.name == "CGN-SRX-01")
    c = next(x for x in srx.data["counters"] if x.key == "srx-rule|r-pba")
    assert c.delta == c.value


def test_state_saved_for_next_run():
    state: dict = {}
    _run(state)
    dev = state["devices"]["CGN-A10-01"]
    assert dev["counters"]["a10-fixed|tcp nat port unavailable"] == 1580
    assert dev["ha"]["vrid 0"] == {"local": "active", "failovers": None}
    assert "f5|pool_cgnat_pba|active clients reached limit" not in state["devices"]["CGN-F5-01"]["counters"]


def test_thresholds_from_inventory():
    m = CgnatHealthModule()
    d = Device("s", "1", "juniper", series="srx", vars={"cgnat": {"pool_ports_warning": 95, "pool_ports_critical": 99}})
    data = m.parse(d, {"show security nat source pool all": sample("srx_nat_source_pool_all.txt")})
    assert not [x for x in m.evaluate(d, data, load_settings(None)) if x.subject.startswith("Pool")]


def test_metrics_and_summary():
    m, run = _run(CgnatHealthModule().demo_state(NOW))
    srx = next(r for r in run.results if r.device.name == "CGN-SRX-01")
    mt = m.metrics(srx)
    assert mt["pools"] == {"cgnat-pba-01": [921344, 1032192, "CGNAT portas"]}        # só NAT dinâmico
    assert mt["nat_sessions"] == 1854500
    s = m.summarize(run)
    assert s["pools_fixed"] == 3 and s["fail_fixed"] == 95 and s["reserve"] == 340
    assert s["fail_dynamic"] == 640 + 2210 + 120
    assert "NAT fixo" in m.summary_line(s)


def test_counter_rule_messages():
    from noc_toolkit.modules.cgnat.module import _counter_rule
    cfg = CgnatHealthModule.default_settings
    c = Counter("k", "x", 5000, "falha", DYNAMIC, delta=1500)
    assert _counter_rule(c, cfg, "1h", None)[0] == Severity.CRITICAL
    c = Counter("k", "x", 50, "limite", DYNAMIC, delta=20)
    assert _counter_rule(c, cfg, "1h", None)[0] == Severity.INFO           # abaixo de limit_warning (100)


# --------------------------------------------------------------------------- A10: partições L3V
def test_a10_partitions_parser_and_followups():
    from noc_toolkit.modules.cgnat.module import A10_PARTITIONS_CMD
    from noc_toolkit.modules.cgnat.parsers import a10_partitions
    txt = ("Total Number of partitions configured: 3\nPartition Name   Id   Application Type   Admin Count\n"
           "-----------------------------------------------\ncgn-res   1   CGNV6   0\ncgn-corp  2   CGNV6   0\n"
           "lab.x     3   ADC     0\n")
    assert a10_partitions(txt) == ["cgn-res", "cgn-corp", "lab.x"]
    assert a10_partitions("Total Number of partitions configured: 0\n") == []
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    s = load_settings(None)
    assert A10_PARTITIONS_CMD in m.commands_for(d, s)
    fu = m.followup_commands(d, {A10_PARTITIONS_CMD: txt}, s)
    assert fu[0] == "[partition cgn-res] show cgnv6 nat pool statistics" and len(fu) == 18
    s.setdefault("modules", {})["cgnat"] = {"partition_exclude": ["^lab"], "checks": ["pools"]}
    assert m.followup_commands(d, {A10_PARTITIONS_CMD: txt}, s) == [
        "[partition cgn-res] show cgnv6 nat pool statistics", "[partition cgn-corp] show cgnv6 nat pool statistics"]
    s["modules"]["cgnat"] = {"partitions": False}
    assert A10_PARTITIONS_CMD not in m.commands_for(d, s) and m.followup_commands(d, {A10_PARTITIONS_CMD: txt}, s) == []
    assert m.followup_commands(Device("F", "1", "f5"), {A10_PARTITIONS_CMD: txt}, load_settings(None)) == []


def test_a10_partitions_demo_and_state():
    m, run = _run()
    a1 = next(r for r in run.results if r.device.name == "CGN-A10-01")
    assert [p["name"] for p in a1.data["partitions"]] == ["cgn-res", "cgn-corp"]
    f = {(x.subject): x for x in a1.findings}
    assert f["Pool cgn-corp/pool-corp"].severity == Severity.CRITICAL
    assert f["Pool cgn-res/pool-res-a"].severity == Severity.WARNING
    assert any(c.key.startswith("cgn-corp|") for c in a1.data["counters"])      # contadores por partição
    assert "cgn-res/vrid 0" in [g.name for g in a1.data["ha"]]
    assert m.metrics(a1)["nat_sessions"] == 3 * 3871204                        # shared + 2 partições
    a2 = next(r for r in run.results if r.device.name == "CGN-A10-02")
    assert a2.data["partitions"] == []
    # estado: contadores das partições entram no histórico com a chave da partição
    st = {}
    _run(state=st)
    assert any(k.startswith("cgn-corp|") for k in st["devices"]["CGN-A10-01"]["counters"])


def test_a10_partition_session_switch():
    """`[partition P] cmd` → active-partition P (uma vez por partição) e o show; erro vira nota, não exceção."""
    from noc_toolkit.core.connection import SSHSession, UnsafeCommandError, split_partition
    sent = []

    class Conn:
        def set_base_prompt(self):
            sent.append("<prompt>")

        def send_command(self, cmd, read_timeout=90):
            sent.append(cmd)
            return "% Partition xx does not exist\n" if cmd == "active-partition xx" else f"ok {cmd}"

    sess = SSHSession(Device("A", "1", "a10"), None, {})
    sess.conn = Conn()
    assert sess.run("[partition p1] show vrrp-a") == "ok show vrrp-a"
    assert sess.run("[partition p1] show session brief") == "ok show session brief"
    assert sess.run("show vrrp-a") == "ok show vrrp-a"
    assert sent == ["active-partition p1", "<prompt>", "show vrrp-a", "show session brief",
                    "active-partition shared", "<prompt>", "show vrrp-a"]
    assert "não foi possível entrar na partição xx" in sess.run("[partition xx] show vrrp-a")
    with pytest.raises(UnsafeCommandError):
        sess.run("[partition p1] clear session all")                    # só show dentro da partição
    with pytest.raises(UnsafeCommandError):
        SSHSession(Device("B", "1", "huawei"), None, {}).run("[partition p1] display version")
    assert split_partition("[partition a;b] show x") == (None, "[partition a;b] show x")   # nome inválido
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    data = m.parse(d, {"show partition": "Partition Name  Id\n---\np1  1\n",
                       "[partition p1] show cgnv6 nat pool statistics": "% não foi possível entrar na partição p1: x"})
    assert data["partitions"][0]["error"] is True
    assert any(n[1] == "Partição p1" and n[0] == Severity.WARNING for n in data["notes"])


def test_a10_real_th3350_fixed_nat_only():
    """Saídas reais de um A10 TH3350 só com NAT fixo, sem VRRP-A e sem partições (09/12/2026)."""
    from noc_toolkit.modules.cgnat.module import A10_PARTITIONS_CMD
    from noc_toolkit.modules.cgnat.parsers import a10_partitions
    smp = Path(__file__).resolve().parents[1] / "noc_toolkit" / "modules" / "cgnat" / "samples"
    rd = lambda n: (smp / n).read_text(encoding="utf-8")                     # noqa: E731
    out = {"show cgnv6 nat pool statistics": "No NAT Pool configured.\n",
           "show cgnv6 lsn statistics": rd("a10_real_lsn_statistics_zero.txt"),
           "show cgnv6 fixed-nat statistics": rd("a10_real_fixed_nat_statistics.txt"),
           "show session brief": rd("a10_real_session_brief.txt"),
           "show vrrp-a": "vrrp-a not enabled\n",
           A10_PARTITIONS_CMD: rd("a10_real_show_partition_empty.txt")}
    assert a10_partitions(out[A10_PARTITIONS_CMD]) == []
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    s = load_settings(None)
    assert m.followup_commands(d, out, s) == []                               # sem partições: nada a repetir
    data = m.parse(d, out)
    assert data["partitions"] == [] and data["unparsed"] == {}
    assert data["sessions"].active == 655949 and data["sessions"].maximum == 655949 + 60724490
    assert data["fixed_in_use"] == 512
    fx = {c.key: c.value for c in data["counters"] if c.nat == FIXED}
    assert fx["a10-fixed|tcp nat port unavailable"] == 10803781880
    f = m.evaluate(d, data, s)
    assert not [x for x in f if x.severity >= Severity.WARNING], [x.message for x in f]
    notes = " | ".join(n[2] for n in data["notes"])
    assert "nenhum pool de NAT dinâmico" in notes and "VRRP-A não habilitado" in notes


def test_port_failure_ratio_interval_and_metric():
    """% de pedidos de porta que falharam: acumulado já na 1ª execução; no período a partir da 2ª."""
    from noc_toolkit.core.models import DeviceResult, RunResult
    from noc_toolkit.modules.cgnat.parsers import a10_port_stats, fail_pct
    smp = Path(__file__).resolve().parents[1] / "noc_toolkit" / "modules" / "cgnat" / "samples"
    fx = (smp / "a10_real_fixed_nat_statistics.txt").read_text(encoding="utf-8")
    st = a10_port_stats(fx)
    assert st["TCP"] == {"allocated": 48641395643, "unavailable": 10803781880}
    assert fail_pct(**st["TCP"]) == 18.17 and fail_pct(0, 0) is None
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    s = load_settings(None)
    zero = (smp / "a10_real_lsn_statistics_zero.txt").read_text(encoding="utf-8")
    data = m.parse(d, {"show cgnv6 fixed-nat statistics": fx, "show cgnv6 lsn statistics": zero})
    rows = {(r["scope"], r["proto"]): r for r in data["port_rows"]}
    assert set(rows) == {(FIXED, "TCP"), (FIXED, "UDP"), (FIXED, "ICMP"), (FIXED, "Sessões")}   # LSN zerado: fora
    assert rows[(FIXED, "Sessões")]["pct_total"] == 14.25
    assert rows[(FIXED, "TCP")]["pct_total"] == 18.17 and rows[(FIXED, "TCP")]["pct_interval"] is None
    # execução anterior com 1.000.000 alocadas e 100.000 indisponíveis a menos → 9,09% no período
    prev = {"devices": {"A": {"ts": "2026-12-08T19:00:00", "counters": {
        "a10-fixed|tcp nat port unavailable": 10803781880 - 100000},
        "ports": {FIXED: {"TCP": [48641395643 - 1000000, 10803781880 - 100000]}}}}}
    run = RunResult("cgnat", "x", started_at=datetime(2026, 12, 9, 12, 42))
    dr = DeviceResult(d, reachable=True)
    dr.data, dr.findings = data, []
    run.results.append(dr)
    m.post_run(run, s, prev)
    tcp = next(r for r in dr.data["port_rows"] if r["proto"] == "TCP")
    assert tcp["pct_interval"] == 9.09 and tcp["d_unavail"] == 100000
    # 9,09% no período < 15%: sem alarme (antes: CRÍTICO pelo aumento absoluto de 100.000)
    assert not [x for x in dr.findings if "TCP" in x.subject and x.severity >= Severity.WARNING]
    assert m.metrics(dr)["port_fail"] == {f"{FIXED} TCP": 9.09}
    assert prev["devices"]["A"]["ports"][FIXED]["TCP"] == [48641395643, 10803781880]


def test_fixed_nat_config():
    from noc_toolkit.modules.cgnat.parsers import a10_fixed_nat_config
    smp = Path(__file__).resolve().parents[1] / "noc_toolkit" / "modules" / "cgnat" / "samples"
    rules = a10_fixed_nat_config((smp / "a10_fixed_nat_config.txt").read_text(encoding="utf-8"))
    assert [(r.inside_ips, r.nat_ips, r.ports_per_user, r.configured_ppu) for r in rules] == [
        (16384, 64, 252, True), (1024, 32, 2016, False)]
    assert rules[0].users_per_nat_ip == 256.0 and rules[0].extra == "vrid 1"
    assert a10_fixed_nat_config("cgnv6 fixed-nat inside-ip-list A nat-ip-list B ports-per-user 512\n")[0].ports_per_user == 512
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    s = load_settings(None)
    assert "show running-config | include fixed-nat" in m.commands_for(d, s)
    s.setdefault("modules", {})["cgnat"] = {"ports_per_ip": 32256}
    data = m.parse(d, {"show running-config | include fixed-nat": (smp / "a10_fixed_nat_config.txt").read_text()})
    m.evaluate(d, data, s)
    assert data["fixed_rules"][1].ports_per_user == 1008                        # recalculado com ports_per_ip


def test_executive_port_fail():
    from datetime import date
    from noc_toolkit.core.executive import build_port_fail
    ev = [{"ts": f"2026-12-0{i}T08:45:00", "device": "CGN", "type": "metrica",
           "port_fail": {"fixo TCP": 10.0 + i, "fixo UDP": 2.0}} for i in range(1, 8)]
    rows = {r["link"]: r for r in build_port_fail(ev, date(2026, 12, 1), date(2026, 12, 7))}
    assert rows["fixo TCP"]["status"] == "crítico" and rows["fixo TCP"]["delta"] == 6.0
    assert rows["fixo UDP"]["status"] == "estável" and len(rows["fixo UDP"]["series"]) == 7


def test_ppu_whatif_and_active_users():
    from noc_toolkit.modules.cgnat.module import ppu_whatif
    from noc_toolkit.modules.cgnat.parsers import FixedNatRule, a10_active_users
    smp = Path(__file__).resolve().parents[1] / "noc_toolkit" / "modules" / "cgnat" / "samples"
    assert a10_active_users((smp / "a10_real_fixed_nat_statistics.txt").read_text()) == 8018
    rules = [FixedNatRule("i", "n", inside_ips=16384, nat_ips=256, ports_per_user=1008, configured_ppu=True)]
    w = ppu_whatif(rules, 8018, 64512)
    assert [x["ppu"] for x in w] == [1008, 2016, 4032, 8064] and [x["k"] for x in w] == [1, 2, 4, 8]
    assert w[0]["current"] and w[0]["need_all"] == 256 and w[0]["extra_all"] == 0
    assert w[1]["need_all"] == 512 and w[1]["extra_all"] == 256
    assert w[1]["need_active"] == -(-8018 * 2016 // 64512) == 251 and w[1]["extra_active"] == 0
    assert ppu_whatif([FixedNatRule("lista a", "lista b", ports_per_user=512)], None, 64512) == []
    # regras com portas diferentes: cada uma escala a sua; a soma de IPs bate com a configuração atual
    two = [FixedNatRule("a", "b", 16384, 64, 252, True), FixedNatRule("c", "d", 1024, 32, 2016, False)]
    w2 = ppu_whatif(two, None, 64512)
    assert w2[0]["label"] == "252–2016" and w2[0]["need_all"] == 64 + 32 and w2[0]["extra_all"] == 0
    assert w2[1]["need_all"] == 128 + 64
    # no módulo (configuração + estatística)
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    data = m.parse(d, {"show running-config | include fixed-nat": (smp / "a10_fixed_nat_config.txt").read_text(),
                       "show cgnv6 fixed-nat statistics": (smp / "a10_real_fixed_nat_statistics.txt").read_text()})
    m.evaluate(d, data, load_settings(None))
    assert data["fixed_active_users"] == 8018 and data["ppu_whatif"][0]["current"]


def test_executive_cgnat_overview():
    from noc_toolkit.core.executive import build_cgnat_overview
    pools = [{"device": "C1", "link": "p1", "kind": "CGNAT portas", "last": 82.0, "status": "atenção", "eta_days": 20},
             {"device": "B1", "link": "x", "kind": "grupo", "last": 99.0, "status": "crítico", "eta_days": None}]
    pf = [{"device": "C1", "link": "fixo TCP", "last": 18.0, "delta": 0.2, "status": "crítico"},
          {"device": "C1", "link": "fixo Sessões", "last": 14.0, "delta": 0.0, "status": "atenção"},
          {"device": "C2", "link": "fixo TCP", "last": 1.0, "delta": -0.5, "status": "estável"}]
    mets = [{"ts": "2026-12-09T08:00:00", "device": "C2", "module": "cgnat", "values": {"nat_sessions": 500}}]
    rows = build_cgnat_overview(pools, pf, mets)
    assert [r["device"] for r in rows] == ["C1", "C2"]                      # B1 é BNG: fora
    assert rows[0]["status"] == "crítico" and rows[0]["pool"]["link"] == "p1" and rows[0]["quota"]["last"] == 14.0
    assert rows[1]["sessions"] == 500 and rows[1]["status"] == "estável"


def test_port_fail_pct_alarm_above_15():
    """Regra pedida: alarma sempre que a % de falha de porta TCP ou UDP passar de 15%."""
    from noc_toolkit.core.models import DeviceResult, RunResult
    smp = Path(__file__).resolve().parents[1] / "noc_toolkit" / "modules" / "cgnat" / "samples"
    fx = (smp / "a10_real_fixed_nat_statistics.txt").read_text(encoding="utf-8")
    m = CgnatHealthModule()
    d = Device("A", "1", "a10", role="cgnat")
    s = load_settings(None)

    def run_once(state):
        run = RunResult("cgnat", "x", started_at=datetime(2026, 12, 9, 13, 19))
        dr = DeviceResult(d, reachable=True)
        dr.data, dr.findings = m.parse(d, {"show cgnv6 fixed-nat statistics": fx}), []
        dr.findings = m.evaluate(d, dr.data, s)
        run.results.append(dr)
        m.post_run(run, s, state)
        return {x.subject: x for x in dr.findings}

    # 1ª leitura: sem período, vale o acumulado — TCP 18,17% > 15% (crítico); UDP 2,45% e ICMP: não
    f = run_once({})
    assert f["Falha de porta TCP (fixo)"].severity == Severity.CRITICAL
    assert "18.2% dos pedidos de porta TCP falharam no acumulado" in f["Falha de porta TCP (fixo)"].message
    assert "Falha de porta UDP (fixo)" not in f and "Falha de porta ICMP (fixo)" not in f
    # período com 20% de falha em UDP (> 15%) e 10% em TCP
    prev = {"devices": {"A": {"ts": "2026-12-09T12:42:00", "counters": {
        "a10-fixed|tcp nat port unavailable": 10803781880 - 1000, "a10-fixed|udp nat port unavailable": 2195963638 - 2000},
        "ports": {FIXED: {"TCP": [48641395643 - 9000, 10803781880 - 1000], "UDP": [87422340376 - 8000, 2195963638 - 2000]}}}}}
    f = run_once(prev)
    assert "Falha de porta TCP (fixo)" not in f and "TCP NAT Port Unavailable (NAT fixo)" not in f
    assert f["Falha de porta UDP (fixo)"].severity == Severity.CRITICAL
    assert "20.0% dos pedidos de porta UDP falharam no período" in f["Falha de porta UDP (fixo)"].message
    # limite e protocolos configuráveis
    s.setdefault("modules", {})["cgnat"] = {"port_fail_pct_critical": 10, "port_fail_protocols": ["TCP"]}
    f = run_once({})
    assert "Falha de porta TCP (fixo)" in f
