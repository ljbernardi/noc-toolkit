"""Algoritmos SSH negociados (relatório) e equipamentos fora do known_hosts (check-config)."""
import base64
import hashlib
import hmac
import os
from types import SimpleNamespace

import paramiko
import pytest

from noc_toolkit.commands.config import cmd_check_config
from noc_toolkit.commands.parser import build_parser
from noc_toolkit.core import sshinfo
from noc_toolkit.core.models import Device, RunResult
from noc_toolkit.core.runner import run_device

KEY = "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"


def _dev(name, host, port=22):
    return Device(name=name, host=host, platform="huawei", port=port)


def _transport(kex_name, **attrs):
    t = object.__new__(paramiko.Transport)
    t.kex_engine = object.__new__(paramiko.Transport._kex_info[kex_name])
    for k, v in attrs.items():
        setattr(t, k, v)
    return t


@pytest.mark.parametrize("kex", sorted(paramiko.Transport._kex_info))
def test_kex_name_roundtrip(kex):
    got = sshinfo._kex_name(_transport(kex))
    info = paramiko.Transport._kex_info
    # aliases da mesma classe (curve25519-sha256 / ...@libssh.org): prefere o nome sem "@"
    assert info[got] is info[kex]
    assert got == kex or "@" not in got


def test_transport_info_fields():
    t = _transport("ecdh-sha2-nistp256", host_key_type="ssh-ed25519", local_cipher="aes256-ctr",
                   local_mac="hmac-sha2-256", remote_version="SSH-2.0-OpenSSH_8.0")
    assert sshinfo.transport_info(t) == {"kex": "ecdh-sha2-nistp256", "host_key": "ssh-ed25519",
                                         "cipher": "aes256-ctr", "mac": "hmac-sha2-256",
                                         "server": "SSH-2.0-OpenSSH_8.0"}
    assert sshinfo.transport_info(None) == {}


@pytest.mark.parametrize("info,n", [
    ({"kex": "curve25519-sha256", "host_key": "ssh-ed25519", "mac": "hmac-sha2-256"}, 0),
    ({"kex": "diffie-hellman-group14-sha1", "host_key": "rsa-sha2-512"}, 1),
    ({"kex": "diffie-hellman-group-exchange-sha1", "host_key": "ssh-rsa"}, 2),
    ({"kex": "ecdh-sha2-nistp256", "host_key": "ssh-dss", "mac": "hmac-sha1"}, 2),
    ({}, 0),
])
def test_legacy_reasons(info, n):
    assert len(sshinfo.legacy_reasons(info)) == n


def test_missing_host_keys_plain_hashed_and_port(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))          # ~/.ssh/known_hosts vazio no teste
    salt = os.urandom(20)
    hashed = hmac.new(salt, b"10.0.0.2", hashlib.sha1).digest()
    kh = tmp_path / "kh"
    kh.write_text(f"10.0.0.1 ssh-ed25519 {KEY}\n"
                  f"|1|{base64.b64encode(salt).decode()}|{base64.b64encode(hashed).decode()} ssh-ed25519 {KEY}\n"
                  f"[10.0.0.3]:2222 ssh-ed25519 {KEY}\n")
    devs = [_dev("a", "10.0.0.1"), _dev("b", "10.0.0.2"), _dev("c", "10.0.0.3", 2222),
            _dev("d", "10.0.0.3"), _dev("e", "10.0.0.4")]
    missing, used = sshinfo.missing_host_keys(devs, {"known_hosts_file": str(kh)})
    assert [d.name for d in missing] == ["d", "e"] and used == [kh]
    assert sshinfo.host_lookup_key(devs[2]) == "[10.0.0.3]:2222"


def test_check_config_lists_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    kh = tmp_path / "kh"
    kh.write_text(f"192.0.2.1 ssh-ed25519 {KEY}\n")
    settings = tmp_path / "s.yaml"
    settings.write_text("ssh:\n  strict_host_key_checking: true\n  known_hosts_file: " + str(kh) + "\n"
                        "credentials:\n  default:\n    username: u\n")
    inv = tmp_path / "i.yaml"
    inv.write_text("devices:\n"
                   "  - {name: OK-01, host: 192.0.2.1, platform: huawei}\n"
                   "  - {name: FALTA-01, host: 192.0.2.9, platform: huawei}\n"
                   "  - {name: FALTA-02, host: 192.0.2.10, platform: huawei, port: 2222}\n")
    args = build_parser().parse_args(["check-config", "--settings", str(settings), "--inventory", str(inv)])
    cmd_check_config(args)
    out = capsys.readouterr().out
    assert "2 de 3 equipamentos sem host key" in out
    assert "FALTA-01" in out and "[192.0.2.10]:2222" in out and "OK-01" not in out.split("sem host key")[1]
    assert "scripts/add_known_hosts.sh -i" in out

    kh.write_text(kh.read_text() + f"192.0.2.9 ssh-ed25519 {KEY}\n[192.0.2.10]:2222 ssh-ed25519 {KEY}\n")
    cmd_check_config(args)
    assert "os 3 equipamentos do inventário têm host key conhecida" in capsys.readouterr().out


class _Mod:
    def commands_for(self, d, s): return ["show version"]
    def followup_commands(self, d, o, s): return []
    def parse(self, d, o): return {}
    def evaluate(self, d, data, s): return []


def _factory(info):
    class S:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): return None
        def run(self, c): return "ok"
        def ssh_info(self):
            if isinstance(info, Exception):
                raise info
            return info
    return S


def test_runner_records_ssh_and_never_fails_on_it():
    cred = SimpleNamespace(profile="default")
    legacy = {"kex": "diffie-hellman-group1-sha1", "host_key": "ssh-rsa"}
    dr = run_device(_Mod(), _dev("x", "1.1.1.1"), cred, {"ssh": {}}, _factory(legacy))
    assert dr.ssh == legacy and len(dr.ssh_legacy) == 2 and not dr.error
    dr = run_device(_Mod(), _dev("x", "1.1.1.1"), cred, {"ssh": {}}, _factory(RuntimeError("x")))
    assert dr.ssh == {} and dr.ssh_legacy == [] and not dr.error and dr.raw_outputs


def test_ssh_session_reads_transport():
    from noc_toolkit.core.connection import SSHSession
    s = object.__new__(SSHSession)
    t = _transport("diffie-hellman-group14-sha256", host_key_type="ssh-rsa")
    s.conn = SimpleNamespace(remote_conn_pre=SimpleNamespace(get_transport=lambda: t))
    assert s.ssh_info() == {"kex": "diffie-hellman-group14-sha256", "host_key": "ssh-rsa"}
    s.conn = SimpleNamespace()
    assert s.ssh_info() == {}


def test_report_section_highlights_sha1(tmp_path):
    from noc_toolkit.cli import main
    rc = main(["bgp", "--demo", "-q", "-o", str(tmp_path)])
    assert rc in (0, 1, 2)
    html = next(tmp_path.glob("bgp_health_*.html")).read_text(encoding="utf-8")
    assert "Algoritmos SSH negociados" in html and 'class="pill warning">SHA-1' in html
    assert "diffie-hellman-group14-sha1" in html and "curve25519-sha256" in html


def test_check_config_write_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    kh = tmp_path / "kh"
    kh.write_text(f"192.0.2.1 ssh-ed25519 {KEY}\n")
    settings = tmp_path / "s.yaml"
    settings.write_text(f"ssh:\n  known_hosts_file: {kh}\ncredentials:\n  default:\n    username: u\n")
    inv = tmp_path / "i.yaml"
    inv.write_text("devices:\n"
                   "  - {name: OK-01, host: 192.0.2.1, platform: huawei}\n"
                   "  - {name: FALTA-01, host: 192.0.2.9, platform: huawei}\n"
                   "  - {name: FALTA-V6, host: '2001:db8::9', platform: huawei, port: 2222}\n")
    out_file = tmp_path / "sub" / "to_ssh.txt"
    args = build_parser().parse_args(["check-config", "--settings", str(settings), "--inventory", str(inv),
                                      "--write-missing", str(out_file)])
    cmd_check_config(args)
    assert f"2 equipamentos sem host key gravados em {out_file}" in capsys.readouterr().out
    body = [ln.split("#")[0].strip() for ln in out_file.read_text().splitlines() if not ln.startswith("#")]
    assert body == ["192.0.2.9", "[2001:db8::9]:2222"] and "# FALTA-01" in out_file.read_text()
    assert build_parser().parse_args(["check-config", "--write-missing"]).write_missing == "inventory/to_ssh.txt"


def _tagged_inventory(tmp_path):
    kh = tmp_path / "kh"
    kh.write_text("")
    s = tmp_path / "s.yaml"
    s.write_text(f"ssh:\n  known_hosts_file: {kh}\ncredentials:\n  default: {{username: u}}\n"
                 "  legado: {username: u}\n  ldap: {username: u}\n")
    inv = tmp_path / "i.yaml"
    inv.write_text("groups:\n  borda: {tags: [borda]}\ndevices:\n"
                   "  - {name: A, host: 192.0.2.1, platform: huawei_ne, group: borda, tags: [regiao-sul], "
                   "credential: legado}\n"
                   "  - {name: B, host: 192.0.2.2, platform: huawei_s, port: 2222, tags: [regiao-sul]}\n"
                   "  - {name: C, host: 192.0.2.3, platform: huawei_s, tags: [Regiao_Sul], credential: legacy}\n"
                   "  - {name: D, host: 192.0.2.4, platform: huawei_s}\n")
    return s, inv


def test_check_config_tags_profiles_and_filtered_write_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    s, inv = _tagged_inventory(tmp_path)
    out_file = tmp_path / "to.txt"
    args = build_parser().parse_args(["check-config", "--settings", str(s), "--inventory", str(inv),
                                      "-t", "regiao-sul", "--write-missing", str(out_file)])
    assert cmd_check_config(args) == 3                                          # perfil 'legacy' não existe
    out = capsys.readouterr().out
    assert "tags (3): regiao-sul: 2, borda: 1, Regiao_Sul: 1 · sem tag: 1" in out
    assert "tags parecidas" in out and "regiao-sul (2) × Regiao_Sul (1)" in out
    assert "perfil 'legacy' usado no inventário (1 equipamento(s)) não existe" in out and "seria 'legado'?" in out
    assert "perfil 'ldap' definido em settings.yaml e não usado" in out
    assert "filtros -t regiao-sul: 2 de 4 equipamentos" in out
    assert "scripts/add_known_hosts.sh -i -t regiao-sul" in out
    assert "strict_host_key_checking desativado" not in out                   # regressão 0.34: aviso falso
    body = [ln.split("#")[0].strip() for ln in out_file.read_text().splitlines() if not ln.startswith("#")]
    assert body == ["192.0.2.1", "[192.0.2.2]:2222"] and "# Filtros: -t regiao-sul" in out_file.read_text()


def test_list_devices_table_csv_and_filters(tmp_path, capsys):
    from noc_toolkit.cli import main
    s, inv = _tagged_inventory(tmp_path)
    base = ["list-devices", "--settings", str(s), "--inventory", str(inv)]
    assert main(base) == 0
    out = capsys.readouterr().out
    assert "4 equipamento(s)" in out and "borda,regiao-sul" in out and "192.0.2.2:2222" in out
    assert main(base + ["-t", "regiao-sul", "-c", "legado", "--format", "csv"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "nome;ip;plataforma;site;funcao;tags;credencial"
    assert lines[1:] == ["A;192.0.2.1;huawei NE;-;-;borda,regiao-sul;legado"]
    assert main(base + ["-t", "nao-existe"]) == 3
    assert "0 equipamento(s) com os filtros -t nao-existe" in capsys.readouterr().out


def test_check_config_flags_joined_tags(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    s = tmp_path / "s.yaml"
    s.write_text("ssh:\n  strict_host_key_checking: false\ncredentials:\n  default: {username: u}\n")
    inv = tmp_path / "i.yaml"
    inv.write_text("groups:\n  acesso: {tags: [acesso]}\ndevices:\n"
                   "  - {name: A, host: 192.0.2.1, platform: huawei_s, group: acesso, tags: [su-pr-parana+senha-nova]}\n"
                   "  - {name: B, host: 192.0.2.2, platform: huawei_s, tags: 'regiao-sul, senha-nova'}\n"
                   "  - {name: C, host: 192.0.2.3, platform: huawei_s, tags: [regiao sul]}\n"
                   "  - {name: D, host: 192.0.2.4, platform: huawei_s, tags: [ok-tag, 'x/y']}\n"
                   "  - {name: E, host: 192.0.2.5, platform: huawei_s, tags: [ok-tag]}\n")
    args = build_parser().parse_args(["check-config", "--settings", str(s), "--inventory", str(inv)])
    cmd_check_config(args)
    out = capsys.readouterr().out
    assert ('tag "su-pr-parana+senha-nova" junta 2 tags numa só (1 equipamento(s): A) — o -t su-pr-parana não '
            "encontra esses equipamentos") in out
    assert "tags: [su-pr-parana, senha-nova]" in out and "noc-toolkit tag-fix --dry-run" in out
    assert 'tag "regiao-sul, senha-nova" junta 2 tags' in out and "tags: [regiao-sul, senha-nova]" in out
    assert 'tag "regiao sul" junta 2 tags' in out
    assert 'tag "x/y" com caractere inválido (1 equipamento(s): D)' in out
    assert 'tag "ok-tag"' not in out and 'tag "acesso"' not in out
