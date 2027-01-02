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


def test_consolidate_cross_module_dedupe(tmp_path):
    from noc_toolkit.web.totals import consolidate
    t0 = datetime(2026, 12, 1, 8)
    s_old = _report(tmp_path / "system_health_20261130_080000.html", [("warning", "SW-A", "CPU", "CPU 85%")], ["SW-A"])
    s = _report(tmp_path / "system_health_20261201_080000.html",
                [("critical", "SW-A", "10.0.0.1", "Timeout — inalcançável"), ("warning", "SW-B", "CPU", "CPU 90%")],
                ["SW-A", "SW-B"])
    e = _report(tmp_path / "environment_health_20261201_081000.html",
                [("critical", "SW-A", "10.0.0.1", "Timeout — inalcançável"), ("warning", "SW-B", "Gi0/1", "sem descrição")],
                ["SW-A", "SW-B"])
    b = _report(tmp_path / "bgp_health_20261201_082000.html", [("critical", "SW-C", "10.9.9.9", "peer caído")], ["SW-C"])
    reps = [{"path": p, "mtime": p.stat().st_mtime, "module": m, "ts": ts, "name": p.name}
            for p, m, ts in ((s_old, "system", t0 - timedelta(days=1)), (s, "system", t0),
                             (e, "environment", t0), (b, "bgp", t0))]
    order = ["bgp", "ospf-mpls", "system", "environment"]
    tags = {"SW-A": ["core"], "SW-B": ["core", "sul"], "SW-C": ["sul"]}
    c = consolidate(reps, tags, order=order)
    assert [x["module"] for x in c["sections"]] == ["bgp", "system", "environment"]   # ordem dos módulos
    sysi = c["sections"][1]["rows"]
    assert all(p["subject"] != "CPU" or p["message"] == "CPU 90%" for p in sysi)       # só o relatório mais recente
    env = c["sections"][2]["rows"]
    ref = next(p for p in env if p["ref"])
    assert ref["device"] == "SW-A" and ref["ref"]["module"] == "system" and ref["ref"]["also"] == ["environment"]
    assert c["total"] == 4 and c["refs"] == 1                                       # timeout contado uma vez
    assert {p["device"] for s_ in consolidate(reps, tags, hosts=["SW-A", "SW-C"], order=order)["sections"]
            for p in s_["rows"]} == {"SW-A", "SW-C"}                                 # hosts = OU
    assert {p["device"] for s_ in consolidate(reps, tags, ["core", "sul"], "and", order=order)["sections"]
            for p in s_["rows"]} == {"SW-B"}
    assert {p["device"] for s_ in consolidate(reps, tags, ["core", "sul"], "or", order=order)["sections"]
            for p in s_["rows"]} == {"SW-A", "SW-B", "SW-C"}


def test_period_status_evolution_and_disk_cache(tmp_path):
    from datetime import date
    from noc_toolkit.web import totals as T
    d1 = _report(tmp_path / "system_health_20261201_080000.html",
                 [("critical", "SW-A", "CPU", "CPU 95%"), ("warning", "SW-B", "Disco", "disco 85%")], ["SW-A", "SW-B"])
    d3 = _report(tmp_path / "system_health_20261203_080000.html", [("critical", "SW-A", "CPU", "CPU 97%")],
                 ["SW-A", "SW-B"])
    old = _report(tmp_path / "system_health_20261101_080000.html", [("warning", "SW-C", "X", "velho")], ["SW-C"])
    reps = [{"path": p, "mtime": p.stat().st_mtime, "module": "system", "ts": ts, "name": p.name}
            for p, ts in ((old, datetime(2026, 11, 1, 8)), (d1, datetime(2026, 12, 1, 8)), (d3, datetime(2026, 12, 3, 8)))]
    t = aggregate(reps, {}, since=datetime(2026, 11, 28), today=date(2026, 12, 4))
    assert t["reports"] == 2 and {p["device"] for p in t["problems"]} == {"SW-A", "SW-B"}   # período
    evo = [(e["d"].day, e["open"], e["critical"]) for e in t["evolution"]]
    assert evo == [(1, 2, 1), (2, 2, 1), (3, 1, 1), (4, 1, 1)]                       # SW-B resolveu no dia 3
    assert sorted(p["device"] for p in aggregate(reps, {}, status="abertos")["problems"]) == ["SW-A", "SW-C"]
    r = aggregate(reps, {}, status="resolvidos")
    assert [p["device"] for p in r["problems"]] == ["SW-B"] and r["all_total"] == 3 and r["all_open"] == 2
    # cache em disco: lido do JSON depois de esvaziar a memória (o HTML nem é aberto)
    cache = tmp_path / "cache"
    T.configure(cache)
    try:
        T._cache.clear()
        rows, devs = T.parse_report(d1, d1.stat().st_mtime)
        assert (cache / (d1.name + ".json")).is_file()
        st = d1.stat()
        d1.write_text("<html>trocado</html>")
        os.utime(d1, ns=(st.st_atime_ns, st.st_mtime_ns))
        T._cache.clear()
        assert T.parse_report(d1, st.st_mtime) == (rows, devs)
        T._cache.clear()
        d1.touch()
        assert T.parse_report(d1, d1.stat().st_mtime)[0] == []                       # mtime mudou: relê o HTML
        assert T.prune([d3.name]) == 1 and not (cache / (d1.name + ".json")).exists()
    finally:
        T.configure(None)
        T._cache.clear()


def test_nice_step_any_size():
    from noc_toolkit.web.common import nice_step
    assert nice_step(3) == 1 and nice_step(7) == 2 and nice_step(48) == 10 and nice_step(260) == 100
    assert nice_step(5193) == 2000 and nice_step(48000) == 10000 and nice_step(2_400_000) == 500000
    for top in (1, 9, 99, 1001, 5193, 12345, 987654):
        st = nice_step(top)
        assert top / st <= 5 and top / st > 1 or top <= 5                # 2 a 5 linhas, nunca uma só lá no alto
    assert nice_step(5400, (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)) == 1800


def test_fast_parser_equals_old_regex_and_parallel(tmp_path):
    """O leitor novo (linha a linha) devolve exatamente o que o regex antigo devolvia; em processos, o mesmo."""
    import html as H
    import time

    from noc_toolkit.web import totals as T
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    for m in ("bgp", "system", "gpon", "bng", "ospf-mpls"):
        subprocess.run([sys.executable, "-m", "noc_toolkit", m, "--demo", "-q", "--output-dir", str(tmp_path)],
                       cwd=tmp_path, env=env, capture_output=True)
    files = sorted(tmp_path.glob("*_health_*.html"))
    assert len(files) >= 5
    for f in files:
        doc = f.read_text()
        old = [(m.group(1), H.unescape(m.group(2)), T._text(m.group(3)), T._text(m.group(4)))
               for m in T.ROW.finditer(doc)]
        assert T._parse_text(doc)[0] == old, f.name
    # 40 cópias: sequencial × 2 processos dão o mesmo resultado; progresso conta todos
    reps = []
    t0 = datetime(2026, 12, 1)
    for i in range(40):
        src = files[i % len(files)]
        d = tmp_path / "big" / f"{src.stem}_{i:03d}.html"
        d.parent.mkdir(exist_ok=True)
        d.write_bytes(src.read_bytes())
        reps.append({"path": d, "mtime": d.stat().st_mtime, "module": src.name.split("_health")[0],
                     "ts": t0 + timedelta(hours=i), "name": d.name})
    T.configure(None)
    T._cache.clear()
    T.parse_many(reps, 1)
    seq = {k: v for k, v in T._cache.items()}
    T._cache.clear()
    prog = {}
    assert T.parse_many(reps, 2, prog) == 40 and prog == {"total": 40, "done": 40}
    assert {k: (v[0], v[1]) for k, v in T._cache.items()} == seq
    assert T.pending(reps) == [] and T.parse_many(reps, 2) == 0
    # em segundo plano, com cache em disco
    T._cache.clear()
    T.configure(tmp_path / "cache")
    st = T.warm_start(reps, 2)
    assert st["running"]
    for _ in range(300):
        if not T.warm_status()["running"]:
            break
        time.sleep(0.1)
    w = T.warm_status()
    assert w["done"] == w["total"] == 40 and w["seconds"] >= 0
    assert len(list((tmp_path / "cache").glob("*.json"))) == 40
    T._cache.clear()
    assert T.pending(reps) == []                    # do disco direto para a memória
    assert T.clear_cache() == 40 and len(T.pending(reps)) == 40
    assert T.effective_workers(0) >= 1 and T.effective_workers(3) == 3 and T.effective_workers(999) == 64
    T.configure(None)
