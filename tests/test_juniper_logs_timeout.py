"""Juniper: "show log messages | last 300" fica no paginador e estoura o tempo — os logs não derrubam a coleta
(servidor SSH de mentira com shell, Netmiko de verdade)."""
import json
import socket
import threading
import time
from importlib import resources

import paramiko
import pytest

from noc_toolkit.core.connection import SSHSession
from noc_toolkit.core.credentials import Credential
from noc_toolkit.core.models import Device, Severity
from noc_toolkit.core.runner import run_device
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules.system.module import SystemHealthModule

S = resources.files("noc_toolkit.modules.system") / "samples"
PROMPT = "noc@CORE-JN-01> "
OUT = {"show chassis routing-engine | display xml": "juniper_re.xml",
       "show system storage | display xml": "juniper_storage.xml",
       "show system alarms": "juniper_system_alarms.txt", "show chassis alarms": "juniper_chassis_alarms.txt"}
LOGS = "show log messages | last 300 | no-more"


class _Srv(paramiko.ServerInterface):
    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_pty_request(self, *a):
        return True

    def check_channel_shell_request(self, channel):
        return True


class FakeJunos:
    """`mode`: ok = só "| last" sem "| no-more" para no paginador; slow = nenhum log responde, Ctrl-C volta ao
    prompt; dead = nem o Ctrl-C responde, só outra sessão; gone = nem outra sessão abre;
    denied = usuário sem permissão para "show log": a recusa vem palavra por palavra, com a linha redesenhada."""

    def __init__(self, mode):
        self.mode = mode
        self.commands = []
        self.sessions = 0
        self.key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket()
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
            self.sessions += 1
            if self.mode == "gone" and self.sessions > 1:
                c.close()
                continue
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        try:
            t = paramiko.Transport(c)
            t.add_server_key(self.key)
            t.start_server(server=_Srv())
            ch = t.accept(10)
            time.sleep(0.2)
            stuck, line = False, ""

            def send(s):
                ch.sendall(s.replace("\n", "\r\n").encode())

            send("\n{master}\n" + PROMPT)
            while data := ch.recv(1024).decode(errors="replace"):
                for k in data:
                    if stuck:
                        if k == "\x03" and self.mode in ("ok", "slow"):
                            stuck = False
                            send("^C\n[abort]\n\n{master}\n" + PROMPT)
                    elif k == "\n":
                        cmd, line = line.strip(), ""
                        if self.mode == "denied" and cmd.startswith("show log"):
                            words = cmd.split()[2:]
                            typed = "show log"
                            send(typed)
                            for w in words:
                                send("\n" + " " * 43 + "^\nsyntax error, expecting <command>.\n\n" + PROMPT + typed
                                     + "   \b\b\b" + w)
                                typed += w
                                time.sleep(0.02)
                            send("\n" + " " * 43 + "^\nsyntax error, expecting <command>.\n\n" + PROMPT)
                            continue
                        send(cmd + "\n")
                        stuck = self._answer(cmd, send)
                    elif k != "\r":
                        line += k
        except (OSError, EOFError):
            return

    def _answer(self, cmd, send):
        if cmd:
            self.commands.append(cmd)
        if cmd.startswith("show log messages"):
            if self.mode != "ok":
                return True
            send((S / "juniper_messages.txt").read_text(encoding="utf-8"))
            if "| no-more" not in cmd:
                send("---(more 100%)---")
                return True
        elif cmd in OUT:
            send((S / OUT[cmd]).read_text(encoding="utf-8"))
        elif cmd.startswith("set cli"):
            send({"screen-width": "Screen width set to 511\n", "complete-on-space": "Disabling complete-on-space\n",
                  "screen-length": "Screen length set to 0\n"}[cmd.split()[2]])
        send("\n{master}\n" + PROMPT)
        return False


@pytest.fixture
def collect():
    servers = []

    def run(mode, logs=None):
        srv = FakeJunos(mode)
        servers.append(srv)
        s = load_settings(None)
        s["ssh"].update(read_timeout=3, strict_host_key_checking=False)
        mod = {"log_reference": "latest"}
        if logs:
            mod["commands"] = {"juniper": {"logs": [logs]}}
        s.setdefault("modules", {})["system"] = mod
        dev = Device("CORE-JN-01", "127.0.0.1", "juniper", port=srv.port)
        return srv, run_device(SystemHealthModule(), dev, Credential("t", "noc", "x"), s, SSHSession)

    yield run
    for srv in servers:
        srv.sock.close()


def test_logs_are_collected_without_pager(collect):
    srv, dr = collect("ok")
    assert dr.error is None and not dr.skipped and LOGS in srv.commands
    assert dr.data["logs"] and dr.data["resources"] and dr.data["alarms"]


@pytest.mark.parametrize("mode,logs", [("slow", None), ("ok", "show log messages | last 300")])
def test_logs_timeout_keeps_the_rest(collect, mode, logs):
    srv, dr = collect(mode, logs)
    cmd = logs or LOGS
    assert dr.error is None and list(dr.skipped) == [cmd]
    assert dr.data["resources"] and dr.data["alarms"] and "logs" not in dr.data["kinds"]
    assert "show chassis alarms" in srv.commands                          # depois dos logs, na mesma sessão
    assert [f.severity for f in dr.findings if f.subject == cmd] == [Severity.WARNING]


@pytest.fixture
def short_recover(monkeypatch):
    recover = SSHSession.recover
    monkeypatch.setattr(SSHSession, "recover", lambda self: recover(self, timeout=2))


def test_stuck_session_is_replaced(collect, short_recover):
    """Na 1.19.1, num roteador real, o Ctrl-C também não devolveu o prompt."""
    srv, dr = collect("dead")
    assert dr.error is None and list(dr.skipped) == [LOGS] and srv.sessions == 2
    assert dr.data["resources"] and dr.data["alarms"] and "show chassis alarms" in srv.commands


def test_device_that_does_not_come_back_is_an_error(collect, short_recover):
    _, dr = collect("gone")
    assert dr.error and LOGS in dr.error and not dr.skipped


def test_resolved_mark_is_not_validated_without_the_logs(collect, tmp_path):
    """Problema de log marcado como resolvido: sem os logs, não dá para dizer que sumiu."""
    from datetime import datetime

    from noc_toolkit.core.marks import MarkStore
    from noc_toolkit.core.models import RunResult

    _, dr = collect("slow")
    store = MarkStore(tmp_path / "tratativas.json")
    (tmp_path / "tratativas.json").write_text(json.dumps({"version": 1, "marks": {"k": {
        "key": "k", "module": "system", "device": "CORE-JN-01", "action": "resolved", "status": "pendente",
        "active": True}}}), encoding="utf-8")
    run = RunResult(module="system", title="t", started_at=datetime.now(), results=[dr])
    assert store.apply(run, "r.html")["validated"] == 0
    dr.skipped.clear()
    assert store.apply(run, "r.html")["validated"] == 1


def test_denied_command_is_reported_as_permission(collect):
    """Classe read-only do Junos: sem "show log". Aviso claro, sem esperar o tempo limite, na mesma sessão."""
    srv, dr = collect("denied")
    assert dr.error is None and list(dr.skipped) == [LOGS] and srv.sessions == 1
    assert "não tem permissão" in dr.skipped[LOGS] and "syntax error, expecting <command>" in dr.skipped[LOGS]
    assert 'allow-commands "show log"' in dr.skipped[LOGS]
    assert dr.data["resources"] and dr.data["alarms"] and "show chassis alarms" in srv.commands
    assert [f.severity for f in dr.findings if f.subject == LOGS] == [Severity.WARNING]


def test_denied_mandatory_command_is_an_error(collect, monkeypatch):
    monkeypatch.setattr(SystemHealthModule, "is_optional", lambda self, command: False)
    _, dr = collect("denied")
    assert dr.error and "não tem permissão" in dr.error and "parou de responder" not in dr.error
