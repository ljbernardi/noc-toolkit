"""Correções da 1.28.0: cada teste reproduz o problema encontrado na revisão da 1.27.0."""
import gzip
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.core import audit, backup, eventlog, executive, jumphost  # noqa: E402
from noc_toolkit.web import envfile  # noqa: E402
from test_web import ADMIN_PW, READ_PW, inst, login, post, tok  # noqa: E402,F401

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------- .env
@pytest.mark.parametrize("pw", ["simples", "ab\\cd", "abc\\", "a\\\\b", "x${HOME}y", "${", "${A:-b}", "$HOME", "it's", "it's\\", "a\\'b",
                                "#abc ", 'as"pas', "á'é\u2028z", "\\", "'", "a\\\\"])
def test_env_guarda_qualquer_senha(tmp_path, pw):
    from dotenv import dotenv_values
    p = tmp_path / ".env"
    envfile.set_var(p, "NOC_A", pw)
    envfile.set_var(p, "NOC_B", "ok")
    envfile.set_var(p, "NOC_A", pw)
    for interpolate in (True, False) if "${" not in pw else (True,):
        assert dict(dotenv_values(p, interpolate=interpolate)) == {"NOC_A": pw, "NOC_B": "ok"}


def test_env_conserta_linha_de_versao_antiga(tmp_path):
    from dotenv import dotenv_values
    p = tmp_path / ".env"
    p.write_text("# meu\nNOC_A='termina\\'\nNOC_B='ok'\nNOC_C='fim\\\\'\n")
    assert "NOC_B" not in dotenv_values(p) and envfile.needs_repair(p)
    envfile.set_var(p, None, None)
    assert dotenv_values(p) == {"NOC_A": "termina\\", "NOC_B": "ok", "NOC_C": "fim\\"} and p.read_text().startswith("# meu\n")
    assert not envfile.needs_repair(p)


# ---------------------------------------------------------------------------- auditoria
def test_auditoria_nao_quebra_com_separador_unicode(inst):  # noqa: F811
    root, app = inst
    c = app.test_client()
    for name in ("a\u2028b", "c\x85d", "e\u2029f", "normal"):
        c.post("/login", data={"csrf": tok(c.get("/login")), "user": name, "password": "x"})
    rows, check = audit.read(root / "logs")
    assert check["ok"] and [r["user"] for r in rows][-4:] == ["a\u2028b", "c\x85d", "e\u2029f", "normal"]


def test_auditoria_aceita_corrente_gravada_ate_a_127_e_acusa_alteracao(tmp_path):
    audit.write(tmp_path, "x\u2028y", "1.1.1.1", "a")
    p = tmp_path / audit.FILE
    line = p.read_text(encoding="utf-8").rstrip("\n")
    rec = {"ts": "t", "user": "z", "ip": "", "action": "b", "target": "", "prev": audit._h(line.splitlines()[-1])}
    rec["mac"] = audit._mac(audit._key(tmp_path, False), rec)
    p.write_text(line + "\n" + json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
    audit.write(tmp_path, "w", "", "c")
    assert audit.read(tmp_path)[1]["ok"]
    p.write_text(p.read_text(encoding="utf-8").replace('"x\u2028', '"q\u2028'), encoding="utf-8")
    assert not audit.read(tmp_path)[1]["ok"]


# ---------------------------------------------------------------------------- usuários e grupos
def test_usuarios_pede_a_senha_de_quem_altera(inst):  # noqa: F811
    _, app = inst
    users = app.extensions["noc"]["users"]
    c = login(app)
    for data in ({}, {"my_password": "errada"}):
        post(c, "/usuarios/2fa-desativar", name="admin", **data)
        post(c, "/usuarios/senha", name="admin", password="Nova-Senha-999", confirm="Nova-Senha-999", **data)
    assert users.get("admin")["totp_enabled"] and users.verify("admin", ADMIN_PW)
    app.extensions["noc"]["throttle"].ok("re:admin|127.0.0.1", "reg:admin")
    c = login(app)
    post(c, "/usuarios/novo", name="intruso", role="admin", password="Nova-Senha-999", confirm="Nova-Senha-999")
    post(c, "/usuarios/perfil", name="leitor", role="admin")
    assert users.get("intruso") is None and users.get("leitor")["role"] == "leitura"
    post(c, "/usuarios/perfil", name="leitor", role="admin", my_password=ADMIN_PW)
    assert users.get("leitor")["role"] == "admin"


def test_apagar_grupo_nao_libera_os_modulos(inst):  # noqa: F811
    _, app = inst
    users = app.extensions["noc"]["users"]
    c = login(app)
    post(c, "/grupos", name="so-bgp", perm_bgp="ver")
    post(c, "/grupos", name="so-gpon", perm_gpon="ver")
    post(c, "/usuarios/grupos", name="leitor", groups="so-bgp")
    post(c, "/grupos", name="so-bgp", action="apagar")
    assert users.get("leitor")["groups"] == ["so-bgp"] and "único grupo de leitor" in c.get("/grupos").get_data(as_text=True)
    users.set_user_groups("leitor", ["so-bgp", "so-gpon"])
    post(c, "/grupos", name="so-bgp", action="apagar")
    assert users.get("leitor")["groups"] == ["so-gpon"] and users.permissions(users.get("leitor"), ["bgp", "gpon"])["bgp"] == "nenhum"


@pytest.mark.parametrize("pelo_painel", [True, False])
def test_conta_recriada_nao_aceita_cookie_da_anterior(inst, pelo_painel):  # noqa: F811
    root, app = inst
    users = app.extensions["noc"]["users"]
    old = login(app, "leitor", READ_PW)
    assert old.get("/").status_code == 200
    if pelo_painel:
        post(login(app), "/usuarios/apagar", name="leitor")
        assert '"leitor"' not in (root / "state" / "web_sessions.json").read_text()
    else:
        users.delete("leitor")                             # noc-toolkit web-user: não passa pelo registro de sessões
    users.add("leitor", "Pessoa-Nova-777", "admin")
    assert old.get("/usuarios").status_code == 302


# ---------------------------------------------------------------------------- restauração, upload e nginx
def test_restauracao_so_aceita_o_nome_exato_do_config_php(tmp_path):
    def make(files):
        man = {"app": "noc-toolkit", "files": {n: {"sha256": sha256(d).hexdigest(), "size": len(d)} for n, d in files.items()}}
        p = tmp_path / "b.tar.gz"
        with tarfile.open(p, "w:gz") as t:
            for n, d in {"MANIFEST.json": json.dumps(man).encode(), **files}.items():
                ti = tarfile.TarInfo(n)
                ti.size = len(d)
                t.addfile(ti, io.BytesIO(d))
        return p
    for bad in ("web/config.phpx.php", "web/config.php.d/shell.php", ".envrc"):
        with pytest.raises(backup.BackupError):
            backup.inspect(make({bad: b"x"}))
    assert backup.inspect(make({"web/config.php": b"x", ".env": b"A=1", "config/settings.yaml": b""}))


def test_porta_de_entrada_do_upload_de_backup(inst):  # noqa: F811
    _, app = inst
    assert app.test_client().get("/backup/permitido").status_code == 401
    assert login(app, "leitor", READ_PW).get("/backup/permitido").status_code == 403
    assert login(app).get("/backup/permitido").status_code == 204
    for f in ("nginx-web", "nginx-web-https", "nginx-web-dual"):
        conf = (ROOT / "web" / f"{f}.conf.example").read_text(encoding="utf-8")
        assert conf.index("auth_request /backup/permitido;") < conf.index("client_max_body_size 1g;") and "internal;" in conf
        assert conf.count("client_max_body_size 1g;") == 2       # sem o limite na consulta, o nginx responde 500 ao envio grande


def test_painel_php_sem_login_nao_libera_cgnat():
    assert not re.search(r"^\s*allow 100\.64", (ROOT / "web" / "nginx.conf.example").read_text(encoding="utf-8"), re.M)


# ---------------------------------------------------------------------------- relatórios
def test_coletas_no_mesmo_segundo_nao_se_sobrescrevem(tmp_path):
    from noc_toolkit.core.report import claim
    when, got, go = datetime(2027, 1, 2, 6, 0, 0), [], threading.Barrier(8)

    def one(i):
        go.wait()
        with claim(lambda t: tmp_path / f"bgp_health_{t:%Y%m%d_%H%M%S}.html", when) as t:
            p = tmp_path / f"bgp_health_{t:%Y%m%d_%H%M%S}.html"
            time.sleep(0.01)
            p.write_text(str(i))
            got.append(p)
    ths = [threading.Thread(target=one, args=(i,)) for i in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert len(set(got)) == 8 and len(list(tmp_path.iterdir())) == 8       # nem reserva esquecida


def test_cli_ao_mesmo_tempo_gera_um_relatorio_por_coleta(tmp_path):
    cmd = [sys.executable, "-m", "noc_toolkit", "system", "--demo", "-q", "--json", "-o", str(tmp_path)]
    ps = [subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(3)]
    assert all(p.wait(120) in (0, 1, 2) for p in ps)
    html = {p.stem for p in tmp_path.glob("system_health_*.html")}
    assert len(html) == 3 and html == {p.stem for p in tmp_path.glob("system_health_*.json")}


def test_tela_da_coleta_acha_o_relatorio_em_qualquer_idioma(inst):  # noqa: F811
    root, app = inst
    name = "bgp_health_20270101_080000.html"
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / name).write_text("<h1>x</h1>")
    jm = app.extensions["noc"]["jobs"]
    c = login(app)
    for i, label in enumerate(("Relatório", "Report")):
        jid = f"20270101-080000-00000{i}"
        (jm.dir / f"{jid}.json").write_text(json.dumps({"id": jid, "label": "BGP", "args": ["bgp"], "user": "admin", "status": "ok",
                                                        "started": "2027-01-01T08:00:00", "finished": None, "exit": 0}))
        (jm.dir / f"{jid}.log").write_text(f"\n{label}: {root}/reports/{name}\nErro: /etc/passwd\n")
        page = c.get(f"/coletas/{jid}").get_data(as_text=True)
        assert f"/relatorios/{name}" in page and "/relatorios/passwd" not in page


def test_js_fica_em_cache_ate_mudar(inst):  # noqa: F811
    _, app = inst
    c = login(app)
    url = re.search(r'src="(/static/app\.js[^"]+)"', c.get("/").get_data(as_text=True))[1].replace("&amp;", "&")
    r = c.get(url)
    assert "immutable" in r.headers["Cache-Control"] and "no-store" not in r.headers["Cache-Control"]
    assert c.get("/static/app.js?l=en").headers["Cache-Control"] == "no-cache" and c.get("/").headers["Cache-Control"] == "no-store"
    assert c.get(url, headers={"If-None-Match": r.headers["ETag"]}).status_code == 304


# ---------------------------------------------------------------------------- jump host
@pytest.fixture()
def jumps(monkeypatch):
    calls = []

    class Conn:
        def get_transport(self):
            return self

        def is_active(self):
            return True

        def close(self):
            pass

    def connect(spec, settings, env=None):
        calls.append(spec.name)
        if spec.name == "morto":
            time.sleep(0.5)
            raise jumphost.JumpHostError("fora do ar")
        return Conn()
    jumphost.close_all()
    monkeypatch.setattr(jumphost, "_connect", connect)
    yield {"jump_hosts": {"morto": {"host": "10.0.0.1"}, "bom": {"host": "10.0.0.2"}}}, calls
    jumphost.close_all()


def test_jump_host_fora_do_ar_nao_segura_os_outros(jumps):
    cfg, calls = jumps
    took = {"morto": [], "bom": []}
    t0 = time.monotonic()

    def go(name):
        try:
            jumphost.client(name, cfg)
        except jumphost.JumpHostError as exc:
            assert "fora do ar" in str(exc)
        took[name].append(time.monotonic() - t0)
    ths = [threading.Thread(target=go, args=("morto" if i % 2 else "bom",)) for i in range(20)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert max(took["bom"]) < 0.4 and max(took["morto"]) < 2        # antes: 10 × 0,5 s, com todos na mesma fila
    assert calls.count("morto") == 1 and calls.count("bom") == 1
    jumphost.close_all()                                            # teste no painel: tenta de novo na hora
    with pytest.raises(jumphost.JumpHostError):
        jumphost.client("morto", cfg)
    assert calls.count("morto") == 2


def test_known_hosts_so_e_relido_quando_muda(tmp_path, monkeypatch):
    import paramiko
    monkeypatch.setenv("HOME", str(tmp_path))
    kh, cfg = tmp_path / "kh", {"known_hosts_file": str(tmp_path / "kh")}
    key = paramiko.ECDSAKey.generate()
    jumphost.save_known_host(cfg, "10.0.0.1", 22, key)
    first = jumphost._host_keys(cfg)
    assert first.lookup("10.0.0.1") and jumphost._host_keys(cfg) is first
    jumphost.save_known_host(cfg, "10.0.0.2", 22, key)
    assert jumphost._host_keys(cfg).lookup("10.0.0.2")
    kh.unlink()
    assert jumphost._host_keys(cfg).lookup("10.0.0.1") is None


# ---------------------------------------------------------------------------- histórico
def _write(path, events):
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")


def test_executivo_igual_lendo_so_o_periodo(tmp_path):
    until = date(2026, 12, 30)
    events = sorted(executive.demo_events(until, 60), key=lambda e: e["ts"])
    _write(tmp_path / "events.jsonl", events)
    for days in (1, 7, 14):
        since = until - timedelta(days=days - 1)
        some = executive.load_events(tmp_path / "events.jsonl", since - timedelta(days=days + 1))
        assert len(some) < len(events)
        assert executive.build(some, since, until) == executive.build(events, since, until)


def test_historico_antigo_vai_para_o_arquivo_do_mes(tmp_path):
    p = tmp_path / "events.jsonl"
    day = [date(2024, 1, 1) + timedelta(days=i) for i in range(900)]
    events = [{"ts": f"{d}T06:00:00", "module": "bgp", "device": "PE-1", "type": "caiu", "subject": "x", "count": 1} for d in day]
    _write(p, events)
    os.chmod(p, 0o640)
    today = day[-1]
    assert eventlog.archive_old(p, 0, today) == 0 and eventlog.archive_old(p, 890, today) == 0      # desligado; menos de um mês
    before = p.read_bytes()
    n = eventlog.archive_old(p, 400, today)
    assert n == 499 and len(eventlog.load(p)) == 401 and p.stat().st_mode & 0o777 == 0o640
    since = day[100]
    assert [e["ts"] for e in eventlog.load(p, since)] == [e["ts"] for e in events[100:]]
    assert eventlog.load(p, day[600]) == events[600:]
    # interrompido depois de gravar os meses e antes de encolher o arquivo: não duplica
    p.write_bytes(before)
    assert [e["ts"] for e in eventlog.load(p, since)] == [e["ts"] for e in events[100:]]
    eventlog.archive_old(p, 400, today)
    with gzip.open(tmp_path / eventlog.FOLDER / "2024-02.jsonl.gz") as fh:
        assert len(fh.readlines()) == 29
    (tmp_path / eventlog.FOLDER / "2024-03.jsonl.gz").write_bytes(b"lixo")
    assert len(eventlog.load(p, day[0])) == 900 - 31


# ---------------------------------------------------------------------------- release
def test_update_sh_confere_so_o_que_baixa():
    sh = (ROOT / "scripts" / "build_release.sh").read_text(encoding="utf-8")
    assert "sha256sum ./*.whl ./*.tar.gz > SHA256SUMS)" in sh
    for f in ("ci.yml", "release.yml"):
        assert "check_update.sh" in (ROOT / ".github" / "workflows" / f).read_text(encoding="utf-8")


def test_release_quem_publica_nao_instala_nada_e_actions_por_hash():
    import yaml
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    assert jobs["permissions"] == {"contents": "read"} and "permissions" not in jobs["jobs"]["build"]
    assert "pip" not in json.dumps(jobs["jobs"]["publish"]) and jobs["jobs"]["publish"]["permissions"]["contents"] == "write"
    for f in (ROOT / ".github" / "workflows").glob("*.yml"):
        for use in re.findall(r"uses: (\S+)", f.read_text(encoding="utf-8")):
            assert re.search(r"@[0-9a-f]{40}$", use), (f.name, use)
