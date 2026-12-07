from pathlib import Path

import pytest

from noc_toolkit.cli import main
from noc_toolkit.core.inventory import InventoryError, load_inventory
from noc_toolkit.core.inventory_import import detect_delimiter, parse_txt

ROOT = Path(__file__).resolve().parents[1]


def test_parse_spaces_quotes_and_defaults():
    r = parse_txt('# comentário\nA-01 10.0.0.1 huawei_ne borda "Filial Norte" 2222\nB-01 10.0.0.2 juniper - - \n',
                  default_port=2200)
    assert not r.errors and r.delimiter == " "
    a, b = r.entries
    assert (a.name, a.host, a.platform, a.group, a.site, a.port) == ("A-01", "10.0.0.1", "huawei_ne", "borda",
                                                                       "Filial Norte", 2222)
    assert (b.group, b.site, b.port) == ("", "", 2200)


@pytest.mark.parametrize("sep", [";", ",", "|", "\t"])
def test_delimiters_and_header(sep):
    text = sep.join(["Porta", "Nome", "IP", "Plataforma", "Site", "Grupo"]) + "\n" + \
        sep.join(["2022", "OLT-1", "10.30.0.1", "huawei_olt", "Filial Sul", "olt"]) + "\n"
    r = parse_txt(text)
    assert detect_delimiter(text.splitlines()) == sep and r.header
    e = r.entries[0]
    assert (e.name, e.port, e.site, e.group, e.platform) == ("OLT-1", 2022, "Filial Sul", "olt", "huawei_olt")


def test_validation_errors():
    r = parse_txt("A 10.0.0.300 huawei\nB 10.0.0.2 mikrotik\nC 10.0.0.3 huawei g s 0\nD 10.0.0.4 huawei g s abc\n"
                  "E 10.0.0.5\nF 10.0.0.6 huawei\nF 10.0.0.7 huawei\n'G H' 10.0.0.8 huawei\nI 10.0.0.6 huawei\n")
    msgs = " | ".join(r.errors)
    assert "10.0.0.300" in msgs and "mikrotik" in msgs and "'0'" in msgs and "'abc'" in msgs
    assert "obrigatórios" in msgs and "repetido" in msgs and "inválido (use letras" in msgs
    assert [e.name for e in r.entries] == ["F", "I"]
    assert any("10.0.0.6:22" in w for w in r.warnings)                # mesmo IP:porta em dois nomes


def test_hostnames_and_ipv6():
    r = parse_txt("A olt01.noc.local zte_c600\nB 2001:db8::1 nokia\n")
    assert not r.errors and r.entries[1].host == "2001:db8::1"


def test_cli_creates_inventory_with_port(tmp_path):
    inv = tmp_path / "inventory" / "devices.yaml"
    txt = tmp_path / "lista.txt"
    txt.write_text("SW-1 10.40.0.7 huawei_s acesso Matriz 22022\nRT-1 10.0.0.1 cisco_xr core - \n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt)]) == 0
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["SW-1"].port == 22022 and devs["SW-1"].series == "s" and devs["SW-1"].role == "acesso"
    assert devs["RT-1"].port == 22 and devs["RT-1"].site == ""
    assert "port: 22022" in inv.read_text() and oct(inv.stat().st_mode & 0o777) == "0o640"


def test_cli_updates_preserving_comments(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text((ROOT / "inventory" / "devices.example.yaml").read_text())
    before = inv.read_text()
    txt = tmp_path / "l.txt"
    txt.write_text("BORDA-JN-01;10.255.0.11;juniper_mx;borda;Matriz;2222\nNOVO;10.9.9.9;huawei;agg;Matriz;\n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt)]) == 0
    after = inv.read_text()
    assert after.count("#") == before.count("#")                       # comentários preservados
    assert "expected_peers" in after and list(tmp_path.glob("devices.yaml.bak-*"))
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["BORDA-JN-01"].port == 2222 and devs["BORDA-JN-01"].credential == "juniper"
    assert devs["NOVO"].port == 22
    block = after[after.index("name: BORDA-JN-01"):]
    assert block.index("port: 2222") < block.index("group: borda")     # inserida no lugar lógico
    # idempotente
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--no-backup"]) == 0
    assert inv.read_text() == after


def test_cli_errors_dry_run_only_new(tmp_path, capsys):
    inv = tmp_path / "devices.yaml"
    txt = tmp_path / "l.txt"
    txt.write_text("A 10.0.0.1 huawei g s 22\nB 10.0.0.300 huawei\n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt)]) == 3 and not inv.exists()
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--skip-invalid", "--dry-run"]) == 0
    assert not inv.exists() and "name: A" in capsys.readouterr().out
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--skip-invalid"]) == 0
    txt.write_text("A 10.0.0.99 huawei g s 2222\n")
    assert main(["--inventory", str(inv), "inventory-import", str(txt), "--only-new", "--no-backup"]) == 0
    assert load_inventory(inv)[0].host == "10.0.0.1"


def test_inventory_rejects_bad_port(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text("devices:\n  - {name: A, host: 10.0.0.1, platform: huawei, port: 70000}\n")
    with pytest.raises(InventoryError, match="porta"):
        load_inventory(inv)


def test_ssh_session_uses_inventory_port():
    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    s = SSHSession(Device("A", "10.0.0.1", "huawei", port=2222), Credential("default", "u", password="x"), {})
    assert s._params()["port"] == 2222


def test_example_txt_is_valid():
    r = parse_txt((ROOT / "inventory" / "devices.example.txt").read_text())
    assert not r.errors and len(r.entries) == 7 and r.entries[1].port == 2222
    assert [e.platform for e in r.entries[-2:]] == ["a10", "juniper_srx"]        # CGNAT dedicado
