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


def test_policy_from_settings_and_warnings():
    from noc_toolkit.web.firewall import parse_duration, parse_policy, policy_text
    pol, w = parse_policy({"fails": 3, "stages": ["5m", "2h", 172800], "reset_after": "12h",
                           "server_ban": {"method": "fail2ban", "min_block": "2h", "ports": [443]}})
    assert not w and pol["fails"] == 3 and pol["stages"] == [300, 7200, 172800] and pol["reset_after"] == 43200
    assert pol["server"] == {"method": "fail2ban", "min_block": 7200, "manual": True, "ports": [443],
                             "status_file": "/run/noc-toolkit/nft-sync.json"}
    assert policy_text(pol) == "3 falhas → 5 min, mais 3 → 2 h, mais 3 → 2 dias (e 2 dias a cada 3 falhas depois)"
    pol, w = parse_policy({"fails": 0, "stages": "x", "server_ban": {"method": "iptables", "ports": "80"}})
    assert len(w) == 4 and pol["fails"] == 5 and pol["stages"] == [600, 3600, 86400] and pol["server"]["method"] == "none"
    assert parse_duration("1w") == 604800 and parse_duration(90) == 90
    with pytest.raises(ValueError):
        parse_duration("-1h")


def test_custom_policy_and_server_ban(tmp_path):
    from noc_toolkit.web.firewall import parse_policy
    pol = parse_policy({"fails": 2, "stages": ["1m", "1d"], "server_ban": {"method": "nftables"}})[0]
    fw = Firewall(tmp_path / "fw.json", lambda: pol, ban_log=tmp_path / "logs" / "web-firewall.log")
    t = 1_000_000.0
    fw.fail("203.0.113.1", "a", now=t)
    b = fw.fail("203.0.113.1", "a", now=t + 1)                       # 2 falhas → 1 min, sem servidor
    assert b["seconds"] == 60 and not b["server"] and fw.server_bans(now=t + 2) == {}
    fw.fail("203.0.113.1", "a", now=t + 100)
    b = fw.fail("203.0.113.1", "a", now=t + 101)                     # mais 2 → 1 dia: vai para o servidor
    assert b["seconds"] == 86400 and b["server"]
    assert fw.server_bans(now=t + 200) == {"203.0.113.1": t + 101 + 86400}
    log = (tmp_path / "logs" / "web-firewall.log").read_text()
    assert " noc-toolkit BAN 203.0.113.1 until=" in log
    fw.block("198.51.100.0/24", None, "adm")                          # manual sem prazo também
    assert "198.51.100.0/24" in fw.server_bans()
    fw.block("198.51.100.77", 600, "adm")                             # 10 min: abaixo do mínimo, só no painel
    assert "198.51.100.77" not in fw.server_bans()
    fw.unblock("203.0.113.1")
    assert "203.0.113.1" not in fw.server_bans() and "UNBAN 203.0.113.1" in (tmp_path / "logs" / "web-firewall.log").read_text()
    fw.allow("198.51.100.0/25", "adm")                                # lista branca tira do servidor
    assert "198.51.100.0/24" not in fw.server_bans()


def test_nft_sync_script_matches_and_filters(tmp_path):
    import importlib.util
    import json
    import time as _t
    from noc_toolkit.web.firewall import nft_script
    spec = importlib.util.spec_from_file_location("nft_sync", ROOT / "scripts" / "nft_sync.py")
    ns = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ns)
    now = _t.time()
    bans = {"203.0.113.9": now + 3600, "198.51.100.0/24": None, "2001:db8::5": None}
    assert ns.nft_script(bans, [80, 443], now) == nft_script(bans, [80, 443], now)     # mesma saída
    state = {"server": {**{k: {"until": v} for k, v in bans.items()}, "192.0.2.1": {"until": now - 5},
                        "lixo; drop": {"until": None}, "10.1.2.3": {"until": None}},
             "allow": {"10.0.0.0/8": {}}}
    got = ns.bans_from_state(state, now)
    assert set(got) == set(bans)                    # sem expirado, sem lixo, sem lista branca
    st = tmp_path / "fw.json"
    st.write_text(json.dumps(state))
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "nft_sync.py"), "--state", str(st), "--print",
                        "--ports", "443"], capture_output=True, text=True)
    assert r.returncode == 0 and "tcp dport { 443 } ip saddr @ban4 counter drop" in r.stdout
    assert "203.0.113.9 timeout" in r.stdout and "198.51.100.0/24" in r.stdout and "10.1.2.3" not in r.stdout
    nft = __import__("shutil").which("nft")
    if nft and os.geteuid() == 0:                                     # sintaxe conferida pelo próprio nft
        f = tmp_path / "t.nft"
        f.write_text(r.stdout)
        assert subprocess.run([nft, "-c", "-f", str(f)], capture_output=True).returncode == 0


def test_install_server_ban_fake_root(tmp_path):
    inst = tmp_path / "opt" / "noc"
    for d in ("scripts", "web/fail2ban", "logs", "state"):
        (inst / d).mkdir(parents=True)
    for f in ("scripts/nft_sync.py", "scripts/install_server_ban.sh", "web/noc-toolkit-nft-sync.service.example",
              "web/noc-toolkit-nft-sync.timer.example", "web/fail2ban/noc-toolkit-filter.conf",
              "web/fail2ban/noc-toolkit-jail.conf"):
        (inst / f).write_bytes((ROOT / f).read_bytes())
    for d in ("systemd", "sbin", "f2b", "bin"):
        (tmp_path / d).mkdir()
    for name in ("systemctl", "fail2ban-client", "nft"):
        (tmp_path / "bin" / name).write_text(f'#!/bin/sh\necho "stub {name} $*"\n')
        (tmp_path / "bin" / name).chmod(0o755)
    env = dict(os.environ, SYSTEMD_DIR=str(tmp_path / "systemd"), SBIN=str(tmp_path / "sbin"),
               F2B_DIR=str(tmp_path / "f2b"), PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}")

    def run(*a):
        return subprocess.run(["bash", str(inst / "scripts" / "install_server_ban.sh"), "--dir", str(inst),
                               "--user", "root", *a], env=env, capture_output=True, text=True)
    r = run("--dry-run", "nftables")
    assert r.returncode == 0 and "SIMULAÇÃO" in r.stdout and not list((tmp_path / "systemd").iterdir())
    if os.geteuid() != 0:
        pytest.skip("instalação de verdade precisa de root")
    r = run("nftables", "--ports", "443")
    assert r.returncode == 0, r.stderr
    svc = (tmp_path / "systemd" / "noc-toolkit-nft-sync.service").read_text()
    assert f"--state {inst}/state/web_firewall.json --ports 443" in svc
    assert (tmp_path / "sbin" / "noc-toolkit-nft-sync").stat().st_mode & 0o777 == 0o755
    assert "enable --now noc-toolkit-nft-sync.timer" in r.stdout and "method: nftables" in r.stdout
    r = run("fail2ban", "--bantime", "2d")
    jail = (tmp_path / "f2b" / "jail.d" / "noc-toolkit.local").read_text()
    assert f"logpath   = {inst}/logs/web-firewall.log" in jail and "bantime   = 2d" in jail
    assert (tmp_path / "f2b" / "filter.d" / "noc-toolkit.conf").exists() and (inst / "logs" / "web-firewall.log").exists()
    r = run("remove")
    assert r.returncode == 0 and not (tmp_path / "f2b" / "jail.d" / "noc-toolkit.local").exists()
    assert not (tmp_path / "sbin" / "noc-toolkit-nft-sync").exists()


def test_install_server_ban_reads_current_config(tmp_path):
    """O fim do instalador confere o settings.yaml de verdade (não repete o trecho se já está configurado)."""
    if os.geteuid() != 0:
        pytest.skip("precisa de root")
    inst = tmp_path / "noc"
    for d in ("scripts", "web", ".venv/bin", "state"):
        (inst / d).mkdir(parents=True)
    for f in ("scripts/nft_sync.py", "scripts/install_server_ban.sh", "web/noc-toolkit-nft-sync.service.example",
              "web/noc-toolkit-nft-sync.timer.example"):
        (inst / f).write_bytes((ROOT / f).read_bytes())
    fake = inst / ".venv" / "bin" / "noc-toolkit"
    for d in ("systemd", "sbin", "bin"):
        (tmp_path / d).mkdir()
    (tmp_path / "bin" / "systemctl").write_text("#!/bin/sh\nexit 0\n")
    (tmp_path / "bin" / "systemctl").chmod(0o755)
    env = dict(os.environ, SYSTEMD_DIR=str(tmp_path / "systemd"), SBIN=str(tmp_path / "sbin"),
               PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}")

    def run():
        return subprocess.run(["bash", str(inst / "scripts" / "install_server_ban.sh"), "--dir", str(inst), "--user",
                               "root", "nftables"], env=env, capture_output=True, text=True)
    fake.write_text("#!/bin/sh\necho 'Bloqueio no servidor: nftables a partir de 1 dia — 0 endereço(s) agora'\n")
    fake.chmod(0o755)
    out = run().stdout
    assert "OK: o config/settings.yaml já está com server_ban.method: nftables" in out and "cole no" not in out
    fake.write_text("#!/bin/sh\necho 'Bloqueio no servidor: desligado'\n")
    out = run().stdout
    assert "ainda NÃO está com server_ban.method: nftables" in out
    assert "\nweb:\n  firewall:\n    server_ban:\n      method: nftables\n" in out          # coluna 0


def test_scripts_are_executable_in_git():
    """Script de shell sem +x no git chega no servidor sem permissão ("sudo: Permission denied")."""
    out = subprocess.run(["git", "ls-files", "-s", "scripts"], cwd=ROOT, capture_output=True, text=True).stdout
    if not out:
        pytest.skip("fora de um clone git")
    modes = {ln.split()[3]: ln.split()[0] for ln in out.splitlines()}
    for path, mode in modes.items():
        if path.endswith(".sh") or path in ("scripts/nft_sync.py", "scripts/check_layout.py"):
            assert mode == "100755", f"{path} sem permissão de execução no git (git update-index --chmod=+x {path})"
