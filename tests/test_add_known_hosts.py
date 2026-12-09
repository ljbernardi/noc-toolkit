"""scripts/add_known_hosts.sh: formatos do arquivo, ssh-keyscan, modo SHA-1 pelo ssh e resumo (ssh simulado)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "add_known_hosts.sh"
pytestmark = pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="ssh-keygen (openssh-client) ausente")


def _pub(tmp, kind):
    subprocess.run(["ssh-keygen", "-q", "-t", kind, "-N", "", "-f", str(tmp / kind)], check=True)
    return " ".join((tmp / f"{kind}.pub").read_text().split()[:2])


@pytest.fixture
def env(tmp_path):
    """ssh-keyscan responde só ao 10.0.0.1 (porta 22) e 10.0.0.3:2222; o ssh "legado" só ao 10.0.0.2."""
    ed, rsa = _pub(tmp_path, "ed25519"), _pub(tmp_path, "rsa")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "ssh-keyscan").write_text(f"""#!/bin/bash
port=22; while getopts "T:p:t:" o; do [ "$o" = p ] && port=$OPTARG; done; shift $((OPTIND-1))
case "$1:$port" in
  10.0.0.1:22) echo "10.0.0.1 {ed}" ;;
  10.0.0.3:2222) echo "[10.0.0.3]:2222 {ed}" ;;
esac
""")
    (bin_ / "ssh").write_text(f"""#!/bin/bash
if [ "$1" = -Q ]; then
  [ "$2" = kex ] && printf 'curve25519-sha256\\ndiffie-hellman-group14-sha1\\ndiffie-hellman-group1-sha1\\n'
  [ "$2" = key ] && printf 'ssh-ed25519\\nssh-rsa\\n'
  exit 0
fi
echo "$@" >> "{tmp_path}/ssh.log"
for a in "$@"; do case "$a" in UserKnownHostsFile=*) kh=${{a#*=}} ;; *@*) host=${{a#*@}} ;; esac; done
if [ "$host" = 10.0.0.2 ]; then echo "10.0.0.2 {rsa}" >> "$kh"; fi
echo "Permission denied (publickey)." >&2; exit 255
""")
    for f in bin_.iterdir():
        f.chmod(0o755)
    e = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", HOME=str(tmp_path))
    return tmp_path, e


def _run(env, *args):
    tmp, e = env
    return subprocess.run(["bash", str(SCRIPT), *args], env=e, capture_output=True, text=True)


def test_adds_modern_legacy_and_reports_failures(env):
    tmp, _ = env
    lst = tmp / "to_ssh.txt"
    lst.write_text("# comentário\r\n10.0.0.1\n10.0.0.2 22\nSW-01;10.0.0.3;huawei_s;acesso;-;2222\n"
                   "10.0.0.9:22\n10.0.0.1\n\n")
    kh = tmp / "kh"
    r = _run(env, "-f", str(lst), "-k", str(kh), "-T", "1")
    assert r.returncode == 1, r.stderr
    assert "(4 equipamentos)" in r.stdout                       # linha repetida conta uma vez
    assert "3/4] [10.0.0.3]:2222" in r.stdout
    assert "Resumo: 2 adicionados, 1 só com SHA-1, 0 já conhecidos, 1 falhas" in r.stdout
    assert "Só SHA-1 (atualizar o SSH): 10.0.0.2" in r.stdout and "Falhas" in r.stdout and "10.0.0.9" in r.stdout
    assert r.stdout.count("SHA256:") == 3                       # fingerprint de cada chave gravada
    lines = kh.read_text().splitlines()
    assert len(lines) == 3 and oct(kh.stat().st_mode & 0o777) == "0o600"
    log = (tmp / "ssh.log").read_text()
    assert "KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group1-sha1" in log
    assert "HostKeyAlgorithms=+ssh-rsa" in log and "StrictHostKeyChecking=accept-new" in log
    assert "PasswordAuthentication=no" in log and "BatchMode=yes" in log   # nunca tenta login

    r = _run(env, "-f", str(lst), "-k", str(kh), "-T", "1")     # 2ª vez: nada duplicado
    assert "0 adicionados, 0 só com SHA-1, 3 já conhecidos, 1 falhas" in r.stdout
    assert len(kh.read_text().splitlines()) == 3


def test_dry_run_changes_nothing(env):
    tmp, _ = env
    lst = tmp / "to_ssh.txt"
    lst.write_text("10.0.0.1\n[2001:db8::1]:2222\n")
    r = _run(env, "-n", "-f", str(lst), "-k", str(tmp / "kh"))
    assert r.returncode == 0 and "seriam adicionados" in r.stdout and "[2001:db8::1]:2222" in r.stdout
    assert not (tmp / "kh").exists() and not (tmp / "ssh.log").exists()


def test_missing_file_is_error(env):
    r = _run(env, "-f", "/nao/existe.txt")
    assert r.returncode == 2 and "arquivo não encontrado" in r.stderr
