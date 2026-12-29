"""Driver F5: nenhuma preferência alterada no equipamento; a paginação é respondida na leitura."""
import pytest

from noc_toolkit.core.drivers import F5TmosSSH

BASH = "[noc@bigip1:Active:Standalone] ~ "
TMOS = "noc@(bigip1)(cfg-sync Standalone)(Active)(/Common)(tmos)"
LINES = [f"pool_{i} valor {i}" for i in range(9)]


class Dev:
    """Equipamento simulado no lugar do canal SSH: conta em bash ou tmsh, less de 4 linhas e a pergunta do tmsh."""

    def __init__(self, shell, pager=True, ask="", end="100%"):
        self.prompt = (TMOS if shell == "tmsh" else BASH) + "# "
        self.pager, self.ask, self.end = pager, ask, end
        self.out, self.left, self.line, self.keys, self.cmds = self.prompt, None, "", [], []
        self.asking = False

    def _page(self):
        page, self.left = self.left[:4], self.left[4:]
        self.out += "".join(f"{x}\r\n" for x in page)
        if self.left or self.end == "(END)":
            self.out += f"\x1b[7m---(less {50 if self.left else 100}%)---\x1b[m" if self.left or self.end != "(END)" \
                else "\x1b[7m(END)\x1b[m"
        elif self.end == "100%":
            self.out += "\x1b[7m---(less 100%)---\x1b[m"
        else:
            self._done()

    def _done(self):
        self.left = None
        self.out += self.prompt

    def _start(self):
        self.left = list(LINES)
        if self.pager:
            self._page()
        else:
            self.out += "".join(f"{x}\r\n" for x in LINES)
            self._done()

    def write_channel(self, data):
        for ch in data:
            if self.asking:
                self.line += ch
                if self.ask == "tecla" or ch == "\n":
                    self.out += "y\r\n" if self.ask == "tecla" else "\r\n"
                    self.asking, self.line = False, ""
                    self._start()
                else:
                    self.out += ch
            elif self.left is not None:
                self.keys.append(ch)
                self.out += "\r\x1b[K"
                if ch == "q":
                    self._done()
                else:
                    assert ch == " ", repr(ch)
                    self._page()
            elif ch == "\n":
                cmd, self.line = self.line.strip(), ""
                self.out += "\r\n"
                if cmd:
                    self.cmds.append(cmd)
                if cmd.startswith("tmsh"):
                    self.prompt = TMOS + "# "
                    self.out += self.prompt
                elif cmd.startswith("show") and self.ask:
                    self.asking = True
                    self.out += "Display all 630 items? (y/n) "
                elif cmd.startswith("show"):
                    self._start()
                else:
                    self.out += self.prompt
            else:
                self.line += ch
                self.out += ch

    def read_channel(self):
        out, self.out = self.out, ""
        return out


def connect(monkeypatch, dev):
    monkeypatch.setattr("time.sleep", lambda s: None)

    def establish(self, *a, **k):
        self.channel = dev
    monkeypatch.setattr(F5TmosSSH, "establish_connection", establish)
    real = F5TmosSSH.read_until_pattern
    monkeypatch.setattr(F5TmosSSH, "read_until_pattern",
                        lambda self, *a, **k: real(self, *a, **{**k, "read_timeout": min(k.get("read_timeout", 2), 2)}))
    return F5TmosSSH(host="192.0.2.1", username="noc", password="x", device_type="f5_tmsh")


@pytest.mark.parametrize("shell,sent", [("bash", ["tmsh -q"]), ("tmsh", [])])
def test_session_changes_nothing_on_the_device(monkeypatch, shell, sent):
    dev = Dev(shell)
    c = connect(monkeypatch, dev)
    assert dev.cmds == sent and c.base_prompt == TMOS


@pytest.mark.parametrize("ask", ["", "tecla", "enter"])
@pytest.mark.parametrize("pager,end", [(False, ""), (True, "100%"), (True, "(END)"), (True, "sai")])
def test_whole_output_with_any_paging(monkeypatch, ask, pager, end):
    dev = Dev("tmsh", pager, ask, end)
    c = connect(monkeypatch, dev)
    for _ in range(2):                                   # o segundo comando não herda sobra do primeiro
        out = c.send_command("show ltm lsn-pool raw", read_timeout=5)
        assert out.splitlines() == LINES
    assert dev.cmds == ["show ltm lsn-pool raw"] * 2


def test_connection_uses_this_driver(monkeypatch):
    from noc_toolkit.core import connection, drivers
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.models import Device
    seen = []
    monkeypatch.setattr(drivers, "F5TmosSSH", lambda **kw: seen.append(kw["device_type"]))
    s = connection.SSHSession(Device(name="F", host="192.0.2.1", platform="f5"),
                              Credential(profile="p", username="u", password=None), {"keyboard_interactive": False})
    s._connect()
    assert seen == ["f5_tmsh"]
