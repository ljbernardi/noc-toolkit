"""Backup automático e envio externo: SigV4 (vetores da AWS), S3 (servidor HTTP local), SFTP e SCP (servidor
paramiko local, com conferência de host key), FTP (ftplib simulado), retenção local e remota."""
import http.server
import json
import os
import re
import socket
import threading
import time
from pathlib import Path

import paramiko
import pytest

from noc_toolkit.core import backup_auto as bauto
from noc_toolkit.core import backup_remote as brem

E = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
AWS = ("AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", "20130524T000000Z")


def test_sigv4_aws_vectors():
    sig = lambda *a: brem.sigv4(*a, *AWS).rsplit("=", 1)[1]  # noqa: E731
    assert sig("GET", "examplebucket.s3.amazonaws.com", "/test.txt", {}, {"Range": "bytes=0-9"}, E) == \
        "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    assert sig("GET", "examplebucket.s3.amazonaws.com", "/", {"lifecycle": ""}, {}, E) == \
        "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543"
    assert sig("GET", "examplebucket.s3.amazonaws.com", "/", {"max-keys": "2", "prefix": "J"}, {}, E) == \
        "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"


def _auto_name(i):
    return f"noc-toolkit-backup_202612{i:02d}_023000_automatico.tar.gz"


# ------------------------------------------------------------------------------------------------- S3
class _S3(http.server.BaseHTTPRequestHandler):
    store: dict = {}
    auths: list = []

    def log_message(self, *a):
        pass

    def _key(self):
        path = self.path.split("?", 1)[0]
        assert path.startswith("/bkt/")
        return path[len("/bkt/"):]

    def do_PUT(self):
        _S3.auths.append(self.headers.get("Authorization", ""))
        n = int(self.headers["Content-Length"])
        _S3.store[self._key()] = self.rfile.read(n)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_DELETE(self):
        _S3.store.pop(self._key(), None)
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&"))
        pfx = q.get("prefix", "").replace("%2F", "/")
        keys = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in sorted(_S3.store) if k.startswith(pfx))
        body = ('<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"{keys}<IsTruncated>false</IsTruncated></ListBucketResult>").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def s3(monkeypatch):
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    _S3.store, _S3.auths = {}, []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _S3)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"protocol": "s3", "bucket": "bkt", "endpoint": f"http://127.0.0.1:{srv.server_port}", "path": "noc",
           "region": "sa-east-1"}
    srv.shutdown()


S3ENV = {brem.S3_ACCESS_ENV: "AKIATEST", brem.S3_SECRET_ENV: "segredo"}


def test_s3_send_and_retention(tmp_path, s3):
    for i in range(1, 4):
        _S3.store[f"noc/{_auto_name(i)}"] = b"old"
    _S3.store["noc/noc-toolkit-backup_20261201_100000_manual.tar.gz"] = b"manual"
    f = tmp_path / _auto_name(10)
    f.write_bytes(b"x" * 1000)
    cfg = brem.config({"backup": {"remote": dict(s3, keep=2)}})
    res = brem.send(f, cfg, S3ENV)
    assert res.location == f"s3://bkt/noc/{f.name}" and _S3.store[f"noc/{f.name}"] == b"x" * 1000
    assert res.pruned == [_auto_name(1), _auto_name(2)]
    assert sorted(_S3.store) == sorted([f"noc/{_auto_name(3)}", f"noc/{f.name}",
                                        "noc/noc-toolkit-backup_20261201_100000_manual.tar.gz"])   # manual fica
    assert re.match(r"AWS4-HMAC-SHA256 Credential=AKIATEST/\d{8}/sa-east-1/s3/aws4_request, "
                    r"SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature=[0-9a-f]{64}$", _S3.auths[0])
    assert "OK" in brem.test(cfg, S3ENV, tmp_dir=tmp_path)
    assert not [k for k in _S3.store if "teste" in k]                                   # teste apaga o arquivo


def test_problems_and_errors(tmp_path, s3):
    cfg = brem.config({"backup": {"remote": {"protocol": "sftp"}}})
    assert set(brem.problems(cfg, {})) == {"informe o servidor", "informe o usuário",
                                           "grave a senha ou informe a chave SSH"}
    with pytest.raises(brem.RemoteError, match="grave a access key"):
        brem.send(tmp_path, brem.config({"backup": {"remote": s3}}), {})
    cfg = brem.config({"backup": {"remote": dict(s3, endpoint="http://127.0.0.1:1")}})
    with pytest.raises(brem.RemoteError, match="S3 inacessível"):
        (tmp_path / "a").write_text("x")
        brem.send(tmp_path / "a", cfg, S3ENV)


# ------------------------------------------------------------------------------------------------- SFTP / SCP
class _Handle(paramiko.SFTPHandle):
    def stat(self):
        return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))


class _SFTP(paramiko.SFTPServerInterface):
    ROOT: Path = Path("/nonexistent")

    def _p(self, path):
        return self.ROOT / path.lstrip("/")

    def open(self, path, flags, attr):
        fh = os.fdopen(os.open(self._p(path), flags, 0o600), "rb+" if flags & os.O_RDWR else
                       ("wb" if flags & os.O_WRONLY else "rb"))
        h = _Handle(flags)
        h.readfile = h.writefile = fh
        return h

    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(self._p(path)))
        except OSError as e:
            return paramiko.SFTPServer.convert_errno(e.errno)
    lstat = stat

    def mkdir(self, path, attr):
        os.mkdir(self._p(path))
        return paramiko.SFTP_OK

    def remove(self, path):
        os.remove(self._p(path))
        return paramiko.SFTP_OK

    def rename(self, old, new):
        os.rename(self._p(old), self._p(new))
        return paramiko.SFTP_OK
    posix_rename = rename

    def list_folder(self, path):
        d = self._p(path)
        out = []
        for n in os.listdir(d):
            a = paramiko.SFTPAttributes.from_stat(os.stat(d / n))
            a.filename = n
            out.append(a)
        return out


class _SrvIf(paramiko.ServerInterface):
    def __init__(self, root):
        self.root = root

    def get_allowed_auths(self, u):
        return "password,publickey"

    def check_auth_password(self, u, p):
        return paramiko.AUTH_SUCCESSFUL if (u, p) == ("bk", "pw") else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_exec_request(self, ch, command):
        m = re.match(rb"scp -t (.+)$", command)
        if not m:
            return False
        dest = self.root / m.group(1).decode().strip("'").lstrip("/")
        threading.Thread(target=_scp_sink, args=(ch, dest), daemon=True).start()
        return True


def _scp_sink(ch, dest):
    ch.sendall(b"\0")
    hdr = b""
    while not hdr.endswith(b"\n"):
        hdr += ch.recv(1)
    _mode, size, name = hdr.decode().strip()[1:].split(" ", 2)
    if not dest.is_dir():
        ch.sendall(b"\x01scp: " + str(dest).encode() + b": No such file or directory\n")
        ch.close()
        return
    ch.sendall(b"\0")
    data = b""
    while len(data) < int(size) + 1:
        data += ch.recv(65536)
    (dest / name).write_bytes(data[:int(size)])
    ch.sendall(b"\0")
    ch.send_exit_status(0)
    ch.close()


@pytest.fixture()
def sshsrv(tmp_path):
    root = tmp_path / "srv"
    root.mkdir()
    _SFTP.ROOT = root
    key = paramiko.RSAKey.generate(1024)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(10)

    def loop():
        while True:
            try:
                c, _ = sock.accept()
            except OSError:
                return
            t = paramiko.Transport(c)
            t.add_server_key(key)
            t.set_subsystem_handler("sftp", paramiko.SFTPServer, _SFTP)
            try:
                t.start_server(server=_SrvIf(root))
            except Exception:  # noqa: BLE001
                pass
    threading.Thread(target=loop, daemon=True).start()
    kh = tmp_path / "known_hosts"
    yield {"root": root, "port": sock.getsockname()[1], "key": key, "kh": kh}
    sock.close()


def _sshcfg(srv, proto, **kw):
    return brem.config({"backup": {"remote": dict(protocol=proto, host="127.0.0.1", port=srv["port"], username="bk",
                                                  path="backups/noc", **kw)}})


def test_sftp_hostkey_then_upload_and_retention(tmp_path, sshsrv):
    ssh_cfg = {"known_hosts_file": str(sshsrv["kh"])}
    env = {brem.PASSWORD_ENV: "pw"}
    f = tmp_path / _auto_name(9)
    f.write_bytes(b"b" * 5000)
    cfg = _sshcfg(sshsrv, "sftp", keep=2)
    with pytest.raises(brem.UnknownHostKey) as ei:
        brem.send(f, cfg, env, ssh_cfg)
    assert ei.value.fingerprint.startswith("SHA256:")
    from noc_toolkit.core.jumphost import save_known_host
    save_known_host(ssh_cfg, "127.0.0.1", sshsrv["port"], ei.value.key)
    (sshsrv["root"] / "backups" / "noc").mkdir(parents=True)
    for i in (1, 2, 3):
        (sshsrv["root"] / "backups" / "noc" / _auto_name(i)).write_bytes(b"o")
    res = brem.send(f, cfg, env, ssh_cfg)
    d = sshsrv["root"] / "backups" / "noc"
    assert (d / f.name).read_bytes() == b"b" * 5000 and not list(d.glob("*.part"))
    assert res.pruned == [_auto_name(1), _auto_name(2)] and sorted(os.listdir(d)) == [_auto_name(3), f.name]
    assert "OK" in brem.test(cfg, env, ssh_cfg, tmp_dir=tmp_path)
    assert sorted(os.listdir(d)) == [_auto_name(3), f.name]
    with pytest.raises(brem.RemoteError, match="senha recusada"):
        brem.send(f, cfg, {brem.PASSWORD_ENV: "errada"}, ssh_cfg)
    # host key trocada: recusa
    other = paramiko.RSAKey.generate(1024)
    sshsrv["kh"].write_text(f"[127.0.0.1]:{sshsrv['port']} ssh-rsa {other.get_base64()}\n")
    with pytest.raises(brem.RemoteError, match="TROCADA|DIFERENTE"):
        brem.send(f, cfg, env, ssh_cfg)


def test_scp_upload(tmp_path, sshsrv):
    ssh_cfg = {"known_hosts_file": str(sshsrv["kh"])}
    sshsrv["kh"].write_text(f"[127.0.0.1]:{sshsrv['port']} ssh-rsa {sshsrv['key'].get_base64()}\n")
    env = {brem.PASSWORD_ENV: "pw"}
    f = tmp_path / _auto_name(9)
    f.write_bytes(b"s" * 3000)
    cfg = _sshcfg(sshsrv, "scp", keep=3)
    with pytest.raises(brem.RemoteError, match="pasta existe"):
        brem.send(f, cfg, env, ssh_cfg)
    (sshsrv["root"] / "backups" / "noc").mkdir(parents=True)
    res = brem.send(f, cfg, env, ssh_cfg)
    assert (sshsrv["root"] / "backups" / "noc" / f.name).read_bytes() == b"s" * 3000
    assert "SCP" in res.prune_note and res.location.startswith("scp://")


# ------------------------------------------------------------------------------------------------- FTP
class _FakeFTP:
    files: dict = {}
    calls: list = []

    def __init__(self, timeout=None):
        self.cwdp = ""

    def connect(self, host, port):
        _FakeFTP.calls.append(("connect", host, port))

    def login(self, u, p):
        import ftplib
        if (u, p) != ("bk", "pw"):
            raise ftplib.error_perm("530 Login incorrect")

    def prot_p(self):
        _FakeFTP.calls.append(("prot_p",))

    def set_pasv(self, v):
        _FakeFTP.calls.append(("pasv", v))

    def cwd(self, d):
        import ftplib
        if d == "/":
            self.cwdp = ""
            return
        n = (self.cwdp + "/" + d).strip("/")
        if n not in _FakeFTP.files.setdefault("__dirs__", {"": 1}):
            raise ftplib.error_perm("550")
        self.cwdp = n

    def mkd(self, d):
        _FakeFTP.files["__dirs__"][(self.cwdp + "/" + d).strip("/")] = 1

    def storbinary(self, cmd, fh):
        _FakeFTP.files[self.cwdp + "/" + cmd.split(" ", 1)[1]] = fh.read()

    def delete(self, n):
        import ftplib
        if self.cwdp + "/" + n not in _FakeFTP.files:
            raise ftplib.error_perm("550")
        del _FakeFTP.files[self.cwdp + "/" + n]

    def rename(self, a, b):
        _FakeFTP.files[self.cwdp + "/" + b] = _FakeFTP.files.pop(self.cwdp + "/" + a)

    def nlst(self):
        return [k.rsplit("/", 1)[1] for k in _FakeFTP.files if k.startswith(self.cwdp + "/")]

    def quit(self):
        pass
    close = quit


def test_ftp_tls_upload_and_retention(tmp_path, monkeypatch):
    import ftplib
    monkeypatch.setattr(ftplib, "FTP_TLS", _FakeFTP)
    monkeypatch.setattr(ftplib, "FTP", _FakeFTP)
    _FakeFTP.files, _FakeFTP.calls = {}, []
    f = tmp_path / _auto_name(9)
    f.write_bytes(b"f" * 10)
    cfg = brem.config({"backup": {"remote": {"protocol": "ftp", "host": "ftp.exemplo", "username": "bk",
                                             "path": "bk/noc", "keep": 1}}})
    res = brem.send(f, cfg, {brem.PASSWORD_ENV: "pw"})
    assert _FakeFTP.files[f"bk/noc/{f.name}"] == b"f" * 10 and ("prot_p",) in _FakeFTP.calls
    assert ("connect", "ftp.exemplo", 21) in _FakeFTP.calls and res.location.startswith("ftps://")
    g = tmp_path / _auto_name(10)
    g.write_bytes(b"g")
    assert brem.send(g, cfg, {brem.PASSWORD_ENV: "pw"}).pruned == [f.name]
    with pytest.raises(brem.RemoteError, match="530"):
        brem.send(g, cfg, {brem.PASSWORD_ENV: "x"})


# ------------------------------------------------------------------------------------------------- automático
def test_auto_run_local_retention_and_remote(tmp_path, s3):
    root = tmp_path / "inst"
    (root / "config").mkdir(parents=True)
    (root / "config" / "settings.yaml").write_text("general: {}\n")
    state, logs = root / "state", root / "logs"
    bk_dir = state / "backups"
    bk_dir.mkdir(parents=True)
    for i in range(1, 5):
        (bk_dir / _auto_name(i)).write_bytes(b"o")
    (bk_dir / "noc-toolkit-backup_20261101_100000_manual.tar.gz").write_bytes(b"m")
    settings = {"backup": {"auto": {"enabled": True, "keep": 2}, "remote": dict(s3, enabled=True, keep=5)},
                "ssh": {}}
    seen = []
    st = bauto.run(root, state, logs, None, settings, S3ENV, "tester", version="9", audit=lambda a, t, **k:
                   seen.append(a))
    assert st["ok"] and st["remote"]["ok"] and st["file"].endswith("_automatico.tar.gz")
    names = sorted(p.name for p in bk_dir.glob("*.tar.gz"))
    assert len([n for n in names if "_automatico" in n]) == 2 and "noc-toolkit-backup_20261101_100000_manual.tar.gz" in names
    assert f"noc/{st['file']}" in _S3.store
    assert seen == ["backup-automatico", "backup-enviado-externo"]
    assert bauto.load_status(state)["file"] == st["file"]
    st2 = bauto.run(root, state, logs, None, dict(settings, backup={"auto": {"keep": 2}, "remote": dict(
        s3, enabled=True, endpoint="http://127.0.0.1:1")}), S3ENV, "t", audit=lambda a, t, **k: seen.append(a))
    assert not st2["ok"] and "S3 inacessível" in st2["remote"]["error"] and seen[-1] == "backup-envio-externo-falhou"


def test_cron_block():
    cfg = bauto.config({"backup": {"auto": {"enabled": True, "frequency": "weekly", "weekday": 6, "time": "3:05"}}})
    line = bauto.cron_block(cfg, Path("/opt/x"), "/opt/x/.venv/bin/noc-toolkit", "/opt/x/logs/backup.log")
    assert "5 3 * * 6 cd /opt/x && flock -n /tmp/noc-toolkit-backup-auto.lock /opt/x/.venv/bin/noc-toolkit " \
           "backup --auto >> /opt/x/logs/backup.log 2>&1" in line and "toda sábado" in line
    assert bauto.cron_block(bauto.config({}), Path("/x"), "e", "l") is None
    from noc_toolkit.web import cronblock
    text = cronblock.replace_block("0 1 * * * outro\n", "linha agendas")
    text = cronblock.replace_block(text, "linha backup", cronblock.BACKUP)
    assert "linha agendas" in text and "linha backup" in text and text.startswith("0 1 * * * outro")
    text = cronblock.replace_block(text, None)                   # reinstalar as agendas não mexe no backup
    assert "linha backup" in text and "linha agendas" not in text
    assert cronblock.current_block(text, cronblock.BACKUP) == "linha backup"


def test_cli_backup_auto_and_send(tmp_path, s3, monkeypatch, capsys):
    from noc_toolkit.cli import main
    root = tmp_path / "inst"
    (root / "config").mkdir(parents=True)
    (root / "inventory").mkdir()
    (root / "inventory" / "devices.yaml").write_text("devices: []\n")
    remote = "\n".join(f"    {k}: {v}" for k, v in dict(s3, enabled="true", keep=2).items())
    (root / "config" / "settings.yaml").write_text(
        f"backup:\n  auto:\n    keep: 1\n  remote:\n{remote}\n")
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for k, v in S3ENV.items():
        monkeypatch.setenv(k, v)
    assert main(["backup", "--auto"]) == 0
    out = capsys.readouterr().out
    assert "backup automático: noc-toolkit-backup_" in out and "envio para S3 s3://bkt/noc/" in out and "OK" in out
    name = re.search(r"(noc-toolkit-backup_\S+_automatico\.tar\.gz)", out).group(1)
    assert f"noc/{name}" in _S3.store
    assert main(["backup", "--auto"]) == 0                     # keep 1: o anterior sai do servidor local
    assert len(list((root / "state" / "backups").glob("*_automatico.tar.gz"))) == 1
    _S3.store.clear()
    assert main(["backup", "--send", name if (root / "state" / "backups" / name).exists() else
                 sorted((root / "state" / "backups").glob("*.tar.gz"))[-1].name]) == 0
    assert len(_S3.store) == 1
    assert main(["backup", "--send", "nao-existe.tar.gz"]) != 0
    audit_txt = (root / "logs" / "web-audit.log").read_text()
    assert "backup-automatico" in audit_txt and "backup-enviado-externo" in audit_txt and "segredo" not in audit_txt
