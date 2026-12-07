"""Fallback para keyboard-interactive: servidor SSH local que anuncia 'password' mas só aceita a senha por
keyboard-interactive (comportamento de A10 ACOS com autenticação externa)."""
import socket
import threading

import paramiko
import pytest

from noc_toolkit.core.sshauth import KbdInteractiveSSHClient, with_kbd_interactive

USER, PASS = "noc", "s3nh@"


class _Server(paramiko.ServerInterface):
    def __init__(self, kbd: bool):
        self.kbd = kbd

    def get_allowed_auths(self, username):
        return "password,keyboard-interactive" if self.kbd else "password"

    def check_auth_password(self, username, password):
        # modo kbd: anuncia password mas recusa (como o A10); senão aceita a senha certa
        if not self.kbd and username == USER and password == PASS:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_interactive(self, username, submethods):
        return paramiko.InteractiveQuery("", "", ("Password: ", False)) if self.kbd else paramiko.AUTH_FAILED

    def check_auth_interactive_response(self, responses):
        return paramiko.AUTH_SUCCESSFUL if list(responses) == [PASS] else paramiko.AUTH_FAILED


def _serve(kbd: bool, server_cls=None):
    key = paramiko.RSAKey.generate(1024)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(5)
    port = sock.getsockname()[1]

    def loop():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            t = paramiko.Transport(conn)
            t.add_server_key(key)
            try:
                t.start_server(server=(server_cls or _Server)(kbd))
                t.accept(5)
            except Exception:
                pass

    threading.Thread(target=loop, daemon=True).start()
    return sock, port


def _connect(client_cls, port, password, **kw):
    c = client_cls(**kw)
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        c.connect("127.0.0.1", port=port, username=USER, password=password, look_for_keys=False,
                  allow_agent=False, timeout=5, auth_timeout=5, banner_timeout=5)
        return c.get_transport().is_authenticated()
    finally:
        c.close()


def test_password_rejected_then_keyboard_interactive_ok():
    sock, port = _serve(kbd=True)
    try:
        with pytest.raises(paramiko.AuthenticationException):
            _connect(paramiko.SSHClient, port, PASS)          # paramiko puro desiste (o erro visto no A10)
        assert _connect(KbdInteractiveSSHClient, port, PASS)    # com o fallback, entra
        with pytest.raises(paramiko.AuthenticationException):
            _connect(KbdInteractiveSSHClient, port, "errada")  # senha errada continua falhando
    finally:
        sock.close()


def test_plain_password_still_works():
    sock, port = _serve(kbd=False)
    try:
        assert _connect(KbdInteractiveSSHClient, port, PASS)
        with pytest.raises(paramiko.AuthenticationException):
            _connect(KbdInteractiveSSHClient, port, "errada")  # sem keyboard-interactive: erro original
    finally:
        sock.close()


def test_netmiko_classes_get_the_client():
    from netmiko.ssh_dispatcher import CLASS_MAPPER
    from noc_toolkit.core.drivers import FiberhomeOltSSH
    for cls in (CLASS_MAPPER["a10"], CLASS_MAPPER["hillstone_stoneos"], CLASS_MAPPER["f5_tmsh"], FiberhomeOltSSH):
        k = with_kbd_interactive(cls)
        inst = k._get_ssh_client_instance(k.__new__(k))
        assert issubclass(k, cls) and isinstance(inst, KbdInteractiveSSHClient) and not inst.kbd_first
        kf = with_kbd_interactive(cls, True)
        assert kf._get_ssh_client_instance(kf.__new__(kf)).kbd_first is True
        assert with_kbd_interactive(cls) is k                    # cache


def test_session_uses_fallback_only_with_password(monkeypatch):
    from noc_toolkit.core import connection
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    made = []

    class Fake:
        def __init__(self, **kw):
            made.append(type(self).__name__)

        def disconnect(self):
            pass

    from netmiko.ssh_dispatcher import CLASS_MAPPER
    monkeypatch.setitem(CLASS_MAPPER, "huawei", Fake)
    d = Device("H", "10.0.0.1", "huawei")
    with connection.SSHSession(d, Credential("default", "u", "p"), {"strict_host_key_checking": False}):
        pass
    with connection.SSHSession(d, Credential("default", "u", "p"), {"strict_host_key_checking": False,
                                                         "keyboard_interactive": False}):
        pass
    assert made == ["KbdFake", "Fake"]


class _Count(_Server):
    """Conta as tentativas por método (para conferir a ordem)."""
    tries: list = []

    def check_auth_password(self, username, password):
        _Count.tries.append("password")
        return super().check_auth_password(username, password)

    def check_auth_interactive(self, username, submethods):
        _Count.tries.append("keyboard-interactive")
        return super().check_auth_interactive(username, submethods)


def test_kbd_first_never_sends_rejected_password():
    """A10: keyboard-interactive primeiro, sem passar por uma senha recusada (que derruba a sessão no A10)."""
    _Count.tries = []
    sock, port = _serve(kbd=True, server_cls=_Count)
    try:
        assert _connect(KbdInteractiveSSHClient, port, PASS, kbd_first=True)
        assert _Count.tries == ["keyboard-interactive"]                       # sem senha recusada antes
    finally:
        sock.close()


def test_kbd_first_falls_back_to_password():
    sock, port = _serve(kbd=False)          # equipamento sem keyboard-interactive
    try:
        assert _connect(KbdInteractiveSSHClient, port, PASS, kbd_first=True)
        with pytest.raises(paramiko.AuthenticationException):
            _connect(KbdInteractiveSSHClient, port, "errada", kbd_first=True)
    finally:
        sock.close()


def test_a10_uses_kbd_first(monkeypatch):
    from noc_toolkit.core import connection
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    made = []

    class Fake:
        def __init__(self, **kw):
            made.append((type(self).__name__, type(self).kbd_first))

        def disconnect(self):
            pass

    from netmiko.ssh_dispatcher import CLASS_MAPPER
    monkeypatch.setattr("noc_toolkit.core.drivers.A10AcosSSH", Fake)      # A10 usa driver próprio
    monkeypatch.setitem(CLASS_MAPPER, "huawei", Fake)
    cred, cfg = Credential("default", "u", "p"), {"strict_host_key_checking": False}
    for d in (Device("A", "1", "a10"), Device("H", "1", "huawei")):
        with connection.SSHSession(d, cred, cfg):
            pass
    with connection.SSHSession(Device("H", "1", "huawei"), cred, {**cfg, "keyboard_interactive": "first"}):
        pass
    assert made == [("KbdFirstFake", True), ("KbdFake", False), ("KbdFirstFake", True)]


def test_eof_after_login_message():
    from noc_toolkit.core.connection import classify_error
    assert "encerrou a conexão SSH logo após o login" in classify_error(EOFError())


class _A10(_Server):
    """Como o A10: só keyboard-interactive vale, e o 1º pedido de autenticação da conexão é sempre recusado."""
    def __init__(self, kbd):
        super().__init__(True)
        self.requests = []

    def check_auth_none(self, username):
        self.requests.append("none")
        return paramiko.AUTH_FAILED

    def check_auth_password(self, username, password):
        self.requests.append("password")
        return paramiko.AUTH_FAILED

    def check_auth_interactive(self, username, submethods):
        self.requests.append("keyboard-interactive")
        if len(self.requests) == 1:           # 1º pedido da conexão: recusado
            return paramiko.AUTH_FAILED
        return super().check_auth_interactive(username, submethods)


def test_a10_first_request_is_discarded_none_absorbs_it():
    sock, port = _serve(kbd=True, server_cls=_A10)
    try:
        assert _connect(KbdInteractiveSSHClient, port, PASS, kbd_first=True)   # none → keyboard-interactive
        with pytest.raises(paramiko.AuthenticationException):
            _connect(paramiko.SSHClient, port, PASS)                          # paramiko puro: falha (o visto)
    finally:
        sock.close()


def test_a10_auth_timeout_floor():
    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    cfg = {"strict_host_key_checking": False, "auth_timeout": 20, "banner_timeout": 20}
    p = SSHSession(Device("A", "1", "a10"), Credential("default", "u", "p"), cfg)._params()
    assert p["auth_timeout"] == 30 and p["banner_timeout"] == 30
    p = SSHSession(Device("H", "1", "huawei"), Credential("default", "u", "p"), cfg)._params()
    assert p["auth_timeout"] == 20
