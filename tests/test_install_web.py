"""scripts/install_web.sh: serviço systemd, site do nginx e primeiro admin, contra um /etc falso."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash não instalado")


def setup(base: Path, owner: str | None = None) -> tuple[Path, dict]:
    inst = base / "opt" / "sistemas" / "noc-toolkit"
    (inst / "web").mkdir(parents=True)
    (inst / "scripts").mkdir()
    for f in ("web/noc-toolkit-web.service.example", "web/nginx-web.conf.example", "web/nginx-web-https.conf.example",
              "web/nginx-web-dual.conf.example",
              "scripts/install_web.sh"):
        shutil.copy2(ROOT / f, inst / f)
    venv = inst / ".venv" / "bin"
    venv.mkdir(parents=True)
    os.symlink(shutil.which("python3"), venv / "python")
    (venv / "noc-toolkit").write_text('#!/bin/sh\n[ "$1 $2" = "web-user list" ] && echo "Nenhum usuário. Crie o '
                                      'primeiro"; exit 0\n')
    (venv / "noc-toolkit").chmod(0o755)
    for d in ("systemd", "avail", "sites", "bin"):
        (base / d).mkdir()
    (base / "sites" / "default").write_text("server { listen 80 default_server; }\n")
    (base / "sites" / "noc-toolkit").write_text(f"server {{\n    listen 80;\n    root {inst}/web;\n}}\n")      # painel PHP antigo
    for name, body in (("nginx", "exit 0"), ("systemctl", 'echo "stub systemctl $*"; [ "$1" = is-active ] && exit 3; exit 0')):
        (base / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (base / "bin" / name).chmod(0o755)
    env = dict(os.environ, SYSTEMD_DIR=str(base / "systemd"), NGINX_AVAIL=str(base / "avail"),
               NGINX_SITES=str(base / "sites"), PATH=f"{base / 'bin'}:{os.environ['PATH']}", HEALTH_TRIES="1")
    if owner:
        for p in [base, *base.rglob("*")]:
            if not p.is_symlink():
                shutil.chown(p, owner, None)
        for p in [base, base / "opt", base / "opt" / "sistemas"]:
            p.chmod(0o755)
    return inst, env


def go(inst, env, *args):
    return subprocess.run(["bash", str(inst / "scripts" / "install_web.sh"), *args], env=env, capture_output=True,
                          text=True, timeout=120, stdin=subprocess.DEVNULL)


def test_dry_run(tmp_path):
    inst, env = setup(tmp_path)
    r = go(inst, env, "--dry-run", "-n", "172.16.1.11", "--port", "8090")
    out = r.stdout
    assert r.returncode == 0, r.stderr
    assert "SIMULAÇÃO" in out and f"WorkingDirectory={inst}" in out and "porta 8090" in out
    assert "server_name 172.16.1.11 → 127.0.0.1:8090" in out and "web-user add admin --role admin" in out
    assert "painel PHP antigo" in out and "(sem terminal para perguntar: pulei — use -y)" in out
    assert not list((tmp_path / "systemd").iterdir()) and not list((tmp_path / "avail").iterdir())


def test_tls_validation(tmp_path):
    inst, env = setup(tmp_path)
    r = go(inst, env, "--dry-run", "--tls-cert", "/x.crt")
    assert r.returncode == 2 and "juntos" in r.stderr
    r = go(inst, env, "--dry-run", "--tls-cert", "rel.crt", "--tls-key", "/k")
    assert r.returncode == 2 and "absoluto" in r.stderr
    r = go(inst, env, "--dry-run", "--tls-cert", "/a b.crt", "--tls-key", "/k")
    assert r.returncode == 2 and "não aceito" in r.stderr
    r = go(inst, env, "--dry-run", "--allow-http")
    assert r.returncode == 2 and "--allow-http" in r.stderr


def test_broken_link_reported(tmp_path):
    inst, env = setup(tmp_path)
    link = tmp_path / "sites" / "antigo"
    link.symlink_to(tmp_path / "avail" / "sumiu")
    r = go(inst, env, "--dry-run", "-y", "-n", "painel.teste")
    assert r.returncode == 0 and f"link quebrado: {link}" in r.stdout and f"+ rm -f {link}" in r.stdout
    assert link.is_symlink()                       # simulação não remove


def test_validation(tmp_path):
    inst, env = setup(tmp_path)
    assert go(inst, env, "--dry-run", "--port", "80a").returncode == 2
    assert go(inst, env, "--dry-run", "--admin", "Admin!").returncode == 2
    r = subprocess.run(["bash", str(ROOT / "scripts" / "install_web.sh"), "--dry-run", "--dir", str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "não parece a instalação" in r.stderr
    if os.geteuid() != 0:
        assert "Rode como root" in go(inst, env).stderr


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="precisa de root")
def test_real_run_as_root():
    if subprocess.run(["id", "nobody"], capture_output=True).returncode != 0:
        pytest.skip("sem usuário nobody")
    base = Path(tempfile.mkdtemp(dir="/tmp"))
    try:
        inst, env = setup(base, owner="nobody")
        r = go(inst, env, "-n", "painel.teste", "-y", "--port", "8091")
        unit = (base / "systemd" / "noc-toolkit-web.service").read_text()
        assert "User=nobody" in unit and f"WorkingDirectory={inst}" in unit
        assert f"ExecStart={inst}/.venv/bin/noc-toolkit web --host 127.0.0.1 --port 8091" in unit
        site = (base / "avail" / "noc-toolkit-web").read_text()
        assert "server_name painel.teste;" in site and "proxy_pass http://127.0.0.1:8091;" in site
        assert os.path.islink(base / "sites" / "noc-toolkit-web")
        assert not (base / "sites" / "noc-toolkit").exists() and not (base / "sites" / "default").exists()
        assert "stub systemctl enable --now noc-toolkit-web.service" in r.stdout
        assert "stub systemctl reload-or-restart nginx" in r.stdout and "não respondeu" in r.stdout
        r2 = go(inst, env, "-n", "painel.teste", "--port", "8091")
        assert "já está assim" in r2.stdout and "daemon-reload" not in r2.stdout
        r3 = go(inst, env, "-n", "outro", "--port", "8091")
        assert "já existe com outro conteúdo" in r3.stdout
        assert "AVISO: site sem HTTPS" in r.stdout
        # com HTTPS: 80 só redireciona, 443 com o certificado informado
        crt, key = base / "c.crt", base / "c.key"
        crt.write_text("x")
        key.write_text("y")
        r4 = go(inst, env, "-n", "painel.teste", "--port", "8091", "--force", "-y", "--tls-cert", str(crt),
                "--tls-key", str(key))
        site = (base / "avail" / "noc-toolkit-web").read_text()
        assert r4.returncode == 0, r4.stderr
        assert "return 301 https://$host$request_uri;" in site and "listen 443 ssl;" in site
        assert f"ssl_certificate     {crt};" in site and f"ssl_certificate_key {key};" in site
        assert site.count("server_name painel.teste;") == 2 and "proxy_pass http://127.0.0.1:8091;" in site
        assert "AVISO: site sem HTTPS" not in r4.stdout
        # HTTP e HTTPS juntos: sem redirecionar e sem HSTS; link quebrado de outro site é removido
        broken = base / "sites" / "antigo"
        broken.symlink_to(base / "avail" / "sumiu")
        r5 = go(inst, env, "-n", "painel.teste", "--port", "8091", "--force", "-y", "--tls-cert", str(crt),
                "--tls-key", str(key), "--allow-http")
        site = (base / "avail" / "noc-toolkit-web").read_text()
        assert r5.returncode == 0 and "return 301" not in site
        assert "listen 80;" in site and "listen 443 ssl;" in site and f"ssl_certificate     {crt};" in site
        assert "proxy_hide_header Strict-Transport-Security;" in site and "server_name painel.teste;" in site
        assert not broken.is_symlink() and "AVISO: --allow-http" in r5.stdout
        # nginx -t com erro: mostra o motivo
        (base / "bin" / "nginx").write_text("#!/bin/sh\necho 'nginx: [emerg] motivo' >&2; exit 1\n")
        r6 = go(inst, env, "-n", "painel.teste", "--port", "8091", "-y")
        assert "[emerg] motivo" in r6.stdout and not (base / "sites" / "noc-toolkit-web").is_symlink()
    finally:
        shutil.rmtree(base, ignore_errors=True)
