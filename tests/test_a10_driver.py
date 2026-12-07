"""Driver A10 (ACOS): enable com nova tentativa quando o TACACS recusa a autorização."""
import re

import pytest

from noc_toolkit.core.drivers import A10AcosSSH

PROMPT = "CGN.SC-SNX-PPS.AN-3350.01"


class FakeA10(A10AcosSSH):
    """Canal simulado: cada 'enable' consome uma resposta da fila."""

    def __init__(self, answers):           # não conecta
        self.base_prompt = PROMPT
        self.secret = ""
        self.answers = list(answers)
        self.sent = []
        self.mode = ">"
        self.buffer = ""
        self.awaiting_pw = False
        self.enable_timeout = 1

    def write_channel(self, data):
        self.sent.append(data)
        if data.strip() == "enable":
            kind = self.answers.pop(0)
            self.buffer = {"authz": f"enable\n% Command authorization failed\n{PROMPT}>",
                           "pw": "enable\nPassword:",
                           "ok": f"enable\n{PROMPT}#"}[kind]
            if kind == "ok":
                self.mode = "#"
            self.awaiting_pw = kind == "pw"
        elif data == "\n" and self.awaiting_pw:
            self.mode, self.awaiting_pw = "#", False
            self.buffer = f"\n{PROMPT}#"
        elif data.strip() == "terminal length 0":
            self.buffer = f"terminal length 0\n{PROMPT}{self.mode}"

    def read_until_pattern(self, pattern="", read_timeout=10.0, re_flags=0, max_loops=None):
        out, self.buffer = self.buffer, ""
        assert re.search(pattern, out, re_flags), (pattern, out)
        return out

    def check_enable_mode(self, check_string="#"):
        return self.mode == "#"

    def normalize_cmd(self, command):
        return command + "\n"


def test_enable_retries_after_authorization_failure(monkeypatch):
    monkeypatch.setattr("noc_toolkit.core.drivers.time.sleep", lambda s: None)
    a = FakeA10(["authz", "pw"])
    a.a10_enable()
    assert a.mode == "#" and a.sent == ["enable\n", "enable\n", "\n"]      # senha de enable em branco


def test_enable_gives_up_with_clear_reason(monkeypatch):
    monkeypatch.setattr("noc_toolkit.core.drivers.time.sleep", lambda s: None)
    a = FakeA10(["authz", "authz", "authz"])
    with pytest.raises(ValueError, match="autorização do comando recusada"):
        a.a10_enable()
    from noc_toolkit.core.connection import classify_error
    try:
        FakeA10(["authz"] * 3).a10_enable()
    except ValueError as e:
        assert "modo enable foi recusado" in classify_error(e)


def test_paging_after_enable():
    a = FakeA10(["ok"])
    a.a10_enable()
    a.a10_paging()
    assert a.sent[-1] == "terminal length 0\n"


def test_command_authorization_note_in_cgnat():
    from noc_toolkit.core.models import Device, Severity
    from noc_toolkit.modules.cgnat.module import CgnatHealthModule
    data = CgnatHealthModule().parse(Device("a", "1", "a10"), {
        "show cgnv6 nat pool statistics": "% Command authorization failed\n"})
    sev, cmd, msg = data["notes"][0]
    assert sev == Severity.WARNING and "não autorizado (TACACS)" in msg and not data["unparsed"]


def test_session_run_retries_authorization(monkeypatch):
    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    monkeypatch.setattr("noc_toolkit.core.connection.time.sleep", lambda s: None)
    outs = ["% Command authorization failed\n", "Pool  Address\n"]

    class Conn:
        def send_command(self, cmd, read_timeout=90):
            return outs.pop(0)

    s = SSHSession(Device("a", "1", "a10"), Credential("default", "u", "p"), {})
    s.conn = Conn()
    assert s.run("show cgnv6 nat pool statistics") == "Pool  Address\n"
