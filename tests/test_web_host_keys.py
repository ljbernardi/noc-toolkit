"""Painel web — Host keys."""

import pytest

pytest.importorskip("flask")

from webfake import ADMIN_PW, HK_STARTED, READ_PW, inst, login, post  # noqa: E402,F401


def test_hostkeys_page_alert_accept_and_triggers(inst, monkeypatch):
    root, app = inst
    c = login(app)
    from noc_toolkit.core import hostkeys as hk
    from noc_toolkit.core.inventory import load_inventory
    import paramiko
    dev = load_inventory(root / "inventory" / "devices.yaml")[0]
    page = c.get("/host-keys").get_data(as_text=True)
    assert "Nenhuma troca de host key pendente" in page and "Sem host key gravada" in page
    # alerta vindo da coleta
    old, new = paramiko.ECDSAKey.generate(), paramiko.ECDSAKey.generate()
    hk.record_mismatch(root / "state", dev, new, old)
    home = c.get("/").get_data(as_text=True)
    assert "Host key SSH trocada em 1 equipamento" in home
    assert "Host key SSH trocada" in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)
    page = c.get("/host-keys").get_data(as_text=True)
    fp = hk.fingerprints(new.get_name(), new.get_base64())["sha256"]
    assert dev.name in page and fp in page and "Trocar no known_hosts" in page
    assert "Trocar no known_hosts" not in login(app, "leitor", READ_PW).get("/host-keys").get_data(as_text=True)
    assert login(app, "leitor", READ_PW).post("/host-keys", data={"action": "verificar"}).status_code in (400, 403)
    # senha errada
    post(c, "/host-keys", action="aceitar", name=dev.name, b64=new.get_base64(), password="errada")
    assert hk.alerts(root / "state")
    # aceitar: o equipamento (simulado) mostra a chave nova
    kh = root / "kh"
    monkeypatch.setattr(hk, "scan", lambda *a, **k: new)
    monkeypatch.setattr(hk, "known_hosts_files", lambda cfg: [kh])
    monkeypatch.setattr(hk, "target_file", lambda cfg: kh)
    kh.write_text(f"{dev.host} {old.get_name()} {old.get_base64()}\nOUTRO ssh-ed25519 AAAA\n")
    r = post(c, "/host-keys", action="aceitar", name=dev.name, b64=new.get_base64(), password=ADMIN_PW)
    assert r.status_code == 302 and not hk.alerts(root / "state")
    txt = kh.read_text()
    assert new.get_base64() in txt and old.get_base64() not in txt and "OUTRO ssh-ed25519 AAAA" in txt
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"action": "hostkey-trocada"' in log and '"action": "hostkey-senha-incorreta"' in log
    # verificar manualmente → tarefa hostkeys scan (admin)
    HK_STARTED.clear()
    post(c, "/host-keys", action="verificar")
    assert HK_STARTED == [["hostkeys", "scan"]]
    # importação dispara a busca só dos importados
    from io import BytesIO
    HK_STARTED.clear()
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (BytesIO(
        b"OLT-HK-01 10.40.0.1 huawei_olt olt Matriz 22\n"), "eq.txt")}, content_type="multipart/form-data")
    import re as _re
    token = _re.search(r'name="token" value="([^"]+)"', r.get_data(as_text=True)).group(1)
    post(c, "/equipamentos/importar", token=token, fname="eq.txt", apply="1")
    assert HK_STARTED == [["hostkeys", "scan", "-d", "OLT-HK-01"]]
    # restauração dispara a de todos
    HK_STARTED.clear()
    post(c, "/backup", action="gerar")
    name = next((root / "state" / "backups").glob("*.tar.gz")).name
    post(c, "/backup", action="restaurar", name=name, password=ADMIN_PW, confirm="RESTAURAR")
    assert HK_STARTED == [["hostkeys", "scan"]]
