"""Host keys: busca, gravação automática, alerta de troca e substituição conferida."""
from pathlib import Path

import paramiko
import pytest

from noc_toolkit.core import hostkeys as hk
from noc_toolkit.core.models import Device
from sshfake import FakeSSH


@pytest.fixture
def srv():
    s = FakeSSH(paramiko.Ed25519Key.from_private_key_file(_ed25519()))
    yield s
    s.close()


def _ed25519() -> str:
    """Chave ed25519 nova em arquivo OpenSSH (paramiko não gera ed25519; o cryptography gera)."""
    import tempfile
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    d = tempfile.mkdtemp(dir="/tmp")
    Path(f"{d}/k").write_bytes(Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()))
    return f"{d}/k"


def _cfg(tmp: Path) -> dict:
    return {"known_hosts_file": str(tmp / "kh"), "strict_host_key_checking": True}


def _dev(port: int, name: str = "SW-1") -> Device:
    return Device(name=name, host="127.0.0.1", platform="huawei", port=port)


@pytest.fixture(autouse=True)
def _no_user_kh(monkeypatch, tmp_path):
    monkeypatch.setattr(hk, "known_hosts_files", lambda cfg: [Path(cfg["known_hosts_file"])])


def test_add_then_ok_then_changed_then_replace(srv, tmp_path):
    cfg, st = _cfg(tmp_path), tmp_path / "state"
    d = _dev(srv.port)
    r = hk.verify([d], cfg, st)[0]
    assert r["status"] == "added" and r["new"]["sha256"].startswith("SHA256:")
    kh = (tmp_path / "kh").read_text()
    assert kh.startswith(f"[127.0.0.1]:{srv.port} ssh-ed25519 ")
    assert (tmp_path / "kh").stat().st_mode & 0o777 == 0o600
    assert hk.verify([d], cfg, st)[0]["status"] == "ok"
    # troca de chave no equipamento
    srv.key = paramiko.Ed25519Key.from_private_key_file(_ed25519())
    r = hk.verify([d], cfg, st)[0]
    assert r["status"] == "changed" and r["fresh"]
    assert (tmp_path / "kh").read_text() == kh                             # known_hosts intocado
    al = hk.alerts(st)
    assert len(al) == 1 and al[0]["device"] == "SW-1" and al[0]["new"]["b64"] == srv.key.get_base64()
    assert hk.verify([d], cfg, st)[0]["fresh"] is False                     # mesmo alerta
    # aceitar com chave diferente da vista: recusa
    with pytest.raises(hk.HostKeyError, match="alerta mudou"):
        hk.replace(d, cfg, st, "AAAA")
    res = hk.replace(d, cfg, st, srv.key.get_base64())
    assert res["removed"] == 1 and srv.key.get_base64() in (tmp_path / "kh").read_text()
    assert kh.strip() not in (tmp_path / "kh").read_text()
    assert list(tmp_path.glob("kh.bak-*")) and not hk.alerts(st)
    assert hk.verify([d], cfg, st)[0]["status"] == "ok"


def test_replace_refuses_if_device_changes_again(srv, tmp_path):
    cfg, st = _cfg(tmp_path), tmp_path / "state"
    d = _dev(srv.port)
    hk.verify([d], cfg, st)
    srv.key = paramiko.Ed25519Key.from_private_key_file(_ed25519())
    hk.verify([d], cfg, st)
    seen = hk.alerts(st)[0]["new"]["b64"]
    srv.key = paramiko.Ed25519Key.from_private_key_file(_ed25519())       # mudou de novo antes do aceite
    with pytest.raises(hk.HostKeyError, match="OUTRA chave"):
        hk.replace(d, cfg, st, seen)
    assert hk.alerts(st)[0]["new"]["b64"] == srv.key.get_base64()          # alerta atualizado
    assert srv.key.get_base64() not in (tmp_path / "kh").read_text()


def test_type_change_is_alert(srv, tmp_path):
    cfg, st = _cfg(tmp_path), tmp_path / "state"
    d = _dev(srv.port)
    hk.verify([d], cfg, st)
    srv.key = paramiko.ECDSAKey.generate()
    r = hk.verify([d], cfg, st)[0]
    assert r["status"] == "changed" and r["new"]["type"].startswith("ecdsa")


@pytest.mark.skipif(__import__("shutil").which("ssh-keygen") is None, reason="ssh-keygen não instalado")
def test_hashed_entry_and_fail(srv, tmp_path):
    cfg, st = _cfg(tmp_path), tmp_path / "state"
    d = _dev(srv.port)
    hk.verify([d], cfg, st)
    import subprocess
    subprocess.run(["ssh-keygen", "-H", "-f", str(tmp_path / "kh")], check=True, capture_output=True)
    assert (tmp_path / "kh").read_text().startswith("|1|")
    assert hk.verify([d], cfg, st)[0]["status"] == "ok"
    srv.key = paramiko.Ed25519Key.from_private_key_file(_ed25519())
    hk.verify([d], cfg, st)
    assert hk.replace(d, cfg, st, srv.key.get_base64())["removed"] == 1
    r = hk.verify([_dev(1, "MORTO")], cfg, st, timeout=1)[0]
    assert r["status"] == "fail" and r["error"]


def test_record_mismatch():
    import tempfile
    st = Path(tempfile.mkdtemp(dir="/tmp"))
    a, b = paramiko.ECDSAKey.generate(), paramiko.ECDSAKey.generate()
    hk.record_mismatch(st, _dev(22), a, b)
    al = hk.alerts(st)[0]
    assert al["source"] == "coleta" and al["new"]["b64"] == a.get_base64() and al["old"][0]["b64"] == b.get_base64()
    assert al["new"]["md5"].startswith("MD5:")


def test_collection_bad_host_key_becomes_alert(tmp_path):
    from noc_toolkit.core import runner
    from noc_toolkit.modules.system.module import SystemHealthModule
    got, exp = paramiko.ECDSAKey.generate(), paramiko.ECDSAKey.generate()

    def factory(*a, **k):
        raise paramiko.BadHostKeyException("10.0.0.1", got, exp)
    dev = Device(name="R1", host="10.0.0.1", platform="huawei")
    settings = {"ssh": {}, "general": {"state_dir": str(tmp_path / "st")}}
    dr = runner.run_device(SystemHealthModule(), dev, type("C", (), {"profile": "default"})(), settings, factory)
    assert "HOST KEY TROCADA" in dr.error
    al = hk.alerts(tmp_path / "st")
    assert al[0]["device"] == "R1" and al[0]["new"]["b64"] == got.get_base64() and al[0]["source"] == "coleta"


def test_cli_scan_list_accept(srv, tmp_path):
    import os
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[1]
    (tmp_path / "config").mkdir()
    (tmp_path / "inventory").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text(f"ssh:\n  known_hosts_file: {tmp_path}/kh\n")
    (tmp_path / "inventory" / "devices.yaml").write_text(
        f"devices:\n  - {{name: SW-1, host: 127.0.0.1, platform: huawei, port: {srv.port}}}\n")
    env = {**os.environ, "PYTHONPATH": str(root), "HOME": str(tmp_path)}

    def cli(*a):
        return subprocess.run([sys.executable, "-m", "noc_toolkit", "hostkeys", *a], cwd=tmp_path, env=env,
                              capture_output=True, text=True)
    r = cli("scan")
    assert r.returncode == 0 and "+ SW-1" in r.stdout and "1 gravadas" in r.stdout
    srv.key = paramiko.Ed25519Key.from_private_key_file(_ed25519())
    r = cli("scan")
    assert r.returncode == 2 and "HOST KEY TROCADA" in r.stdout
    r = cli("list")
    assert r.returncode == 2 and "NOVA:" in r.stdout
    fp = hk.fingerprints("ssh-ed25519", srv.key.get_base64())["sha256"]
    assert cli("accept", "-d", "SW-1", "--fingerprint", "SHA256:errada").returncode == 3
    r = cli("accept", "-d", "SW-1", "--fingerprint", fp)
    assert r.returncode == 0 and "host key trocada" in r.stdout
    assert cli("scan").returncode == 0
    log = (tmp_path / "logs" / "web-audit.log").read_text()
    assert '"hostkeys-gravadas"' in log and '"hostkey-alerta"' in log and '"hostkey-trocada"' in log
