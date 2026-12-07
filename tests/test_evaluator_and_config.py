import os

import pytest

from noc_toolkit.core.credentials import resolve_credential
from noc_toolkit.core.inventory import InventoryError, filter_devices, load_inventory
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.settings import ConfigError, load_settings
from noc_toolkit.modules.bgp.evaluator import evaluate_peers
from noc_toolkit.modules.bgp.parsers import BgpPeer

CFG = {"flap_threshold_minutes": 60, "warn_zero_prefixes": True, "max_out_queue": 100, "report_admin_down": True}


def peer(**kw):
    base = dict(address="10.0.0.2", remote_as="65000", state="Established", uptime_seconds=86400,
                prefixes_received=10, out_queue=0)
    base.update(kw)
    return BgpPeer(**base)


def test_rules():
    dev = Device("R1", "10.0.0.1", "huawei", vars={"bgp": {
        "expected_peers": [{"address": "10.0.0.9", "description": "RR-09"},
                           {"address": "10.0.0.5", "min_prefixes": 100}],
        "ignore_peers": ["10.0.0.7"]}})
    peers = [
        peer(),
        peer(address="10.0.0.3", state="Active", prefixes_received=None),
        peer(address="10.0.0.4", uptime_seconds=300),
        peer(address="10.0.0.5", prefixes_received=50),
        peer(address="10.0.0.6", prefixes_received=0),
        peer(address="10.0.0.7", state="Idle"),
        peer(address="10.0.0.8", state="Idle(Admin)", admin_down=True),
        peer(address="10.0.0.10", out_queue=500),
    ]
    findings = evaluate_peers(dev, peers, CFG)
    by = {(f.subject.split()[0], f.severity) for f in findings}
    assert ("10.0.0.3", Severity.CRITICAL) in by
    assert ("10.0.0.4", Severity.WARNING) in by
    assert ("10.0.0.5", Severity.WARNING) in by
    assert ("10.0.0.6", Severity.WARNING) in by
    assert ("10.0.0.8", Severity.INFO) in by
    assert ("10.0.0.10", Severity.WARNING) in by
    assert ("10.0.0.9", Severity.CRITICAL) in by          # esperado e ausente
    assert not any(f.subject.startswith("10.0.0.7") for f in findings)  # ignorado
    assert peers[0].severity == Severity.OK


def test_settings_reject_plaintext_password(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text("credentials:\n  default:\n    username: noc\n    password: 123\n")
    with pytest.raises(ConfigError):
        load_settings(f)


def test_inventory(tmp_path):
    f = tmp_path / "inv.yaml"
    f.write_text("""
defaults: {credential: default}
groups:
  borda: {role: borda, tags: [borda]}
devices:
  - {name: A, host: 10.0.0.1, platform: huawei, group: borda, site: Matriz}
  - {name: B, host: 10.0.0.2, platform: junos, site: Norte}
  - {name: C, host: 10.0.0.3, platform: ios, site: Norte, tags: [core]}
""")
    devs = load_inventory(f)
    assert [d.platform for d in devs] == ["huawei", "juniper", "cisco_ios"]
    assert devs[0].role == "borda" and devs[0].tags == ["borda"]
    assert [d.name for d in filter_devices(devs, sites=["norte"])] == ["B", "C"]
    assert [d.name for d in filter_devices(devs, tags=["borda"])] == ["A"]
    assert [d.name for d in filter_devices(devs, platforms=["junos"])] == ["B"]


def test_inventory_rejects_password(tmp_path):
    f = tmp_path / "inv.yaml"
    f.write_text("devices:\n  - {name: A, host: 1.1.1.1, platform: huawei, password: x}\n")
    with pytest.raises(InventoryError):
        load_inventory(f)


def test_credential_from_env(monkeypatch):
    monkeypatch.setenv("NOC_SSH_USER", "noc-ro")
    monkeypatch.setenv("NOC_SSH_PASSWORD", "s3cr3t")
    cred = resolve_credential("default", load_settings(None), interactive=False)
    assert cred.username == "noc-ro" and cred.password == "s3cr3t" and cred.source == "env"
    assert "s3cr3t" not in repr(cred)


def test_credential_missing_non_interactive(monkeypatch):
    monkeypatch.delenv("NOC_SSH_USER", raising=False)
    monkeypatch.delenv("NOC_SSH_PASSWORD", raising=False)
    with pytest.raises(ConfigError):
        resolve_credential("default", load_settings(None), interactive=False)


def test_credential_env_name_misuse(monkeypatch):
    import pytest as _pytest

    from noc_toolkit.core.credentials import resolve_credential
    from noc_toolkit.core.settings import ConfigError
    for cfg in ({"username_env": "lbernardi"}, {"username": "x", "password_env": "Minh@Senha123"},
                {"username": "x", "password_env": "senha"}):
        with _pytest.raises(ConfigError) as e:
            resolve_credential("default", {"credentials": {"default": cfg}}, interactive=False)
        assert "NOME de uma variável" in str(e.value)
        assert "Minh@Senha123" not in str(e.value) and "lbernardi" not in str(e.value)


def test_credential_literal_username_and_env_password(monkeypatch):
    from noc_toolkit.core.credentials import resolve_credential
    monkeypatch.setenv("NOC_TEST_PASS", "s3cr3t")
    c = resolve_credential("default", {"credentials": {"default": {"username": "lbernardi",
                                                                   "password_env": "NOC_TEST_PASS"}}},
                           interactive=False)
    assert (c.username, c.password, c.source) == ("lbernardi", "s3cr3t", "env")


def test_credential_empty_username_reprompts(monkeypatch):
    from noc_toolkit.core.credentials import resolve_credential
    answers = iter(["", "  ", "lbernardi"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "x")
    c = resolve_credential("default", {"credentials": {"default": {}}}, interactive=True)
    assert c.username == "lbernardi"
