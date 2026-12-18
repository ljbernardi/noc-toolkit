"""Jump host (gateway SSH): coleta pelo bastião com direct-tcpip, aprendizado da host key que o jump host já
conhece (ssh-keygen -F), recusa de chave divergente, inventário e painel (cadastro, campo, ação em lote)."""
import os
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

    def check_auth_publickey(self, username, key):
        ok = username == "bastiao" and self.owner.auth_key is not None and \
            key.get_base64() == self.owner.auth_key.get_base64()
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "publickey,password"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        if not self.owner.forwarding:
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        self.dest[chanid] = destination
        self.owner.forwards.append(destination)
        return paramiko.OPEN_SUCCEEDED

    def check_channel_exec_request(self, channel, command):
        if self.owner.no_exec:
            return False
        self.owner.commands.append(command.decode())
        self.execs[channel.get_id()] = command.decode()
        return True


class FakeJump:
    """Bastião SSH: aceita senha, encaminha direct-tcpip e responde ao 'ssh-keygen -F' com known_hosts."""

    def __init__(self, known_lines=""):
        self.key = paramiko.RSAKey.generate(1024)
        self.known_lines = known_lines
        self.forwarding = True
        self.auth_key = None
        self.forwards, self.commands = [], []
        self.no_keygen = False          # bastião sem ssh-keygen: responde o marcador e serve o known_hosts por SFTP
        self.no_exec = False            # bastião sem exec (só encaminhamento/SFTP)
        self.sftp_files = {}            # caminho -> conteúdo (bytes) servidos por SFTP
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
        owner = self

        class _SFTP(paramiko.SFTPServerInterface):
            def open(self, path, flags, attr):
                data = owner.sftp_files.get(path)
                if data is None:
                    return paramiko.SFTP_NO_SUCH_FILE
                import io
                h = paramiko.SFTPHandle(flags)
                h.readfile = io.BytesIO(data)
                return h

            def stat(self, path):
                data = owner.sftp_files.get(path)
                if data is None:
                    return paramiko.SFTP_NO_SUCH_FILE
                a = paramiko.SFTPAttributes()
                a.st_size, a.st_mode = len(data), 0o100644
                return a
            lstat = stat
        t.set_subsystem_handler("sftp", paramiko.SFTPServer, _SFTP)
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
        if cmd.startswith("ssh-keygen -F") and self.no_keygen:
            ch.sendall(f"{jumphost.NO_KEYGEN}\n".encode())
        elif cmd.startswith("ssh-keygen -F"):
            ch.sendall(self.known_lines.encode())
        elif "command -v ssh-keygen" in cmd and self.no_keygen:
            ch.sendall(b"SEM\n")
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


# ---------------------------------------------------------------------------- v0.89: chave, host keys, import
def test_jump_login_with_ssh_key_and_env(env, tmp_path):
    home, dev, jump = env
    _trust_jump(home, jump)
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    k = ed25519.Ed25519PrivateKey.generate()
    kf = tmp_path / "bastiao_ed25519"
    kf.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                                   serialization.NoEncryption()))
    kf.chmod(0o600)
    jump.auth_key = paramiko.PKey.from_path(str(kf))
    s = _settings(jump)
    s["credentials"]["bastiao"] = {"username": "bastiao", "key_file": str(kf)}
    c = jumphost.client("sul", s)
    assert c.get_transport().is_authenticated()
    jumphost.close_all()
    # senha vinda do .env do painel (env=), sem estar no ambiente do processo
    s = _settings(jump)
    s["credentials"]["bastiao"]["password_env"] = "SO_NO_ENV_DO_PAINEL"
    with pytest.raises(Exception):
        jumphost.client("sul", s)
    c = jumphost.client("sul", s, env={"SO_NO_ENV_DO_PAINEL": "s3nha"})
    assert c.get_transport().is_authenticated()


def test_hostkeys_verify_through_jump(env):
    from noc_toolkit.core import hostkeys as hk
    home, dev, jump = env
    _trust_jump(home, jump)
    s = _settings(jump)
    state = home / "state"
    state.mkdir()
    d = Device("BNG-TESTE", "127.0.0.1", "huawei", port=dev.port, jump_host="sul")
    # o jump host conhece outra chave: nada gravado
    jump.known_lines = _known_line(dev.port, paramiko.RSAKey.generate(1024))
    r = hk.verify([d], s["ssh"], state, settings=s)[0]
    assert r["status"] == "fail" and "OUTRA chave" in r["error"]
    # conhece a mesma: gravada como aprendida
    jump.known_lines = _known_line(dev.port, dev.key)
    r = hk.verify([d], s["ssh"], state, settings=s)[0]
    assert r["status"] == "added" and r["via"] == "sul" and r["jump"] == "confere"
    kh = (home / ".ssh/known_hosts").read_text()
    assert f"aprendida pelo jump host sul" in kh and dev.key.get_base64() in kh
    notes = jumphost.key_notes(s["ssh"])
    assert notes[f"[127.0.0.1]:{dev.port}"].startswith("aprendida pelo jump host sul")
    r = hk.verify([d], s["ssh"], state, settings=s)[0]
    assert r["status"] == "ok"
    # sem settings (comportamento antigo) não passa pelo jump host
    assert ("127.0.0.1", dev.port) in jump.forwards


def test_import_with_jump_host(tmp_path):
    from noc_toolkit.core.inventory_import import ImportFileError, apply_entries, parse_txt
    from noc_toolkit.core.yamledit import yaml_rt
    txt = ("nome;ip;plataforma;jump_host\nR1;192.0.2.1;huawei;bastiao-sul\nR2;192.0.2.2;huawei;\n"
           "R3;192.0.2.3;huawei;direto\nR4;192.0.2.4;huawei;outro\n")
    res = parse_txt(txt, jump_hosts=["bastiao-sul", "bastiao-norte"])
    assert {e.name: e.jump_host for e in res.entries} == {"R1": "bastiao-sul", "R2": "", "R3": "direto"}
    assert any("outro" in e and "não existe" in e for e in res.errors)
    res = parse_txt(txt, jump_hosts=["bastiao-sul", "bastiao-norte"], default_jump="bastiao-norte")
    assert {e.name: e.jump_host for e in res.entries}["R2"] == "bastiao-norte"
    with pytest.raises(ImportFileError):
        parse_txt(txt, jump_hosts=["bastiao-sul"], default_jump="nao-existe")
    # posicional: 9ª coluna
    res = parse_txt("R5 192.0.2.5 huawei - - 22 - - bastiao-sul\n", jump_hosts=["bastiao-sul"])
    assert res.entries[0].jump_host == "bastiao-sul" and not res.errors
    # só o nome: troca o jump host de um já cadastrado
    data = yaml_rt().load("devices:\n  - {name: R1, host: 192.0.2.1, platform: huawei}\n")
    rep = apply_entries(data, parse_txt("nome;jump_host\nR1;bastiao-sul\n", jump_hosts=["bastiao-sul"]).entries)
    assert rep.updated and data["devices"][0]["jump_host"] == "bastiao-sul"


def test_cli_import_jump_host(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path as P

    from noc_toolkit.cli import main
    from noc_toolkit.core.inventory import load_inventory
    root = P(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    st = (root / "config/settings.example.yaml").read_text()
    st = st.replace("\nmodules:\n", "\njump_hosts:\n  bastiao-sul: {host: 198.51.100.5, credential: default}\n\nmodules:\n", 1)
    (tmp_path / "config/settings.yaml").write_text(st)
    src = tmp_path / "lista.txt"
    src.write_text("R1 192.0.2.1 huawei\nR2 192.0.2.2 huawei - - 22 - - direto\n")
    assert main(["inventory-import", str(src), "--jump-host", "bastiao-sul"]) == 0
    devs = {d.name: d for d in load_inventory(tmp_path / "inventory/devices.yaml")}
    assert devs["R1"].jump_host == "bastiao-sul" and devs["R2"].jump_host == ""
    assert main(["inventory-import", str(src), "--jump-host", "nao-existe"]) != 0


def test_panel_import_key_and_hostkeys_page(inst, monkeypatch):
    root, app = inst
    monkeypatch.setenv("HOME", str(root))
    c = login(app)
    st = root / "config/settings.yaml"
    st.write_text(st.read_text().replace("\nmodules:\n", "\njump_hosts:\n  bastiao-sul: {host: 198.51.100.5, "
                                         "credential: default}\n\nmodules:\n", 1))
    # importação com o jump host escolhido na tela
    html = c.get("/equipamentos/importar").get_data(as_text=True)
    assert 'name="jump_default"' in html and '<option value="bastiao-sul">' in html
    import io
    data = {"csrf": c.csrf, "jump_default": "bastiao-sul",
            "file": (io.BytesIO(b"SW-J1;192.0.2.61;huawei\nSW-J2;192.0.2.62;huawei;-;-;22;-;-;direto\n"), "l.txt")}
    r = c.post("/equipamentos/importar", data=data, content_type="multipart/form-data")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "via bastiao-sul" in html and 'name="jump_default" value="bastiao-sul"' in html
    tok = re.search(r'name="token" value="([0-9a-f]{32})"', html).group(1)
    r = post(c, "/equipamentos/importar", token=tok, fname="l.txt", jump_default="bastiao-sul", apply="1")
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    devs = {d.name: d for d in load_inventory(root / "inventory/devices.yaml")}
    assert devs["SW-J1"].jump_host == "bastiao-sul" and devs["SW-J2"].jump_host == ""
    assert '"jump_host": "bastiao-sul"' in (root / "logs/web-audit.log").read_text()
    # página de host keys: seção via jump host
    html = c.get("/host-keys").get_data(as_text=True)
    assert "Via jump host" in html and "SW-J1" in html
    # chave SSH no perfil: gerar, mostrar a pública, recusar arquivo aberto, tirar
    r = post(c, "/credenciais/default/chave", action="gerar")
    kf = root / "state/ssh_keys/default_ed25519"
    assert r.status_code == 302 and kf.is_file() and kf.stat().st_mode & 0o777 == 0o600
    assert f"key_file: {kf}" in st.read_text()
    html = c.get("/credenciais").get_data(as_text=True)
    assert "ssh-ed25519 " in html and "BEGIN" not in html and "jump bastiao-sul" in html
    assert "(chave)" in c.get("/jump-hosts").get_data(as_text=True)
    other = root / "aberta"
    other.write_bytes(kf.read_bytes())
    other.chmod(0o644)
    r = post(c, "/credenciais/default/chave", action="usar", key_file=str(other))
    assert "chmod 600" in c.get(r.headers["Location"]).get_data(as_text=True)
    r = post(c, "/credenciais/default/chave", action="remover")
    import yaml
    assert not kf.exists() and "key_file" not in yaml.safe_load(st.read_text())["credentials"]["default"]
    other.chmod(0o600)
    r = post(c, "/credenciais/default/chave", action="usar", key_file=str(other))
    assert f"key_file: {other}" in st.read_text()
    (root / "lixo").write_text("não é chave")
    (root / "lixo").chmod(0o600)
    post(c, "/credenciais/default/chave", action="remover")
    r = post(c, "/credenciais/default/chave", action="usar", key_file=str(root / "lixo"))
    assert "não é uma chave privada" in c.get(r.headers["Location"]).get_data(as_text=True)
    audit = (root / "logs/web-audit.log").read_text()
    assert "credencial-chave-gerada" in audit and "credencial-chave-removida" in audit


def test_report_shows_via_jump_host(tmp_path, monkeypatch):
    import dataclasses

    from noc_toolkit.cli import main
    from noc_toolkit.modules.bgp.module import BgpHealthModule
    orig = BgpHealthModule.demo

    def demo(self):
        devs, outs, unr = orig(self)
        return [dataclasses.replace(devs[0], jump_host="bastiao-sul"), *devs[1:]], outs, unr
    monkeypatch.setattr(BgpHealthModule, "demo", demo)
    monkeypatch.chdir(tmp_path)
    main(["bgp", "--demo", "-q", "--output-dir", str(tmp_path / "r")])
    html = next((tmp_path / "r").glob("bgp_health_*.html")).read_text()
    assert html.count('class="via"') == 1 and ">via bastiao-sul</span>" in html


def test_panel_credential_created_on_web_works_on_jump(inst, monkeypatch):
    """Perfil criado só pelo painel (senha ou chave) já loga no jump host; incompleto é explicado, sem CLI."""
    root, app = inst
    monkeypatch.setenv("HOME", str(root))
    (root / ".ssh").mkdir(exist_ok=True)
    jump = FakeJump()
    try:
        _trust_jump(root, jump)
        c = login(app)
        # sem senha e sem confirmação igual: recusado
        r = post(c, "/credenciais/novo", name="noctoolkit", username="bastiao", auth="senha", password="a", confirm="b")
        assert "confirmação" in c.get(r.headers["Location"]).get_data(as_text=True)
        # "definir depois": criado, marcado incompleto, e o teste explica o que falta
        r = post(c, "/credenciais/novo", name="noctoolkit", username="bastiao", auth="depois")
        html = c.get(r.headers["Location"]).get_data(as_text=True)
        assert "ainda não dá para usar" in html and "incompleto" in html
        post(c, "/jump-hosts/gravar", name="borda-snx-teste", host="127.0.0.1", port=str(jump.port),
             credential="noctoolkit", learn_host_keys="1")
        assert "incompleto" in c.get("/jump-hosts").get_data(as_text=True)
        html = post(c, "/jump-hosts/borda-snx-teste/testar").get_data(as_text=True)
        assert "Login não testado" in html and "Gravar senha" in html and "não há terminal" not in html
        # grava a senha pela tela → o teste loga
        post(c, "/credenciais/noctoolkit/senha", password="s3nha", confirm="s3nha")
        assert "NOC_NOCTOOLKIT_PASSWORD" not in os.environ
        html = post(c, "/jump-hosts/borda-snx-teste/testar").get_data(as_text=True)
        assert "Login com o perfil noctoolkit aceito" in html
        assert "pronto" in c.get("/credenciais").get_data(as_text=True)
        # perfil novo já com senha, em um passo
        r = post(c, "/credenciais/novo", name="outro", username="bastiao", auth="senha", password="s3nha",
                 confirm="s3nha")
        assert "criado e pronto" in c.get(r.headers["Location"]).get_data(as_text=True)
        # perfil novo por chave: gera, grava key_file sem password_env e loga com ela
        r = post(c, "/credenciais/novo", name="por-chave", username="bastiao", auth="chave")
        html = c.get(r.headers["Location"]).get_data(as_text=True)
        assert "criado com chave SSH" in html and "ssh-ed25519 " in html
        import yaml
        prof = yaml.safe_load((root / "config/settings.yaml").read_text())["credentials"]["por-chave"]
        assert prof["key_file"].endswith("state/ssh_keys/por-chave_ed25519") and "password_env" not in prof
        jump.auth_key = paramiko.PKey.from_path(prof["key_file"])
        post(c, "/jump-hosts/gravar", old="borda-snx-teste", name="borda-snx-teste", host="127.0.0.1",
             port=str(jump.port), credential="por-chave", learn_host_keys="1")
        html = post(c, "/jump-hosts/borda-snx-teste/testar").get_data(as_text=True)
        assert "Login com o perfil por-chave aceito (chave SSH)" in html
        assert "ssh-keygen disponível" in html
        jump.no_keygen = True                                  # 1.11: sem ssh-keygen, mas com SFTP
        html = post(c, "/jump-hosts/borda-snx-teste/testar").get_data(as_text=True)
        assert "Sem ssh-keygen no jump host" in html and "por SFTP (fallback)" in html
    finally:
        jumphost.close_all()
        jump.close()


def test_panel_credential_login_test_on_device(inst, monkeypatch):
    """Credenciais → Testar login: sessão real no equipamento escolhido (direto e pelo jump host)."""
    root, app = inst
    monkeypatch.setenv("HOME", str(root))
    (root / ".ssh").mkdir(exist_ok=True)
    from test_huawei_paging import FakeHuawei as _FH
    dev = _FH([])
    jump = FakeJump()
    try:
        _trust_jump(root, jump)
        jumphost.save_known_host({}, "127.0.0.1", dev.port, dev.key)
        c = login(app)
        post(c, "/credenciais/novo", name="teste-hw", username="noc", auth="senha", password="segredo",
             confirm="segredo")
        post(c, "/credenciais/novo", name="errada", username="noc", auth="senha", password="nao", confirm="nao")
        post(c, "/credenciais/novo", name="bastiao", username="bastiao", auth="senha", password="s3nha",
             confirm="s3nha")
        post(c, "/equipamentos/novo", name="BNG-TESTE", host="127.0.0.1", platform="huawei", port=str(dev.port),
             group="", site="", role="", credential="", series="", tags="", jump_host="")
        html = c.get("/credenciais").get_data(as_text=True)
        assert 'list="dl-cred-devs"' in html and '<option value="BNG-TESTE">' in html
        html = post(c, "/credenciais/teste-hw/testar", device="BNG-TESTE").get_data(as_text=True)
        assert "Login aceito com o perfil teste-hw (senha)" in html and "dá para aplicar em massa" in html
        html = post(c, "/credenciais/errada/testar", device="BNG-TESTE").get_data(as_text=True)
        assert "Falha de autenticação" in html and "Nada foi alterado" in html
        html = post(c, "/credenciais/teste-hw/testar", device="NAO-EXISTE")
        assert "não está no inventário" in c.get(html.headers["Location"]).get_data(as_text=True)
        # o inventário não mudou (credencial do equipamento continua a padrão)
        from noc_toolkit.core.inventory import load_inventory
        d = {x.name: x for x in load_inventory(root / "inventory/devices.yaml")}["BNG-TESTE"]
        assert d.credential != "teste-hw"
        # pelo jump host (senha do jump também vinda do .env do painel)
        post(c, "/jump-hosts/gravar", name="sul", host="127.0.0.1", port=str(jump.port), credential="bastiao",
             learn_host_keys="1")
        post(c, "/equipamentos/BNG-TESTE/editar", name="BNG-TESTE", host="127.0.0.1", platform="huawei",
             port=str(dev.port), group="", site="", role="", credential="", series="", tags="", jump_host="sul")
        html = post(c, "/credenciais/teste-hw/testar", device="BNG-TESTE").get_data(as_text=True)
        assert "via sul" in html and "Login aceito" in html and ("127.0.0.1", dev.port) in jump.forwards
        assert "credencial-teste" in (root / "logs/web-audit.log").read_text()
    finally:
        jumphost.close_all()
        jump.close()
        dev.close()



def _hashed_line(port, key):
    """Linha de known_hosts com o nome em hash (HashKnownHosts yes), como o OpenSSH grava."""
    import base64
    import hashlib
    import hmac
    salt = os.urandom(20)
    h = hmac.new(salt, f"[127.0.0.1]:{port}".encode(), hashlib.sha1).digest()
    return f"|1|{base64.b64encode(salt).decode()}|{base64.b64encode(h).decode()} {key.get_name()} {key.get_base64()}\n"


def test_learns_key_by_sftp_when_jump_has_no_ssh_keygen(env):
    """1.11: sem ssh-keygen no jump host, o known_hosts dele é lido por SFTP e conferido pelo paramiko (com hash)."""
    home, dev, jump = env
    _trust_jump(home, jump)
    jump.no_keygen = True
    other = paramiko.RSAKey.generate(1024)
    jump.sftp_files = {".ssh/known_hosts": ("# comentario\n@revoked * " + other.get_name() + " "
                                            + other.get_base64() + "\n" + _hashed_line(dev.port, dev.key)).encode()}
    with _session(dev, _settings(jump)) as sess:
        assert "Versatile Routing Platform" in sess.run("display version")
    assert sess.jump_key == "aprendida"
    assert dev.key.get_base64() in (home / ".ssh/known_hosts").read_text()


def test_learns_key_by_sftp_when_jump_refuses_exec(env):
    home, dev, jump = env
    _trust_jump(home, jump)
    jump.no_exec = True
    jump.sftp_files = {"/etc/ssh/ssh_known_hosts": _known_line(dev.port, dev.key).encode()}
    with _session(dev, _settings(jump)) as sess:
        sess.run("display version")
    assert sess.jump_key == "aprendida" and not jump.commands


def test_sftp_fallback_still_refuses_a_different_key(env):
    home, dev, jump = env
    _trust_jump(home, jump)
    jump.no_keygen = True
    jump.sftp_files = {".ssh/known_hosts": _known_line(dev.port, paramiko.RSAKey.generate(1024)).encode()}
    with pytest.raises(Exception):
        with _session(dev, _settings(jump)):
            pass
    assert dev.key.get_base64() not in (home / ".ssh/known_hosts").read_text()


def test_lookup_known_lines_handles_hash_ports_and_markers():
    k = paramiko.RSAKey.generate(1024)
    lines = [_hashed_line(2222, k).strip(), f"10.0.0.1 {k.get_name()} {k.get_base64()}",
             f"@cert-authority * {k.get_name()} {k.get_base64()}", "linha estragada",
             "10.0.0.9 ssh-rsa NAO-E-BASE64!!"]
    assert jumphost.lookup_known_lines(lines, "[127.0.0.1]:2222") == [(k.get_name(), k.get_base64())]
    assert jumphost.lookup_known_lines(lines, "10.0.0.1") == [(k.get_name(), k.get_base64())]
    assert jumphost.lookup_known_lines(lines, "10.0.0.2") == []
    assert jumphost.lookup_known_lines([], "10.0.0.1") == []
