"""Fase 3 de segurança: CSP dos relatórios por hash, auditoria assinada, locks fora do /tmp, corpo sem tamanho,
favicon SVG isolado, .env atômico, algoritmos SHA-1 por equipamento e o painel PHP fechado por padrão."""
import hashlib
import json
import re
import threading
from pathlib import Path

import pytest
from webfake import inst, login  # noqa: F401

from noc_toolkit.core import audit
from noc_toolkit.web import report_csp

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------------- 10. CSP
def test_report_csp_has_no_unsafe_inline_and_covers_templates():
    from noc_toolkit.web.common import REPORT_CSP, REPORT_CSP_PANEL
    for csp in (REPORT_CSP, REPORT_CSP_PANEL):
        script = re.search(r"script-src ([^;]+)", csp).group(1)
        assert "unsafe-inline" not in script and "'sha256-" in script
    hist = set(report_csp.HISTORY.read_text().split())
    # todo <script> dos modelos atuais precisa estar no histórico (senão os relatórios desta versão sumiriam dele
    # quando o modelo mudar): rode scripts/report_script_hashes.py
    assert report_csp.template_hashes() <= hist


def test_injected_script_is_not_allowed():
    allowed = set(report_csp.allowed())
    evil = report_csp.script_hash("fetch('/x?'+document.body.dataset.csrf)")
    assert evil not in allowed


# ------------------------------------------------------------------------------------------------- 11. auditoria
def test_audit_hmac_detects_rewritten_chain(tmp_path):
    for i in range(3):
        audit.write(tmp_path, "ana", "1.1.1.1", "acao", f"alvo{i}")
    assert (tmp_path / audit.KEY_FILE).stat().st_mode & 0o777 == 0o600
    rows, chk = audit.read(tmp_path)
    assert chk["ok"] and chk["signed"] == 3 and chk["key"]
    # quem só tem o arquivo reescreve a 2ª linha e refaz a corrente inteira de forma coerente: o HMAC denuncia
    lines = (tmp_path / audit.FILE).read_text().splitlines()
    recs = [json.loads(x) for x in lines]
    recs[1]["target"] = "alterado"
    out, prev = [], None
    for r in recs:
        r["prev"] = hashlib.sha256(prev.encode()).hexdigest() if prev else audit.GENESIS
        line = json.dumps(r, ensure_ascii=False)
        out.append(line)
        prev = line
    (tmp_path / audit.FILE).write_text("\n".join(out) + "\n")
    rows, chk = audit.read(tmp_path)
    assert not chk["ok"] and chk["broken_at"] is None and chk["bad_mac_at"] == 2


def test_audit_key_never_in_backup(tmp_path):
    from noc_toolkit.core import backup as bk
    root = tmp_path / "i"
    (root / "config").mkdir(parents=True)
    (root / "config" / "settings.yaml").write_text("general: {}\n")
    logs = root / "logs"
    audit.write(logs, "a", "", "x")
    f = bk.create(root, root / "state", logs, None, "t")
    import tarfile
    with tarfile.open(f) as t:
        assert not [n for n in t.getnames() if "audit.key" in n]


def test_audit_syslog(monkeypatch, tmp_path):
    sent = []
    import syslog
    monkeypatch.setattr(syslog, "syslog", lambda prio, msg: sent.append(msg))
    monkeypatch.setattr(syslog, "openlog", lambda *a: None)
    audit.configure({"general": {"audit_syslog": True}})
    try:
        audit.write(tmp_path, "ana", "", "teste-syslog")
    finally:
        audit.configure({})
    assert sent and json.loads(sent[0])["action"] == "teste-syslog"


# ------------------------------------------------------------------------------------------------- 12. locks
def test_no_tmp_locks_in_generated_cron():
    from noc_toolkit.core import backup_auto, backup_verify
    from noc_toolkit.core.schedule import crontab, parse_jobs
    jobs = parse_jobs({"jobs": [{"name": "x", "modules": ["system"], "at": "01:00", "tags": ["a"]}]}, ["system"])
    text = crontab(jobs, Path("/opt/x"), "nt", Path("/opt/x/config/schedule.yaml"), lock_dir=Path("/opt/x/st/locks"))
    text += backup_auto.cron_block(backup_auto.config({"backup": {"auto": {"enabled": True}}}), Path("/opt/x"), "nt",
                                   "l", lock_dir=Path("/opt/x/st/locks"))
    text += backup_verify.cron_line(backup_verify.config({"backup": {"verify": {"enabled": True}}}), Path("/opt/x"),
                                    "nt", "l", lock_dir=Path("/opt/x/st/locks"))
    assert "/tmp" not in text and text.count("mkdir -p /opt/x/st/locks && flock -n /opt/x/st/locks/") == 3
    php = (ROOT / "web" / "panel_pdf.php").read_text()
    assert "sys_get_temp_dir() . '/noc-toolkit-pdf.lock'" not in php and "private_tmp()" in php


# ------------------------------------------------------------------------------------------------- 15.
def test_chunked_body_rejected(inst):
    _, app = inst
    c = login(app)
    r = c.post("/preferencias/tema", headers={"Transfer-Encoding": "chunked"}, data=b"csrf=x")
    assert r.status_code in (411, 400)


def test_svg_favicon_is_sandboxed(inst, monkeypatch):
    import noc_toolkit.web.routes.layout as A
    _, app = inst
    svg = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciLz4="
    monkeypatch.setattr(A, "identity", lambda s, with_logo=False: {"favicon": svg, "logo": svg, "header": "",
                                                                  "organization": ""})
    r = app.test_client().get("/favicon.ico")
    assert r.mimetype == "image/svg+xml" and "sandbox" in r.headers["Content-Security-Policy"]


# ------------------------------------------------------------------------------------------------- 16. .env
def test_envfile_concurrent_writes_keep_all(tmp_path):
    from noc_toolkit.web import envfile
    env = tmp_path / ".env"
    env.write_text("A='1'\n")
    env.chmod(0o600)

    def put(i):
        envfile.set_var(env, f"V{i}", f"valor-{i}")
    ts = [threading.Thread(target=put, args=(i,)) for i in range(20)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    names = envfile.defined(env)
    assert {f"V{i}" for i in range(20)} | {"A"} <= names
    assert env.stat().st_mode & 0o777 == 0o600 and not list(tmp_path.glob(".*.tmp"))
    envfile.set_var(env, "V3", None)
    assert "V3" not in envfile.defined(env)


# ------------------------------------------------------------------------------------------------- 17. SHA-1
def test_legacy_ssh_per_device():
    from noc_toolkit.core.connection import LEGACY_SHA1, legacy_disabled
    from noc_toolkit.core.models import Device
    old = Device("SW-OLD", "192.0.2.1", "huawei", vars={"legacy_ssh": True})
    new = Device("CORE", "192.0.2.2", "huawei")
    assert legacy_disabled({}, new) is None                                   # padrão: compatível (como antes)
    off = {"legacy_algorithms": False, "disabled_algorithms": {"ciphers": ["3des-cbc"]}}
    d = legacy_disabled(off, new)
    assert set(LEGACY_SHA1["kex"]) <= set(d["kex"]) and d["ciphers"] == ["3des-cbc"]
    assert legacy_disabled(off, old) == {"ciphers": ["3des-cbc"]}            # exceção por equipamento
    assert legacy_disabled({"legacy_algorithms": True},
                           Device("X", "192.0.2.3", "huawei", vars={"legacy_ssh": False}))["kex"]


# ------------------------------------------------------------------------------------------------- 18. PHP
def test_mode_a_nginx_restricted_and_generators_off():
    conf = (ROOT / "web" / "nginx.conf.example").read_text()
    assert re.search(r"^\s*deny all;", conf, re.M) and re.search(r"^\s*allow 10\.0\.0\.0/8;", conf, re.M)
    cfg = (ROOT / "web" / "config.example.php").read_text()
    assert "'pdf_generate' => false" in cfg and "'exec_generate' => false" in cfg
