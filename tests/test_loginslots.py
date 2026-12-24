"""Limite de logins simultâneos por perfil (ssh.max_logins_per_credential)."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_huawei_paging import FakeHuawei  # noqa: E402

from noc_toolkit.core import loginslots  # noqa: E402
from noc_toolkit.core.connection import SSHSession  # noqa: E402
from noc_toolkit.core.credentials import Credential  # noqa: E402
from noc_toolkit.core.models import Device  # noqa: E402
from noc_toolkit.core.settings import DEFAULTS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _cfg(tmp_path, n):
    return {"ssh": {"max_logins_per_credential": n}, "general": {"state_dir": str(tmp_path)}}


def _pico(s, perfis):
    """Maior número de blocos ao mesmo tempo, com uma thread por perfil da lista."""
    lock, agora, pico = threading.Lock(), [0], [0]

    def roda(p):
        with loginslots.slot(s, p, poll=0.01):
            with lock:
                agora[0] += 1
                pico[0] = max(pico[0], agora[0])
            time.sleep(0.1)
            with lock:
                agora[0] -= 1
    ths = [threading.Thread(target=roda, args=(p,)) for p in perfis]
    [t.start() for t in ths]
    [t.join(10) for t in ths]
    assert not any(t.is_alive() for t in ths)
    return pico[0]


def test_padrao_ilimitado_nao_cria_nada(tmp_path):
    assert DEFAULTS["ssh"]["max_logins_per_credential"] == 0
    assert _pico(_cfg(tmp_path, 0), ["a"] * 6) == 6
    assert not (tmp_path / "locks").exists()


@pytest.mark.parametrize("valor,esperado", [(None, 0), ("", 0), ("x", 0), (-1, 0), ("3", 3), (9999, 200)])
def test_valores(valor, esperado):
    assert loginslots.limit({"ssh": {"max_logins_per_credential": valor}}) == esperado


def test_limita_por_perfil(tmp_path):
    assert _pico(_cfg(tmp_path, 2), ["a"] * 6) == 2
    assert _pico(_cfg(tmp_path, 1), ["a/b", "a_b", "c"]) == 3        # perfis diferentes não disputam a mesma vaga


def test_soma_outro_processo_e_libera_se_ele_morrer(tmp_path):
    s = _cfg(tmp_path, 1)
    code = ("import sys,time; sys.path.insert(0, %r)\n"
            "from noc_toolkit.core import loginslots\n"
            "with loginslots.slot(%r, 'a'):\n"
            "    print('ok', flush=True); time.sleep(60)\n") % (str(ROOT), s)
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "ok"
        entrou = threading.Event()

        def espera():
            with loginslots.slot(s, "a", poll=0.02):
                entrou.set()
        th = threading.Thread(target=espera)
        th.start()
        assert not entrou.wait(0.5)
    finally:
        p.kill()
        p.wait()
    assert entrou.wait(5)
    th.join(5)


def test_vaga_solta_quando_o_login_falha(tmp_path):
    s = _cfg(tmp_path, 1)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            with loginslots.slot(s, "a", max_wait=1):
                raise RuntimeError("login recusado")


def test_trava_indisponivel_ou_presa_nao_impede_o_login(tmp_path, caplog):
    (tmp_path / "locks").write_text("não é pasta")
    with loginslots.slot(_cfg(tmp_path, 1), "a"):
        pass
    assert "não aplicado" in caplog.text
    s = _cfg(tmp_path / "x", 1)
    with loginslots.slot(s, "a"), loginslots.slot(s, "a", poll=0.02, max_wait=0.1):
        pass
    assert "sem o limite" in caplog.text


@pytest.mark.skipif(os.name != "posix", reason="flock")
def test_sessao_aberta_nao_ocupa_vaga(tmp_path):
    """Com limite 1, duas sessões ficam abertas ao mesmo tempo: a vaga é só do login."""
    srv = FakeHuawei([])
    try:
        s = _cfg(tmp_path, 1)
        s["ssh"].update(read_timeout=20, strict_host_key_checking=False)
        dev, cred = Device("SW", "127.0.0.1", "huawei", port=srv.port), Credential("p", "noc", "segredo")
        with SSHSession(dev, cred, s["ssh"], settings=s) as a, SSHSession(dev, cred, s["ssh"], settings=s) as b:
            assert "Versatile" in a.run("display version") and "Versatile" in b.run("display version")
        assert len(list((tmp_path / "locks").glob("login-p-*-1.lock"))) == 1
    finally:
        srv.close()
