"""Segurança do envio/restauração externos (v1.9.1): FTPS com certificado conferido e restauração que não aceita
backup sem criptografia vindo do servidor externo, nem web/config.php sem pedido explícito."""
from __future__ import annotations

import datetime as dt
import hashlib
import ipaddress
import ssl
import threading
import time
from pathlib import Path

import pytest

from noc_toolkit.core import backup as bk
from noc_toolkit.core import backup_crypt as bc
from noc_toolkit.core import backup_remote as brem


# ------------------------------------------------------------------ fingerprint e contexto TLS
def test_norm_and_show_fingerprint():
    h = "ab" * 32
    assert brem.norm_fingerprint("") == ""
    assert brem.norm_fingerprint(h.upper()) == h
    shown = brem.show_fingerprint(h)
    assert shown.startswith("SHA256:AB:AB") and brem.norm_fingerprint(shown) == h
    assert brem.norm_fingerprint("sha256:" + h) == h
    for bad in ("SHA256:zz", "ab" * 31, "ab" * 33, "../../etc"):
        with pytest.raises(ValueError):
            brem.norm_fingerprint(bad)


def test_tls_context_verifies_by_default():
    cfg = brem.config({"backup": {"remote": {"protocol": "ftp", "tls": True}}})
    ctx, pin = brem.tls_context(cfg)
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname and pin == ""
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2


def test_tls_context_pinned_and_disabled():
    h = "cd" * 32
    cfg = brem.config({"backup": {"remote": {"protocol": "ftp", "tls_fingerprint": brem.show_fingerprint(h)}}})
    ctx, pin = brem.tls_context(cfg)
    assert pin == h and ctx.verify_mode == ssl.CERT_NONE          # cadeia não usada: vale a fingerprint
    cfg = brem.config({"backup": {"remote": {"protocol": "ftp", "tls_verify": False}}})
    assert not cfg["tls_verify"]
    assert any("sem conferir o certificado" in w for w in brem.warnings(dict(cfg, enabled=True), {}))
    bad = brem.config({"backup": {"remote": {"protocol": "ftp", "host": "h", "username": "u",
                                             "tls_fingerprint": "xx"}}})
    assert any("tls_fingerprint inválida" in p for p in brem.problems(bad, {brem.PASSWORD_ENV: "x"}))
    with pytest.raises(brem.RemoteError):
        brem.tls_context(bad)


# ------------------------------------------------------------------ servidor FTPS de verdade (pyftpdlib)
def _self_signed(tmp: Path) -> tuple[Path, str, Path]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                                        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    pem = tmp / "srv.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    ca = tmp / "ca.pem"
    ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return ca, hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest(), pem


@pytest.fixture()
def ftps(tmp_path):
    pytest.importorskip("pyftpdlib")
    pytest.importorskip("OpenSSL")
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import TLS_FTPHandler
    from pyftpdlib.servers import FTPServer
    ca, fp, pem = _self_signed(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    auth = DummyAuthorizer()
    auth.add_user("bk", "pw", str(home), perm="elradfmw")

    class H(TLS_FTPHandler):
        certfile = str(pem)
        tls_control_required = True
        tls_data_required = True
    H.authorizer = auth
    H.passive_ports = None
    srv = FTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=srv.serve_forever, kwargs={"timeout": 0.2}, daemon=True)
    th.start()
    time.sleep(0.1)
    port = srv.socket.getsockname()[1]
    yield {"port": port, "ca": ca, "fp": fp, "home": home, "tmp": tmp_path}
    srv.close_all()


def _cfg(port: int, **kw) -> dict:
    return brem.config({"backup": {"remote": {"enabled": True, "protocol": "ftp", "host": "127.0.0.1", "port": port,
                                              "username": "bk", "path": "", "tls": True, "timeout": 10,
                                              "encrypt": False, **kw}}})


ENV = {brem.PASSWORD_ENV: "pw"}


def test_ftps_self_signed_refused_and_fingerprint_shown(ftps):
    f = ftps["tmp"] / "noc-toolkit-backup_20261218_100000_x.tar.gz"
    f.write_bytes(b"x" * 100)
    with pytest.raises(brem.UnknownCert) as ei:
        brem.send(f, _cfg(ftps["port"]), ENV)
    assert brem.norm_fingerprint(ei.value.fingerprint) == ftps["fp"]
    assert not any(ftps["home"].iterdir())                         # nada enviado e a senha não saiu
    assert brem.probe_cert("127.0.0.1", ftps["port"]) == ftps["fp"]


def test_ftps_pinned_fingerprint_uploads_and_lists(ftps):
    f = ftps["tmp"] / "noc-toolkit-backup_20261218_100000_x.tar.gz"
    f.write_bytes(b"y" * 1000)
    cfg = _cfg(ftps["port"], tls_fingerprint=brem.show_fingerprint(ftps["fp"]))
    res = brem.send(f, cfg, ENV)
    assert res.location.startswith("ftps://") and (ftps["home"] / f.name).read_bytes() == b"y" * 1000
    assert [x["name"] for x in brem.list_remote(cfg, ENV)] == [f.name]
    dl = ftps["tmp"] / "dl"
    dl.mkdir()
    got = brem.fetch(cfg, ENV, f.name, dl)
    assert got.read_bytes() == b"y" * 1000


def test_ftps_wrong_pin_refused(ftps):
    f = ftps["tmp"] / "a.tar.gz"
    f.write_bytes(b"z")
    with pytest.raises(brem.RemoteError, match="CERTIFICADO DIFERENTE"):
        brem.send(f, _cfg(ftps["port"], tls_fingerprint="00" * 32), ENV)
    assert not any(ftps["home"].iterdir())


def test_ftps_ca_file_and_hostname(ftps):
    f = ftps["tmp"] / "b.tar.gz"
    f.write_bytes(b"w")
    brem.send(f, _cfg(ftps["port"], ca_file=str(ftps["ca"])), ENV)
    assert (ftps["home"] / "b.tar.gz").is_file()


# ------------------------------------------------------------------ restauração
def _make_backup(root: Path, state: Path) -> Path:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "settings.yaml").write_text("general: {}\n")
    (root / "web").mkdir(exist_ok=True)
    (root / "web" / "config.php").write_text("<?php return ['tv_refresh' => 60];\n")
    state.mkdir(exist_ok=True)
    return bk.create(root, state, root / "logs", None, "admin", label="teste", version="1.9.1")


def test_restore_skips_php_config_unless_asked(tmp_path):
    root, state = tmp_path / "inst", tmp_path / "inst" / "state"
    root.mkdir()
    b = _make_backup(root, state)
    (root / "web" / "config.php").write_text("<?php return [];  // atual\n")
    res = bk.restore(b, root, state, None)
    assert bk.PHP_CONFIG in res["skipped"] and "atual" in (root / "web" / "config.php").read_text()
    res = bk.restore(b, root, state, None, php_config=True)
    assert bk.PHP_CONFIG in res["restored"] and "tv_refresh" in (root / "web" / "config.php").read_text()


def test_remote_plain_problem(tmp_path):
    root, state = tmp_path / "inst", tmp_path / "inst" / "state"
    root.mkdir()
    plain = _make_backup(root, state)
    enc = bk.backup_dir(state) / (plain.name + ".enc")
    bc.encrypt_file(plain, enc, "senha-de-teste-123")
    pw = "senha-de-teste-123"
    assert bk.remote_plain_problem(enc.name, enc, pw) == ""                     # cifrado: GCM prova a origem
    assert "foi trocado" in bk.remote_plain_problem(enc.name, plain, None, plain_ok=True)   # .enc em claro
    assert "recusada" in bk.remote_plain_problem(plain.name, plain, pw, plain_ok=True)     # senha configurada
    assert "Confirme" in bk.remote_plain_problem(plain.name, plain, None)                 # sem senha: confirmar
    assert bk.remote_plain_problem(plain.name, plain, None, plain_ok=True) == ""
