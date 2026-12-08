from datetime import datetime, timedelta
from importlib import resources

import pytest

from noc_toolkit.core.models import Device, DeviceResult, RunResult, Severity
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.bng.module import BngHealthModule
from noc_toolkit.modules.bng.parsers import (parse_cards, parse_license, parse_pools, parse_radius, parse_sessions,
                                             parse_subscribers)

S = resources.files("noc_toolkit.modules.bng") / "samples"


def sample(name):
    return (S / name).read_text(encoding="utf-8")


def test_subscribers():
    hw = parse_subscribers(sample("huawei_access_user_total.txt"))
    assert hw.total == 11846 and hw.by_type["PPPoE"] == 10212 and hw.by_type["IPoE"] == 1634
    jn = parse_subscribers(sample("juniper_subscribers_summary.txt"))
    assert jn.total == 5536 and jn.by_state["INIT"] == 412 and jn.stuck == 515 and jn.by_type["DHCP"] == 812
    assert parse_subscribers("The total number of online users is: 1234\n").total == 1234
    assert parse_subscribers("nada aqui\n") is None


def test_pools():
    hw = {p.name: p for p in parse_pools(sample("huawei_ip_pool.txt"))}
    assert hw["ipoe-pub-1"].usage == 100 and hw["ipoe-pub-1"].free == 0 and hw["pppoe-cgn-1"].used == 13940
    jn = {p.name: p for p in parse_pools(sample("juniper_address_pools.txt"))}
    assert jn["pool-dhcp-1"].usage == 79.5 and jn["pool-pppoe-1"].total == 8190
    nat = {p.name: p for p in parse_pools(sample("huawei_nat_address_group.txt"), "nat")}
    assert nat["cgn-pub-1"].usage == 91 and nat["cgn-pub-1"].ports_pct == 74
    spc3 = {p.name: p for p in parse_pools(sample("juniper_nat_pool_spc3.txt"), "nat")}
    assert spc3["cgn-pool-1"].used == 101 and spc3["cgn-pool-1"].ports_pct == pytest.approx(81.4, abs=0.1)
    ms = parse_pools(sample("cgnat_nat_pool_detail.txt"), "nat")
    assert ms[0].name == "cgn-msmpc-1" and ms[0].usage == pytest.approx(77.3, abs=0.1)


def test_pool_disabled_and_groups():
    from noc_toolkit.modules.bng.parsers import Pool, group_pools
    hw = {p.name: p for p in parse_pools(sample("huawei_ip_pool_ne40.txt"))}
    p2 = hw["pool-cgnat-pppoe-dynamic-02"]
    assert p2.disabled == 127 and p2.available == 8062 and p2.free == 7795 and p2.usage == 3.3
    groups = group_pools(list(hw.values()), {"pool_group_auto": True})
    assert [g.name for g in groups] == ["pool-cgnat-pppoe-dynamic"]
    g = groups[0]
    assert g.available == 8189 + 8062 and g.used == 8455 and g.usage == 52.0 and hw["debito"].group == ""
    assert group_pools(list(hw.values()), {"pool_group_auto": False}) == []
    cfg = {"pool_groups": {"pppoe": ["^pool-cgnat-", "suspenso"]}}
    gc = group_pools(list(hw.values()), cfg)
    assert len(gc) == 1 and gc[0].source == "config" and len(gc[0].pools) == 3
    # grupo explícito com 1 pool é mantido; auto com 1 pool não
    assert len(group_pools([Pool("x-1", total=10, used=1)], {"pool_groups": {"g": ["x-1"]}})) == 1
    assert group_pools([Pool("x-1", total=10, used=1)], {}) == []


def test_domains_config_and_verbose():
    from noc_toolkit.modules.bng.parsers import group_pools, parse_domains
    d = parse_domains(sample("huawei_aaa_domains.txt"))
    assert d["pppoe-vero"] == ["pool-cgnat-pppoe-dynamic-01", "pool-cgnat-pppoe-dynamic-02", "suspenso"]
    assert d["pppoe-debito"] == ["debito"] and "default0" not in d and "auth-radius" not in str(d)
    v = parse_domains("  Domain-name     : vero\n  Domain-state    : Active\n  IP-pool-name    : pool-a\n"
                      "                    pool-b\n  Accounting-scheme-name : acct1\n")
    assert v == {"vero": ["pool-a", "pool-b"]}
    pools = parse_pools(sample("huawei_ip_pool_ne40.txt"))
    gs = group_pools(pools, {}, d)
    # domínios com o mesmo conjunto de pools viram um grupo só; domínio com 1 pool não vira grupo
    assert [(g.name, g.source, len(g.pools)) for g in gs] == [("pppoe-vero, pppoe-empresas", "domain", 3)]
    # grupo configurado tem prioridade sobre o domínio
    gc = group_pools(pools, {"pool_groups": {"cgnat": ["^pool-cgnat-"]}}, d)
    assert [g.source for g in gc] == ["config"]


def test_pool_in_two_domains():
    from noc_toolkit.modules.bng.parsers import Pool, group_pools
    a, b, c = Pool("a", total=100, used=100), Pool("b", total=100, used=0), Pool("c", total=100, used=95)
    gs = group_pools([a, b, c], {"pool_group_auto": False}, {"d1": ["a", "b"], "d2": ["a", "c"]})
    assert len(gs) == 2 and a.group == "d1; d2"


def test_domains_output_never_attached():
    from noc_toolkit.core.models import Device
    m = BngHealthModule()
    d = Device("B", "10.0.0.1", "huawei", series="ne", role="bng")
    data = m.parse(d, {"display current-configuration configuration aaa | exclude cipher": "aaa\n local-user x\n"})
    assert not data.get("unparsed") and data["domains"] == {}


def test_group_exhausted_stays_critical():
    from noc_toolkit.core.models import Device
    m = BngHealthModule()
    d = Device("B", "10.0.0.1", "huawei", series="ne", role="bng")
    out = "\n".join(f"  Pool-Name : p-{i}\n  IP address Statistic\n    Total :100\n    Used :{u}  Free :{100-u}\n"
                    f"    Ratio :{u}%" for i, u in ((1, 100), (2, 95)))
    data = m.parse(d, {"display ip pool": out})
    f = {x.subject: x for x in m.evaluate(d, data, load_settings(None))}
    assert f["Grupo de pools p"].severity == Severity.CRITICAL
    assert f["Pool p-1"].severity == Severity.CRITICAL      # grupo sem folga: não rebaixa


def test_unparsed_output_attached():
    from noc_toolkit.core.models import Device
    m = BngHealthModule()
    d = Device("B", "10.0.0.1", "huawei", series="ne", role="bng")
    data = m.parse(d, {"display ip pool": "formato inesperado 123\n" * 400})
    assert "display ip pool" in data["unparsed"] and "cortado" in data["unparsed"]["display ip pool"]
    assert any("anexada" in msg for _, _, msg in data["notes"])


def test_pools_huawei_ne40_detail():
    """`display ip pool` em blocos (NE40, saída real) — o resumo global final não pode virar pool."""
    pools = parse_pools(sample("huawei_ip_pool_ne40.txt"))
    hw = {p.name: p for p in pools}
    assert list(hw) == ["pool-cgnat-pppoe-dynamic-01", "pool-cgnat-pppoe-dynamic-02", "debito", "suspenso"]
    assert hw["pool-cgnat-pppoe-dynamic-01"].usage == 99 and hw["pool-cgnat-pppoe-dynamic-01"].free == 1
    assert hw["pool-cgnat-pppoe-dynamic-02"].used == 267 and hw["pool-cgnat-pppoe-dynamic-02"].pct == 4
    assert hw["suspenso"].total == 510 and hw["debito"].usage == 0


def test_radius_license_sessions_cards():
    hw = parse_radius(sample("huawei_radius.txt"))
    assert [(r.address, r.port, r.role, r.state) for r in hw][2] == ("10.10.1.11", "1812", "autenticação", "down")
    jn = parse_radius(sample("juniper_radius.txt"))
    assert {r.group for r in jn} == {"aaa-vero", "aaa-backup"} and sum(r.state == "down" for r in jn) == 2
    lic = {x.feature.split(" · ")[0]: x for x in parse_license(sample("huawei_license.txt"))}
    assert lic["BAS user"].pct == 92.5 and "IPv6" not in lic                 # 0/0 descartado
    assert {x.feature for x in parse_license(sample("juniper_license.txt"))} >= {"scale-subscriber", "services-cgnat"}
    assert parse_sessions(sample("huawei_nat_session.txt")) == (1802211, {})
    total, per = parse_sessions(sample("juniper_sessions_count.txt"))
    assert total == 810412 and per["vms-1/1/0"] == 398112
    cards = {c.name: c for c in parse_cards(sample("juniper_service_sets.txt"))}
    assert cards["vms-1/1/0"].cpu_pct == 91.4
    assert parse_cards("ms-1/0/0   down\n")[0].state == "down"


def _run(state=None, settings=None):
    m = BngHealthModule()
    s = settings or load_settings(None)
    devices, outputs, _ = m.demo()
    run = RunResult("bng", "x", started_at=datetime(2026, 12, 7, 9, 0))
    for d in devices:
        if d.name in outputs:
            cmds = m.commands_for(d, s)
            assert all(c in outputs[d.name] for c in cmds), d.name
            # a demonstração real também roda a 2ª rodada: toda consulta precisa de saída de exemplo
            fu = m.followup_commands(d, {c: outputs[d.name][c] for c in cmds}, s)
            assert all(c in outputs[d.name] for c in fu), (d.name, [c for c in fu if c not in outputs[d.name]])
            cmds = cmds + [c for c in fu if c not in cmds]
            dr = DeviceResult(d, reachable=True)
            dr.data = m.parse(d, {c: outputs[d.name][c] for c in cmds})
            dr.findings = m.evaluate(d, dr.data, s)
            run.results.append(dr)
    m.post_run(run, s, state)
    return m, run


def test_demo_rules():
    m, run = _run(BngHealthModule().demo_state(datetime(2026, 12, 7, 9, 0)))
    f = {(x.device, x.subject): x for x in run.findings}
    assert f[("BNG-HW-01", "Pool ipoe-pub-1")].severity == Severity.CRITICAL
    # pppoe-cgn-1 a 86% dentro do ip-pool-group poolpub (70%): uso em sequência, não alarma
    assert ("BNG-HW-01", "Pool pppoe-cgn-1") not in f or f[("BNG-HW-01", "Pool pppoe-cgn-1")].severity <= Severity.INFO
    assert f[("BNG-HW-01", "RADIUS radius-vero")].severity == Severity.WARNING
    assert f[("BNG-HW-01", "Pool NAT cgn-pub-1")].severity == Severity.CRITICAL
    assert "queda de 35%" in f[("BNG-HW-01", "Assinantes")].message
    assert f[("BNG-JN-01", "RADIUS aaa-vero")].severity == Severity.CRITICAL
    assert f[("BNG-JN-01", "CGNAT vms-1/1/0")].severity == Severity.CRITICAL
    assert "fora de ACTIVE" in f[("BNG-JN-01", "Assinantes")].message
    assert f[("CGNAT-JN-01", "Sessões NAT")].severity == Severity.CRITICAL
    # BNG-HW-02 (saída real do NE40): pool 01 a 99% mas o grupo tem folga → alerta, não crítico
    hw2 = f[("BNG-HW-02", "Pool pool-cgnat-pppoe-dynamic-01")]
    assert hw2.severity == Severity.WARNING and "grupo pppoe-vero, pppoe-empresas" in hw2.message
    assert not any(x.device == "BNG-HW-02" and x.severity >= Severity.WARNING and x is not hw2 for x in run.findings)
    # BNG-JN-02: total estável e IPv6 caiu 43% → alerta específico de IPv6 (DHCPv6/PD, RA)
    jn2 = [x for x in run.findings if x.device == "BNG-JN-02" and x.severity >= Severity.WARNING]
    assert [x.subject for x in jn2] == ["Assinantes IPv6"] and "só o IPv6 caiu" in jn2[0].message
    # BNG-HW-01: IPv6 caiu junto com a queda geral → só informação (o alarme de Assinantes já cobre)
    assert f[("BNG-HW-01", "Assinantes IPv6")].severity == Severity.INFO
    s = m.summarize(run)
    assert s["subscribers"] == 11846 + 6402 + 5536 + 3210 and s["cgnat_devices"] == 3 and "VLAN" not in s["by_type"]


def test_first_run_no_drop_and_state_saved():
    state = {}
    m, run = _run(state)
    assert not any("queda" in x.message for x in run.findings)
    assert state["counts"]["BNG-HW-01"]["subscribers"] == 11846
    assert state["counts"]["CGNAT-JN-01"]["subscribers"] is None


def test_commands_with_and_without_cgnat():
    m = BngHealthModule()
    s = load_settings(None)
    plain = m.commands_for(Device("B", "1", "huawei", series="ne"), s)
    assert plain == ["display access-user online-total-number", "display access-user", "display ip pool",
                     "display ip-pool pool-usage",
                     "display current-configuration configuration aaa | exclude cipher",
                     "display current-configuration | include ip.pool",
                     "display radius-server configuration", "display license resource usage",
                     "display ipv6 pool", "display ipv6 prefix", "display ipv6-pool pool-usage"]
    s2 = load_settings(None)
    s2.setdefault("modules", {})["bng"] = {"pool_group_domain": False}
    assert not any("aaa" in c for c in m.commands_for(Device("B", "1", "huawei", series="ne"), s2))
    s3 = load_settings(None)
    s3.setdefault("modules", {})["bng"] = {"checks": ["subscribers"]}
    assert not any("aaa" in c for c in m.commands_for(Device("B", "1", "huawei", series="ne"), s3))
    cg = m.commands_for(Device("B", "1", "juniper", vars={"bng": {"cgnat": True, "cgnat_card": "msmpc"}}), s)
    assert "show services nat pool detail" in cg and "show subscribers summary" in cg
    only = m.commands_for(Device("C", "1", "juniper", vars={"bng": {"cgnat": True, "subscribers": False}}), s)
    assert only == ["show services nat source pool all", "show services sessions count",
                    "show services service-sets summary"]
    s["modules"] = {"bng": {"_force_cgnat": True, "checks": ["cgnat"]}}
    assert m.commands_for(Device("B", "1", "huawei"), s) == ["display nat address-group usage",
                                                             "display nat session table size", "display nat instance"]


def test_supports():
    m = BngHealthModule()
    assert m.supports(Device("A", "1", "huawei", series="ne", role="bng"))
    assert m.supports(Device("A", "1", "juniper", series="mx", tags=["cgnat"]))
    assert m.supports(Device("A", "1", "juniper", vars={"bng": {"cgnat": True}}))
    assert not m.supports(Device("A", "1", "huawei", series="ne", role="borda"))      # roteador comum: fora
    assert not m.supports(Device("A", "1", "huawei", series="s", role="bng"))
    assert not m.supports(Device("A", "1", "juniper", series="qfx", role="bng"))
    assert not m.supports(Device("A", "1", "huawei", series="olt", role="bng"))
    assert not m.supports(Device("A", "1", "cisco_xr", role="bng"))


def test_min_subscribers_and_zero_nat_sessions():
    m = BngHealthModule()
    s = load_settings(None)
    d = Device("B", "1", "juniper", vars={"bng": {"min_subscribers": 10000, "cgnat": True}})
    data = m.parse(d, {"show subscribers summary": sample("juniper2_subscribers_summary.txt"),
                       "show services sessions count": "Interface    Session Count\nvms-1/0/0    0\n"})
    subj = {(x.subject, x.severity) for x in m.evaluate(d, data, s)}
    assert ("Assinantes", Severity.CRITICAL) in subj and ("CGNAT", Severity.CRITICAL) in subj


@pytest.mark.parametrize("cmd", ["display access-user online-total-number", "display nat address-group usage",
                                 "show subscribers summary", "show network-access aaa radius-servers",
                                 "show services nat source pool all", "show services service-sets summary"])
def test_bng_commands_allowed(cmd):
    from noc_toolkit.core.connection import assert_read_only
    assert_read_only(cmd)


def test_bng_cli_demo(tmp_path):
    from noc_toolkit.cli import main
    assert main(["bng", "--demo", "-q", "-o", str(tmp_path)]) == 2
    html = next(tmp_path.glob("bng_health_*_DEMO.html")).read_text()
    assert "Visão por equipamento" in html and "CGNAT-JN-01" in html and "cgn-pool-1" in html


def test_unparsed_in_environment_and_system():
    from noc_toolkit.core.models import Device
    from noc_toolkit.modules.environment.module import EnvironmentHealthModule
    from noc_toolkit.modules.system.module import SystemHealthModule
    d = Device("R", "10.0.0.1", "huawei", series="ne")
    env = EnvironmentHealthModule().parse(d, {"display power": "formato desconhecido 1 2 3\nxyz 9\n"})
    assert "display power" in env["unparsed"]
    sysd = SystemHealthModule().parse(d, {"display cpu-usage": "formato desconhecido 1 2 3\n"})
    assert "display cpu-usage" in sysd["unparsed"]


def test_pool_metrics_and_executive_trend():
    from datetime import date
    from noc_toolkit.core.executive import build_pool_trends
    m, run = _run(BngHealthModule().demo_state(datetime(2026, 12, 7, 9, 0)))
    hw2 = next(r for r in run.results if r.device.name == "BNG-HW-02")
    mt = m.metrics(hw2)["pools"]
    assert mt["pppoe-vero, pppoe-empresas"][2] == "grupo" and "debito" not in mt   # débito = cativo, fora
    hw1 = m.metrics(next(r for r in run.results if r.device.name == "BNG-HW-01"))["pools"]
    # Huawei com uso por domínio: o IPv4 vem do domínio (não do grupo), e os prefixos IPv6 entram por tipo
    assert hw1["domínio bras-empire, vero-nacional"] == [25270, 36320, "domínio IPv4"]
    assert "poolpub (bras-empire, vero-nacional)" not in hw1 and "domínio debito" not in hw1
    assert hw1["prefix_ipv6_pd"] == [61815, 65536, "IPv6 PD"] and hw1["prefix_ipv6_ndra"][2] == "IPv6 ND/RA"
    assert "debito-v6" not in hw1
    assert "pool-cgnat-pppoe-dynamic-01" not in mt          # já contado no grupo
    ev = [{"ts": f"2026-12-0{d}T08:00:00", "device": "B", "module": "bng", "type": "metrica",
           "pools": {"g": [700 + 20 * d, 1000, "grupo"], "s": [100, 1000, "pool"]}} for d in range(1, 8)]
    t = {x["link"]: x for x in build_pool_trends(ev, date(2026, 12, 1), date(2026, 12, 7))}
    assert t["g"]["status"] == "atenção" and t["g"]["last"] == 84.0 and t["g"]["slope"] == 2.0 and t["g"]["eta_days"] == 8
    assert t["s"]["status"] == "estável" and t["s"]["eta_days"] is None


def test_juniper_pool_links():
    from noc_toolkit.modules.bng.parsers import group_pools, parse_pool_links
    assert parse_pool_links(sample("juniper_pool_links.txt")) == {"pool-pppoe-1": ["pool-pppoe-1", "pool-pppoe-ovf"]}
    ch = parse_pool_links("set access address-assignment pool a link b\nset access address-assignment pool b link c\n")
    assert ch == {"a": ["a", "b", "c"]}
    hier = parse_pool_links("pool a {\n    link b;\n    family inet { network 10.0.0.0/16; }\n}\npool b {\n  link a;\n}\n")
    assert hier == {"a": ["a", "b"]}                     # ciclo não trava
    assert parse_pool_links("") == {}
    pools = {p.name: p for p in parse_pools(sample("juniper_address_pools.txt"))}
    gs = group_pools(list(pools.values()), {}, None, parse_pool_links(sample("juniper_pool_links.txt")))
    assert [(g.name, g.source, len(g.pools)) for g in gs] == [("pool-pppoe-1", "link", 2)]
    # configurado continua com prioridade
    gc = group_pools(list(pools.values()), {"pool_groups": {"x": ["^pool-pppoe"]}}, None,
                     parse_pool_links(sample("juniper_pool_links.txt")))
    assert [g.source for g in gc] == ["config"]


def test_juniper_link_command_and_demo():
    from noc_toolkit.core.connection import assert_read_only
    from noc_toolkit.modules.bng.module import LINK_CMD
    assert_read_only(LINK_CMD)
    m = BngHealthModule()
    assert LINK_CMD in m.commands_for(Device("J", "1", "juniper", series="mx"), load_settings(None))
    m, run = _run(BngHealthModule().demo_state(datetime(2026, 12, 7, 9, 0)))
    f = {(x.device, x.subject): x for x in run.findings}
    # pool cheio dentro de cadeia `link` é normal: não vira achado, só observação no pool
    assert ("BNG-JN-01", "Pool pool-pppoe-1") not in f
    jn = next(r for r in run.results if r.device.name == "BNG-JN-01")
    p1 = next(p for p in jn.data["pools"] if p.name == "pool-pppoe-1")
    assert p1.severity == Severity.INFO and "normal em cadeia" in p1.issues[0][1]


def test_juniper_pool_links_real_mx204():
    """Saída real de um MX204: uma cadeia de 125 pools, linhas fora de ordem e saltos (42→44, 97→126, 138→141)."""
    from noc_toolkit.modules.bng.parsers import Pool, group_pools, parse_pool_links
    ch = parse_pool_links(sample("juniper_pool_links_mx204.txt"))
    assert list(ch) == ["pool-1"]
    c = ch["pool-1"]
    assert len(c) == 125 and c[:3] == ["pool-1", "pool-12", "pool-13"] and c[-1] == "pool-166"
    assert c[c.index("pool-42") + 1] == "pool-44" and c[c.index("pool-97") + 1] == "pool-126"
    assert c[c.index("pool-138") + 1] == "pool-141" and "pool-43" not in c and "pool-98" not in c
    pools = [Pool(n, total=254, used=254 if i < 100 else 10) for i, n in enumerate(c)]
    g = group_pools(pools, {}, None, ch)
    assert len(g) == 1 and g[0].source == "link" and len(g[0].pools) == 125 and g[0].free == 25 * 244
    # avaliação: 100 pools cheios não geram 100 achados — só a cadeia alarma
    m = BngHealthModule()
    d = Device("MX", "10.0.0.1", "juniper", series="mx", role="bng")
    rows = ["Pool Name        Family    Total     Used      Used(%)"] + \
        [f"{n:<16} inet      254       {254 if i < 100 else 10:<9} 0" for i, n in enumerate(c)]
    from noc_toolkit.modules.bng.module import LINK_CMD
    data = m.parse(d, {"show network-access address-assignment address-pools": "\n".join(rows),
                       LINK_CMD: sample("juniper_pool_links_mx204.txt")})
    fs = m.evaluate(d, data, load_settings(None))
    assert [x.subject for x in fs] == ["Cadeia de pools pool-1"]
    assert fs[0].severity == Severity.WARNING and fs[0].message == "81% em uso na cadeia (≥ 80%)"


def test_subscriber_license_and_metric():
    from noc_toolkit.modules.bng.parsers import License, parse_license, subscriber_license
    assert subscriber_license(parse_license(sample("huawei_license.txt"))).installed == 12800
    assert subscriber_license(parse_license(sample("juniper_license.txt"))).feature == "scale-subscriber"
    assert subscriber_license([License("scale-l2tp", 0, 1000), License("services-cgnat", 1, 10)]) is None
    m, run = _run(BngHealthModule().demo_state(datetime(2026, 12, 7, 9, 0)))
    hw1 = next(r for r in run.results if r.device.name == "BNG-HW-01")
    mt = m.metrics(hw1)
    assert mt["subscribers"] == 11846 and mt["sub_license"] == 12800


def test_no_name_grouping_when_device_has_links():
    from noc_toolkit.modules.bng.parsers import Pool, group_pools, parse_pool_links
    ch = parse_pool_links(sample("juniper_pool_links_mx204.txt"))
    names = ch["pool-1"] + ["pool-43", "pool-98", "pool-99", "pool-139"]
    gs = group_pools([Pool(n, total=254, used=10) for n in names], {}, None, ch)
    assert [g.name for g in gs] == ["pool-1"]                  # sem grupo "pool" com os que estão fora da cadeia
    assert len(group_pools([Pool(n, total=254, used=10) for n in ("pool-43", "pool-98")], {})) == 1   # sem link: pelo nome



# --------------------------------------------------------------------------- IPv6
def test_ipv6_subscriber_stack_huawei():
    s = parse_subscribers(sample("huawei_access_user_total.txt"))
    assert s.by_stack == {"IPv4": 2950, "IPv6": 8, "Dual-stack": 8888}
    assert s.v6 == 8896 and s.v6_share == 75.1
    assert "IPv6" not in s.by_type and "Dual-stack" not in s.by_type        # pilha ≠ tipo de acesso
    assert s.by_type["PPPoE"] == 10212 and s.by_type["IPoE"] == 1634


def test_ipv6_juniper_bindings_and_inet6_pools():
    from noc_toolkit.modules.bng.parsers import parse_dhcpv6_bindings
    assert parse_dhcpv6_bindings(sample("juniper_dhcpv6_binding_summary.txt")) == 4290
    assert parse_dhcpv6_bindings("1820 clients, (0 init)") == 1820
    assert parse_dhcpv6_bindings("nada") is None
    m = BngHealthModule()
    d = Device("J", "1", "juniper", series="mx", role="bng")
    data = m.parse(d, {"show subscribers summary": sample("juniper_subscribers_summary.txt"),
                       "show network-access address-assignment address-pools": sample("juniper_address_pools.txt"),
                       "show dhcpv6 server binding summary": sample("juniper_dhcpv6_binding_summary.txt")})
    assert [p.name for p in data["pools_v6"]] == ["pool-v6-pd"]
    assert "pool-v6-pd" not in [p.name for p in data["pools"]]               # fora dos grupos IPv4
    assert data["subscribers"].v6 == 4290


def test_ipv6_huawei_lists_followup_and_rules():
    """NE40: `display ipv6 pool`/`prefix` são listas sem uso; o uso vem de `display ipv6 prefix NOME`."""
    from noc_toolkit.modules.bng.parsers import parse_ipv6_pool_list, parse_ipv6_prefixes
    assert parse_ipv6_pool_list(sample("huawei_ipv6_pool_list.txt"))[1] == ("pool_ipv6_pd", "BAS DELEGATION")
    lst = parse_ipv6_prefixes(sample("huawei_ipv6_prefix_list.txt"))
    assert [(p.name, p.v6_type, p.prefix) for p in lst][:2] == [
        ("prefix_ipv6_ndra", "LOCAL", "2001:db8:d0::/44"), ("prefix_ipv6_pd", "DELEGATION", "2001:db8:200::/40")]
    assert all(p.total is None for p in lst)
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    st = load_settings(None)
    out = {"display ipv6 pool": sample("huawei_ipv6_pool_list.txt"),
           "display ipv6 prefix": sample("huawei_ipv6_prefix_list.txt")}
    fu = [c for c in m.followup_commands(d, out, st) if c.startswith("display ipv6 prefix ")]
    assert fu == ["display ipv6 prefix prefix_ipv6_ndra", "display ipv6 prefix prefix_ipv6_pd",
                  "display ipv6 prefix debito-v6", "display ipv6 prefix debito-wan"]
    # sem a 2ª rodada: lista reconhecida (nada de "saída não reconhecida"), uso não informado = INFO
    data = m.parse(d, out)
    assert "unparsed" not in data and len(data["v6_pool_list"]) == 6 and len(data["pools_v6"]) == 4
    f = m.evaluate(d, data, st)
    assert all(x.severity <= Severity.INFO for x in f)
    assert any("uso não informado para 4 prefixo(s)" in x.message for x in f)
    # com o detalhe: PD /40 entregando /56 = 65536 prefixos; uso 94% → crítico
    out["display ipv6 prefix prefix_ipv6_pd"] = sample("huawei_ipv6_prefix_detail_pd.txt")
    out["display ipv6 prefix prefix_ipv6_ndra"] = sample("huawei_ipv6_prefix_detail_ndra.txt")
    data = m.parse(d, out)
    v6 = {p.name: p for p in data["pools_v6"]}
    assert v6["prefix_ipv6_pd"].total == 65536 and v6["prefix_ipv6_pd"].deleg_len == 56
    assert v6["prefix_ipv6_pd"].prefix == "2001:db8:200::/40" and v6["prefix_ipv6_pd"].v6_type == "DELEGATION"
    assert v6["prefix_ipv6_ndra"].total == 262143 and v6["prefix_ipv6_ndra"].usage == 4.6
    f = {x.subject: x for x in m.evaluate(d, data, st)}
    assert f["Pool IPv6 prefix_ipv6_pd"].severity == Severity.CRITICAL
    assert "Pool IPv6 prefix_ipv6_ndra" not in f
    # PD sem contagem total/livre: capacidade pelo tamanho; LOCAL sem contagem não é estimado
    txt = "Prefix Name : x\nPrefix Type : DELEGATION\nPrefix Address : 2001:db8::/48\n" \
          "Delegation Prefix Length : 56\nUsed Prefix Count : 128\n"
    p = parse_ipv6_prefixes(txt)[0]
    assert (p.total, p.used, p.usage) == (256, 128, 50.0)
    assert parse_ipv6_prefixes(txt.replace("DELEGATION", "LOCAL"))[0].total is None
    # ignore_pools e ipv6_prefix_detail
    st.setdefault("modules", {})["bng"] = {"ignore_pools": ["debito"]}
    assert len([c for c in m.followup_commands(d, out, st) if c.startswith("display ipv6 prefix ")]) == 2
    st["modules"]["bng"] = {"ipv6_prefix_detail": False, "ipv6_pool_detail": False}
    assert m.followup_commands(d, out, st) == []
    assert m.followup_commands(Device("J", "1", "juniper", series="mx"), out, st) == []

def test_ipv6_min_share_and_zero():
    m = BngHealthModule()
    s = load_settings(None)
    s.setdefault("modules", {})["bng"] = {"ipv6_min_share": 80}
    d = Device("H", "1", "huawei", series="ne", role="bng")
    data = m.parse(d, {"display access-user online-total-number": sample("huawei_access_user_total.txt")})
    f = {x.subject: x for x in m.evaluate(d, data, s)}
    assert "só 75%" in f["Assinantes IPv6"].message
    # IPv6 zerou com o total estável → crítico
    from noc_toolkit.core.models import DeviceResult, RunResult
    txt = sample("huawei_access_user_total.txt").replace(": 8888", ": 0").replace("IPv6 users                                  : 8",
                                                                                "IPv6 users                                  : 0")
    run = RunResult("bng", "x", started_at=datetime(2026, 12, 8, 13, 0))
    dr = DeviceResult(d, reachable=True)
    dr.data = m.parse(d, {"display access-user online-total-number": txt})
    dr.findings = []
    run.results.append(dr)
    m.post_run(run, load_settings(None), {"counts": {"H": {"ts": "2026-12-08T12:00:00", "subscribers": 11846,
                                                           "subscribers_v6": 8896}}})
    msg = next(x for x in dr.findings if x.subject == "Assinantes IPv6")
    assert msg.severity == Severity.CRITICAL and "IPv6 zerou" in msg.message and "só o IPv6 caiu" in msg.message


def test_ipv6_commands_follow_checks():
    m = BngHealthModule()
    d = Device("J", "1", "juniper", series="mx")
    s = load_settings(None)
    s.setdefault("modules", {})["bng"] = {"checks": ["subscribers", "pools", "radius", "license", "cgnat"]}
    assert "show dhcpv6 server binding summary" in m.commands_for(d, s)       # settings antigos: IPv6 vai junto
    s["modules"]["bng"] = {"checks": ["radius"]}
    assert "show dhcpv6 server binding summary" not in m.commands_for(d, s)
    s["modules"]["bng"] = {"checks": ["ipv6"]}                                # -C ipv6 sozinho
    cmds = m.commands_for(d, s)
    assert "show dhcpv6 server binding summary" in cmds and "show subscribers summary" in cmds
    s["modules"]["bng"] = {"ipv6": False}
    assert "show dhcpv6 server binding summary" not in m.commands_for(d, s)


def test_huawei_ne40_prefix_detail_real_format():
    """Saída real do NE40 (prefixos trocados por 2001:db8): contadores Bound/RADIUS não são o uso."""
    from noc_toolkit.modules.bng.parsers import parse_ipv6_prefixes
    pd = parse_ipv6_prefixes(sample("huawei_ipv6_prefix_detail_pd.txt"))[0]
    assert (pd.v6_type, pd.prefix, pd.deleg_len) == ("DELEGATION", "2001:db8:200::/40", 56)
    assert (pd.total, pd.used, pd.free) == (65536, 61815, 3721)          # livres + em uso = 2^(56-40)
    nd = parse_ipv6_prefixes(sample("huawei_ipv6_prefix_detail_ndra.txt"))[0]
    assert (nd.v6_type, nd.total, nd.used) == ("LOCAL", 262143, 12127)


def test_huawei_domains_with_ip_pool_group():
    from noc_toolkit.modules.bng.parsers import (parse_domains, parse_domains_v6, parse_ip_pool_groups,
                                                 resolve_pool_groups)
    aaa = sample("huawei_aaa_pool_group.txt")
    assert parse_domains(aaa) == {"bras-empire": ["@poolpub"], "debito": ["@debito-group"],
                                  "vero-nacional": ["@poolpub"]}
    assert parse_domains_v6(aaa)["debito"] == ["pool-debito-v6", "wan-debito-v6"]
    g = parse_ip_pool_groups(sample("huawei_ip_pool_group.txt"))
    assert g == {"poolpub": ["pppoe-cgn-1", "pppoe-cgn-2", "pppoe-pub-1"], "debito-group": ["debito-1"]}
    assert resolve_pool_groups(parse_domains(aaa), g)["vero-nacional"] == ["pppoe-cgn-1", "pppoe-cgn-2", "pppoe-pub-1"]
    # no módulo: os dois domínios do mesmo grupo viram um grupo só, nomeado pelo ip-pool-group
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    from noc_toolkit.modules.bng.module import AAA_CMD, POOL_GROUP_CMD
    data = m.parse(d, {"display ip pool": sample("huawei_ip_pool.txt"), AAA_CMD: aaa,
                       POOL_GROUP_CMD: sample("huawei_ip_pool_group.txt")})
    m.evaluate(d, data, load_settings(None))
    names = [x.name for x in data["pool_groups"]]
    assert "poolpub (bras-empire, vero-nacional)" in names
    # sem a saída dos grupos: INFO e nada de grupo por domínio
    data = m.parse(d, {"display ip pool": sample("huawei_ip_pool.txt"), AAA_CMD: aaa})
    f = m.evaluate(d, data, load_settings(None))
    assert any("ip-pool-group não encontrados (debito-group, poolpub)" in x.message for x in f)


def test_ne40_pool_group_real_output_and_ipv6_with_pools():
    from noc_toolkit.modules.bng.parsers import parse_ip_pool_groups
    g = parse_ip_pool_groups(sample("huawei_ip_pool_group_ne40.txt"))
    assert g == {"debito-group": ["debito"],
                 "poolpub": ["pool-cgnat-pppoe-dynamic-01", "pool-cgnat-pppoe-dynamic-02"]}   # `acl ip-pool` fora
    m = BngHealthModule()
    s = load_settings(None)
    s.setdefault("modules", {})["bng"] = {"checks": ["ipv6", "pools"]}       # -C ipv6 -C pools
    cmds = m.commands_for(Device("H", "1", "huawei", series="ne", role="bng"), s)
    assert "display access-user online-total-number" in cmds and "display ipv6 prefix" in cmds
    summ = {"devices_total": 1, "devices_unreachable": 0, "subscribers": None, "pools_bad": 0, "pools_total": 4,
            "radius_down": 0, "radius_total": 0, "cgnat_devices": 0, "critical": 0, "warning": 0}
    line = m.summary_line(summ)
    assert "assinantes não coletados" in line and "RADIUS" not in line and "CGNAT" not in line


def test_ne40_domain_usage_real_output():
    from noc_toolkit.modules.bng.parsers import (merge_domain_usage, parse_domain_users, parse_ip_pool_usage,
                                                 parse_ipv6_pool_usage)
    au = sample("huawei_access_user_ne40.txt")
    sub = parse_subscribers(au)
    assert sub.total == 8705 and sub.by_stack == {"IPv4": 529, "IPv6": 0, "Dual-stack": 8174}
    assert sub.v6 == 8174 and sub.v6_share == 93.9
    users = parse_domain_users(au)
    assert users["vero-nacional"] == 8703 and users["default_admin"] == 2
    v4 = parse_ip_pool_usage(sample("huawei_ip_pool_usage_ne40.txt"))
    assert v4["bras-empire"] == (16378, 8561) and "Total" not in v4 and "total" not in "".join(v4)
    v6 = parse_ipv6_pool_usage(sample("huawei_ipv6_pool_usage_ne40.txt"))
    assert v6["vero-nacional"] == {"v6_addr": (262143, 7820), "v6_ndra": (0, 0), "v6_pd": (65536, 8107)}
    assert not any(k.lower().startswith("total") for k in v6)
    rows = merge_domain_usage(v4, v6, users)
    assert [r.domains for r in rows] == [["bras-empire", "vero-nacional"], ["debito"]]   # sem default0/1/admin
    assert rows[0].users == 8703 and rows[0].usage["v6_pd"].usage == 12.3 and "v6_ndra" not in rows[0].usage
    # no módulo: domínio sem grupo/prefixo que cubra → alarma pelo domínio
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    from noc_toolkit.modules.bng.module import V4_DOMAIN_USAGE, V6_DOMAIN_USAGE
    hot = sample("huawei_ip_pool_usage_ne40.txt").replace("16378  8561    52%", "16378 15000    91%")
    data = m.parse(d, {"display access-user online-total-number": au, V4_DOMAIN_USAGE: hot,
                       V6_DOMAIN_USAGE: sample("huawei_ipv6_pool_usage_ne40.txt")})
    assert data["subscribers"].by_domain == {"default_admin": 2, "vero-nacional": 8703}
    f = {x.subject: x for x in m.evaluate(d, data, load_settings(None))}
    assert f["Domínio bras-empire, vero-nacional"].severity == Severity.CRITICAL
    assert "IPv4: 92% em uso no domínio" in f["Domínio bras-empire, vero-nacional"].message


def test_ne40_online_total_number_dual_users():
    """NE40 escreve "Dual users" no online-total-number; "IPv6 users" = só IPv6 (esperado 0)."""
    s = parse_subscribers(sample("huawei_access_user_total_ne40.txt"))
    assert s.total == 8699 and s.by_stack == {"IPv4": 528, "IPv6": 0, "Dual-stack": 8171}
    assert s.v6 == 8171 and s.v6_only == 0 and s.stack_gap == 0
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    cmd = "display access-user online-total-number"
    f = m.evaluate(d, m.parse(d, {cmd: sample("huawei_access_user_total_ne40.txt")}), load_settings(None))
    assert not [x for x in f if x.subject == "Assinantes IPv6"]
    # assinantes só com IPv6 → alerta (ipv6_only_max: 0); -1 desliga
    txt = sample("huawei_access_user_total_ne40.txt").replace("IPv6 users   : 0", "IPv6 users   : 12") \
        .replace("Dual users   : 8171", "Dual users   : 8159")
    data = m.parse(d, {cmd: txt})
    f = {x.subject: x for x in m.evaluate(d, data, load_settings(None))}
    assert f["Assinantes IPv6"].severity == Severity.WARNING and "12 assinante(s) só com IPv6" in f["Assinantes IPv6"].message
    st = load_settings(None)
    st.setdefault("modules", {})["bng"] = {"ipv6_only_max": -1}
    assert not [x for x in m.evaluate(d, m.parse(d, {cmd: txt}), st) if x.subject == "Assinantes IPv6"]
    # rótulo desconhecido → INFO de contagem incompleta
    data = m.parse(d, {cmd: sample("huawei_access_user_total_ne40.txt").replace("Dual users", "Xyz users")})
    assert any("contagem por pilha incompleta" in x.message for x in m.evaluate(d, data, load_settings(None)))


def test_ip_pool_group_first_pool_full_is_info():
    """NE40: pool-cgnat-pppoe-dynamic-01 a 99% com o poolpub a 52% — o ip-pool-group usa os pools em sequência."""
    from noc_toolkit.modules.bng.module import AAA_CMD, POOL_GROUP_CMD
    from noc_toolkit.modules.bng.parsers import Pool
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    data = m.parse(d, {AAA_CMD: sample("huawei_aaa_pool_group.txt"),
                       POOL_GROUP_CMD: sample("huawei_ip_pool_group_ne40.txt")})
    data["pools"] = [Pool("pool-cgnat-pppoe-dynamic-01", total=8189, used=8150),
                     Pool("pool-cgnat-pppoe-dynamic-02", total=8189, used=411)]
    f = m.evaluate(d, data, load_settings(None))
    assert not [x for x in f if x.severity >= Severity.WARNING]
    p1 = data["pools"][0]
    assert p1.severity == Severity.INFO and "normal no ip-pool-group" in p1.issues[0][1]
    assert data["pool_groups"][0].name == "poolpub (bras-empire, vero-nacional)" and data["pool_groups"][0].ordered


def test_part1_domain_rules():
    from noc_toolkit.modules.bng.module import AAA_CMD, DOMAIN_USERS_CMD, POOL_GROUP_CMD
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    st = load_settings(None)
    tot = "display access-user online-total-number"
    # online por domínio vem do `display access-user`; os totais continuam do online-total-number
    au = sample("huawei_access_user_ne40.txt").replace("default1                           : 0",
                                                       "default1                           : 4")
    data = m.parse(d, {tot: sample("huawei_access_user_total_ne40.txt"), DOMAIN_USERS_CMD: au})
    assert data["subscribers"].total == 8699 and data["subscribers"].by_domain["default1"] == 4
    f = {x.subject: x for x in m.evaluate(d, data, st)}
    assert f["Domínio default1"].severity == Severity.WARNING and "4 assinante(s)" in f["Domínio default1"].message
    # versão que lista usuário a usuário: ignora com INFO
    big = "\n".join(f"{i}  user{i}@vero  10.0.{i // 250}.{i % 250}  aaaa-bbbb-{i:04x}" for i in range(600))
    data = m.parse(d, {tot: sample("huawei_access_user_total_ne40.txt"), DOMAIN_USERS_CMD: big})
    assert data["domain_users"] == {} and any("usuário a usuário" in n[2] for n in data["notes"])
    st2 = load_settings(None)
    st2.setdefault("modules", {})["bng"] = {"domain_users": False}
    assert DOMAIN_USERS_CMD not in m.commands_for(d, st2)
    # ip-pool-group inexistente (configuração lida) e vazio → ALERTA
    groups = sample("huawei_ip_pool_group_ne40.txt").replace(" ip-pool debito\n", "")
    aaa = (" domain bras-empire\n  ip-pool-group poolX\n  ipv6-pool pool_ipv6_pd\n"
           " domain debito\n  ip-pool-group debito-group\n domain vero-nacional\n  ip-pool-group poolpub\n")
    data = m.parse(d, {AAA_CMD: aaa, POOL_GROUP_CMD: groups})
    f = {x.subject: x for x in m.evaluate(d, data, st)}
    assert "não existe" in f["Grupo de pools poolX"].message and "bras-empire" in f["Grupo de pools poolX"].message
    assert "está vazio" in f["Grupo de pools debito-group"].message
    assert f["Grupo de pools debito-group"].severity == Severity.WARNING


def test_part1_dual_to_v4_only_and_state():
    from noc_toolkit.core.models import DeviceResult, RunResult
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    cmd = "display access-user online-total-number"
    # antes: 528 só-IPv4 / 8171 dual; agora 4000 dual viraram só-IPv4 (total estável)
    txt = sample("huawei_access_user_total_ne40.txt").replace(": 528", ": 4528").replace(": 8171", ": 4171")
    run = RunResult("bng", "x", started_at=datetime(2026, 12, 8, 13, 0))
    dr = DeviceResult(d, reachable=True)
    dr.data = m.parse(d, {cmd: txt})
    dr.findings = []
    run.results.append(dr)
    state = {"counts": {"H": {"ts": "2026-12-08T12:00:00", "subscribers": 8699, "subscribers_v6": 8171,
                              "subscribers_v4_only": 528}}}
    m.post_run(run, load_settings(None), state)
    x = next(f for f in dr.findings if f.subject == "Assinantes IPv6")
    assert "Os só-IPv4 subiram 4000 (528 → 4528)" in x.message and "reconectando sem IPv6" in x.message
    assert state["counts"]["H"]["subscribers_v4_only"] == 4528 and state["counts"]["H"]["subscribers_v6_only"] == 0
    assert m.metrics(dr)["subscribers_v6_only"] == 0


def test_part2_captive_pools_and_suspended_count():
    from noc_toolkit.modules.bng.module import AAA_CMD, DOMAIN_USERS_CMD, POOL_GROUP_CMD, V4_DOMAIN_USAGE
    from noc_toolkit.modules.bng.parsers import Pool
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    st = load_settings(None)
    data = m.parse(d, {AAA_CMD: sample("huawei_aaa_pool_group.txt"),
                       POOL_GROUP_CMD: sample("huawei_ip_pool_group_ne40.txt"),
                       V4_DOMAIN_USAGE: sample("huawei_ip_pool_usage_ne40.txt").replace(
                           "509     0     0%", "509   500    98%"),
                       "display access-user online-total-number": sample("huawei_access_user_total_ne40.txt")})
    data["pools"] = [Pool("suspenso", total=253, used=250), Pool("debito", total=253, used=250),
                     Pool("pool-cgnat-pppoe-dynamic-01", total=8189, used=100)]
    f = m.evaluate(d, data, st)
    assert not [x for x in f if x.severity >= Severity.WARNING], [x.message for x in f]
    assert all(p.captive for p in data["pools"][:2]) and data["pools"][0].severity == Severity.INFO
    assert data["subscribers"].captive == 500                  # usados nos pools cativos (sem online por domínio)
    assert m.metrics(type("R", (), {"data": data})())["subscribers_captive"] == 500
    # com online por domínio, a contagem vem do domínio cativo
    au = sample("huawei_access_user_ne40.txt").replace("debito                             : 0",
                                                       "debito                             : 37")
    data = m.parse(d, {"display access-user online-total-number": sample("huawei_access_user_total_ne40.txt"),
                       DOMAIN_USERS_CMD: au})
    m.evaluate(d, data, st)
    assert data["subscribers"].captive == 37


def test_part2_radius_template_unused_and_time_not_ip():
    from noc_toolkit.modules.bng.module import AAA_CMD
    from noc_toolkit.modules.bng.parsers import parse_domains_radius, parse_radius
    rad = parse_radius("Server-template-name : radius-ispti-100\n"
                       "  Primary Authentication Server  : 00:56:49 10.10.1.11 :1812 :- :Down\n"
                       "  Secondary Authentication Server: 10.10.1.12 :1812 :- :Up\n"
                       "Server-template-name : radius-vero\n"
                       "  Primary Authentication Server  : 10.10.1.10 :1812 :- :Down\n"
                       "  Secondary Authentication Server: 10.10.1.13 :1812 :- :Up\n")
    assert [r.address for r in rad] == ["10.10.1.11", "10.10.1.12", "10.10.1.10", "10.10.1.13"]
    aaa = " domain vero-nacional\n  radius-server radius-vero\n  ip-pool-group poolpub\n"
    assert parse_domains_radius(aaa) == {"vero-nacional": ["radius-vero"]}
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    data = m.parse(d, {AAA_CMD: aaa})
    data["radius"] = rad
    f = {x.subject: x for x in m.evaluate(d, data, load_settings(None))}
    assert f["RADIUS radius-ispti-100"].severity == Severity.INFO and "não usado" in f["RADIUS radius-ispti-100"].message
    assert f["RADIUS radius-vero"].severity == Severity.WARNING


def test_part3_pool_prefix_link_and_route_check():
    from noc_toolkit.modules.bng.module import AAA_CMD, V6_PREFIX_LIST, V6_POOL_LIST
    from noc_toolkit.modules.bng.parsers import parse_bgp_route_present, parse_ipv6_pool_prefixes
    assert parse_ipv6_pool_prefixes(sample("huawei_ipv6_pool_detail_pd.txt")) == ["prefix_ipv6_pd"]
    assert parse_ipv6_pool_prefixes(" ipv6 pool x bas delegation\n  prefix pfx-1\n") == ["pfx-1"]
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    st = load_settings(None)
    out = {V6_POOL_LIST: sample("huawei_ipv6_pool_list.txt"), V6_PREFIX_LIST: sample("huawei_ipv6_prefix_list.txt"),
           AAA_CMD: sample("huawei_aaa_pool_group.txt")}
    fu = m.followup_commands(d, out, st)
    assert "display ipv6 pool pool_ipv6_pd" in fu and not any("bgp" in c for c in fu)
    st.setdefault("modules", {})["bng"] = {"ipv6_route_check": True}
    fu = m.followup_commands(d, out, st)
    # só PD global unicast (2001:db8:200::/40); debito-v6 é fd00::/48 (ULA) e fica de fora
    assert [c for c in fu if "bgp" in c] == ["display bgp ipv6 routing-table 2001:db8:200:: 40"]
    out["display ipv6 pool pool_ipv6_pd"] = sample("huawei_ipv6_pool_detail_pd.txt")
    out["display ipv6 prefix prefix_ipv6_pd"] = sample("huawei_ipv6_prefix_detail_pd.txt")
    out["display bgp ipv6 routing-table 2001:db8:200:: 40"] = "Info: The network does not exist.\n"
    data = m.parse(d, out)
    v6 = {p.name: p for p in data["pools_v6"]}
    assert v6["prefix_ipv6_pd"].v6_pools == ["pool_ipv6_pd"] and v6["prefix_ipv6_pd"].link_src == "equipamento"
    assert v6["prefix_ipv6_pd"].domains == ["bras-empire", "vero-nacional"]
    assert v6["prefix_ipv6_ndra"].v6_pools == ["pool_ipv6_ndra"] and v6["prefix_ipv6_ndra"].link_src == "nome"
    assert v6["debito-v6"].v6_pools == ["pool-debito-v6"] and v6["debito-v6"].domains == ["debito"]
    assert v6["prefix_ipv6_pd"].route == "ausente"
    f = [x for x in m.evaluate(d, data, st) if x.subject == "Pool IPv6 prefix_ipv6_pd"]
    assert any(x.severity == Severity.WARNING and "não está na tabela BGP" in x.message for x in f)
    ok = ("BGP local router ID : 10.0.0.1\n BGP routing table entry information of 2001:DB8:200::/40:\n"
          " From: 10.0.0.2\n Paths: 1 available, 1 best\n")
    assert parse_bgp_route_present(ok, "2001:db8:200::") is True
    assert parse_bgp_route_present("weird", "2001:db8:200::") is None


def test_part4_executive_ipv6_share():
    from datetime import date
    from noc_toolkit.core.executive import build_sub_trends
    ev = [{"ts": f"2026-12-0{d}T08:00:00", "device": "B", "type": "metrica",
           "values": {"subscribers": 1000, "subscribers_v6": 900 - 50 * d}} for d in range(1, 8)]
    x = build_sub_trends(ev, date(2026, 12, 1), date(2026, 12, 7))[0]
    assert x["v6_share"] == 55.0 and x["v6_delta"] == -30.0
    ev2 = [{"ts": "2026-12-01T08:00:00", "device": "C", "type": "metrica", "values": {"subscribers": 10}}]
    assert build_sub_trends(ev2, date(2026, 12, 1), date(2026, 12, 7))[0]["v6_share"] is None


def test_part5_pool_group_cache(tmp_path):
    from types import SimpleNamespace
    from noc_toolkit.core.models import DeviceResult, RunResult
    from noc_toolkit.modules.bng.module import AAA_CMD, POOL_GROUP_CMD
    m = BngHealthModule()
    st = load_settings(None)
    st.setdefault("general", {})["state_dir"] = str(tmp_path)
    m.configure(SimpleNamespace(check=None, cgnat=False, demo=False), st)
    d = Device("H", "1", "huawei", series="ne", role="bng")
    assert POOL_GROUP_CMD in m.commands_for(d, st)                 # sem cache: lê a configuração
    out = {AAA_CMD: sample("huawei_aaa_pool_group.txt"), POOL_GROUP_CMD: sample("huawei_ip_pool_group_ne40.txt")}
    run = RunResult("bng", "x", started_at=datetime.now())
    dr = DeviceResult(d, reachable=True, raw_outputs=dict(out))
    dr.data = m.parse(d, out)
    run.results.append(dr)
    m.post_run(run, st, None)
    assert (tmp_path / "bng_cache.json").exists()
    m.configure(SimpleNamespace(check=None, cgnat=False, demo=False), st)
    assert POOL_GROUP_CMD not in m.commands_for(d, st)             # dentro de pool_group_cache_hours
    data = m.parse(d, {AAA_CMD: sample("huawei_aaa_pool_group.txt")})
    assert data["ip_pool_groups"]["poolpub"] == ["pool-cgnat-pppoe-dynamic-01", "pool-cgnat-pppoe-dynamic-02"]
    assert data["pool_groups_cached"]
    st["modules"]["bng"] = {"pool_group_cache_hours": 0}
    assert POOL_GROUP_CMD in m.commands_for(d, st)                 # 0 = sempre lê
    # demonstração não usa nem grava cache
    m.configure(SimpleNamespace(check=None, cgnat=False, demo=True), st)
    assert m._cache == {}
    BngHealthModule._cache = {}


def test_part5_timings_and_credential_history(tmp_path):
    from noc_toolkit.core.history import HistoryStore
    from noc_toolkit.core.models import DeviceResult, RunResult
    from noc_toolkit.core.runner import _progress
    m = BngHealthModule()
    d = Device("H", "1", "huawei", series="ne", role="bng")
    hs = HistoryStore(tmp_path / "h.json")
    for i, cred in enumerate(["tacacs", "a10_local"]):
        run = RunResult("bng", "x", started_at=datetime(2026, 12, 8, 10 + i, 0))
        dr = DeviceResult(d, reachable=True, credential=cred, timings={"display x": 31.0})
        run.results.append(dr)
        hs.apply(m, run)
    assert any(f.subject == "Credencial" and "tacacs → a10_local" in f.message for f in dr.findings)
    assert hs.data["bng"]["H"]["_credential"] == "a10_local"
    assert any(e["type"] == "credencial" for e in hs.events)
    import io
    import sys
    buf, old = io.StringIO(), sys.stderr
    sys.stderr = buf
    try:
        _progress(1, 1, dr, False)
    finally:
        sys.stderr = old
    assert "mais lento: 'display x' 31.0s" in buf.getvalue()


def test_report_theme_toggle():
    from noc_toolkit.core.report import render_html
    m = BngHealthModule()
    from noc_toolkit.core.models import RunResult
    run = RunResult("bng", "BNG", started_at=datetime(2026, 12, 8, 10, 0))
    html = render_html(m, run, load_settings(None))
    assert 'id="theme-btn"' in html and "localStorage.getItem('noc-theme')" in html
    assert ":root[data-theme=dark]{color-scheme:dark; --bg:#0f141b" in html
    assert "@media (prefers-color-scheme: dark){ :root:not([data-theme=light]){ --bg:#0f141b" in html
