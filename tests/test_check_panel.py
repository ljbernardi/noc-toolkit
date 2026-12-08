"""scripts/check_panel.sh contra um /etc falso (PHP-FPM, nginx) e uma instalação falsa."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_panel.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash não instalado")


def run(tmp: Path, ini: str, pool: str = "", sock: str | None = None, user: str = "www-data"):
    php = tmp / "php" / "8.4" / "fpm"
    (php / "pool.d").mkdir(parents=True)
    (php / "php.ini").write_text(ini)
    (php / "pool.d" / "www.conf").write_text(pool)
    inst = tmp / "inst"
    (inst / "web").mkdir(parents=True)
    (inst / "reports").mkdir()
    (inst / "reports" / "bgp_health_20261208_101010.html").write_text("x")
    sites = tmp / "sites"
    sites.mkdir()
    s = sock or str(tmp / "nao-existe.sock")
    (sites / "noc").write_text(f"server {{ root {inst}/web; location ~ \\.php$ {{ fastcgi_pass unix:{s}; }} }}\n")
    env = dict(os.environ, PHP_ETC=str(tmp / "php"), NGINX_SITES=str(sites))
    return subprocess.run(["bash", str(SCRIPT), "--dir", str(inst), "--user", user], env=env, capture_output=True, text=True,
                          timeout=120)


def test_proc_open_blocked_and_bad_socket(tmp_path):
    r = run(tmp_path, "disable_functions = exec,proc_open,system\n", "php_admin_value[open_basedir] = /var/www\n")
    assert r.returncode == 1
    assert "proc_open está em disable_functions" in r.stdout
    assert "open_basedir=/var/www" in r.stdout
    assert "nao-existe.sock, que não existe" in r.stdout
    assert "sem web/config.php" in r.stdout


def test_ok(tmp_path):
    import socket
    sock = tmp_path / "fpm.sock"
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(sock))
    try:
        import getpass
        r = run(tmp_path, "disable_functions = pcntl_alarm\n", sock=str(sock), user=getpass.getuser())
    finally:
        srv.close()
    assert "proc_open liberado" in r.stdout and f"→ {sock}" in r.stdout
    # o teste do Chromium depende do ambiente (navegador instalado/sandbox); o resto não pode ter erro
    assert not [ln for ln in r.stdout.splitlines() if ln.strip().startswith("ERRO") and "Chromium" not in ln], r.stdout
