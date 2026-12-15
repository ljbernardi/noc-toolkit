"""Arquivo mensal dos relatórios antigos (.tar.gz + resumo) e o cache dos Totais gravado na coleta."""
import os
import subprocess
import sys
import tarfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_web import inst  # noqa: E402,F401

from noc_toolkit.core import archive as A
from noc_toolkit.web import totals as T

ROOT = Path(__file__).resolve().parents[1]


def _row(dev, subj, msg, sev="warning"):
    return (f'<tr class="sev-{sev}"><td>x</td><td><a href="#device-{dev}" data-jump="{dev}">{dev}</a></td>'
            f'<td class="mono">{subj}</td><td>{msg}</td></tr>')


def _report(folder: Path, mod: str, ts: datetime, rows: str, demo=False) -> Path:
    p = folder / f"{mod}_health_{ts.strftime('%Y%m%d_%H%M%S')}{'_DEMO' if demo else ''}.html"
    p.write_text(f"<html><body><table>{rows}</table><details class='device' id='device-SW-A'></details></body></html>")
    return p


@pytest.fixture
def reports(tmp_path):
    rep = tmp_path / "reports"
    rep.mkdir()
    now = datetime(2026, 12, 15, 12, 0)
    old1 = _report(rep, "system", datetime(2026, 8, 10, 3, 0), _row("SW-A", "CPU", "CPU 91%", "critical"))
    old2 = _report(rep, "bgp", datetime(2026, 8, 20, 3, 0), _row("SW-B", "Peer 192.0.2.1", "Idle"))
    old3 = _report(rep, "system", datetime(2026, 9, 1, 3, 0), _row("SW-A", "CPU", "CPU 95%", "critical"))
    (rep / (old1.name[:-5] + ".pdf")).write_bytes(b"%PDF-1.4 fake")
    (rep / (old2.name[:-5] + ".descricoes.txt")).write_text("interface X\n description Y\n")
    ex = rep / "executivo_quedas_20260801-20260831_20260901_040000.html"
    ex.write_text("<html>executivo</html>")
    new = _report(rep, "system", now - timedelta(days=3), _row("SW-A", "CPU", "CPU 88%"))
    (rep / "notas.txt").write_text("arquivo do usuário")
    return rep, now, (old1, old2, old3, ex, new)


def test_archive_by_month_and_idempotent(reports):
    rep, now, (old1, old2, old3, ex, new) = reports
    dry = A.archive(rep, 90, now=now, dry_run=True)
    assert set(dry.months) == {"2026-08", "2026-09"} and old1.exists()
    res = A.archive(rep, 90, now=now)
    assert not res.errors and set(res.months) == {"2026-08", "2026-09"}
    assert res.months["2026-08"] == {"files": 4, "reports": 2, "bytes": res.months["2026-08"]["bytes"]}
    assert res.months["2026-09"]["files"] == 2 and res.months["2026-09"]["reports"] == 1    # executivo: só no tar
    for p in (old1, old2, old3, ex):
        assert not p.exists()
    assert new.exists() and (rep / "notas.txt").exists()
    with tarfile.open(rep / "arquivo/2026-08.tar.gz") as t:
        names = set(t.getnames())
        assert names == {old1.name, old2.name, old1.name[:-5] + ".pdf", old2.name[:-5] + ".descricoes.txt"}
        assert t.extractfile(old1.name).read().startswith(b"<html>")
    summ = A.load_month(rep / "arquivo/2026-08.resumo.json")
    assert [r["name"] for r in summ] == [old1.name, old2.name]
    assert summ[0]["rows"] == [["critical", "SW-A", "CPU", "CPU 91%"]] and "SW-A" in summ[0]["devs"]
    # rodar de novo: nada; um relatório antigo novo no mesmo mês é acrescentado
    assert A.archive(rep, 90, now=now).files == 0
    late = _report(rep, "gpon", datetime(2026, 8, 30, 3, 0), _row("OLT-1", "PON 0/1/1", "Rx baixo"))
    res = A.archive(rep, 90, now=now)
    assert res.files == 1 and not late.exists()
    with tarfile.open(rep / "arquivo/2026-08.tar.gz") as t:
        assert late.name in t.getnames() and old1.name in t.getnames()
    assert len(A.load_month(rep / "arquivo/2026-08.resumo.json")) == 3
    ms = A.months(rep)
    assert [m["month"] for m in ms] == ["2026-09", "2026-08"] and ms[1]["reports"] == 3
    ents = A.totals_entries(rep)
    assert {e["archived"] for e in ents} == {"2026-08", "2026-09"} and all("rows" in e for e in ents)


def test_totals_same_after_archive(reports):
    """Os Totais contam igual antes e depois de arquivar (o problema só some do link)."""
    rep, now, files = reports
    T.configure(None)
    T._cache.clear()

    def reps_now():
        out = []
        for p in rep.glob("*_health_*.html"):
            m = A._HEALTH.match(p.name)
            ts = datetime.strptime(p.name.split("_health_")[1][:15], "%Y%m%d_%H%M%S")
            out.append({"name": p.name, "module": m.group(1), "ts": ts, "path": p, "mtime": p.stat().st_mtime})
        return out + A.totals_entries(rep)
    before = T.aggregate(reps_now(), {})
    A.archive(rep, 90, now=now)
    after = T.aggregate(reps_now(), {})
    key = lambda t: sorted((p["module"], p["device"], p["subject"], p["count"], p["severity"])  # noqa: E731
                           for p in t["problems"])
    assert key(before) == key(after) and before["reports"] == after["reports"] == 4
    bgp = next(p for p in after["problems"] if p["module"] == "bgp")
    assert bgp["archived"] == "2026-08"
    cpu = next(p for p in after["problems"] if p["module"] == "system")
    assert cpu["archived"] == "" and cpu["count"] == 3


def test_cli_archive_cleanup_and_precache(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    (tmp_path / "config").mkdir()
    (tmp_path / "config/settings.yaml").write_text((ROOT / "config/settings.example.yaml").read_text())
    rep = tmp_path / "reports"
    rep.mkdir()
    old = _report(rep, "system", datetime.now() - timedelta(days=120), _row("SW-A", "CPU", "CPU 91%"))
    run = lambda *a: subprocess.run([sys.executable, "-m", "noc_toolkit", *a], cwd=tmp_path, env=env,  # noqa: E731
                                    capture_output=True, text=True)
    r = run("reports-archive", "--dry-run")
    assert r.returncode == 0 and "seriam arquivados" in r.stdout and old.exists()
    r = run("reports-archive")
    assert r.returncode == 0 and not old.exists() and list((rep / "arquivo").glob("*.tar.gz"))
    # cleanup arquiva antes de apagar
    old2 = _report(rep, "bgp", datetime.now() - timedelta(days=100), _row("SW-B", "Peer", "Idle"))
    r = run("cleanup")
    assert "arquivado(s)" in r.stdout and not old2.exists()
    month = (datetime.now() - timedelta(days=100)).strftime("%Y-%m")
    with tarfile.open(rep / "arquivo" / f"{month}.tar.gz") as t:
        assert old2.name in t.getnames()
    old3 = _report(rep, "bgp", datetime.now() - timedelta(days=100, hours=1), _row("SW-B", "Peer", "Idle"))
    r = run("cleanup", "--no-archive")
    assert not old3.exists() and "arquivado" not in r.stdout
    # coleta grava o cache dos Totais na hora
    r = run("system", "--demo", "-q")
    html = next(rep.glob("system_health_*_DEMO.html"))
    assert (tmp_path / "state/cache/relatorios" / (html.name + ".json")).is_file()


def test_panel_archive(inst):
    from test_web import login, post  # noqa: F401
    root, app = inst
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    old = _report(rep, "bgp", datetime.now() - timedelta(days=130), _row("SW-OLD", "Peer 192.0.2.9", "Idle"))
    T.clear_cache()
    c = login(app)
    html = c.get("/relatorios").get_data(as_text=True)
    assert "Arquivo mensal" in html and "Nenhum mês arquivado" in html and old.name in html
    th = app.extensions["noc"]["archive_now"]()
    assert th is not None
    th.join(10)
    assert not old.exists()
    month = (datetime.now() - timedelta(days=130)).strftime("%Y-%m")
    html = c.get("/relatorios").get_data(as_text=True)
    assert f"/relatorios/arquivo/{month}.tar.gz" in html and old.name not in html.split('id="arquivo"')[0]
    r = c.get(f"/relatorios/arquivo/{month}.tar.gz")
    assert r.status_code == 200 and r.data[:2] == b"\x1f\x8b"
    assert c.get("/relatorios/arquivo/2026-13.tar.gz").status_code == 404
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "SW-OLD" in page and f"arquivado {month}" in page
    log = (root / "logs/web-audit.log").read_text()
    assert "relatorios-arquivados" in log and "baixar-arquivo-mensal" in log
