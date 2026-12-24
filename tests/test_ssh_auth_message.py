"""Mensagem de falha de login com o que foi tentado de fato (servidor SSH local com paramiko)."""
import socket
import threading

import paramiko
import pytest

from noc_toolkit.core.connection import auth_failure_text, classify_error
from noc_toolkit.core.sshauth import KbdInteractiveSSHClient

USER, PASS = "noc", "s3nh@"


class _Server(paramiko.ServerInterface):
    def __init__(self, mode, transport):
        self.mode, self.t = mode, transport

    def get_allowed_auths(self, username):
        return "password" if self.mode == "password_only" else "publickey,password"

    def check_auth_publickey(self, username, key):
        if self.mode == "close_on_key":       # como alguns Huawei S: recusa a chave e derruba a sessão
            self.t.sock.shutdown(socket.SHUT_RDWR)
        return paramiko.AUTH_FAILED

    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL if (username, password) == (USER, PASS) else paramiko.AUTH_FAILED


def _serve(mode):
    hostkey = paramiko.RSAKey.generate(1024)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(5)

    def loop():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            t = paramiko.Transport(conn)
            t.add_server_key(hostkey)
            try:
                t.start_server(server=_Server(mode, t))
                t.accept(5)
            except Exception:
                pass
    threading.Thread(target=loop, daemon=True).start()
    return sock, sock.getsockname()[1]


@pytest.fixture()
def keyfile(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    k = ed25519.Ed25519PrivateKey.generate()
    p = tmp_path / "id_ed25519"
    p.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                  serialization.NoEncryption()))
    return str(p)


def _login(port, password, keyfile=None):
    c = KbdInteractiveSSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect("127.0.0.1", port=port, username=USER, password=password, key_filename=keyfile,
                  look_for_keys=False, allow_agent=False, timeout=5, auth_timeout=5)
        return None
    except Exception as exc:  # noqa: BLE001
        return exc
    finally:
        c.close()


def test_key_rejected_and_connection_closed(keyfile):
    sock, port = _serve("close_on_key")
    try:
        exc = _login(port, PASS, keyfile)
    finally:
        sock.close()
    msg = classify_error(exc)
    assert msg.startswith("Falha de autenticação: chave ed25519 recusada e conexão encerrada pelo equipamento; "
                          "senha não tentada"), msg


def test_key_rejected_password_fallback_works(keyfile):
    sock, port = _serve("key_rejected")
    try:
        assert _login(port, PASS, keyfile) is None        # equipamento mantém a conexão: a senha entra
        exc = _login(port, "errada", keyfile)
    finally:
        sock.close()
    msg = auth_failure_text(exc)
    assert "chave ed25519 recusada; senha (método password) recusada" in msg and "encerrada" not in msg, msg


def test_password_only_device(keyfile):
    sock, port = _serve("password_only")
    try:
        exc = _login(port, "errada")
    finally:
        sock.close()
    assert auth_failure_text(exc).startswith("Falha de autenticação: senha (método password) recusada"), exc


def test_no_info_generic():
    msg = classify_error(paramiko.AuthenticationException("Authentication failed."))
    assert msg.startswith("Falha de autenticação (sem acesso: login recusado, nenhum comando executado")
    assert "permissão" not in msg
    assert "keyboard-interactive" not in msg


def test_netmiko_wrapping_keeps_details(keyfile):
    from netmiko.exceptions import NetmikoAuthenticationException
    sock, port = _serve("close_on_key")
    try:
        inner = _login(port, PASS, keyfile)
    finally:
        sock.close()
    try:
        try:
            raise inner
        except paramiko.AuthenticationException as e:    # como o Netmiko faz em establish_connection
            raise NetmikoAuthenticationException("Authentication to device failed.\n\n" + str(e))
    except NetmikoAuthenticationException as wrapped:
        msg = classify_error(wrapped)
    assert "chave ed25519 recusada e conexão encerrada pelo equipamento; senha não tentada" in msg
    from noc_toolkit.core.authfail import is_auth_error
    assert is_auth_error(msg)
