"""Huawei VRP: `compare configuration` em todos os módulos; configuração não salva = CRÍTICO."""
from types import SimpleNamespace

import pytest

from noc_toolkit.core import savedconfig
from noc_toolkit.core.connection import UnsafeCommandError, assert_read_only
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.runner import run_device

SAME_V8 = "Info: The current configuration is the same as the next startup configuration file.\n"
DIFF_V8 = """Warning: The current configuration is not the same as the next startup configuration file. There may be several differences, and the following are some of them:
====== Current configuration line 70 ======
 sysname PE-01
====== Configuration file line 69 ======
 sysname PE-1
====== Current configuration line 210 ======
 ip route-static 0.0.0.0 0 192.0.2.1
====== Configuration file line 208 ======
"""
DIFF_S = """====== Current configuration line 33 ======
interface Vlanif100
====== Configuration file line 33 ======
"""


@pytest.mark.parametrize("out,status,diffs", [
    (SAME_V8, "saved", 0),
    ("The current configuration is the same as the next startup configuration file.", "saved", 0),
    (DIFF_V8, "unsaved", 2),
    (DIFF_S, "unsaved", 1),
    ("Warning: The current configuration is not the same as the next startup configuration file.", "unsaved", 0),
    ("Error: The next startup configuration file does not exist.", "unsaved", 0),
    ("              ^\nError: Unrecognized command found at '^' position.", "unknown", 0),
    ("", "unknown", 0),
    ("algo inesperado", "unknown", 0),
])
def test_parse(out, status, diffs):
    info = savedconfig.parse(out)
    assert (info["status"], info["diffs"]) == (status, diffs), info


def test_findings():
    d = Device(name="PE-01", host="192.0.2.1", platform="huawei")
    f = savedconfig.finding(d, savedconfig.parse(DIFF_V8))
    assert f.severity is Severity.CRITICAL and "não salva" in f.message and "2 trecho" in f.message
    assert savedconfig.finding(d, savedconfig.parse(SAME_V8)) is None
    assert savedconfig.finding(d, savedconfig.parse("Error: Unrecognized command")).severity is Severity.INFO


@pytest.mark.parametrize("platform,series,cfg,expected", [
    ("huawei", "", {}, True), ("huawei", "ne", {}, True), ("huawei", "s", {}, True),
    ("huawei", "olt", {}, False), ("juniper", "mx", {}, False), ("cisco_xr", "", {}, False),
    ("huawei", "ne", {"general": {"check_saved_config": False}}, False),
])
def test_applies(platform, series, cfg, expected):
    d = Device(name="x", host="1.1.1.1", platform=platform, series=series)
    assert savedconfig.applies(d, cfg) is expected


def test_read_only_allows_only_compare_configuration():
    assert_read_only("compare configuration")
    assert_read_only("compare configuration | include line")
    for bad in ("compare", "compare configuration ; save", "compare configuration\nsave", "save",
                "compare configuration startup.cfg reboot"):
        with pytest.raises(UnsafeCommandError):
            assert_read_only(bad)


class _Mod:
    def commands_for(self, d, s): return ["display version"]
    def followup_commands(self, d, o, s): return []
    def parse(self, d, o):
        assert savedconfig.COMMAND not in o, "a saída do compare não pode ir para o leitor do módulo"
        return {}
    def evaluate(self, d, data, s): return []


def _factory(out, ran):
    class S:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): return None
        def run(self, c):
            ran.append(c)
            if c == savedconfig.COMMAND and isinstance(out, Exception):
                raise out
            return out if c == savedconfig.COMMAND else "ok"
    return S


CRED = SimpleNamespace(profile="default")


def test_runner_flags_unsaved_huawei_as_critical():
    ran = []
    d = Device(name="PE-01", host="192.0.2.1", platform="huawei", series="ne")
    dr = run_device(_Mod(), d, CRED, {"ssh": {}}, _factory(DIFF_V8, ran))
    assert ran == ["display version", "compare configuration"]
    assert dr.saved_config["status"] == "unsaved" and dr.severity is Severity.CRITICAL and not dr.error
    assert any(f.subject == savedconfig.SUBJECT for f in dr.findings)
    assert savedconfig.COMMAND not in dr.raw_outputs and savedconfig.COMMAND in dr.timings   # diff não é anexado


def test_runner_saved_and_other_platforms():
    ran = []
    d = Device(name="PE-01", host="192.0.2.1", platform="huawei")
    dr = run_device(_Mod(), d, CRED, {"ssh": {}}, _factory(SAME_V8, ran))
    assert dr.saved_config["status"] == "saved" and dr.severity is Severity.OK
    ran.clear()
    j = Device(name="MX-01", host="192.0.2.2", platform="juniper", series="mx")
    dr = run_device(_Mod(), j, CRED, {"ssh": {}}, _factory(SAME_V8, ran))
    assert ran == ["display version"] and dr.saved_config == {}
    ran.clear()
    dr = run_device(_Mod(), d, CRED, {"ssh": {}, "general": {"check_saved_config": False}}, _factory(DIFF_V8, ran))
    assert ran == ["display version"] and dr.severity is Severity.OK


def test_runner_command_failure_does_not_break_collection():
    ran = []
    d = Device(name="PE-01", host="192.0.2.1", platform="huawei")
    dr = run_device(_Mod(), d, CRED, {"ssh": {}}, _factory(OSError("timeout"), ran))
    assert not dr.error and dr.reachable and dr.saved_config["status"] == "unknown"
    assert dr.severity is Severity.INFO


def test_demo_report_section(tmp_path):
    from noc_toolkit.cli import main
    assert main(["system", "--demo", "-q", "-o", str(tmp_path)]) in (0, 1, 2)
    html = next(tmp_path.glob("system_health_*.html")).read_text(encoding="utf-8")
    assert "Configuração salva (Huawei — compare configuration)" in html
    assert "equipamentos Huawei com a configuração <b>não salva</b>" in html
    assert "Configuração não salva: running" in html                     # também na tabela de ocorrências


@pytest.mark.parametrize("module", ["system", "bng", "environment", "bgp", "ospf-mpls", "cgnat"])
def test_demo_no_false_unparsed_and_no_config_lines(tmp_path, module):
    """Regressão 0.35.0: o leitor dos módulos acusava "saída não reconhecida" e anexava o diff da configuração."""
    from noc_toolkit.cli import main
    main([module, "--demo", "-q", "-o", str(tmp_path), "--include-raw"])
    html = next(tmp_path.glob("*.html")).read_text(encoding="utf-8")
    assert '<b class="mono">compare configuration</b>' not in html
    assert "<td class=\"mono\">compare configuration</td>" not in html
    assert "UPLINK-NOVO" not in html and "next startup configuration file" not in html


def _run_with(results):
    from datetime import datetime
    from noc_toolkit.core.models import DeviceResult, RunResult
    run = RunResult(module="system", title="System Health Check", started_at=datetime(2026, 12, 9, 15, 0, 0))
    for name, status in results:
        dr = DeviceResult(device=Device(name=name, host="192.0.2.1", platform="huawei", series="s"))
        dr.saved_config = {"status": status, "diffs": 1, "detail": "1 trecho(s) diferente(s)"} if status else {}
        run.results.append(dr)
    return run


SETTINGS = {"general": {"report_header": "CGR"}}


def test_unsaved_report_only_when_there_are_unsaved(tmp_path):
    assert savedconfig.write_unsaved_report(_run_with([("A", "saved"), ("B", "unknown"), ("C", "")]),
                                            SETTINGS, tmp_path) is None
    assert list(tmp_path.iterdir()) == []
    p = savedconfig.write_unsaved_report(_run_with([("SW-B", "unsaved"), ("SW-A", "unsaved"), ("SW-OK", "saved"),
                                                    ("SW-U", "unknown")]), SETTINGS, tmp_path, source="x.html")
    assert p.name == "config-nao-salva_health_20261209_150000.html"
    html = p.read_text(encoding="utf-8")
    assert '<div class="banner critical">' in html and "2 equipamento(s) Huawei" in html
    assert html.index("SW-A") < html.index("SW-B") and "SW-OK" not in html            # só os não salvos, por nome
    assert "Algoritmos SSH negociados" not in html and "Configuração salva (Huawei" not in html
    assert "Não verificados" in html and "x.html" in html


def test_system_run_writes_unsaved_report_and_switch_off(tmp_path):
    from noc_toolkit.cli import main
    main(["system", "--demo", "-q", "-o", str(tmp_path / "a")])
    assert len(list((tmp_path / "a").glob("config-nao-salva_health_*_DEMO.html"))) == 1
    main(["bgp", "--demo", "-q", "-o", str(tmp_path / "b")])                        # só o system gera
    assert not list((tmp_path / "b").glob("config-nao-salva_*"))
    s = tmp_path / "s.yaml"
    s.write_text("general:\n  check_saved_config: false\n")
    main(["system", "--demo", "-q", "-o", str(tmp_path / "c"), "--settings", str(s)])
    assert not list((tmp_path / "c").glob("config-nao-salva_*"))


def test_unsaved_report_name_known_to_panel_and_cleanup():
    from pathlib import Path
    from noc_toolkit.core import cleanup
    assert cleanup._NAME.match("config-nao-salva_health_20261209_150000_DEMO.html")
    php = (Path(__file__).resolve().parent.parent / "web" / "panel_text.php").read_text(encoding="utf-8")
    assert "'config-nao-salva' => 'Configuração não salva (Huawei)'" in php


def test_unsaved_report_shows_tags(tmp_path):
    run = _run_with([("SW-A", "unsaved")])
    run.results[0].device.tags = ["regiao-sul"]
    html = savedconfig.write_unsaved_report(run, SETTINGS, tmp_path).read_text(encoding="utf-8")
    assert '<span class="tag">regiao-sul</span>' in html and "Filtrar por nome, IP, site, grupo, tag" in html
