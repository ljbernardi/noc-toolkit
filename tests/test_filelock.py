"""Trava entre processos (core/filelock.py) e os arquivos compartilhados que a usam."""
import json
import multiprocessing as mp
import os
import threading
import time
from pathlib import Path

import pytest

from noc_toolkit.core import audit, filelock

pytestmark = pytest.mark.skipif(os.name != "posix", reason="flock")
CTX = mp.get_context("spawn")     # o pytest tem threads: fork poderia travar o filho
N, EACH = 4, 12


def _run(target, *args):
    """N processos começando juntos; devolve quando todos terminam, sem erro."""
    go = CTX.Barrier(N)
    ps = [CTX.Process(target=_go, args=(go, target, i, *args)) for i in range(N)]
    for p in ps:
        p.start()
    for p in ps:
        p.join(60)
    assert [p.exitcode for p in ps] == [0] * N


def _go(go, target, i, *args):
    go.wait(30)
    target(i, *args)


def _users(i, path):
    from noc_toolkit.web.auth import UserStore
    s = UserStore(path)
    for k in range(EACH):
        s.set_group(f"g{i}-{k}", "", {}, [])


def test_user_store_keeps_changes_from_every_process(tmp_path):
    p = tmp_path / "web_users.json"
    _run(_users, p)
    assert len(json.loads(p.read_text())["groups"]) == N * EACH
    assert filelock.lock_path(p).stat().st_mode & 0o777 == 0o600


def _audit(i, logs):
    for k in range(EACH):
        audit.write(logs, f"u{i}", "", "acao", str(k))


def test_audit_chain_survives_concurrent_processes(tmp_path):
    _run(_audit, tmp_path)
    rows, check = audit.read(tmp_path)
    assert len(rows) == N * EACH and check["ok"], check


def _yaml(i, path):
    from noc_toolkit.core.yamledit import edit_inventory
    for k in range(EACH):
        edit_inventory(path, lambda d: d["devices"].append({"name": f"d{i}-{k}"}), backup=False)


def test_yaml_edits_from_every_process(tmp_path):
    import yaml
    p = tmp_path / "devices.yaml"
    p.write_text("devices:\n  - name: a\n")
    p.chmod(0o640)
    _run(_yaml, p)
    assert len(yaml.safe_load(p.read_text())["devices"]) == N * EACH + 1
    assert filelock.lock_path(p).stat().st_mode & 0o777 == 0o640          # quem lê e grava o arquivo consegue travar


def _sched(i, path):
    from noc_toolkit.core import schedlog
    schedlog.MAX_LINES = 4                                               # apara o tempo todo
    for k in range(EACH):
        schedlog._append(path, {"id": f"{i}-{k}", "pad": "x" * 300}, None)
        assert f'"{i}-{k}"' in path.read_text() or path.stat().st_size


def test_schedule_log_trim_keeps_valid_lines(tmp_path):
    p = tmp_path / "schedule_runs.jsonl"
    _run(_sched, p)
    assert all(json.loads(ln)["id"] for ln in p.read_text().splitlines())


def _collect(i, state, monkey_cwd):
    os.chdir(monkey_cwd)
    from noc_toolkit.core.history import HistoryStore
    path = Path(state) / "history.json"
    for k in range(EACH):
        with filelock.locked(path):
            s = HistoryStore(path)
            s.data.setdefault("bgp", {})[f"{i}-{k}"] = {}
            s.save()


def test_history_keeps_every_collection(tmp_path):
    _run(_collect, tmp_path, tmp_path)
    assert len(json.loads((tmp_path / "history.json").read_text())["bgp"]) == N * EACH


def test_cli_holds_history_lock_from_load_to_save(tmp_path, monkeypatch):
    from noc_toolkit import cli
    from noc_toolkit.commands import collect
    from noc_toolkit.core.history import HistoryStore
    held = []
    real_init, real_save = HistoryStore.__init__, HistoryStore.save

    def busy(path):
        import fcntl
        fd = os.open(filelock.lock_path(path), os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True
        finally:
            os.close(fd)
    monkeypatch.setattr(HistoryStore, "__init__", lambda s, p, **k: (held.append(busy(p)), real_init(s, p, **k))[1])
    monkeypatch.setattr(HistoryStore, "save", lambda s: (held.append(busy(s.path)), real_save(s))[1])
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("{}\n")
    module = collect.REGISTRY["bgp"]
    devices, _outputs = module.demo()[:2]
    from noc_toolkit.core.models import RunResult
    import datetime as dt
    monkeypatch.setattr(collect, "load_inventory", lambda *_: list(devices))
    monkeypatch.setattr(collect, "resolve_credential", lambda *a, **k: type("C", (), {"source": "teste"})())
    now = dt.datetime.now()
    monkeypatch.setattr(collect, "run_module", lambda m, devs, *a, **k: RunResult(module="bgp", title="BGP", results=[],
                                                                            started_at=now, finished_at=now))
    cli.main(["bgp", "-q"])
    assert held == [True, True]


def test_reentrant_in_thread_and_exclusive_between_threads(tmp_path):
    p, order = tmp_path / "x.json", []
    lk = filelock.FileLock(p)

    def other():
        with filelock.locked(p):
            order.append("b")
    with lk, filelock.locked(p), lk:
        t = threading.Thread(target=other)
        t.start()
        time.sleep(0.2)
        order.append("a")
    t.join(10)
    assert order == ["a", "b"]


def test_lock_released_on_error(tmp_path):
    p = tmp_path / "x.json"
    with pytest.raises(ValueError), filelock.locked(p):
        raise ValueError
    done = threading.Event()
    threading.Thread(target=lambda: filelock.locked(p).__enter__() or done.set(), daemon=True).start()
    assert done.wait(5)


def test_crontab_blocks_do_not_erase_each_other(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noc_toolkit.web import cronblock
    tab = {"text": ""}

    def run(cmd, input=None, **kw):
        if cmd == ["crontab", "-l"]:
            text = tab["text"]
            time.sleep(0.1)                      # janela entre ler e gravar
            return SimpleNamespace(returncode=0, stdout=text, stderr="")
        tab["text"] = input
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(cronblock.subprocess, "run", run)
    ts = [threading.Thread(target=cronblock.install, args=("# a",), kwargs={"lock_dir": tmp_path}),
          threading.Thread(target=cronblock.install, args=("# b", cronblock.BACKUP), kwargs={"lock_dir": tmp_path})]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert cronblock.current_block(tab["text"]) == "# a"
    assert cronblock.current_block(tab["text"], cronblock.BACKUP) == "# b"


def test_backup_leaves_lock_files_out(tmp_path):
    from noc_toolkit.core import backup
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("{}\n")
    with filelock.locked(tmp_path / "config" / "settings.yaml"):
        pass
    assert [n for _p, n in backup.collect(tmp_path, tmp_path / "state", tmp_path / "logs", None)] == \
        ["config/settings.yaml"]
