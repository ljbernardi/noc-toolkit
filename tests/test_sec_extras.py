"""v1.6.0: checagem de segurança no CI, lista de equipamentos com SSH SHA-1 e backups locais cifrados."""

import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from webfake import inst, login, tok  # noqa: F401

from noc_toolkit.core import backup as bk
from noc_toolkit.core.backup_crypt import PASSWORD_ENV, is_encrypted
from noc_toolkit.core.models import Device
from noc_toolkit.core.sshlegacy import SshAlgos

ROOT = Path(__file__).resolve().parents[1]
PW = "senha-de-cifra-longa-123"


# ------------------------------------------------------------------------------------------------- CI
def test_ci_runs_security_job():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert re.search(r"^  security:", ci, re.M) and "bash scripts/security_check.sh" in ci
    # "CI ok" é a única verificação exigida: job fora da lista, ou na lista e não conferido, poderia falhar sem barrar
    jobs = yaml.safe_load(ci)["jobs"]
    final = jobs["ci-ok"]
    must = set(jobs) - {"ci-ok", "docs-aviso"}               # docs-aviso só avisa
    assert "security" in must and set(final["needs"]) == must
    assert set(re.findall(r'needs\.([\w-]+)\.result \}\}" = success', final["steps"][0]["run"])) == must
    sh = (ROOT / "scripts" / "security_check.sh").read_text()
    assert "bandit -q -r noc_toolkit -ll -ii" in sh and "pip-audit -r requirements.lock" in sh
    # toda exceção do pip-audit tem justificativa logo acima
    assert "PYSEC-2026-2858" in sh and "SHA-1" in sh


# ------------------------------------------------------------------------------------------------- SHA-1
def _r(name, host, ssh=None, legacy=(), error=None):
    return SimpleNamespace(device=Device(name, host, "huawei"), ssh=ssh or {}, ssh_legacy=list(legacy), error=error)


def test_store_records_negotiated_and_refused(tmp_path):
    st = SshAlgos(tmp_path)
    st.record([
        _r("OLD", "192.0.2.1", {"kex": "diffie-hellman-group14-sha1", "host_key": "ssh-rsa", "mac": "hmac-sha1",
                                "jump_key": "x"}, ["kex diffie-hellman-group14-sha1"]),
        _r("NEW", "192.0.2.2", {"kex": "curve25519-sha256", "host_key": "ssh-ed25519"}),
        _r("REF", "192.0.2.3", error="Algoritmos SSH incompatíveis: o equipamento só aceita algoritmos antigos"),
        _r("DOWN", "192.0.2.4", error="sem resposta (timeout)"),
    ], module="igp")
    d = st.load()
    assert set(d) == {"OLD", "NEW", "REF"}
    assert d["OLD"]["legacy"] and "jump_key" not in d["OLD"] and d["OLD"]["module"] == "igp"
    assert d["NEW"]["legacy"] == [] and d["REF"]["refused"] is True
    assert oct(os.stat(tmp_path / "ssh_algos.json").st_mode & 0o777) == "0o660"
    st.record([_r("OLD", "192.0.2.1", {"kex": "curve25519-sha256", "host_key": "ssh-ed25519"})])
    assert st.load()["OLD"]["legacy"] == [] and "REF" in st.load()           # só atualiza quem apareceu


def _seed(app, root):
    state = root / "state"
    SshAlgos(state).record([
        _r("BORDA-HW-01", "192.0.2.10", {"kex": "diffie-hellman-group14-sha1", "host_key": "ssh-rsa",
                                         "mac": "hmac-sha1"}, ["kex diffie-hellman-group14-sha1"]),
        _r("BORDA-JN-01", "192.0.2.11", {"kex": "curve25519-sha256", "host_key": "ssh-ed25519"}),
    ], module="bgp")


def test_page_lists_and_bulk_allows(inst):
    root, app = inst
    _seed(app, root)
    c = login(app)
    r = c.get("/equipamentos/ssh-sha1")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "BORDA-HW-01" in html and "BORDA-JN-01" not in html.split("<table>")[-1]
    # global ligado e o equipamento sem exceção: desligar exige confirmação
    r = c.post("/equipamentos/ssh-sha1", data={"csrf": tok(r), "action": "desligar-global"})
    assert "sem a exceção" in c.get(r.headers["Location"]).get_data(as_text=True)
    assert "legacy_algorithms: false" not in (root / "config" / "settings.yaml").read_text()
    r = c.post("/equipamentos/ssh-sha1", data={"csrf": tok(c.get("/equipamentos/ssh-sha1")), "action": "liberar",
                                               "name": ["BORDA-HW-01", "../x"]})
    assert r.status_code == 302
    inv = (root / "inventory" / "devices.yaml").read_text()
    blk = inv.split("- name: BORDA-HW-01", 1)[1].split("- name:", 1)[0]
    assert "legacy_ssh: true" in blk
    r = c.post("/equipamentos/ssh-sha1", data={"csrf": tok(c.get("/equipamentos/ssh-sha1")),
                                               "action": "desligar-global"})
    assert "legacy_algorithms: false" in (root / "config" / "settings.yaml").read_text()
    from noc_toolkit.core import audit
    rows, _ = audit.read(root / "logs")
    assert {"ssh-sha1-liberar", "ssh-sha1-global"} <= {x["action"] for x in rows}
    r = c.post("/equipamentos/ssh-sha1", data={"csrf": tok(c.get("/equipamentos/ssh-sha1")), "action": "remover",
                                               "name": "BORDA-HW-01"})
    inv = (root / "inventory" / "devices.yaml").read_text()
    assert "legacy_ssh" not in inv.split("- name: BORDA-HW-01", 1)[1].split("- name:", 1)[0]


def test_page_is_admin_only(inst):
    _, app = inst
    c = login(app, "leitor", __import__("webfake").READ_PW)
    assert c.get("/equipamentos/ssh-sha1").status_code in (302, 403)


# ------------------------------------------------------------------------------------------------- backup local
def _mk(tmp_path):
    root = tmp_path
    for d in ("config", "inventory", "state", "logs"):
        (root / d).mkdir(exist_ok=True)
    (root / "config" / "settings.yaml").write_text("general: {}\n")
    (root / "inventory" / "devices.yaml").write_text("devices: []\n")
    (root / ".env").write_text("NOC_X=1\n")
    return root


def test_create_encrypted_leaves_no_plain(tmp_path):
    root = _mk(tmp_path)
    dest = bk.create(root, root / "state", root / "logs", None, "t", encrypt_password=PW)
    assert dest.name.endswith(".tar.gz.enc") and is_encrypted(dest) and bk.LOCAL_NAME_RE.match(dest.name)
    assert not list(bk.backup_dir(root / "state").glob("*.tar.gz"))
    rows = bk.list_backups(root / "state")
    assert rows[0]["encrypted"] and rows[0]["name"] == dest.name
    plain = bk.decrypt_for_restore(dest, root / "state", PW)
    assert bk.inspect(plain)["files"] and plain.name != dest.name


def test_local_password_policy():
    assert bk.local_password({}, {PASSWORD_ENV: PW}) is None
    on = {"backup": {"encrypt_local": True}}
    assert bk.local_password(on, {PASSWORD_ENV: PW}) == PW
    with pytest.raises(bk.BackupError, match="encrypt_local"):
        bk.local_password(on, {})


def test_prune_counts_encrypted_autos(tmp_path):
    from noc_toolkit.core import backup_auto
    d = bk.backup_dir(tmp_path)
    names = [f"noc-toolkit-backup_2026120{i}_020000_automatico.tar.gz" + (".enc" if i % 2 else "") for i in range(1, 6)]
    for n in names:
        (d / n).write_bytes(b"x")
    gone = backup_auto.prune_local(tmp_path, 2)
    assert gone == names[:3] and sorted(p.name for p in d.iterdir()) == names[3:]


def test_panel_generates_encrypted_and_restores(inst):
    root, app = inst
    from noc_toolkit.web import envfile
    c = login(app)
    r = c.post("/backup/cifrar-local", data={"csrf": tok(c.get("/backup")), "on": "1"})
    assert "encrypt_local: true" not in (root / "config" / "settings.yaml").read_text()   # sem senha: recusa
    envfile.set_var(root / ".env", PASSWORD_ENV, PW)
    c.post("/backup/cifrar-local", data={"csrf": tok(c.get("/backup")), "on": "1"})
    assert "encrypt_local: true" in (root / "config" / "settings.yaml").read_text()
    c.post("/backup", data={"csrf": tok(c.get("/backup")), "action": "gerar"})
    files = sorted(p.name for p in bk.backup_dir(root / "state").iterdir() if p.is_file())
    assert len(files) == 1 and files[0].endswith(".enc")
    page = c.get("/backup").get_data(as_text=True)
    assert "cifrado" in page
    r = c.post("/backup", data={"csrf": tok(c.get("/backup?aba=restaurar")), "action": "restaurar",
                                "aba": "restaurar", "name": files[0], "password": __import__("webfake").ADMIN_PW,
                                "confirm": "RESTAURAR"})
    assert r.status_code == 302
    after = sorted(p.name for p in bk.backup_dir(root / "state").iterdir() if p.is_file())
    # nada em claro: o original, a cópia anterior (cifrada) e nenhum .tar.gz decifrado sobrando
    assert all(n.endswith(".enc") for n in after) and len(after) == 2
    assert any("antes-da-restauracao" in n for n in after)
    from noc_toolkit.core import audit
    rows, _ = audit.read(root / "logs")
    assert "backup-restaurado" in {x["action"] for x in rows}
    r = c.post("/backup/baixar", data={"csrf": tok(c.get("/backup")), "name": files[0],
                                       "password": __import__("webfake").ADMIN_PW})
    assert r.status_code == 200 and r.data.startswith(b"NOCTKENC1")



# ------------------------------------------------------------------------------------------------- 1.7.0
def test_weekly_security_workflow():
    wf = (ROOT / ".github" / "workflows" / "security.yml").read_text()
    assert "schedule:" in wf and "workflow_dispatch:" in wf and "bash scripts/security_check.sh" in wf
    assert "contents: read" in wf


def _fake_handshake(needs_sha1, down=()):
    """Equipamentos em needs_sha1 só aceitam SHA-1: recusam quando o SHA-1 está desligado."""
    calls = []

    def hs(device, settings, disabled, timeout):
        calls.append((device.name, bool(disabled and "diffie-hellman-group14-sha1" in disabled.get("kex", []))))
        if device.name in down:
            raise TimeoutError("timed out")
        strict = bool(disabled and "ssh-rsa" in disabled.get("keys", []))
        if device.name in needs_sha1:
            if strict:
                import paramiko
                raise paramiko.SSHException("Incompatible ssh peer (no acceptable kex algorithm)")
            return {"kex": "diffie-hellman-group14-sha1", "host_key": "ssh-rsa", "mac": "hmac-sha1"}
        return {"kex": "curve25519-sha256", "host_key": "ssh-ed25519", "mac": "hmac-sha2-256"}
    return hs, calls


def test_probe_tries_without_sha1_first(monkeypatch):
    from noc_toolkit.core import sshlegacy
    hs, calls = _fake_handshake({"OLD"}, down={"DOWN"})
    monkeypatch.setattr(sshlegacy, "_handshake", hs)
    st = {"ssh": {"disabled_algorithms": {"ciphers": ["3des-cbc"]}}}
    new = sshlegacy.probe(Device("NEW", "192.0.2.1", "juniper"), st)
    assert new["status"] == "atual" and new["legacy"] == [] and calls == [("NEW", True)]
    old = sshlegacy.probe(Device("OLD", "192.0.2.2", "huawei"), st)
    assert old["status"] == "sha1" and any("sha1" in r for r in old["legacy"])
    assert calls[-2:] == [("OLD", True), ("OLD", False)]
    down = sshlegacy.probe(Device("DOWN", "192.0.2.3", "huawei"), st)
    assert down["status"] == "erro" and calls[-1] == ("DOWN", True)        # timeout não tenta de novo


def test_scan_records_and_keeps_unreachable(tmp_path, monkeypatch):
    from noc_toolkit.core import sshlegacy
    hs, _ = _fake_handshake({"OLD"}, down={"DOWN"})
    monkeypatch.setattr(sshlegacy, "_handshake", hs)
    st = {"general": {"state_dir": str(tmp_path)}, "ssh": {}}
    sshlegacy.SshAlgos(tmp_path).record([_r("DOWN", "192.0.2.3", {"kex": "diffie-hellman-group1-sha1"},
                                            ["kex diffie-hellman-group1-sha1"])], module="bgp")
    seen = []
    res = sshlegacy.scan([Device("OLD", "192.0.2.2", "huawei"), Device("NEW", "192.0.2.1", "juniper"),
                          Device("DOWN", "192.0.2.3", "huawei")], st, workers=2, progress=lambda n, t: seen.append(t))
    assert res["sha1"] == ["OLD"] and res["atual"] == ["NEW"] and res["erro"] == ["DOWN"] and seen == [3, 3, 3]
    d = sshlegacy.SshAlgos(tmp_path).load()
    assert d["OLD"]["module"] == "verificação" and d["OLD"]["legacy"] and d["NEW"]["legacy"] == []
    assert d["DOWN"]["module"] == "bgp"                       # sem resposta: fica o que a coleta registrou


def test_cli_ssh_sha1(inst, monkeypatch, capsys):
    root, _ = inst
    from noc_toolkit import cli
    from noc_toolkit.core import sshlegacy
    import yaml
    names = [d["name"] for d in yaml.safe_load((root / "inventory" / "devices.yaml").read_text())["devices"]]
    hs, _ = _fake_handshake({names[0]})
    monkeypatch.setattr(sshlegacy, "_handshake", hs)
    monkeypatch.chdir(root)
    rc = cli.main(["ssh-sha1", "-d", names[0], "-d", names[1]])
    out = capsys.readouterr().out
    assert rc == 2 and f"SHA-1  {names[0]}" in out and "1 precisam de SHA-1, 1 com algoritmos atuais" in out
    assert names[0] in sshlegacy.SshAlgos(root / "state").load()


def test_panel_verify_now(inst, monkeypatch):
    root, app = inst
    from noc_toolkit.core import sshlegacy
    import yaml
    names = [d["name"] for d in yaml.safe_load((root / "inventory" / "devices.yaml").read_text())["devices"]]
    hs, _ = _fake_handshake({names[0]})
    monkeypatch.setattr(sshlegacy, "_handshake", hs)
    c = login(app)
    r = c.post("/equipamentos/ssh-sha1", data={"csrf": tok(c.get("/equipamentos/ssh-sha1")), "action": "verificar"})
    assert r.status_code == 302
    html = c.get("/equipamentos/ssh-sha1").get_data(as_text=True)
    assert "Última verificação" in html and names[0] in html and 'http-equiv="refresh"' not in html
    from noc_toolkit.core import audit
    rows, _ = audit.read(root / "logs")
    assert "ssh-sha1-verificacao" in {x["action"] for x in rows}


# a thread do servidor paramiko às vezes reclama do socket fechado no encerramento (ruído do teste, não do toolkit)
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_kex_name_survives_after_handshake():
    """O paramiko zera o kex_engine ao fim da troca de chaves: sem o gancho, o kex sumia dos relatórios."""
    import socket
    import threading

    import paramiko

    from noc_toolkit.core.sshinfo import install_kex_hook, legacy_reasons, transport_info
    install_kex_hook()
    a, b = socket.socketpair()
    srv = paramiko.Transport(b)
    srv.add_server_key(paramiko.RSAKey.generate(1024))
    th = threading.Thread(target=lambda: srv.start_server(server=paramiko.ServerInterface()), daemon=True)
    th.start()
    cli = paramiko.Transport(a, disabled_algorithms={"kex": ["curve25519-sha256", "curve25519-sha256@libssh.org",
                                                             "ecdh-sha2-nistp256", "ecdh-sha2-nistp384",
                                                             "ecdh-sha2-nistp521", "diffie-hellman-group16-sha512",
                                                             "diffie-hellman-group-exchange-sha256"]})
    try:
        cli.start_client(timeout=10)
        info = transport_info(cli)
        assert cli.kex_engine is None and info["kex"] == "diffie-hellman-group14-sha256"
        assert legacy_reasons(info) == []
    finally:
        cli.close()                      # o servidor vê o EOF e encerra a própria thread
        srv.join(timeout=5)
        th.join(timeout=5)
        srv.close()
        a.close()
        b.close()
