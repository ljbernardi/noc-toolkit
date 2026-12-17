"""Limite de agendas simultâneas (general.schedule_max_parallel): vagas com flock, fila e "pulada"."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_web import inst, login, post  # noqa: E402,F401

from noc_toolkit.core import jobslots  # noqa: E402
from noc_toolkit.core.schedlog import SchedLog  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_slots_limit_queue_and_skip(tmp_path):
    lim = jobslots.Limits(2, 0.02)                      # 1,2 s de fila
    with jobslots.slot(tmp_path, lim, "a") as s1, jobslots.slot(tmp_path, lim, "b") as s2:
        assert {s1, s2} == {1, 2}
        busy = jobslots.busy(tmp_path, 2)
        assert sorted(b["job"] for b in busy) == ["a", "b"] and all(b["pid"] == os.getpid() for b in busy)
        waited = []
        t0 = time.monotonic()
        with pytest.raises(jobslots.NoSlot):
            with jobslots.slot(tmp_path, lim, "c", on_wait=waited.append, poll=0.1):
                pass
        assert waited and 1.0 <= time.monotonic() - t0 < 5
    assert jobslots.busy(tmp_path, 2) == []                # soltou ao sair
    # fila: a terceira espera e entra quando uma vaga libera
    lim = jobslots.Limits(1, 1)
    got = []
    with jobslots.slot(tmp_path, lim, "longa"):
        th = threading.Thread(target=_take, args=(tmp_path, lim, got))
        th.start()
        time.sleep(0.4)
        assert not got
    th.join(5)
    assert got == ["entrou"]
    with jobslots.slot(tmp_path, jobslots.Limits(0), "x") as v:          # 0 = sem limite
        assert v == 0
    assert jobslots.limits({"general": {"schedule_max_parallel": "3", "schedule_queue_minutes": 5}}) == \
        jobslots.Limits(3, 5.0)


def _take(path, lim, got):
    with jobslots.slot(path, lim, "fila", poll=0.1):
        got.append("entrou")


def test_lock_released_when_process_dies(tmp_path):
    code = ("import sys,time; sys.path.insert(0, %r)\n"
            "from noc_toolkit.core import jobslots\n"
            "with jobslots.slot(__import__('pathlib').Path(%r), jobslots.Limits(1, 1), 'morre'):\n"
            "    print('ok', flush=True); time.sleep(30)\n") % (str(ROOT), str(tmp_path))
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ok"
    assert [b["job"] for b in jobslots.busy(tmp_path, 1)] == ["morre"]
    p.kill()
    p.wait()
    assert jobslots.busy(tmp_path, 1) == []
    with jobslots.slot(tmp_path, jobslots.Limits(1, 0), "depois") as v:
        assert v == 1


def test_schedule_run_skipped_logged(tmp_path):
    """schedule run sem vaga: pula, registra PULADA com o motivo e devolve erro."""
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    (tmp_path / "config").mkdir()
    st = (ROOT / "config/settings.example.yaml").read_text().replace(
        "  schedule_max_parallel: 0 ", "  schedule_max_parallel: 1 ").replace(
        "  schedule_queue_minutes: 30 ", "  schedule_queue_minutes: 0 ")
    (tmp_path / "config/settings.yaml").write_text(st)
    (tmp_path / "config/schedule.yaml").write_text(
        "jobs:\n  - name: sistema\n    modules: [system]\n    cron: \"*/15 * * * *\"\n")
    with jobslots.slot(tmp_path / "state", jobslots.Limits(1, 1), "outra"):
        r = subprocess.run([sys.executable, "-m", "noc_toolkit", "schedule", "run", "sistema"], cwd=tmp_path,
                           env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "PULADA" in r.stderr, r.stderr[-500:]
    runs = SchedLog(tmp_path / "state/schedule_runs.jsonl").runs()
    assert runs[0]["status"] == "pulada" and "sem vaga" in runs[0]["reason"]
    # com vaga livre roda normal e mostra a vaga
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "schedule", "run", "sistema"], cwd=tmp_path, env=env,
                       capture_output=True, text=True)
    assert "vaga 1 de 1" in r.stdout, (r.stdout[-400:], r.stderr[-400:])
    assert SchedLog(tmp_path / "state/schedule_runs.jsonl").runs()[0]["status"] != "pulada"


def test_panel_limits(inst):
    import yaml
    root, app = inst
    c = login(app)
    page = c.get("/agendas").get_data(as_text=True)
    assert 'id="limite"' in page and "Sem limite" in page
    r = post(c, "/agendas/limite", max_parallel="2", queue_minutes="45")
    assert "Até 2 agenda(s)" in c.get(r.headers["Location"]).get_data(as_text=True)
    g = yaml.safe_load((root / "config/settings.yaml").read_text())["general"]
    assert g["schedule_max_parallel"] == 2 and g["schedule_queue_minutes"] == 45
    r = post(c, "/agendas/limite", max_parallel="99", queue_minutes="45")
    assert "de 0 a 64" in c.get(r.headers["Location"]).get_data(as_text=True)
    with jobslots.slot(root / "state", jobslots.Limits(2, 1), "backbone-15min"):
        page = c.get("/agendas").get_data(as_text=True)
        assert "backbone-15min · desde" in page
    assert "agendas-limite" in (root / "logs/web-audit.log").read_text()
