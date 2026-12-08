from datetime import datetime

from noc_toolkit.core.cleanup import cleanup, report_time


def _mk(d, name, size=10):
    p = d / name
    p.write_bytes(b"x" * size)
    return p


def test_cleanup(tmp_path):
    now = datetime(2026, 12, 8, 12, 0)
    old = ["bgp_health_20260801_083000.html", "bgp_health_20260801_083000.pdf", "bgp_health_20260801_083000.json",
           "executivo_quedas_20260701-20260707_20260708_080000.html", "ospf-mpls_health_20260901_000000.html"]
    new = ["bng_health_20261201_101010.html", "gpon_health_20261207_071826_DEMO.html"]
    demo_old = ["system_health_20261120_101010_DEMO.html"]
    other = ["notas.txt", "bgp_health_lixo.html", "index.html"]
    for n in old + new + demo_old + other:
        _mk(tmp_path, n, 100)
    r = cleanup(tmp_path, 90, dry_run=True, now=now)
    assert sorted(p.name for p in r.removed) == sorted(old) and all((tmp_path / n).exists() for n in old)
    r = cleanup(tmp_path, 90, demo_days=7, now=now)
    assert sorted(p.name for p in r.removed) == sorted(old + demo_old) and r.freed == 600
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == sorted(new + other)
    assert report_time(tmp_path / "notas.txt") is None
    assert cleanup(tmp_path / "nao-existe", 90).errors


def test_cleanup_cli(tmp_path, capsys):
    from noc_toolkit import cli
    _mk(tmp_path, "bgp_health_20200101_000000.html")
    assert cli.main(["cleanup", "--keep-days", "30", "--dry-run", "-o", str(tmp_path)]) == 0
    assert "1 arquivo(s) seriam apagados" in capsys.readouterr().out
    assert cli.main(["cleanup", "--keep-days", "30", "-o", str(tmp_path)]) == 0
    assert not (tmp_path / "bgp_health_20200101_000000.html").exists()
    assert cli.main(["cleanup", "--keep-days", "0", "-o", str(tmp_path)]) == cli.EXIT_ERROR
