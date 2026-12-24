"""Primeira carga do Netmiko com vários workers: cada plataforma entra por um módulo diferente (_DeadlockError)."""
import subprocess
import sys

# processo novo: aqui o Netmiko já pode estar carregado. O finder atrasa cada import do Netmiko para a corrida
# acontecer sempre; a porta 1 recusa a conexão, então o único erro esperado é o de TCP.
_SCRIPT = """
import sys, threading, time

class Slow:
    def find_spec(self, name, path=None, target=None):
        if name.startswith("netmiko"):
            time.sleep(0.002)
        return None

sys.meta_path.insert(0, Slow())
from noc_toolkit.core.connection import SSHSession
from noc_toolkit.core.credentials import Credential
from noc_toolkit.core.models import Device
assert "netmiko" not in sys.modules
plats = ["juniper", "huawei", "a10", "datacom", "fiberhome"] * 2
barrier = threading.Barrier(len(plats))
errors = []

def go(i, plat):
    dev = Device(name=f"r{i}", host="127.0.0.1", platform=plat, port=1)
    cred = Credential(profile="p", username="u", password="x")
    sess = SSHSession(dev, cred, {"conn_timeout": 2, "strict_host_key_checking": False})
    barrier.wait()
    try:
        sess.__enter__()
    except Exception as exc:
        errors.append(type(exc).__name__)

ts = [threading.Thread(target=go, args=x) for x in enumerate(plats)]
[t.start() for t in ts]
[t.join() for t in ts]
print(sorted(set(errors)), len(errors))
"""


def test_first_ssh_import_in_parallel_does_not_deadlock():
    r = subprocess.run([sys.executable, "-c", _SCRIPT], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "['NetmikoTimeoutException'] 10"
