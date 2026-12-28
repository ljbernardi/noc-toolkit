"""JobManager: limite de coletas simultâneas e início que falha no meio."""
import os
import subprocess
import sys
import threading
import time

import pytest

from noc_toolkit.web import jobs as J

REAL_POPEN = subprocess.Popen


@pytest.fixture
def jm(tmp_path, monkeypatch):
    """Tarefa de mentira: um processo que dorme."""
    started = []

    def popen(cmd, **kw):
        p = REAL_POPEN([sys.executable, "-c", "import time; time.sleep(60)"], **kw)
        started.append(p)
        return p
    monkeypatch.setattr(J.subprocess, "Popen", popen)
    m = J.JobManager(tmp_path, tmp_path / "jobs")
    m.started = started
    yield m
    for p in started:
        p.kill()
        p.wait()


def _wait(cond, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def _files(m):
    return sorted(p.name for p in m.dir.iterdir() if not p.name.startswith(".vaga-"))


def test_concurrent_requests_never_pass_the_limit(jm):
    go, ok, refused = threading.Barrier(12), [], []

    def req():
        go.wait()
        try:
            ok.append(jm.start(["bgp"], "ana", "BGP"))
        except RuntimeError:
            refused.append(1)
    ts = [threading.Thread(target=req) for _ in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    assert len(ok) == J.MAX_RUNNING == len(jm.started) and len(refused) == 12 - J.MAX_RUNNING


def test_limit_counts_other_panel_processes(jm, tmp_path):
    other = J.JobManager(tmp_path, tmp_path / "jobs")          # trava é por descritor: vale como outro processo
    for m in (jm, other):
        m.start(["bgp"], "ana", "BGP")
    for m in (jm, other):
        with pytest.raises(RuntimeError):
            m.start(["bgp"], "ana", "BGP")


def test_slot_returns_when_job_ends(jm):
    for _ in range(J.MAX_RUNNING):
        jid = jm.start(["bgp"], "ana", "BGP")
    jm.started[-1].kill()
    assert _wait(lambda: jm.running() == J.MAX_RUNNING - 1)
    assert _wait(lambda: jm.get(jid)[0]["status"] == "erro")
    jm.start(["bgp"], "ana", "BGP")


def _open_fds(path):
    out = []
    for f in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{f}")
        except FileNotFoundError:      # fechado por outra thread entre a listagem e a leitura
            continue
        if target.startswith(str(path)):
            out.append(f)
    return out


needs_proc = pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="/proc")


@needs_proc
def test_popen_failure_leaves_nothing_behind(jm, monkeypatch):
    def boom(*a, **k):
        raise OSError("sem memória")
    monkeypatch.setattr(J.subprocess, "Popen", boom)
    for _ in range(J.MAX_RUNNING + 1):                          # a vaga volta: nunca vira "já há 2 rodando"
        with pytest.raises(RuntimeError, match="sem memória"):
            jm.start(["bgp"], "ana", "BGP")
    assert _files(jm) == [] and jm.running() == 0 and _open_fds(jm.dir) == []


@needs_proc
def test_metadata_failure_stops_the_process(jm, monkeypatch):
    def boom(meta):
        (jm.dir / f"{meta['id']}.tmp").write_text("{")          # disco cheio no meio da gravação
        raise OSError("disco cheio")
    monkeypatch.setattr(jm, "_write", boom)
    for _ in range(J.MAX_RUNNING + 1):
        with pytest.raises(RuntimeError, match="disco cheio"):
            jm.start(["bgp"], "ana", "BGP")
    assert all(p.poll() is not None for p in jm.started) and len(jm.started) == J.MAX_RUNNING + 1
    assert _files(jm) == [] and jm.running() == 0 and _open_fds(jm.dir) == []


@needs_proc
def test_slot_returns_even_if_the_result_cannot_be_saved(jm, monkeypatch):
    jm.start(["bgp"], "ana", "BGP")

    def boom(meta):
        raise OSError("disco cheio")
    monkeypatch.setattr(jm, "_write", boom)
    jm.started[0].kill()
    assert _wait(lambda: _open_fds(jm.dir) == []) and jm.running() == 0
