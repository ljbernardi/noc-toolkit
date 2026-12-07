import stat
from importlib import resources

from noc_toolkit.core.inventory import load_inventory
from noc_toolkit.core.models import Severity
from noc_toolkit.modules.bgp.discovery import discover, update_inventory
from noc_toolkit.modules.bgp.evaluator import evaluate_peers
from noc_toolkit.modules.bgp.parsers import parse_huawei_peers

SAMPLES = resources.files("noc_toolkit.modules.bgp") / "samples"
CFG = {"flap_threshold_minutes": 60, "warn_zero_prefixes": True, "max_out_queue": 100, "report_admin_down": True}

INVENTORY = """# Inventário de teste
defaults:
  credential: default

devices:
  # borda principal
  - name: BORDA-HW-01
    host: 10.255.0.1
    platform: huawei
    site: Matriz
    bgp:
      expected_peers:
        - address: 198.51.100.1
          description: TRANSITO-A
          min_prefixes: 900000   # full table
        - address: 203.0.113.50
          status: enabled
          pin_status: true
        - address: 192.0.2.200
          description: PEER-ANTIGO
  - name: OUTRO
    host: 10.0.0.9
    platform: cisco_ios
"""


def hw_peers():
    peers = []
    for f, afi in [("huawei_bgp_peer.txt", "ipv4"), ("huawei_bgp_ipv6.txt", "ipv6"),
                   ("huawei_bgp_vpnv4.txt", "vpnv4"), ("huawei_bgp_vpnv6.txt", "vpnv6")]:
        peers += parse_huawei_peers((SAMPLES / f).read_text(), afi)[0]
    return peers


def test_discover_rules():
    found = {(d.address, d.vrf): d for d in discover(hw_peers(), 30)}
    assert found[("10.255.0.2", "default")].afis == ["ipv4", "vpnv4", "vpnv6"]
    assert found[("203.0.113.50", "default")].status == "disabled"        # Idle há 52 dias
    assert found[("203.0.113.9", "default")].status == "enabled"          # Active há 2h
    assert found[("2001:db8:cafe::2", "CLIENTE-CORP")].status == "disabled"
    assert found[("2001:db8:cafe::2", "CLIENTE-CORP")].afis == ["ipv6"]
    assert found[("172.16.10.2", "CLIENTE-CORP")].status == "enabled"
    assert discover(hw_peers(), 60) and {d.status for d in discover(hw_peers(), 60)} == {"enabled"}


def test_update_inventory_preserves_and_is_idempotent(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text(INVENTORY)
    inv.chmod(0o600)
    found = discover(hw_peers(), 30)

    reports, backup, text = update_inventory(inv, {"BORDA-HW-01": found})
    rep = reports[0]
    assert backup and backup.exists() and backup.read_text() == INVENTORY
    assert stat.S_IMODE(inv.stat().st_mode) == 0o600
    content = inv.read_text()
    for comment in ("# Inventário de teste", "# borda principal", "# full table"):
        assert comment in content
    assert "min_prefixes: 900000" in content                  # campo manual preservado
    assert len(rep.added) == 8                                # 10 descobertos - 2 já existentes
    assert "192.0.2.200" in rep.not_found                     # mantido, só reportado
    assert any("203.0.113.50" in p for p in rep.pinned)       # pin_status respeitado
    assert "name: OUTRO" in content

    devs = {d.name: d for d in load_inventory(inv)}
    exp = devs["BORDA-HW-01"].vars["bgp"]["expected_peers"]
    by = {(e["address"], e.get("vrf")): e for e in exp}
    assert by[("203.0.113.50", None)]["status"] == "enabled"   # pinado
    assert by[("2001:db8:cafe::2", "CLIENTE-CORP")]["status"] == "disabled"
    assert by[("198.51.100.1", None)]["afi"] == ["ipv4"]

    # segunda execução: nada novo, sem duplicar
    reports2, _, _ = update_inventory(inv, {"BORDA-HW-01": found}, backup=False)
    assert reports2[0].added == [] and reports2[0].status_changed == []
    assert inv.read_text().count("address: 10.255.0.2") == 1
    assert inv.read_text().count("address: 198.51.100.1") == 1


def test_dry_run_does_not_write(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text(INVENTORY)
    _, backup, text = update_inventory(inv, {"BORDA-HW-01": discover(hw_peers(), 30)}, dry_run=True)
    assert backup is None and inv.read_text() == INVENTORY and "203.0.113.9" in text


def test_evaluator_respects_disabled(tmp_path):
    inv = tmp_path / "devices.yaml"
    inv.write_text(INVENTORY.replace("          pin_status: true\n", ""))
    update_inventory(inv, {"BORDA-HW-01": discover(hw_peers(), 30)}, backup=False)
    dev = {d.name: d for d in load_inventory(inv)}["BORDA-HW-01"]
    peers = hw_peers()
    findings = evaluate_peers(dev, peers, CFG)
    subjects = " ".join(f.subject for f in findings)
    assert "203.0.113.50" not in subjects and "2001:DB8:CAFE::2" not in subjects  # disabled não alarma
    assert any(p.disabled for p in peers)
    assert any("203.0.113.9" in f.subject and f.severity == Severity.CRITICAL for f in findings)
    assert any("192.0.2.200" in f.subject and "não encontrado" in f.message for f in findings)
