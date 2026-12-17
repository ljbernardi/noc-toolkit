from pathlib import Path

from noc_toolkit.web import toollogs

LOG = """2026-12-06 22:32:32,678 INFO    noc_toolkit: Credencial 'default' carregada via env
2026-12-06 22:32:32,761 WARNING noc_toolkit.core.runner: AGG-EX-01 (192.0.2.61): Timeout — equipamento inalcançável
2026-12-06 22:32:33,000 ERROR   noc_toolkit.core.runner: BORDA-01 (192.0.2.6): falha BGP
Traceback (most recent call last):
  File "x.py", line 1
2026-12-06 22:32:34,000 INFO    noc_toolkit.core.runner: AGG-EX-010 (192.0.2.610): ok
"""


def _dir(tmp_path: Path) -> Path:
    (tmp_path / "noc-toolkit.log.1").write_text("2026-12-05 10:00:00,000 INFO    noc_toolkit: antigo\n")
    (tmp_path / "noc-toolkit.log").write_text(LOG)
    (tmp_path / "schedule.log").write_text("=== diario — 06/12/2026 03:00:00\nPULADA: sem vaga\n")
    return tmp_path


def test_read_newest_first_with_traceback(tmp_path):
    e = toollogs.read(_dir(tmp_path))
    assert [x.text.split(":")[0] for x in e[:2]] == ["AGG-EX-010 (192.0.2.610)", "BORDA-01 (192.0.2.6)"]
    assert e[1].level == "ERROR" and len(e[1].extra) == 2
    assert e[-1].text == "antigo" and e[-1].file == "noc-toolkit.log.1"


def test_filters(tmp_path):
    e = toollogs.read(_dir(tmp_path))
    f = toollogs.filter_entries
    assert [x.text[:9] for x in f(e, hosts=["agg-ex-01"])] == ["AGG-EX-01"]       # não casa AGG-EX-010
    assert len(f(e, ips=["192.0.2.6"])) == 1                                         # não casa .61 / .610
    assert len(f(e, words="BGP traceback")) == 1                                     # todas as palavras, inclui traceback
    assert len(f(e, min_level="WARNING")) == 2
    assert [x.text[:8] for x in f(e, tag_targets=["borda-01"])] == ["BORDA-01"]
    assert f(e, tag_targets=[]) == []


def test_cron_source_and_highlight(tmp_path):
    e = toollogs.read(_dir(tmp_path), "cron")
    assert e[0].level == "ERROR" and e[0].ts.year == 2026
    assert str(toollogs.highlight("a <b> Timeout", ["timeout"])) == "a &lt;b&gt; <mark>Timeout</mark>"
