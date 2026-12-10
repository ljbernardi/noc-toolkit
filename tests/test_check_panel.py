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


def _toolkit(inst: Path, fail: bool = False) -> None:
    exe = inst / ".venv" / "bin" / "noc-toolkit"
    exe.parent.mkdir(parents=True)
    body = ('echo "AVISO: sem log em arquivo (logs/noc-toolkit.log: Permission denied)" >&2; '
            + ('echo "PermissionError: [Errno 13] Permission denied: \'/x/state/events.jsonl\'" >&2; exit 1' if fail else
               'for a in "$@"; do [ "$p" = "-o" ] && o="$a"; p="$a"; done; echo "<h1>x</h1>" > "$o/executivo_quedas_1-2_3.html"'))
    exe.write_text("#!/bin/sh\n" + body + "\n")
    exe.chmod(0o755)
    (inst / "state").mkdir()
    (inst / "state" / "events.jsonl").write_text("{}\n")
    (inst / "config").mkdir()
    (inst / "config" / "settings.yaml").write_text("general: {}\n")


def _run_with_toolkit(tmp_path, fail=False):
    import getpass
    orig = run.__globals__["run"]
    inst = tmp_path / "inst"
    # cria a instalação antes (run() cria inst/web e inst/reports)
    (inst / "web").mkdir(parents=True)
    (inst / "reports").mkdir()
    _toolkit(inst, fail)
    import shutil as sh
    sh.rmtree(inst / "web")
    sh.rmtree(inst / "reports")
    return orig(tmp_path, "disable_functions =\n", user=getpass.getuser())


def test_exec_button_generates_as_web_user(tmp_path):
    r = _run_with_toolkit(tmp_path)
    out = r.stdout
    assert "lê " in out and "state/events.jsonl" in out and "config/settings.yaml" in out
    if os.geteuid() == 0:
        assert "relatório executivo gerado como" in out and "AVISO: sem log em arquivo" in out
    else:
        assert "rode como root para testar a geração" in out
    assert "grava em" in out and "entra na lista" in out
    assert not list(Path("/tmp").glob("tmp*/executivo_quedas_*"))


def test_exec_button_failure_and_missing_toolkit(tmp_path):
    if os.geteuid() == 0:
        r = _run_with_toolkit(tmp_path, fail=True)
        assert r.returncode == 1 and "o executivo não foi gerado como" in r.stdout
        assert "Permission denied: '/x/state/events.jsonl'" in r.stdout
    r2 = run(tmp_path / "b", "disable_functions =\n")
    assert "noc-toolkit não encontrado em" in r2.stdout and "não aparece" in r2.stdout
