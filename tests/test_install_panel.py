"""scripts/install_panel.sh contra um /etc falso (PHP-FPM, nginx) e uma instalação falsa."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install_panel.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash não instalado")


def setup(tmp: Path) -> tuple[Path, dict]:
    (tmp / "php" / "8.5" / "fpm" / "pool.d").mkdir(parents=True)
    (tmp / "php" / "8.5" / "fpm" / "php.ini").write_text("")
    for d in ("avail", "sites", "bin"):
        (tmp / d).mkdir()
    (tmp / "sites" / "default").write_text("")
    inst = tmp / "opt" / "sistemas" / "noc-toolkit"
    (inst / "web").mkdir(parents=True)
    (inst / "scripts").mkdir()
    for f in ("web/index.php", "web/config.example.php", "web/nginx.conf.example", "scripts/check_panel.sh",
              "scripts/install_panel.sh", *(f"web/{p.name}" for p in (ROOT / "web").glob("panel_*.php"))):
        shutil.copy2(ROOT / f, inst / f)
    (inst / "state").mkdir()
    (inst / "state" / "events.jsonl").write_text("{}\n")
    for name, body in (("nginx", "exit 0"), ("systemctl", 'echo "stub systemctl $*"')):
        (tmp / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp / "bin" / name).chmod(0o755)
    env = dict(os.environ, PHP_ETC=str(tmp / "php"), NGINX_AVAIL=str(tmp / "avail"), NGINX_SITES=str(tmp / "sites"),
               PHP_RUN=str(tmp / "run"), PATH=f"{tmp / 'bin'}:{os.environ['PATH']}")
    return inst, env


def go(inst: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(inst / "scripts" / "install_panel.sh"), *args], env=env, capture_output=True,
                          text=True, timeout=120, stdin=subprocess.DEVNULL)


def test_dry_run_changes_nothing(tmp_path):
    inst, env = setup(tmp_path)
    r = go(inst, env, "--dry-run", "-n", "painel.teste")
    out = r.stdout
    assert r.returncode == 0, r.stderr
    assert "SIMULAÇÃO" in out and f"+ mkdir -p {inst}/reports" in out
    assert f"+ cp {inst}/web/config.example.php {inst}/web/config.php" in out
    assert f"root {inst}/web, server_name painel.teste, php8.5-fpm.sock" in out
    assert "general.output_dir:" in out and "check_panel.sh --dir" in out
    assert not (inst / "reports").exists() and not (inst / "web" / "config.php").exists()
    assert not list((tmp_path / "avail").iterdir())


def test_versionless_socket_preferred(tmp_path):
    """Com o php-fpm.sock (Debian/Ubuntu), o site não fica preso à versão do PHP instalada."""
    import socket
    inst, env = setup(tmp_path)
    (tmp_path / "run").mkdir()
    with socket.socket(socket.AF_UNIX) as srv:
        srv.bind(str(tmp_path / "run" / "php-fpm.sock"))
        out = go(inst, env, "--dry-run", "-n", "painel.teste").stdout
    assert "server_name painel.teste, php-fpm.sock" in out and "php8.5-fpm.sock" not in out


def test_requires_root_and_install(tmp_path):
    inst, env = setup(tmp_path)
    if os.geteuid() != 0:
        r = go(inst, env)
        assert r.returncode == 2 and "Rode como root" in r.stderr
    r2 = subprocess.run(["bash", str(SCRIPT), "--dry-run", "--dir", str(tmp_path / "nada")], capture_output=True,
                        text=True)
    assert r2.returncode == 2 and "web/index.php não existe" in r2.stderr


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() != 0, reason="precisa de root")
def test_real_run_as_root(tmp_path):
    inst, env = setup(tmp_path)
    if subprocess.run(["id", "www-data"], capture_output=True).returncode != 0:
        pytest.skip("sem usuário www-data")
    r = go(inst, env, "-n", "painel.teste")
    site = (tmp_path / "avail" / "noc-toolkit").read_text()
    assert f"root {inst}/web;" in site and "server_name painel.teste;" in site
    assert f"unix:{tmp_path}/run/php8.5-fpm.sock;" in site
    assert os.path.islink(tmp_path / "sites" / "noc-toolkit") and (tmp_path / "sites" / "default").exists()
    assert "stub systemctl reload nginx" in r.stdout
    rep = inst / "reports"
    assert rep.is_dir() and rep.stat().st_mode & 0o2000 and rep.group() == "www-data"   # setgid (ACL muda a máscara)
    st = inst / "state"
    assert st.group() == "www-data" and st.stat().st_mode & 0o2000
    ev = st / "events.jsonl"
    assert ev.group() == "www-data" and oct(ev.stat().st_mode)[-3:] == "640"
    assert "state_group: www-data" in r.stdout
    assert (inst / "web" / "config.php").is_file()
    assert "7. Conferência" in r.stdout and "Painel web —" in r.stdout
    # segunda vez: o site existente não é sobrescrito
    (tmp_path / "sites" / "noc-toolkit").unlink()
    (tmp_path / "sites" / "noc-toolkit").symlink_to(tmp_path / "avail" / "noc-toolkit")
    r2 = go(inst, env)
    assert "já aponta para" in r2.stdout and "OK: já existe (não alterado)" in r2.stdout
    assert "no grupo www-data com setgid" in r2.stdout


def test_identity_step(tmp_path):
    inst, env = setup(tmp_path)
    (inst / "config").mkdir()
    (inst / "config" / "settings.yaml").write_text("general:\n  organization: \"\"\n  department: CGR\n  logo: config/l.png\n")
    (inst / "config" / "l.png").write_bytes(b"\x89PNG")
    tk = inst / ".venv" / "bin" / "noc-toolkit"
    tk.parent.mkdir(parents=True)
    tk.write_text("#!/bin/sh\necho \"identity $*\"\n")
    tk.chmod(0o755)
    out = go(inst, env, "--dry-run").stdout
    assert "general.organization está vazio — depois: noc-toolkit identity" in out      # sem terminal: não pergunta
    out = go(inst, env, "--dry-run", "--org", "Provedor Z", "--dept", "NOC").stdout
    assert f"-- env -C {inst} {tk} identity -o Provedor Z -d NOC" in out
    (inst / "config" / "settings.yaml").write_text("general:\n  organization: 'Provedor Z'  # x\n  department: NOC\n")
    assert "OK: identificação: Provedor Z · NOC" in go(inst, env, "--dry-run").stdout
