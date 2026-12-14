"""Totais do servidor: problemas de todos os relatórios, cada um contado uma vez, com filtro por tag (OU/E)."""
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from noc_toolkit.web.totals import aggregate, norm, parse_report, tag_match

ROOT = Path(__file__).resolve().parents[1]


def _report(path: Path, rows, devices):
    body = "".join(
        f'<tr class="sev-{s}"><td><span class="pill {s}">X</span></td>\n'
        f'<td class="nw"><a href="#device-{d}" data-jump="{d}">{d}</a></td>\n'
        f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
    det = "".join(f'<details class="device" id="device-{d}" data-sev="ok"></details>' for d in devices)
    path.write_text(f"<table><tbody>{body}</tbody></table>{det}")
    return path


def test_dedupe_open_and_tags(tmp_path):
    t0 = datetime(2026, 12, 1, 8)
    r1 = _report(tmp_path / "system_health_20261201_080000.html",
                 [("warning", "SW-A", "CPU", "CPU 87% (limite 80%)"), ("critical", "SW-B", "Disco", "disco 97% cheio")],
                 ["SW-A", "SW-B", "SW-C"])
    r2 = _report(tmp_path / "system_health_20261202_080000.html",
                 [("critical", "SW-A", "CPU", "CPU 95% (limite 80%)"), ("warning", "SW-C", "Memória", "memória 85%")],
                 ["SW-A", "SW-B", "SW-C"])
    r3 = _report(tmp_path / "bgp_health_20261202_090000.html",
                 [("critical", "SW-A", "10.0.0.1", "peer caído")], ["SW-A"])
    reps = [{"path": p, "mtime": p.stat().st_mtime, "module": m, "ts": t0 + timedelta(days=i), "name": p.name}
            for i, (p, m) in enumerate(((r1, "system"), (r2, "system"), (r3, "bgp")))]
    tags = {"SW-A": ["core", "sul"], "SW-B": ["core"], "SW-C": ["sul"]}
    t = aggregate(reps, tags)
    assert t["total"] == 4 and t["reports"] == 3                      # CPU 87%/95% no SW-A = um problema só
    cpu = next(p for p in t["problems"] if p["subject"] == "CPU")
    assert cpu["count"] == 2 and cpu["severity"] == "critical" and cpu["message"].startswith("CPU 95%") and cpu["open"]
    disco = next(p for p in t["problems"] if p["subject"] == "Disco")
    assert not disco["open"]                                           # SW-B verificado depois sem o problema
    assert t["open"] == 3 and t["critical"] == 3 and t["warning"] == 1 and t["devices"] == 3
    assert t["by_module"]["system"]["total"] == 3
    # filtro por tag: OU e E
    assert {p["device"] for p in aggregate(reps, tags, ["core"])["problems"]} == {"SW-A", "SW-B"}
    assert {p["device"] for p in aggregate(reps, tags, ["core", "sul"], "or")["problems"]} == {"SW-A", "SW-B", "SW-C"}
    assert {p["device"] for p in aggregate(reps, tags, ["core", "sul"], "and")["problems"]} == {"SW-A"}
    assert aggregate(reps, tags, ["nada"])["reports"] == 0
    assert norm("caiu e voltou: ativo há 3h12") == norm("caiu e voltou: ativo há 10h05")
    assert tag_match(["A"], ["a"], "or")


def test_parser_matches_real_reports(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    for m in ("bgp", "system", "gpon"):
        subprocess.run([sys.executable, "-m", "noc_toolkit", m, "--demo", "-q", "--output-dir", str(tmp_path)],
                       cwd=tmp_path, env=env, capture_output=True)
    files = [f for f in tmp_path.glob("*_health_*.html") if 'data-jump="' in f.read_text()]
    assert len(files) == 3
    for f in files:
        rows, devs = parse_report(f, f.stat().st_mtime)
        doc = f.read_text()
        import re
        expected = len(re.findall(r'<tr class="sev-(?:critical|warning)"[^>]*>(?:(?!</tr>).)*?data-jump=', doc, re.S))
        assert rows and len(rows) == expected, f.name                  # toda linha de ocorrência foi lida
        assert {r[1] for r in rows} <= devs
