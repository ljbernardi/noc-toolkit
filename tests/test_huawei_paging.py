"""Huawei: "display radius-server configuration" para em "Are you sure to display next [Y/N]" — a coleta
responde "y" e junta as páginas (servidor SSH de mentira com shell, Netmiko de verdade)."""
import socket
import threading
from pathlib import Path

import paramiko
import pytest

from noc_toolkit.core.connection import SSHSession
from noc_toolkit.core.credentials import Credential
from noc_toolkit.core.models import Device
from noc_toolkit.modules.bng.parsers import parse_radius

SAMPLE = (Path(__file__).resolve().parents[1] / "noc_toolkit/modules/bng/samples/huawei3_radius.txt").read_text()
PAGE1, PAGE2 = SAMPLE.split("  Are you sure to display next [Y/N]:y\n", 1)
PROMPT = "<BNG-TESTE>"


class _Srv(paramiko.ServerInterface):
    def __init__(self):
        self.shell = threading.Event()

    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL if (username, password) == ("noc", "segredo") else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_pty_request(self, *a):
        return True

    def check_channel_shell_request(self, channel):
        self.shell.set()
        return True


class FakeHuawei:
    def __init__(self, answers):
        self.answers = answers            # o que a coleta respondeu a cada [Y/N]
        self.key = paramiko.RSAKey.generate(1024)
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        t = paramiko.Transport(c)
        t.add_server_key(self.key)
        srv = _Srv()
        t.start_server(server=srv)
        ch = t.accept(10)
        if ch is None:
            return
        srv.shell.wait(10)
        send = lambda s: ch.sendall(s.replace("\n", "\r\n").encode())
        send("\n" + PROMPT)
        buf = ""
        try:
            while True:
                data = ch.recv(1024)
                if not data:
                    return
                buf += data.decode(errors="replace")
                while "\n" in buf or "\r" in buf:
                    i = min(x for x in (buf.find("\n"), buf.find("\r")) if x >= 0)
                    line, buf = buf[:i].strip(), buf[i + 1:].lstrip("\r\n")
                    send(line + "\n")                       # eco
                    if line.startswith("display radius-server configuration") or line == "display radius":
                        send(PAGE1 + "  Are you sure to display next [Y/N]:")
                        ans = ""
                        while not ans:
                            ans = (buf or ch.recv(16).decode(errors="replace")).strip()
                            buf = ""
                        self.answers.append(ans[0].lower())
                        if ans[0].lower() == "y":
                            send("y\n\n" + PAGE2)
                        else:
                            send("n\n")
                    elif line.startswith(("display version", "display current")):
                        send("Huawei Versatile Routing Platform Software\n")
                    send(PROMPT)
        except (OSError, EOFError):
            return

    def close(self):
        self.sock.close()


@pytest.fixture
def huawei():
    answers = []
    srv = FakeHuawei(answers)
    yield srv, answers
    srv.close()


def test_radius_pages_are_joined(huawei):
    srv, answers = huawei
    dev = Device("BNG-TESTE", "127.0.0.1", "huawei", port=srv.port)
    cfg = {"read_timeout": 20, "strict_host_key_checking": False}
    with SSHSession(dev, Credential("teste", "noc", "segredo"), cfg) as s:
        out = s.run("display radius-server configuration")
        again = s.run("display version")                    # a sessão continua utilizável depois
    assert answers == ["y"]
    assert "radius-regional" in out and "radius-nacional" in out and "Total 2,2 printed" in out
    servers = parse_radius(out)
    assert {r.group for r in servers} == {"radius-regional", "radius-nacional"} and len(servers) == 6
    assert [r.address for r in servers if r.state == "down"] == ["198.51.100.11"]
    assert "Versatile Routing Platform" in again


def test_radius_parser_new_huawei_format():
    servers = parse_radius(SAMPLE)
    roles = {(r.group, r.address, r.port, r.role, r.state) for r in servers}
    assert ("radius-regional", "192.0.2.195", "1812", "autenticação", "up") in roles
    assert ("radius-nacional", "198.51.100.11", "1849", "contabilização", "up") in roles
    assert ("radius-nacional", "198.51.100.11", "1848", "autenticação", "down") in roles
    assert not any(r.address.startswith("20") for r in servers)          # "Status changing" não vira servidor
