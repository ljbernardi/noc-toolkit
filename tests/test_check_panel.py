"""scripts/check_panel.sh contra um /etc falso (PHP-FPM, nginx) e uma instalação falsa."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_panel.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash não instalado")


def run(tmp: Path, ini: str, pool: str = "", sock: str | None = None, user: str = "www-data",
        config: str | None = None, site: bool = True):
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
    if site:
        (sites / "noc").write_text(f"server {{ root {inst}/web; location ~ \\.php$ {{ fastcgi_pass unix:{s}; }} }}\n")
    if config is not None:
        (inst / "web" / "config.php").write_text(config)
    env = dict(os.environ, PHP_ETC=str(tmp / "php"), NGINX_SITES=str(sites), PHP_RUN=str(tmp / "run"))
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
            'echo "AVISO: não consegui ler /x/.env (Permission denied); seguindo sem ele" >&2; '
            'echo "AVISO: outra coisa" >&2; '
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
        assert "relatório executivo gerado como" in out and "AVISO: sem log em arquivo" not in out
        assert "OK     " in out and "não grava o log em arquivo — esperado" in out
        assert "não lê o .env — esperado" in out and "AVISO  executivo como" in out and "outra coisa" in out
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


needs_php = pytest.mark.skipif(shutil.which("php") is None, reason="php-cli não instalado")


@needs_php
def test_snap_wrapper_and_reports_fallback(tmp_path):
    wrapper = tmp_path / "chromium-browser"     # como o /usr/bin/chromium-browser do Ubuntu
    wrapper.write_text('#!/bin/sh\nexec /snap/bin/chromium "$@"\n')
    wrapper.chmod(0o755)
    r = run(tmp_path, "disable_functions =\n", user="nobody-x",
            config=f"<?php return ['pdf_browser' => '{wrapper}', 'reports_dir' => '/opt/nao-existe/reports'];\n")
    # a saída inteira na mensagem: se falhar na CI de novo, dá para ver o que o script leu
    assert f"{wrapper} é o Chromium snap" in r.stdout and "google-chrome-stable_current_amd64.deb" in r.stdout, r.stdout
    assert "reports_dir do web/config.php (/opt/nao-existe/reports) não existe — o painel usa" in r.stdout, r.stdout
    assert "pasta de relatórios não existe" not in r.stdout, r.stdout


def test_cfg_get_ignores_php_warnings(tmp_path):
    """Avisos do PHP (extensão, JIT, opcache) não podem virar parte do valor lido do web/config.php."""
    fake = tmp_path / "bin"
    fake.mkdir()
    real = shutil.which("php")
    if not real:
        pytest.skip("php-cli não instalado")
    (fake / "php").write_text(f'#!/bin/sh\ncase " $* " in *" -n "*) ;; *) echo "PHP Warning: JIT is incompatible";; esac\n'
                              f'exec {real} "$@"\n')
    (fake / "php").chmod(0o755)
    wrapper = tmp_path / "chromium-browser"
    wrapper.write_text('#!/bin/sh\nexec /snap/bin/chromium "$@"\n')
    wrapper.chmod(0o755)
    old = os.environ["PATH"]
    os.environ["PATH"] = f"{fake}:{old}"
    try:
        r = run(tmp_path, "disable_functions =\n", user="nobody-x", config=f"<?php return ['pdf_browser' => '{wrapper}'];\n")
    finally:
        os.environ["PATH"] = old
    assert f"{wrapper} é o Chromium snap" in r.stdout, r.stdout


def test_reports_missing_hint(tmp_path):
    inst = tmp_path / "inst"
    r = run(tmp_path, "disable_functions =\n", user="nobody-x")
    shutil.rmtree(inst / "reports")
    r = subprocess.run(["bash", str(SCRIPT), "--dir", str(inst), "--user", "nobody-x"], capture_output=True, text=True,
                       env=dict(os.environ, PHP_ETC=str(tmp_path / "php"), NGINX_SITES=str(tmp_path / "sites"),
                                PHP_RUN=str(tmp_path / "run")))
    assert f"mkdir -p {inst}/reports" in r.stdout and "general.output_dir" in r.stdout


def test_nginx_php_version_mismatch_and_missing_site(tmp_path):
    r = run(tmp_path, "disable_functions =\n", sock="/run/php/php8.5-fpm.sock", user="nobody-x")
    assert "usa o PHP 8.5 (/run/php/php8.5-fpm.sock), mas o PHP-FPM instalado é 8.4" in r.stdout
    assert f"fastcgi_pass unix:{tmp_path}/run/php8.4-fpm.sock;" in r.stdout and r.returncode == 1
    r2 = run(tmp_path / "b", "disable_functions =\n", site=False, user="nobody-x")
    inst = tmp_path / "b" / "inst"
    assert f"s#/opt/noc-toolkit/web#{inst}/web#" in r2.stdout and "php8.4-fpm.sock" in r2.stdout
    assert "sudo nginx -t" in r2.stdout


def test_versionless_socket_follows_php_upgrade(tmp_path):
    """php-fpm.sock (link do Debian/Ubuntu para a versão em uso): é o indicado e mostra para qual versão aponta."""
    import socket
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    with socket.socket(socket.AF_UNIX) as srv:
        srv.bind(str(run_dir / "php8.6-fpm.sock"))
        (run_dir / "php-fpm.sock").symlink_to(run_dir / "php8.6-fpm.sock")
        ok = run(tmp_path, "disable_functions =\n", sock=str(run_dir / "php-fpm.sock"), user="nobody-x")
        assert f"→ {run_dir}/php-fpm.sock (php8.6-fpm.sock)" in ok.stdout, ok.stdout
        # site preso ao 8.4, já removido, com /etc/php/8.4 ainda no disco
        env = dict(os.environ, PHP_ETC=str(tmp_path / "php"), NGINX_SITES=str(tmp_path / "sites"), PHP_RUN=str(run_dir))
        site = tmp_path / "sites" / "noc"
        site.write_text(site.read_text().replace("run/php-fpm.sock", "run/php8.4-fpm.sock"))
        old = subprocess.run(["bash", str(SCRIPT), "--dir", str(tmp_path / "inst"), "--user", "nobody-x"], env=env,
                             capture_output=True, text=True, timeout=120)
        assert old.returncode == 1 and "php8.4-fpm.sock, que não existe" in old.stdout
        assert f"troque para: fastcgi_pass unix:{run_dir}/php-fpm.sock;" in old.stdout


def test_pdf_prefers_deb_over_snap(tmp_path, monkeypatch):
    from noc_toolkit.core import pdf
    monkeypatch.setattr(pdf, "EXTRA_PATHS", ())
    snap = tmp_path / "chromium-browser"
    snap.write_text('#!/bin/sh\nexec /snap/bin/chromium "$@"\n')
    deb = tmp_path / "google-chrome"
    deb.write_bytes(b"\x7fELF" + b"\0" * 100)
    for f in (snap, deb):
        f.chmod(0o755)
    monkeypatch.setattr(pdf, "BROWSERS", ("chromium-browser", "google-chrome"))
    monkeypatch.setenv("PATH", str(tmp_path))
    assert pdf.is_snap(str(snap)) and not pdf.is_snap(str(deb))
    assert pdf.find_browser({}) == str(deb)
    deb.unlink()
    assert pdf.find_browser({}) == str(snap)       # só o snap: usa (fora do PHP-FPM pode funcionar)
