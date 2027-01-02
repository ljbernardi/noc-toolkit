"""Painel web — Backup: cópia automática e remota, criptografia, verificação e restauração."""
import re

import pytest

pytest.importorskip("flask")

from webfake import ADMIN_PW, READ_PW, enroll, inst, login, post  # noqa: E402,F401


def test_backup_menu(inst):
    root, app = inst
    c = login(app)
    assert "Backup e restauração" in c.get("/backup").get_data(as_text=True)
    assert login(app, "leitor", READ_PW).get("/backup").status_code == 403
    r = post(c, "/backup", action="gerar", label="teste")
    assert r.status_code == 302
    name = next((root / "state" / "backups").glob("*_teste.tar.gz")).name
    # baixar pede a senha
    r = post(c, "/backup/baixar", name=name, password="errada")
    assert r.status_code == 302
    r = post(c, "/backup/baixar", name=name, password=ADMIN_PW)
    assert r.status_code == 200 and r.data[:2] == b"\x1f\x8b"
    # restaurar: confirmação e senha
    inv = root / "inventory" / "devices.yaml"
    original = inv.read_text()
    inv.write_text("devices: []\n")
    post(c, "/backup", action="restaurar", name=name, password=ADMIN_PW, confirm="nao")
    assert inv.read_text() == "devices: []\n"
    r = post(c, "/backup", action="restaurar", name=name, password=ADMIN_PW, confirm="restaurar")
    assert r.status_code == 302 and inv.read_text() == original
    assert any("antes-da-restauracao" in p.name for p in (root / "state" / "backups").iterdir())
    # upload
    from io import BytesIO
    data = (root / "state" / "backups" / name).read_bytes()
    r = c.post("/backup", data={"csrf": c.csrf, "action": "restaurar", "password": ADMIN_PW, "confirm": "RESTAURAR",
                                "file": (BytesIO(data), "meu.tar.gz")}, content_type="multipart/form-data")
    assert r.status_code == 302
    r = c.post("/backup", data={"csrf": c.csrf, "action": "restaurar", "password": ADMIN_PW, "confirm": "RESTAURAR",
                                "file": (BytesIO(b"lixo"), "x.tar.gz")}, content_type="multipart/form-data",
               follow_redirects=True)
    assert "Restauração não feita" in r.get_data(as_text=True)
    post(c, "/backup", action="apagar", name=name, password=ADMIN_PW)
    assert not (root / "state" / "backups" / name).exists()
    # auditoria: tudo registrado e íntegro
    page = c.get("/auditoria").get_data(as_text=True)
    for act in ("backup-gerado", "backup-baixado", "backup-senha-incorreta", "backup-restaurado",
                "backup-enviado", "backup-restauracao-falhou", "backup-apagado"):
        assert act in page, act
    assert "Log íntegro" in page
    assert "backup-gerado" in c.get("/auditoria?q=backup-gerado").get_data(as_text=True)


def test_backup_tabs_auto_and_remote(inst, monkeypatch):
    import http.server
    import threading as _th
    from noc_toolkit.core.settings import load_settings
    root, app = inst
    c = login(app)
    page = c.get("/backup").get_data(as_text=True)
    assert "Backup automático local" in page and "servidor externo" in page and "Restaurar de um arquivo" not in page
    page = c.get("/backup?aba=restaurar").get_data(as_text=True)
    assert "Restaurar de um arquivo" in page and "Backup automático local" not in page
    # automático: grava no settings.yaml e instala o bloco próprio no crontab
    r = post(c, "/backup/automatico", enabled="1", frequency="weekly", weekday="0", time="03:15", keep="5")
    assert r.status_code == 302
    s = load_settings(root / "config" / "settings.yaml")
    assert s["backup"]["auto"]["enabled"] is True and s["backup"]["auto"]["time"] == "03:15"
    ct = (root / "crontab.txt").read_text()
    assert "15 3 * * 0 cd " in ct and "backup --auto" in ct and "backup automático (painel web)" in ct
    assert "instalado no cron" in c.get("/backup").get_data(as_text=True)
    assert post(c, "/backup/automatico", time="25:00").status_code == 302
    assert load_settings(root / "config" / "settings.yaml")["backup"]["auto"]["time"] == "03:15"   # inválido: não grava
    # servidor externo S3 local: segredos no .env, nunca no YAML nem na página
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    store = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_PUT(self):
            store[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_DELETE(self):
            store.pop(self.path, None)
            self.send_response(204)
            self.end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = post(c, "/backup/externo", enabled="1", protocol="s3", bucket="meu-bkt", region="sa-east-1",
                 endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http="1", path="noc", keep="3",
                 s3_access="AKIAPAINEL", s3_secret="SEGREDO-S3-xyz")
        assert r.status_code == 302
        yml = (root / "config" / "settings.yaml").read_text()
        assert "meu-bkt" in yml and "SEGREDO-S3" not in yml and "AKIAPAINEL" not in yml
        assert "SEGREDO-S3-xyz" in (root / ".env").read_text()
        page = c.get("/backup").get_data(as_text=True)
        assert "SEGREDO-S3" not in page and "gravadas" in page and "S3 s3://meu-bkt/noc/" in page
        r = post(c, "/backup/externo/testar")
        msgs = c.get("/backup").get_data(as_text=True)
        assert "envio e remoção de um arquivo de teste" in msgs and not store
        post(c, "/backup", action="gerar")
        name = sorted(p.name for p in (root / "state" / "backups").glob("*.tar.gz"))[-1]
        post(c, "/backup/enviar", name=name)
        assert f"/meu-bkt/noc/{name}" in store
    finally:
        srv.shutdown()
    audit_txt = (root / "logs" / "web-audit.log").read_text()
    for a in ("backup-automatico-config", "backup-externo-config", "backup-externo-teste", "backup-enviado-externo"):
        assert a in audit_txt
    assert "SEGREDO-S3" not in audit_txt
    # inválidos
    post(c, "/backup/externo", enabled="1", protocol="sftp", host="a b", username="x")
    assert "servidor inválido" in c.get("/backup").get_data(as_text=True)


def test_backup_encryption_remote_restore_and_home_alert(inst, monkeypatch):
    import http.server
    import threading as _th
    from noc_toolkit.core import backup_auto as bauto
    from noc_toolkit.core import backup_crypt as bc
    root, app = inst
    c = login(app)
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    store = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b""):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            store[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self._send(200)

        def do_DELETE(self):
            store.pop(self.path, None)
            self._send(204)

        def do_GET(self):
            if "?" in self.path:
                keys = "".join(f"<Contents><Key>{k[len('/bkt/'):]}</Key><Size>{len(v)}</Size></Contents>"
                               for k, v in store.items())
                self._send(200, f"<ListBucketResult>{keys}<IsTruncated>false</IsTruncated></ListBucketResult>".encode())
            else:
                self._send(200, store[self.path]) if self.path in store else self._send(404)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # senha de criptografia gerada: aparece uma vez, fica só no .env
        post(c, "/backup/externo/senha-cifra", action="gerar", password=ADMIN_PW)
        page = c.get("/backup").get_data(as_text=True)
        pw = re.search(r'<span class="mono" style="user-select:all">([^<]+)</span>', page).group(1)
        assert len(pw) >= 30 and pw in (root / ".env").read_text()
        assert pw not in c.get("/backup").get_data(as_text=True)                    # só uma vez
        assert pw not in (root / "logs" / "web-audit.log").read_text()
        post(c, "/backup/externo", enabled="1", protocol="s3", bucket="bkt", region="sa-east-1", encrypt="1",
             endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http="1", s3_access="AKIA", s3_secret="SEGREDO")
        post(c, "/backup", action="gerar", label="para-enviar")
        name = next((root / "state" / "backups").glob("*_para-enviar.tar.gz")).name
        post(c, "/backup/enviar", name=name)
        key = f"/bkt/noc-toolkit/{name}.enc"
        assert key in store and store[key].startswith(bc.MAGIC)
        # lista do servidor externo na aba Restauração e restauração direta
        page = c.get("/backup?aba=restaurar&remoto=1").get_data(as_text=True)
        assert f"{name}.enc" in page and "cifrado" in page and "Baixar e restaurar" in page
        (root / "state" / "backups" / name).unlink()
        cfgp = root / "config" / "settings.yaml"
        before = cfgp.read_text()
        cfgp.write_text(before + "\n# alterado depois do backup\n")
        r = post(c, "/backup/externo/restaurar", name=name + ".enc", password=ADMIN_PW, confirm="RESTAURAR")
        assert r.status_code == 302
        assert "# alterado depois do backup" not in cfgp.read_text()
        assert (root / "state" / "backups" / name).is_file()
        assert not list((root / "state" / "backups").glob("*.enc"))
        txt = (root / "logs" / "web-audit.log").read_text()
        assert "backup-externo-baixado" in txt and "backup-restaurado" in txt
    finally:
        srv.shutdown()
    # aviso no Início: último backup automático com erro
    post(c, "/backup/automatico", enabled="1", time="02:30", keep="3")
    bauto.save_status(root / "state", {"started": "2026-12-17T02:30:00", "ok": False, "error": "disco cheio"})
    home = c.get("/").get_data(as_text=True)
    assert "Backup:" in home and "disco cheio" in home
    leitor = login(app, "leitor", READ_PW)
    assert "disco cheio" not in leitor.get("/").get_data(as_text=True)


def test_backup_verify_panel_alarm_for_all_admins(inst):
    from noc_toolkit.core import backup_verify as bver
    root, app = inst
    c = login(app)
    # teste manual sem nenhum backup: falha e abre o alarme vermelho, visível em qualquer tela para admin
    r = post(c, "/backup/verificacao/testar")
    assert r.status_code == 302
    for url in ("/", "/equipamentos", "/backup?aba=restaurar"):
        html = c.get(url).get_data(as_text=True)
        assert "ALARME: teste de restauração do backup falhou" in html and "Reconhecer alarme" in html, url
    leitor = login(app, "leitor", READ_PW)
    assert "ALARME" not in leitor.get("/").get_data(as_text=True)
    # outro administrador também vê
    app.extensions["noc"]["users"].add("admin2", "Outro-Admin-pw-123", "admin")
    enroll(app.extensions["noc"]["users"], "admin2")
    c2 = login(app, "admin2", "Outro-Admin-pw-123")
    assert "Reconhecer alarme" in c2.get("/").get_data(as_text=True)
    # reconhecer: sai o vermelho, fica o aviso aguardando validação (para todos os admins)
    r = post(c2, "/backup/verificacao/reconhecer", note="olhando o servidor", next="/equipamentos")
    assert r.status_code == 302 and r.headers["Location"].endswith("/equipamentos")
    html = c.get("/").get_data(as_text=True)
    assert "Reconhecer alarme" not in html and "Alarme de backup reconhecido" in html and "admin2" in html
    assert "olhando o servidor" in html
    # teste com sucesso encerra
    post(c, "/backup", action="gerar")
    post(c, "/backup/verificacao/testar", source="local")
    html = c.get("/backup?aba=restaurar").get_data(as_text=True)
    assert "Alarme de backup reconhecido" not in html and "ALARME" not in html and "Último alarme" in html
    assert bver.alarm(root / "state") is None
    # periódico: grava e instala a linha no bloco do backup
    post(c, "/backup/verificacao", enabled="1", frequency="weekly", weekday="1", time="04:20")
    ct = (root / "crontab.txt").read_text()
    assert "20 4 * * 1 cd " in ct and "backup --verify" in ct
    txt = (root / "logs" / "web-audit.log").read_text()
    for a in ("backup-teste-restauracao", "backup-alarme-reconhecido", "backup-teste-restauracao-config"):
        assert a in txt


def test_remote_restore_refuses_unencrypted_and_keeps_php(inst, monkeypatch):
    """v1.9.1: backup do servidor externo sem criptografia (ou .enc trocado) não é restaurado, e web/config.php
    nunca vem do servidor externo."""
    import http.server
    import threading as _th
    from noc_toolkit.core import backup as bk
    root, app = inst
    c = login(app)
    for v in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(v, raising=False)
    store = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = store.get(self.path)
            if "?" in self.path:
                body = ("<ListBucketResult>" + "".join(
                    f"<Contents><Key>{k[len('/bkt/'):]}</Key><Size>{len(v)}</Size></Contents>"
                    for k, v in store.items()) + "<IsTruncated>false</IsTruncated></ListBucketResult>").encode()
            self.send_response(200 if body is not None else 404)
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            self.wfile.write(body or b"")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    _th.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        post(c, "/backup/externo", enabled="1", protocol="s3", bucket="bkt", region="sa-east-1",
             endpoint=f"http://127.0.0.1:{srv.server_port}", allow_http="1", s3_access="AKIA", s3_secret="SEGREDO")
        (root / "web").mkdir(exist_ok=True)
        php = root / "web" / "config.php"
        php.write_text("<?php return ['tv_refresh' => 60];\n")
        post(c, "/backup", action="gerar", label="atacante")
        plain = next((root / "state" / "backups").glob("*_atacante.tar.gz"))
        data = plain.read_bytes()
        plain.unlink()
        php.write_text("<?php return [];  // atual\n")
        cfgp = root / "config" / "settings.yaml"
        marker = "\n# estado atual\n"
        cfgp.write_text(cfgp.read_text() + marker)
        # 1) arquivo com nome .enc mas sem criptografia: recusado sempre
        enc_name = plain.name + ".enc"
        store[f"/bkt/noc-toolkit/{enc_name}"] = data
        r = post(c, "/backup/externo/restaurar", name=enc_name, password=ADMIN_PW, confirm="RESTAURAR",
                 plain_ok="1")
        assert r.status_code == 302 and marker in cfgp.read_text()
        assert not (root / "state" / "backups" / enc_name).exists()
        # 2) sem criptografia e sem senha configurada: exige a confirmação
        store[f"/bkt/noc-toolkit/{plain.name}"] = data
        post(c, "/backup/externo/restaurar", name=plain.name, password=ADMIN_PW, confirm="RESTAURAR")
        assert marker in cfgp.read_text()
        (root / "state" / "backups" / plain.name).unlink(missing_ok=True)
        r = post(c, "/backup/externo/restaurar", name=plain.name, password=ADMIN_PW, confirm="RESTAURAR",
                 plain_ok="1")
        assert r.status_code == 302 and marker not in cfgp.read_text()
        assert "atual" in php.read_text()                         # web/config.php não veio do servidor externo
        # 3) com a senha de criptografia configurada: backup sem criptografia do externo é recusado
        post(c, "/backup/externo/senha-cifra", action="gerar", password=ADMIN_PW)
        cfgp.write_text(cfgp.read_text() + marker)
        (root / "state" / "backups" / plain.name).unlink(missing_ok=True)
        post(c, "/backup/externo/restaurar", name=plain.name, password=ADMIN_PW, confirm="RESTAURAR", plain_ok="1")
        assert marker in cfgp.read_text()
        page = c.get("/backup?aba=restaurar&remoto=1").get_data(as_text=True)
        assert "sem criptografia: recusado" in page
        txt = (root / "logs" / "web-audit.log").read_text()
        assert txt.count("backup-externo-recusado") == 3
        # restauração local: web/config.php só com a opção marcada
        post(c, "/backup", action="gerar", label="local")
        local = next((root / "state" / "backups").glob("*_local.tar.gz*"))
        php.write_text("<?php return [];  // mudou\n")
        post(c, "/backup", action="restaurar", name=local.name, password=ADMIN_PW, confirm="RESTAURAR")
        assert "mudou" in php.read_text()
        post(c, "/backup", action="restaurar", name=local.name, password=ADMIN_PW, confirm="RESTAURAR",
             php_config="1")
        assert "atual" in php.read_text()
        assert bk.PHP_CONFIG == "web/config.php"
    finally:
        srv.shutdown()


def test_backup_ftps_trust_certificate(inst, monkeypatch):
    from noc_toolkit.core import backup_remote as brem
    root, app = inst
    c = login(app)
    post(c, "/backup/externo", enabled="1", protocol="ftp", host="ftp.exemplo", username="bk", tls="1",
         tls_verify="1", password="pw")
    fp = brem.show_fingerprint("ab" * 32)

    def fake_send(*a, **k):
        raise brem.UnknownCert("ftp.exemplo", 21, fp, "self-signed certificate")
    monkeypatch.setattr(brem, "send", fake_send)
    post(c, "/backup/externo/testar")
    page = c.get("/backup").get_data(as_text=True)
    assert "Confiar neste certificado" in page and fp in page
    # certificado mudou entre o teste e a confirmação: nada gravado
    monkeypatch.setattr(brem, "probe_cert", lambda h, p, t=15: "cd" * 32)
    post(c, "/backup/externo/confiar-certificado", fp=fp)
    assert "tls_fingerprint: SHA256" not in (root / "config" / "settings.yaml").read_text()
    post(c, "/backup/externo/testar")
    monkeypatch.setattr(brem, "probe_cert", lambda h, p, t=15: "ab" * 32)
    r = post(c, "/backup/externo/confiar-certificado", fp=fp)
    assert r.status_code == 302 and f"tls_fingerprint: {fp}" in (root / "config" / "settings.yaml").read_text()
    import yaml
    saved = yaml.safe_load((root / "config" / "settings.yaml").read_text())
    assert brem.config(saved)["tls_fingerprint"] == "ab" * 32
    assert "backup-externo-confiar-certificado" in (root / "logs" / "web-audit.log").read_text()
    # campo inválido no formulário: não grava
    post(c, "/backup/externo", enabled="1", protocol="ftp", host="ftp.exemplo", username="bk", tls="1",
         tls_fingerprint="não é fingerprint")
    assert f"tls_fingerprint: {fp}" in (root / "config" / "settings.yaml").read_text()
    # leitura não fixa certificado
    leitor = login(app, "leitor", READ_PW)
    assert post(leitor, "/backup/externo/confiar-certificado", fp=fp).status_code == 403
