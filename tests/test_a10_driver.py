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
        assert "autorização de comandos (TACACS)" in classify_error(e)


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


class FakeA10Pw(FakeA10):
    """Enable pede senha; só aceita a senha certa."""

    def __init__(self, good):
        super().__init__([])
        self.good = good

    def write_channel(self, data):
        self.sent.append(data)
        if data.strip() == "enable":
            self.buffer, self.awaiting_pw = "enable\nPassword:", True
        elif self.awaiting_pw:
            self.awaiting_pw = False
            if data.strip() == self.good:
                self.mode = "#"
                self.buffer = f"\n{PROMPT}#"
            else:
                self.buffer = f"\n% Access denied\n{PROMPT}>"


def test_enable_password_wrong_and_right(monkeypatch):
    monkeypatch.setattr("noc_toolkit.core.drivers.time.sleep", lambda s: None)
    a = FakeA10Pw("segredo")
    with pytest.raises(ValueError, match="senha do enable recusada .foi enviada em branco"):
        a.a10_enable()
    from noc_toolkit.core.connection import classify_error
    try:
        FakeA10Pw("segredo").a10_enable()
    except ValueError as e:
        assert "enable_password_env" in classify_error(e)
    b = FakeA10Pw("segredo")
    b.secret = "segredo"
    b.a10_enable()
    assert b.mode == "#"


def test_enable_password_from_profile(monkeypatch):
    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import resolve_credential
    from noc_toolkit.core.models import Device
    monkeypatch.setenv("NOC_T_PW", "loginpw")
    monkeypatch.setenv("NOC_T_EN", "enablepw")
    st = {"credentials": {
        "a": {"username": "u", "password_env": "NOC_T_PW", "enable_password_env": "NOC_T_EN"},
        "b": {"username": "u", "password_env": "NOC_T_PW", "enable_password": "login"},
        "c": {"username": "u", "password_env": "NOC_T_PW"},
        "d": {"username": "u", "password_env": "NOC_T_PW", "enable_password_env": "NOC_T_FALTA"}}}
    assert resolve_credential("a", st, False).enable_password == "enablepw"
    assert resolve_credential("b", st, False).enable_password == "loginpw"
    assert resolve_credential("c", st, False).enable_password is None
    # variável ausente ou vazia = não informada → enable em branco (sem erro)
    assert resolve_credential("d", st, False).enable_password is None
    monkeypatch.setenv("NOC_T_FALTA", "")
    assert resolve_credential("d", st, False).enable_password is None
    p = SSHSession(Device("A", "1", "a10"), resolve_credential("a", st, False), {})._params()
    assert p["secret"] == "enablepw"
    assert "secret" not in SSHSession(Device("A", "1", "a10"), resolve_credential("c", st, False), {})._params()


def test_enable_without_password_sends_blank(monkeypatch):
    """Sem senha de enable no perfil: o A10 recebe Enter em branco e entra no modo #."""
    monkeypatch.setattr("noc_toolkit.core.drivers.time.sleep", lambda s: None)
    a = FakeA10Pw("")
    a.secret = ""                       # netmiko: secret padrão quando o perfil não informa
    a.a10_enable()
    assert a.mode == "#" and a.sent[-1].strip() == ""
