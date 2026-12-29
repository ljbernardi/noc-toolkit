"""A allowlist de core/connection.py é a fonte única: tudo que o toolkit envia a um equipamento é conferido contra ela."""
import re
from pathlib import Path

import pytest

from noc_toolkit.core import connection as C
from noc_toolkit.core import mgmtplane, savedconfig
from noc_toolkit.core.inventory import PLATFORMS, SERIES_DEVICE_TYPE
from noc_toolkit.core.models import Device
from noc_toolkit.core.settings import load_settings
from noc_toolkit.modules import REGISTRY

ROOT = Path(C.__file__).resolve().parent.parent


def _devices():
    for p in PLATFORMS:
        for series in ("", "olt") if p == "huawei" else ("",):
            yield Device(name=f"{p}{series}", host="192.0.2.1", platform=p, series=series)


def test_exceptions_only_on_their_platform():
    assert C.READ_ONLY_EXCEPTIONS == {"compare configuration": frozenset({"huawei"})}, "exceção nova: decisão do dono"
    C.assert_read_only(savedconfig.COMMAND, "huawei")
    for p in set(PLATFORMS) - {"huawei"}:
        with pytest.raises(C.UnsafeCommandError):
            C.assert_read_only(savedconfig.COMMAND, p)


@pytest.mark.parametrize("cmd", ["save", "reboot", "configure terminal", "system-view", "commit", "undo smart",
                                 "screen-length 0 temporary", "enable", "compare configuration x", "comparex configuration",
                                 "show version | save x", "display version ; save"])
def test_everything_else_is_blocked(cmd):
    for p in ("", "huawei"):
        with pytest.raises(C.UnsafeCommandError):
            C.assert_read_only(cmd, p)


def test_module_and_auxiliary_commands_are_in_the_allowlist():
    settings = load_settings(None)
    n = 0
    for module in REGISTRY.values():
        for d in _devices():
            if d.platform in module.platforms and module.supports(d):
                for cmd in module.commands_for(d, settings):
                    C.assert_read_only(C.split_partition(cmd)[1], d.platform)
                    n += 1
    for d in _devices():
        for cmd in mgmtplane.commands(d):
            C.assert_read_only(cmd, d.platform)
            n += 1
        if savedconfig.applies(d, settings):
            C.assert_read_only(savedconfig.COMMAND, d.platform)
    assert n > 100


def test_session_run_checks_the_device_platform():
    class Conn:
        sent = []

        def send_command(self, cmd, **kw):
            self.sent.append(cmd)
            return ""
    s = C.SSHSession(Device(name="J", host="192.0.2.1", platform="juniper"), None, {})
    s.conn = Conn()
    with pytest.raises(C.UnsafeCommandError):
        s.run("compare configuration")
    s.run("show version")
    assert Conn.sent == ["show version"]


def test_session_commands():
    assert C.assert_session_command("enable", "a10") == "enable"
    C.assert_session_command("active-partition cgn-res", "a10")
    for cmd, p in (("active-partition x", "huawei"), ("active-partition x\nreload", "a10"), ("active-partition x\n", "a10"),
                   ("configure", "a10"), ("terminal length 0", "datacom"), ("enable", "")):
        with pytest.raises(C.UnsafeCommandError):
            C.assert_session_command(cmd, p)


def _key(platform, series=""):
    return "huawei_olt" if (platform, series) == ("huawei", "olt") else platform


@pytest.mark.parametrize("platform,series", [(p, "") for p in PLATFORMS if p not in ("datacom", "fiberhome")]
                         + [("huawei", "olt")])
def test_netmiko_sends_nothing_outside_the_session_list(platform, series, monkeypatch):
    """Roda a preparação de sessão do driver com um canal falso e anota o que ele escreve. Pega comando novo numa versão
    nova do Netmiko."""
    from netmiko.ssh_dispatcher import CLASS_MAPPER

    from noc_toolkit.core.drivers import A10AcosSSH, F5TmosSSH, JunosSSH
    base = {"a10": A10AcosSSH, "juniper": JunosSSH, "f5": F5TmosSSH}.get(platform) or \
        CLASS_MAPPER[SERIES_DEVICE_TYPE.get((platform, series), PLATFORMS[platform])]
    sent: list[str] = []

    class Rec(base):
        def __init__(self):  # noqa: super().__init__ conectaria
            self.RETURN, self.RESPONSE_RETURN = "\n", "\n"
            self.base_prompt, self.secret, self.global_delay_factor = "X", "", 0
            self.global_cmd_verify, self.fast_cli, self._read_buffer = None, False, ""
            self.ansi_escape_codes = False
            self.modes = 0
            self._config_mode = False

        def write_channel(self, out): sent.append(out)
        def read_until_pattern(self, *a, **k): return "root@X#"
        def read_until_prompt(self, *a, **k): return "X#"
        def _test_channel_read(self, *a, **k): return "YES.NO"
        def set_base_prompt(self, *a, **k): return "X"
        def clear_buffer(self, *a, **k): return ""
        def read_channel(self): return ""
        def select_delay_factor(self, *a, **k): return 0
        def send_command_timing(self, cmd, **k): sent.append(cmd); return ""
        def _send_command_str(self, cmd, **k): sent.append(cmd); return ""
        def _determine_mode(self, *a, **k): return "shell"
        def exit_enable_mode(self, *a, **k): sent.append("disable"); return ""

        def check_enable_mode(self, *a, **k):          # fora do enable na 1ª pergunta, dentro nas seguintes
            self.modes += 1
            return self.modes > 1

    monkeypatch.setattr("time.sleep", lambda *_: None)
    Rec().session_preparation()
    cmds = {c.strip() for c in sent if c.strip()}
    allowed = C.SESSION_COMMANDS[_key(platform, series)]
    assert cmds and cmds <= allowed, cmds - allowed


def test_nothing_writes_to_a_device_around_the_policy():
    """Só connection.py e drivers.py falam com o equipamento, e os literais dos drivers passam pela conferência."""
    call = re.compile(r"\.(?:send_command\w*|send_config\w*|write_channel|send_multiline\w*)\(")
    users = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.py") if call.search(p.read_text(encoding="utf-8"))}
    assert users == {"core/connection.py", "core/drivers.py"}
    for line in (ROOT / "core" / "drivers.py").read_text(encoding="utf-8").splitlines():
        if re.search(r"(?:send_command\w*|normalize_cmd|cmd=)\(?\"", line):
            assert "assert_session_command(" in line, line
