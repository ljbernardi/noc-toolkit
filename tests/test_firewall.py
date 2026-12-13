"""Firewall da aplicação: política progressiva 5→10 min, +5→1 h, +5→1 dia; lista branca; bloqueio manual."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from noc_toolkit.web.firewall import DECAY, Firewall, FirewallError

ROOT = Path(__file__).resolve().parents[1]


def test_progressive_policy(tmp_path):
    fw = Firewall(tmp_path / "fw.json")
    t = 1_000_000.0
    for i in range(4):
        assert fw.fail("203.0.113.1", "a", now=t + i) is None
    b = fw.fail("203.0.113.1", "a", now=t + 4)
    assert b["seconds"] == 600 and b["stage"] == 1
    assert fw.blocked("203.0.113.1", now=t + 10)["kind"] == "auto"
    assert fw.blocked("203.0.113.1", now=t + 700) is None                 # passou o bloqueio
    t2 = t + 700
    for i in range(4):
        assert fw.fail("203.0.113.1", "a", now=t2 + i) is None
    assert fw.fail("203.0.113.1", "a", now=t2 + 4)["seconds"] == 3600      # mais 5 → 1 h
    t3 = t2 + 3700
    for i in range(4):
        fw.fail("203.0.113.1", "a", now=t3 + i)
    assert fw.fail("203.0.113.1", "a", now=t3 + 4)["seconds"] == 86400     # mais 5 → 1 dia
    t4 = t3 + 86400 + 10
    for i in range(4):
        fw.fail("203.0.113.1", "a", now=t4 + i)
    assert fw.fail("203.0.113.1", "a", now=t4 + 4)["seconds"] == 86400     # continua 1 dia
    # um dia sem falhas zera o estágio
    t5 = t4 + 86400 + DECAY + 10
    for i in range(4):
        fw.fail("203.0.113.1", "a", now=t5 + i)
    assert fw.fail("203.0.113.1", "a", now=t5 + 4)["seconds"] == 600
    # login certo zera
    fw.ok("203.0.113.1")
    assert fw.blocked("203.0.113.1", now=t5 + 5) is None
    assert (tmp_path / "fw.json").stat().st_mode & 0o777 == 0o600


def test_whitelist_manual_and_validation(tmp_path):
    fw = Firewall(tmp_path / "fw.json")
    fw.allow("10.1.0.0/16", "adm", "NOC")
    for _ in range(20):
        assert fw.fail("10.1.2.3", "x") is None
    assert fw.blocked("10.1.2.3") is None and fw.summary()["recent"][0]["white"]
    k = fw.block("198.51.100.7", None, "adm", "scanner")
    assert k == "198.51.100.7" and fw.blocked("198.51.100.7")["until"] is None
    assert fw.block("198.51.100.0/24", 60, "adm") == "198.51.100.0/24"
    assert fw.blocked("198.51.100.200")["kind"] == "manual"
    fw.allow("198.51.100.200", "adm")
    assert fw.blocked("198.51.100.200") is None                            # lista branca vence o bloqueio
    with pytest.raises(FirewallError, match="larga demais"):
        fw.block("10.0.0.0/8", 60, "adm")
    with pytest.raises(FirewallError, match="seu próprio IP"):
        fw.block("192.0.2.0/24", 60, "adm", protect="192.0.2.10")
    with pytest.raises(FirewallError, match="não é um IP"):
        fw.allow("abc", "adm")
    assert fw.unblock("198.51.100.0/24") and fw.disallow("10.1.0.0/16")
    assert not fw.disallow("10.1.0.0/16")


def test_cli_unblock_and_allow(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text("general:\n  state_dir: state\n")
    fw = Firewall(tmp_path / "state" / "web_firewall.json")
    for _ in range(5):
        fw.fail("203.0.113.5", "admin")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}

    def cli(*a):
        return subprocess.run([sys.executable, "-m", "noc_toolkit", "web-firewall", *a], cwd=tmp_path, env=env,
                              capture_output=True, text=True)
    r = cli("list")
    assert r.returncode == 0 and "203.0.113.5" in r.stdout and "automático (10 min)" in r.stdout
    assert cli("unblock", "203.0.113.5").returncode == 0
    assert Firewall(tmp_path / "state" / "web_firewall.json").blocked("203.0.113.5") is None
    assert cli("allow", "10.0.0.0/8", "--note", "NOC").returncode == 0
    assert cli("block", "10.0.0.0/8").returncode == 3                         # larga demais
    assert "10.0.0.0/8" in cli("list").stdout
    assert '"firewall-desbloqueio"' in (tmp_path / "logs" / "web-audit.log").read_text()
