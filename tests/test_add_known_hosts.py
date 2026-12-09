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
case "$1" in 10.0.0.5*) sleep 1; exit 0 ;; esac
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
case "$host" in 10.0.0.5*) exit 255 ;; esac
if [ "$host" = 10.0.0.2 ]; then echo "10.0.0.2 {rsa}" >> "$kh"; fi
echo "Permission denied (publickey)." >&2; exit 255
""")
    for f in bin_.iterdir():
        f.chmod(0o755)
    e = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", HOME=str(tmp_path))
    tmp_path.joinpath("ed.pub").write_text(ed)
    tmp_path.joinpath("rsa.pub").write_text(rsa)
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
    assert "(4 equipamentos," in r.stdout                       # linha repetida conta uma vez
    assert "3/4] [10.0.0.3]:2222" in r.stdout
    assert "2 adicionados, 1 só com SHA-1, 0 já conhecidos, 1 falhas" in r.stdout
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


def _fp(tmp, name, alg):
    out = subprocess.run(["ssh-keygen", "-lf", str(tmp / name), "-E", alg], capture_output=True, text=True).stdout
    return out.split()[1]


def test_parallel_does_not_wait_one_by_one(env):
    tmp, _ = env
    lst = tmp / "to_ssh.txt"
    lst.write_text("".join(f"10.0.0.5{n}\n" for n in range(8)))
    import time
    t = time.monotonic()
    r = _run(env, "-f", str(lst), "-k", str(tmp / "kh"), "-T", "1", "-j", "8")
    assert time.monotonic() - t < 4, "8 equipamentos de 1 s com -j 8 deveriam levar ~1 s"
    assert r.returncode == 1 and "8 falhas" in r.stdout and "8 em paralelo" in r.stdout
    assert [ln.split("]")[1].split()[0] for ln in r.stdout.splitlines() if "FALHOU" in ln] == \
        [f"10.0.0.5{n}" for n in range(8)]                     # relatório na ordem do arquivo


def test_reference_verifies_and_blocks_mismatch(env):
    tmp, _ = env
    lst = tmp / "to_ssh.txt"
    lst.write_text("10.0.0.1\n10.0.0.2\n10.0.0.3:2222\n")
    md5 = _fp(tmp, "rsa.pub", "md5")[4:].replace(":", "")      # 10.0.0.2: MD5 em hex sem ":"
    ref = tmp / "ref.txt"
    ref.write_text(f"# exportado dos equipamentos\n"
                   f"10.0.0.1 {_fp(tmp, 'ed.pub', 'sha256')}\n"
                   f"10.0.0.2;{md5}\n"
                   f"[10.0.0.3]:2222 SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\n"
                   f"lixo sem ip\n")
    kh = tmp / "kh"
    r = _run(env, "-f", str(lst), "-k", str(kh), "-T", "1", "-r", str(ref))
    assert r.returncode == 3, r.stdout + r.stderr
    assert "10.0.0.1                     adicionado e conferido" in r.stdout
    assert "10.0.0.2                     adicionado e conferido (só aceita SSH com SHA-1" in r.stdout
    assert "FINGERPRINT DIFERENTE DA REFERÊNCIA" in r.stdout and "[10.0.0.3]:2222" in r.stdout
    assert "1 item(ns) da referência" in r.stderr
    names = [ln.split()[0] for ln in kh.read_text().splitlines()]
    assert names == ["10.0.0.1", "10.0.0.2"]                     # a divergente não foi gravada


def test_reference_formats_and_noref(env):
    tmp, _ = env
    lst = tmp / "to_ssh.txt"
    lst.write_text("10.0.0.1\n10.0.0.3:2222\n")
    import base64
    import hashlib
    blob = (tmp / "ed.pub").read_text().split()[1]
    sha_hex = hashlib.sha256(base64.b64decode(blob)).hexdigest()
    ref = tmp / "ref.txt"
    ref.write_text(f"10.0.0.1 {':'.join(sha_hex[i:i + 2] for i in range(0, 64, 2))}\n")   # SHA-256 em hex com ":"
    kh = tmp / "kh"
    r = _run(env, "-f", str(lst), "-k", str(kh), "-T", "1", "-r", str(ref))
    assert r.returncode == 1 and "adicionado e conferido" in r.stdout
    assert "[10.0.0.3]:2222" in r.stdout and "SEM REFERÊNCIA — não gravado" in r.stdout
    assert len(kh.read_text().splitlines()) == 1
    ref.write_text(f"10.0.0.3 ssh-ed25519 {blob}\n")                # chave pública; IP vale para qualquer porta
    r = _run(env, "-f", str(lst), "-k", str(kh), "-T", "1", "-r", str(ref))
    assert r.returncode == 0 and "[10.0.0.3]:2222" in r.stdout and "adicionado e conferido" in r.stdout


def test_from_inventory(env):
    """-i: gera a lista pelo check-config (noc-toolkit real) e adiciona só os que faltam."""
    import sys
    tmp, e = env
    noc = shutil.which("noc-toolkit", path=os.path.dirname(sys.executable)) or shutil.which("noc-toolkit")
    if not noc:
        pytest.skip("noc-toolkit não instalado no PATH")
    kh = tmp / "kh"
    kh.write_text((tmp / "ed.pub").read_text().replace("ssh-", "10.0.0.1 ssh-", 1) + "\n")   # 10.0.0.1 já conhecido
    (tmp / "s.yaml").write_text(f"ssh:\n  known_hosts_file: {kh}\ncredentials:\n  default:\n    username: u\n")
    (tmp / "i.yaml").write_text("devices:\n"
                                "  - {name: A, host: 10.0.0.1, platform: huawei}\n"
                                "  - {name: B, host: 10.0.0.2, platform: huawei}\n"
                                "  - {name: C, host: 10.0.0.3, platform: huawei, port: 2222}\n")
    e = dict(e, PATH=f"{e['PATH']}:{os.path.dirname(noc)}", NOC_TOOLKIT_SETTINGS=str(tmp / "s.yaml"),
             NOC_TOOLKIT_INVENTORY=str(tmp / "i.yaml"))
    lst = tmp / "to_ssh.txt"
    r = subprocess.run(["bash", str(SCRIPT), "-i", "-f", str(lst), "-k", str(kh), "-T", "1"], env=e,
                       capture_output=True, text=True, cwd=tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Lista gerada do inventário: 2 equipamentos" in r.stdout and "(2 equipamentos," in r.stdout
    assert "1 adicionados, 1 só com SHA-1, 0 já conhecidos, 0 falhas" in r.stdout
    r = subprocess.run(["bash", str(SCRIPT), "-i", "-f", str(lst), "-k", str(kh)], env=e,
                       capture_output=True, text=True, cwd=tmp)
    assert r.returncode == 0 and "Nada a fazer" in r.stdout


def test_from_inventory_with_tag_filter(env):
    import sys
    tmp, e = env
    noc = shutil.which("noc-toolkit", path=os.path.dirname(sys.executable)) or shutil.which("noc-toolkit")
    if not noc:
        pytest.skip("noc-toolkit não instalado no PATH")
    kh = tmp / "kh"
    kh.write_text("")
    (tmp / "s.yaml").write_text(f"ssh:\n  known_hosts_file: {kh}\ncredentials:\n  default:\n    username: u\n")
    (tmp / "i.yaml").write_text("devices:\n"
                                "  - {name: A, host: 10.0.0.1, platform: huawei, tags: [sul]}\n"
                                "  - {name: B, host: 10.0.0.2, platform: huawei, tags: [norte]}\n")
    e = dict(e, PATH=f"{e['PATH']}:{os.path.dirname(noc)}", NOC_TOOLKIT_SETTINGS=str(tmp / "s.yaml"),
             NOC_TOOLKIT_INVENTORY=str(tmp / "i.yaml"))
    lst = tmp / "to_ssh.txt"
    r = subprocess.run(["bash", str(SCRIPT), "-i", "-t", "sul", "-f", str(lst), "-k", str(kh), "-T", "1"], env=e,
                       capture_output=True, text=True, cwd=tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "(1 equipamentos," in r.stdout and "10.0.0.2" not in r.stdout and "# Filtros: -t sul" in lst.read_text()
    r = subprocess.run(["bash", str(SCRIPT), "-t", "sul", "-f", str(lst)], env=e, capture_output=True, text=True)
    assert r.returncode == 2 and "use junto com -i" in r.stderr
