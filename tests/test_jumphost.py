"""Jump host (gateway SSH): coleta pelo bastião com direct-tcpip, aprendizado da host key que o jump host já
conhece (ssh-keygen -F), recusa de chave divergente, inventário e painel (cadastro, campo, ação em lote)."""
import re
import socket
import threading

import paramiko
import pytest

from noc_toolkit.core import jumphost
from noc_toolkit.core.connection import SSHSession
from noc_toolkit.core.credentials import Credential
from noc_toolkit.core.models import Device
from test_huawei_paging import FakeHuawei


class _JumpSrv(paramiko.ServerInterface):
    def __init__(self, owner):
        self.owner = owner
        self.dest = {}
        self.execs = {}

    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL if (username, password) == ("bastiao", "s3nha") else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        if not self.owner.forwarding:
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        self.dest[chanid] = destination
        self.owner.forwards.append(destination)
        return paramiko.OPEN_SUCCEEDED

    def check_channel_exec_request(self, channel, command):
        self.owner.commands.append(command.decode())
        self.execs[channel.get_id()] = command.decode()
        return True


class FakeJump:
    """Bastião SSH: aceita senha, encaminha direct-tcpip e responde ao 'ssh-keygen -F' com known_hosts."""

    def __init__(self, known_lines=""):
        self.key = paramiko.RSAKey.generate(1024)
        self.known_lines = known_lines
        self.forwarding = True
        self.forwards, self.commands = [], []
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
        srv = _JumpSrv(self)
        try:
            t.start_server(server=srv)
        except (paramiko.SSHException, OSError, EOFError):     # quem só leu a chave e desconectou
            return
        while t.is_active():
            ch = t.accept(1)
            if ch is None:
                continue
            threading.Thread(target=self._chan, args=(srv, ch), daemon=True).start()

    def _chan(self, srv, ch):
        cid = ch.get_id()
        if cid in srv.dest:
            host, port = srv.dest[cid]
            try:
                up = socket.create_connection((host, port), timeout=5)
            except OSError:
                ch.close()
                return

            def pump(a, b, recv, send):
                try:
                    while True:
                        d = recv(a)
                        if not d:
                            break
                        send(b, d)
                except (OSError, EOFError):
                    pass
                finally:
                    for x in (a, b):
                        try:
                            x.close()
                        except Exception:  # noqa: BLE001
                            pass
            threading.Thread(target=pump, args=(ch, up, lambda a: a.recv(4096), lambda b, d: b.sendall(d)),
                             daemon=True).start()
            pump(up, ch, lambda a: a.recv(4096), lambda b, d: b.sendall(d))
            return
        for _ in range(50):                      # o pedido de exec chega logo depois de abrir o canal
            if cid in srv.execs:
                break
            threading.Event().wait(0.05)
        cmd = srv.execs.get(cid, "")
        if cmd.startswith("ssh-keygen -F"):
            ch.sendall(self.known_lines.encode())
        elif "command -v ssh-keygen" in cmd:
            ch.sendall(b"/usr/bin/ssh-keygen\n")
        ch.send_exit_status(0)
        ch.close()

    def close(self):
        self.sock.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JUMP_PASS", "s3nha")
    (tmp_path / ".ssh").mkdir()
    dev = FakeHuawei([])
    jump = FakeJump()
    yield tmp_path, dev, jump
    jumphost.close_all()
    dev.close()
    jump.close()


def _settings(jump, learn=True, strict=True):
    return {"ssh": {"strict_host_key_checking": strict, "read_timeout": 20},
            "credentials": {"bastiao": {"username": "bastiao", "password_env": "JUMP_PASS"}},
            "jump_hosts": {"sul": {"host": "127.0.0.1", "port": jump.port, "credential": "bastiao",
                                   "learn_host_keys": learn}}}


def _trust_jump(home, jump):
    jumphost.save_known_host({}, "127.0.0.1", jump.port, jump.key)
    assert (home / ".ssh/known_hosts").stat().st_mode & 0o777 == 0o600


def _known_line(port, key):
    return f"[127.0.0.1]:{port} {key.get_name()} {key.get_base64()}\n"


def _session(dev, settings):
    d = Device("BNG-TESTE", "127.0.0.1", "huawei", port=dev.port, jump_host="sul")
    return SSHSession(d, Credential("teste", "noc", "segredo"), settings["ssh"], settings=settings)


def test_collects_through_jump_and_learns_key_the_jump_knows(env):
    home, dev, jump = env
    _trust_jump(home, jump)
    jump.known_lines = "# Host [127.0.0.1]:%d found: line 3\n" % dev.port + _known_line(dev.port, dev.key)
    s = _settings(jump)
    with _session(dev, s) as sess:
        out = sess.run("display version")
    assert "Versatile Routing Platform" in out
    assert sess.jump_key == "aprendida"
    assert ("127.0.0.1", dev.port) in jump.forwards
    assert any(c.startswith("ssh-keygen -F '[127.0.0.1]:%d'" % dev.port) for c in jump.commands)
    kh = (home / ".ssh/known_hosts").read_text()
    assert dev.key.get_base64() in kh and "aprendida pelo jump host sul" in kh
    jumphost.close_all()
    jump.commands.clear()
    with _session(dev, s) as sess:                          # 2ª vez: já conhecida, sem perguntar ao bastião
        sess.run("display version")
    assert sess.jump_key == "conhecida" and not jump.commands


def test_refuses_when_jump_knows_a_different_key(env):
    home, dev, jump = env
    _trust_jump(home, jump)
    other = paramiko.RSAKey.generate(1024)
    jump.known_lines = _known_line(dev.port, other)
    with pytest.raises(Exception) as exc:
        with _session(dev, _settings(jump)):
            pass
    assert "known_hosts" in str(exc.value) or "host key" in str(exc.value).lower()
    assert dev.key.get_base64() not in (home / ".ssh/known_hosts").read_text()


def test_learning_disabled_and_unknown_jump_key(env):
    home, dev, jump = env
    jump.known_lines = _known_line(dev.port, dev.key)
    with pytest.raises(jumphost.JumpHostError, match="chave SSH do jump host desconhecida"):
        with _session(dev, _settings(jump)):
            pass
    _trust_jump(home, jump)
    jumphost.close_all()
    assert jumphost.ensure_device_key("sul", _settings(jump, learn=False), "127.0.0.1", dev.port) == "desconhecida"
    assert not jump.commands


def test_forwarding_denied_message(env):
    home, dev, jump = env
    jump.forwarding = False
    s = _settings(jump, strict=False)
    with pytest.raises(jumphost.JumpHostError, match="AllowTcpForwarding"):
        with _session(dev, s):
            pass


def test_inventory_jump_host_and_problems(tmp_path):
    from noc_toolkit.core.inventory import load_inventory
    inv = tmp_path / "inv.yaml"
    inv.write_text("groups:\n  sul:\n    jump_host: bastiao-sul\ndevices:\n"
                   "  - {name: R1, host: 192.0.2.1, platform: huawei, group: sul}\n"
                   "  - {name: R2, host: 192.0.2.2, platform: huawei, group: sul, jump_host: direto}\n"
                   "  - {name: R3, host: 192.0.2.3, platform: huawei, jump_host: outro}\n")
    devs = {d.name: d for d in load_inventory(inv)}
    assert devs["R1"].jump_host == "bastiao-sul" and devs["R2"].jump_host == "" and devs["R3"].jump_host == "outro"
    s = {"credentials": {"default": {}}, "jump_hosts": {"bastiao-sul": {"host": "198.51.100.5"}}}
    probs = jumphost.problems(s, list(devs.values()))
    assert probs == ["R3: jump host 'outro' não existe em jump_hosts"]
    bad = tmp_path / "bad.yaml"
    bad.write_text("devices:\n  - {name: R9, host: 192.0.2.9, platform: huawei, jump_host: 'X Y'}\n")
    with pytest.raises(Exception, match="jump_host"):
        load_inventory(bad)


# ---------------------------------------------------------------------------- painel
from test_web import inst, login, post  # noqa: E402,F401 — fixture e helpers do painel


def test_panel_jump_hosts_form_and_bulk(inst, monkeypatch):
    root, app = inst
    monkeypatch.setenv("HOME", str(root))
    jump = FakeJump()
    try:
        c = login(app)
        r = c.get("/jump-hosts")
        assert r.status_code == 200 and "Nenhum jump host cadastrado" in r.get_data(as_text=True)
        assert 'href="/jump-hosts"' in c.get("/equipamentos").get_data(as_text=True)          # menu Configurações
        r = post(c, "/jump-hosts/gravar", name="Bastiao Sul", host="127.0.0.1", port="22", credential="default")
        assert "não gravado" in c.get(r.headers["Location"]).get_data(as_text=True).lower()  # nome inválido
        r = post(c, "/jump-hosts/gravar", name="bastiao-sul", host="127.0.0.1", port=str(jump.port),
                 credential="default", learn_host_keys="1", description="Regional sul")
        assert r.status_code == 302
        st = (root / "config/settings.yaml").read_text()
        assert "jump_hosts:" in st and "bastiao-sul:" in st and "learn_host_keys: true" in st
        assert "senha" not in st.split("jump_hosts:")[1].lower()
        # cadastro do equipamento com o jump host; inexistente é recusado
        base = dict(host="10.9.9.9", platform="huawei", port="22", group="", site="", role="", credential="",
                    series="", tags="")
        r = post(c, "/equipamentos/novo", name="SW-JUMP-01", jump_host="nao-existe", **base)
        assert r.status_code == 400 and "não existe" in r.get_data(as_text=True)
        r = post(c, "/equipamentos/novo", name="SW-JUMP-01", jump_host="bastiao-sul", **base)
        assert r.status_code == 302
        inv = root / "inventory/devices.yaml"
        from noc_toolkit.core.inventory import load_inventory
        devs = {d.name: d for d in load_inventory(inv)}
        assert devs["SW-JUMP-01"].jump_host == "bastiao-sul"
        html = c.get("/equipamentos/SW-JUMP-01/editar").get_data(as_text=True)
        assert re.search(r'<option value="bastiao-sul" selected', html)
        lst = c.get("/equipamentos").get_data(as_text=True)
        assert 'value="set_jump"' in lst and '<option value="bastiao-sul">' in lst
        # apagar em uso: bloqueado
        r = post(c, "/jump-hosts/bastiao-sul/apagar")
        assert "usado por 1" in c.get(r.headers["Location"]).get_data(as_text=True)
        # lote: vincular, direto, remover
        others = [n for n in devs if n != "SW-JUMP-01"][:2]
        r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": others, "action": "set_jump",
                                             "jump_value": "bastiao-sul"})
        assert r.status_code == 302
        devs = {d.name: d for d in load_inventory(inv)}
        assert all(devs[n].jump_host == "bastiao-sul" for n in others)
        r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": others[:1], "action": "set_jump",
                                             "jump_value": "direto"})
        r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": others[1:], "action": "set_jump",
                                             "jump_value": ""})
        devs = {d.name: d for d in load_inventory(inv)}
        assert devs[others[0]].jump_host == "" and "jump_host: direto" in inv.read_text()
        assert devs[others[1]].jump_host == ""
        r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": others, "action": "set_jump",
                                             "jump_value": "nao-existe"})
        assert "inexistente" in c.get(r.headers["Location"]).get_data(as_text=True)
        # testar: chave desconhecida → botão Confiar; confiar grava no known_hosts
        html = post(c, "/jump-hosts/bastiao-sul/testar").get_data(as_text=True)
        fp = jumphost.fingerprint(jump.key)
        assert fp in html and "Confiar nesta chave" in html
        r = post(c, "/jump-hosts/bastiao-sul/confiar", fp="SHA256:outra")
        assert "mudou" in c.get(r.headers["Location"]).get_data(as_text=True)
        r = post(c, "/jump-hosts/bastiao-sul/confiar", fp=fp)
        assert jump.key.get_base64() in (root / ".ssh/known_hosts").read_text()
        audit = (root / "logs/web-audit.log").read_text()
        for ev in ("jump-host-novo", "jump-host-teste", "jump-host-confiar"):
            assert ev in audit
    finally:
        jumphost.close_all()
        jump.close()
