"""Backup/restauração (tar.gz) e log de auditoria encadeado (só acréscimo)."""
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from noc_toolkit.core import audit
from noc_toolkit.core import backup as bk

ROOT = Path(__file__).resolve().parents[1]


def _inst(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    for d in ("config", "inventory", "state", "logs", "reports"):
        (tmp / d).mkdir()
    (tmp / "config" / "settings.yaml").write_text("general:\n  organization: Antes\n")
    (tmp / "inventory" / "devices.yaml").write_text("devices: []\n")
    (tmp / ".env").write_text("NOC_SSH_PASSWORD='segredo'\n")
    os.chmod(tmp / ".env", 0o600)
    (tmp / "state" / "events.jsonl").write_text('{"a":1}\n')
    (tmp / "state" / "web_users.json").write_text('{"users": {}}')
    (tmp / "state" / "web_jobs").mkdir()
    (tmp / "state" / "web_jobs" / "x.log").write_text("job")
    (tmp / "reports" / "r.html").write_text("<h1>r</h1>")
    audit.write(tmp / "logs", "ana", "1.1.1.1", "login")
    return tmp


def test_create_contents_and_modes(tmp_path):
    root = _inst(tmp_path)
    f = bk.create(root, root / "state", root / "logs", root / "reports", "ana", label="Teste Migração!")
    assert bk.NAME_RE.match(f.name) and f.name.endswith("_teste-migra-o.tar.gz")
    assert stat.S_IMODE(f.stat().st_mode) == 0o600 and stat.S_IMODE(f.parent.stat().st_mode) == 0o700
    names = tarfile.open(f).getnames()
    assert {"MANIFEST.json", "config/settings.yaml", "inventory/devices.yaml", ".env", "state/events.jsonl",
            "state/web_users.json", "logs/web-audit.log"} <= set(names)
    assert "state/web_jobs/x.log" not in names and "reports/r.html" not in names
    assert not any(n.startswith("state/backups") for n in names)
    f2 = bk.create(root, root / "state", root / "logs", root / "reports", "ana", with_reports=True)
    assert "reports/r.html" in tarfile.open(f2).getnames()


def test_restore_roundtrip_keeps_audit(tmp_path):
    root = _inst(tmp_path)
    f = bk.create(root, root / "state", root / "logs", root / "reports", "ana")
    (root / "config" / "settings.yaml").write_text("general:\n  organization: Depois\n")
    (root / ".env").write_text("NOC_SSH_PASSWORD='outra'\n")
    audit.write(root / "logs", "ana", "1.1.1.1", "depois-do-backup")
    before = (root / "logs" / "web-audit.log").read_text()
    res = bk.restore(f, root, root / "state", root / "reports")
    assert "Antes" in (root / "config" / "settings.yaml").read_text() and "segredo" in (root / ".env").read_text()
    assert stat.S_IMODE((root / ".env").stat().st_mode) == 0o600
    assert (root / "logs" / "web-audit.log").read_text() == before        # auditoria intacta
    assert "logs/web-audit.log" in res["skipped"]


def _evil(tmp: Path, name: str, data: bytes = b"x", kind=tarfile.REGTYPE, manifest_name: str | None = None,
          sha: str | None = None) -> Path:
    import hashlib
    f = tmp / "evil.tar.gz"
    man = {"app": "noc-toolkit", "files": {manifest_name or name: {"sha256": sha or hashlib.sha256(data).hexdigest()}}}
    with tarfile.open(f, "w:gz") as tar:
        m = json.dumps(man).encode()
        ti = tarfile.TarInfo("MANIFEST.json")
        ti.size = len(m)
        tar.addfile(ti, io.BytesIO(m))
        ti = tarfile.TarInfo(name)
        ti.type = kind
        if kind == tarfile.SYMTYPE:
            ti.linkname = "/etc/passwd"
            tar.addfile(ti)
        else:
            ti.size = len(data)
            tar.addfile(ti, io.BytesIO(data))
    return f


@pytest.mark.parametrize("name,kind,err", [
    ("../fora.txt", tarfile.REGTYPE, "caminho recusado"),
    ("/etc/cron.d/x", tarfile.REGTYPE, "caminho recusado"),
    ("config/link", tarfile.SYMTYPE, "tipo de arquivo recusado"),
    ("bin/evil.sh", tarfile.REGTYPE, "fora do que o backup restaura"),
])
def test_rejects_malicious(tmp_path, name, kind, err):
    root = _inst(tmp_path / "i")
    with pytest.raises(bk.BackupError, match=err):
        bk.restore(_evil(tmp_path, name, kind=kind), root, root / "state", root / "reports")


def test_rejects_tampered(tmp_path):
    root = _inst(tmp_path / "i")
    with pytest.raises(bk.BackupError, match="SHA-256"):
        bk.restore(_evil(tmp_path, "config/settings.yaml", b"hack", sha="0" * 64), root, root / "state", None)
    assert "Antes" in (root / "config" / "settings.yaml").read_text()          # nada gravado
    with pytest.raises(bk.BackupError, match="não é um backup"):
        (tmp_path / "x.tar.gz").write_text("lixo")
        bk.inspect(tmp_path / "x.tar.gz")


def test_audit_chain_detects_tampering(tmp_path):
    for i in range(4):
        audit.write(tmp_path, "u", "ip", "acao", str(i))
    rows, check = audit.read(tmp_path)
    assert check["ok"] and len(rows) == 4 and stat.S_IMODE((tmp_path / audit.FILE).stat().st_mode) == 0o600
    lines = (tmp_path / audit.FILE).read_text().splitlines()
    del lines[1]                                                         # alguém apagou um registro
    (tmp_path / audit.FILE).write_text("\n".join(lines) + "\n")
    _, check = audit.read(tmp_path)
    assert not check["ok"] and check["broken_at"] == 2


def test_cli_backup_restore(tmp_path):
    root = _inst(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(root / "home")}
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "backup", "--label", "cli"], cwd=root, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    f = next((root / "state" / "backups").glob("*_cli.tar.gz"))
    (root / "inventory" / "devices.yaml").write_text("devices: [x]\n")
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "restore", str(f), "--check"], cwd=root, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0 and "conferido" in r.stdout
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "restore", str(f), "-y"], cwd=root, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (root / "inventory" / "devices.yaml").read_text() == "devices: []\n"
    rows, check = audit.read(root / "logs")
    acts = [x["action"] for x in rows]
    assert check["ok"] and "backup-gerado" in acts and "backup-restaurado" in acts and rows[-1]["ip"] == "cli"


def test_known_hosts_in_backup_and_merge(tmp_path):
    root = _inst(tmp_path / "i")
    kh = tmp_path / "home" / ".ssh" / "known_hosts"
    kh.parent.mkdir(parents=True)
    kh.write_text("10.0.0.1 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGQ1Mzd0ZWxlbWV0cmlhLWFudGlnYWNoYXZlMTIz\n"
                  "[10.0.0.2]:2222 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHRlc3RlLWRvLWJhY2t1cC1jaGF2ZS0yMjIyMjIy\n")
    f = bk.create(root, root / "state", root / "logs", None, "ana", known_hosts=kh)
    assert "ssh/known_hosts" in tarfile.open(f).getnames()
    # servidor novo: known_hosts com outra chave para 10.0.0.1 e sem 10.0.0.2
    kh2 = tmp_path / "novo" / "known_hosts"
    kh2.parent.mkdir()
    kh2.write_text("10.0.0.1 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG91dHJhLWNoYXZlLW5vLXNlcnZpZG9yLW5vdm8xMjM0\n")
    res = bk.restore(f, root, root / "state", None, known_hosts=kh2)
    txt = kh2.read_text()
    assert res["known_hosts_added"] == 1 and "[10.0.0.2]:2222" in txt
    assert "IG91dHJh" in txt and "IGQ1Mzd0" not in txt          # a existente não foi trocada
    assert not (root / "ssh").exists()                                          # não grava dentro da instalação
