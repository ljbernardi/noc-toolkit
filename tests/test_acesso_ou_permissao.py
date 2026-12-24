"""Falha de login (sem acesso) x comando negado com o login aceito (sem permissão)."""
import paramiko
import pytest

from noc_toolkit.core import mgmtplane, savedconfig
from noc_toolkit.core.authfail import AuthFailures, is_auth_error
from noc_toolkit.core.connection import classify_error, permission_denied
from noc_toolkit.core.credentials import Credential
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.runner import _progress, run_device
from noc_toolkit.modules.bgp.module import BgpHealthModule
from noc_toolkit.modules.system.module import SystemHealthModule

NEGADO = "Error: You do not have permission to run the command or the command is incomplete."
DEV = Device("SW-1", "192.0.2.1", "huawei", series="s")


class _Sessao:
    def __init__(self, saidas, padrao=""):
        self.saidas, self.padrao = saidas, padrao

    def __call__(self, *_a):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def run(self, cmd):
        return self.saidas.get(cmd, self.padrao)


def _roda(modulo, saidas, padrao=""):
    cfg = {"ssh": {}, "general": {"check_saved_config": False}, "modules": {"system": {"check_management": False}}}
    return run_device(modulo, DEV, Credential("p", "u"), cfg, _Sessao(saidas, padrao))


@pytest.mark.parametrize("saida", [
    NEGADO,
    "Error: Do not have permission to run the command or the command is incomplete.\n",
    "% Command authorization failed",
    "\n% Authorization failed.\n",
    "% Permission denied for the role",
    "% This command is not authorized",
    "error: permission denied: configuration",
])
def test_recusa_reconhecida(saida):
    assert permission_denied(saida)


@pytest.mark.parametrize("saida", [
    "", None,
    "Error: Unrecognized command found at '^' position.",            # pode ser versão: não afirma permissão
    "% BGP not active",
    "Dec 24 2026 10:00:00 SW-1 %%01SSH/4/LOGIN(l): Failed to login, authorization failed",
    " description permission denied",
    "Error: permission denied\n" + "linha de log\n" * 20,
])
def test_nao_e_recusa(saida):
    assert permission_denied(saida) == ""


def test_todos_negados_vira_erro_de_permissao(tmp_path):
    dr = _roda(BgpHealthModule(), {}, NEGADO)
    assert dr.error.startswith("Login aceito, mas sem permissão") and NEGADO in dr.error
    assert dr.severity == Severity.CRITICAL and not is_auth_error(dr.error)
    st = AuthFailures(tmp_path)
    st.record([(DEV, "p", "Falha de autenticação (x)")])
    st.record([(DEV, "p", dr.error)])                                  # o login passou: sai da lista
    assert st.load() == {}


def test_um_negado_vira_alerta_e_a_coleta_segue(capsys):
    cmd = "display bgp vpnv4 all peer"
    dr = _roda(BgpHealthModule(), {cmd: NEGADO})
    assert dr.error is None and list(dr.denied) == [cmd]
    f = [x for x in dr.findings if cmd in (x.subject + x.message)]
    assert len(f) == 1 and f[0].severity == Severity.WARNING and f[0].message.startswith("Sem permissão")
    _progress(1, 1, dr, False)
    assert "sem permissão em 1 comando(s)" in capsys.readouterr().err


def test_system_nao_diz_que_o_comando_nao_e_suportado():
    dr = _roda(SystemHealthModule(), {"display alarm active": NEGADO})
    f = [x for x in dr.findings if x.subject == "display alarm active"]
    assert len(f) == 1 and "Sem permissão" in f[0].message
    assert not any("não suportado" in x.message for x in dr.findings)


def test_sessao_nao_aberta_depois_do_login():
    msg = classify_error(paramiko.ChannelException(1, "Administratively prohibited"))
    assert msg.startswith("Login aceito, mas o equipamento não abriu a sessão") and "TACACS" in msg


def test_juniper_comando_recusado_sai_da_lista_de_falhas(tmp_path):
    from noc_toolkit.core.drivers import CommandRejected
    st = AuthFailures(tmp_path)
    st.record([(DEV, "p", "Falha de autenticação (x)")])
    st.record([(DEV, "p", classify_error(CommandRejected("syntax error"), "o comando 'show bgp summary'"))])
    assert st.load() == {}


def test_configuracao_salva_e_plano_de_gerencia():
    assert "sem permissão" in savedconfig.parse(NEGADO)["detail"]
    r = mgmtplane.parse(DEV, {c: NEGADO for c in mgmtplane.commands(DEV)})
    assert r["status"] == "unknown" and "sem permissão" in r["detail"]
