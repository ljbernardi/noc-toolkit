"""general.state_group: events.jsonl com 640 e o grupo do painel (sem ACL); diagnóstico do check_panel.sh."""
import grp
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from noc_toolkit.core import history
from noc_toolkit.core.history import HistoryStore, apply_group
from noc_toolkit.core.models import RunResult

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 11, 10, 0)


def _save(tmp: Path, group: str | None) -> Path:
    store = HistoryStore(tmp / "state" / "history.json", group=group)
    run = RunResult(module="bgp", title="bgp", started_at=T0, finished_at=T0)
    store._event(run, "bgp", "*", "execucao")
    store.save()
    return tmp / "state" / "events.jsonl"


def test_default_is_600(tmp_path):
    ev = _save(tmp_path, None)
    assert oct(ev.stat().st_mode)[-3:] == "600"


def test_state_group_640_and_group(tmp_path):
    mine = grp.getgrgid(os.getgid()).gr_name
    ev = _save(tmp_path, mine)
    assert oct(ev.stat().st_mode)[-3:] == "640" and ev.stat().st_gid == os.getgid()
    os.chmod(ev, 0o600)                           # arquivo antigo, de antes da opção: volta a 640
    _save(tmp_path, mine)
    assert oct(ev.stat().st_mode)[-3:] == "640"


def test_state_group_warnings(tmp_path, monkeypatch, caplog):
    ev = _save(tmp_path, None)
    assert "não existe neste servidor" in apply_group(ev, "grupo-que-nao-existe-x")[0]
    other = next((g for g in grp.getgrall() if g.gr_gid != ev.stat().st_gid), None)
    if other is None:
        pytest.skip("sem outro grupo")

    def no_chown(*a):
        raise PermissionError("EPERM")
    monkeypatch.setattr(history.os, "chown", no_chown)
    w = apply_group(ev, other.gr_name)
    assert w and f"sudo chgrp {other.gr_name} {ev.parent} {ev}" in w[0] and "chmod 2750" in w[0]
    assert oct(ev.stat().st_mode)[-3:] == "640"          # leitura do grupo mesmo sem trocar o grupo


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0 or shutil.which("setfacl") is None,
                    reason="precisa de root e do setfacl")
def test_check_panel_diagnoses_zeroed_mask():
    import tempfile
    if subprocess.run(["id", "www-data"], capture_output=True).returncode != 0:
        pytest.skip("sem usuário www-data")
    tmp_path = Path(tempfile.mkdtemp(dir="/tmp"))      # o tmp_path do pytest fica sob uma pasta 700
    try:
        _diagnose(tmp_path)
    finally:
        shutil.rmtree(tmp_path, ignore_errors=True)


def _diagnose(tmp_path: Path):
    inst = tmp_path / "inst"
    for d in ("web", "reports", "state", "config"):
        (inst / d).mkdir(parents=True)
    exe = inst / ".venv" / "bin" / "noc-toolkit"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\nexit 0\n")
    exe.chmod(0o755)
    ev = inst / "state" / "events.jsonl"
    ev.write_text("{}\n")
    (inst / "config" / "settings.yaml").write_text("general: {}\n")
    for d in (tmp_path, inst):
        d.chmod(0o755)
    subprocess.run(["setfacl", "-m", "u:www-data:r", str(ev)], check=True)
    ev.chmod(0o600)                                       # zera a máscara
    (tmp_path / "php" / "8.5" / "fpm").mkdir(parents=True)
    (tmp_path / "php" / "8.5" / "fpm" / "php.ini").write_text("")
    (tmp_path / "sites").mkdir()
    env = dict(os.environ, PHP_ETC=str(tmp_path / "php"), NGINX_SITES=str(tmp_path / "sites"),
               PHP_RUN=str(tmp_path / "run"))
    r = subprocess.run(["bash", str(ROOT / "scripts" / "check_panel.sh"), "--dir", str(inst)], env=env,
                       capture_output=True, text=True, timeout=120)
    assert f"diagnóstico de {ev}:" in r.stdout and "#effective:---" in r.stdout
    assert "máscara da ACL está zerada (mask::---" in r.stdout and f"sudo setfacl -m m::r {ev}" in r.stdout
    assert "general.state_group: www-data" in r.stdout
    (tmp_path).chmod(0o700)                               # agora uma pasta acima bloqueia
    r = subprocess.run(["bash", str(ROOT / "scripts" / "check_panel.sh"), "--dir", str(inst)], env=env,
                       capture_output=True, text=True, timeout=120)
    assert f"a pasta {tmp_path} não deixa o www-data passar" in r.stdout
