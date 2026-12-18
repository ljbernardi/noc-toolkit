"""A release automática (.github/workflows/release.yml) depende destas garantias."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)


def test_version_same_in_all_files():
    vs = rn.versions()
    assert len(set(vs.values())) == 1 and all(vs.values()), vs


def test_current_version_has_notes():
    v = next(iter(rn.versions().values()))
    text = rn.notes(v)
    assert f"v{v}" in text and len(text) > 200


def test_changelog_section_extraction():
    body = rn.changelog_section("0.15.0")
    assert body.startswith("### Adicionado") and "[0.14.0]" not in body and not body.endswith("---")
    assert rn.changelog_section("9.9.9") is None


def test_notes_have_install_section():
    v = next(iter(rn.versions().values()))
    text = rn.notes(v)
    assert f"noc_toolkit-{v}-py3-none-any.whl" in text and f"noc-toolkit-{v}-arquivos.tar.gz" in text
    assert f"gh release download v{v}" in text and "sha256sum -c SHA256SUMS" in text and "scripts/update.sh" in text


def test_build_script_packs_support_files():
    sh = (ROOT / "scripts" / "build_release.sh").read_text(encoding="utf-8")
    for f in ("config/settings.example.yaml", "inventory/devices.example.yaml", "web/index.php", ".env.example",
              "scripts/update.sh"):
        assert f in sh and (ROOT / f).exists(), f
    assert "SHA256SUMS" in sh and "--demo" in sh


def test_update_script_never_touches_user_files():
    import subprocess
    sh = (ROOT / "scripts" / "update.sh").read_text(encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(ROOT / "scripts" / "update.sh")]).returncode == 0
    assert "sha256sum -c" in sh and ".git" in sh and "--force" in sh
    # o tar.gz que o update.sh espalha na instalação não pode conter arquivos do usuário
    build = (ROOT / "scripts" / "build_release.sh").read_text(encoding="utf-8")
    for user_file in ("config/settings.yaml", "inventory/devices.yaml", "web/config.php", " .env "):
        assert user_file not in build, user_file


def test_lock_pins_exact_versions_and_release_uses_it():
    """requirements.lock: tudo com ==, paramiko travado antes do 5 (que removeu SHA-1) e usado em build/update/CI."""
    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    pins = [ln.split(";")[0].strip() for ln in lock.splitlines() if ln.strip() and not ln.startswith("#")]
    assert pins and all("==" in p for p in pins), pins
    names = {p.split("==")[0].lower().replace("_", "-") for p in pins}
    assert {"netmiko", "paramiko", "jinja2", "pyyaml", "rich", "python-dotenv"} <= names
    paramiko = [p for p in pins if p.lower().startswith("paramiko==")]
    assert len(paramiko) == 1 and int(paramiko[0].split("==")[1].split(".")[0]) < 5
    build = (ROOT / "scripts" / "build_release.sh").read_text(encoding="utf-8")
    assert "requirements.lock" in build and "-c " in build
    update = (ROOT / "scripts" / "update.sh").read_text(encoding="utf-8")
    assert '-c "$STAGE/requirements.lock"' in update
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "-c requirements.lock" in ci
    assert "requirements.lock" in rn.notes(next(iter(rn.versions().values())))


def _pins(path):
    return sorted(ln.split("\\")[0].strip() for ln in path.read_text(encoding="utf-8").splitlines()
                  if ln[:1].isalnum())


def test_hash_locks_match_plain_lock_and_cover_every_package():
    """1.10.0: requirements*.hashes.lock com SHA-256 em todo pacote e as mesmas versões do requirements.lock."""
    import re
    plain = _pins(ROOT / "requirements.lock")
    keyring = _pins(ROOT / "requirements-keyring.hashes.lock")
    base = _pins(ROOT / "requirements.hashes.lock")
    assert keyring == plain                                   # mesmo conjunto/versões (o lock sem hash é derivado)
    assert set(base) <= set(plain) and not any(p.startswith("keyring==") for p in base)
    for name in ("requirements.hashes.lock", "requirements-keyring.hashes.lock"):
        text = (ROOT / name).read_text(encoding="utf-8")
        blocks = re.split(r"\n(?=[A-Za-z0-9])", text.split("\n", 3)[3])
        assert blocks and all(re.search(r"--hash=sha256:[0-9a-f]{64}", b) for b in blocks), name
    # o requirements.lock continua sem hash: o update.sh das versões antigas usa -c com o .whl (com hash, falharia)
    assert "--hash" not in (ROOT / "requirements.lock").read_text(encoding="utf-8")


def test_install_paths_use_hashes():
    inst = (ROOT / "scripts" / "install_deps.sh").read_text(encoding="utf-8")
    assert "--require-hashes" in inst and "--no-deps" in inst and "\"$PIP\" check" in inst
    update = (ROOT / "scripts" / "update.sh").read_text(encoding="utf-8")
    assert "install_deps.sh" in update and "requirements.hashes.lock" in update
    build = (ROOT / "scripts" / "build_release.sh").read_text(encoding="utf-8")
    assert "install_deps.sh" in build and "requirements.hashes.lock" in build
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "install_deps.sh" in ci
    web = (ROOT / "scripts" / "install_web.sh").read_text(encoding="utf-8")
    assert "install_deps.sh" in web


def test_release_attests_and_update_verifies():
    rel = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "actions/attest@" in rel and "id-token: write" in rel and "attestations: write" in rel
    assert rel.index("actions/attest@") < rel.index("gh release create")      # atesta antes de publicar
    update = (ROOT / "scripts" / "update.sh").read_text(encoding="utf-8")
    assert "gh attestation verify" in update and "--signer-workflow" in update and "release.yml" in update
    assert "--skip-attestation" in update and "--require-attestation" in update


def test_install_deps_refuses_wrong_hash(tmp_path):
    """Pacote com hash diferente do lock: o pip recusa antes de instalar (sem rede: só confere a recusa do lock)."""
    import subprocess
    lock = tmp_path / "requirements.hashes.lock"
    lock.write_text("pyyaml==6.0.4 \\\n    --hash=sha256:" + "0" * 64 + "\n")
    r = subprocess.run(["bash", str(ROOT / "scripts" / "install_deps.sh"), "--pip", "/bin/false",
                        "--lock-dir", str(tmp_path), "-e", str(ROOT)], capture_output=True, text=True)
    assert r.returncode != 0
    lock.write_text("pyyaml==6.0.4\n")                         # lock sem hash: recusado pelo próprio script
    r = subprocess.run(["bash", str(ROOT / "scripts" / "install_deps.sh"), "--pip", "/bin/false",
                        "--lock-dir", str(tmp_path), "-e", str(ROOT)], capture_output=True, text=True)
    assert r.returncode != 0 and "sem hashes" in r.stderr


def test_install_deps_hides_only_the_editable_warning(tmp_path):
    """1.10.1: o aviso genérico do setuptools no -e . some; outro aviso e erro de instalação continuam aparecendo."""
    import subprocess
    for n in ("requirements.hashes.lock", "requirements-keyring.hashes.lock"):
        (tmp_path / n).write_text("pyyaml==6.0.4 \\\n    --hash=sha256:" + "a" * 64 + "\n")
    banner = r"""  /tmp/x/setuptools/command/editable_wheel.py:354: BuildBackendWarning: Editable installation.
  !!

          ********************************************************************************
          Please be careful with folders in your working directory with the same
          name as your package as they may take precedence during imports.
          ********************************************************************************

  !!
    with strategy, WheelFile(wheel_path, "w") as wheel_obj:"""
    fake = tmp_path / "bin" / "pip"
    fake.parent.mkdir()

    def run(extra: str, fail: bool):
        fake.write_text("#!/bin/bash\n"
                        'case " $* " in *" -r "*) exit 0 ;; *" check "*) echo "No broken requirements found."; '
                        "exit 0 ;; esac\n"
                        f"cat <<'TXT' >&2\n{banner}\n{extra}\nTXT\n"
                        f"exit {1 if fail else 0}\n")
        fake.chmod(0o755)
        return subprocess.run(["bash", str(ROOT / "scripts" / "install_deps.sh"), "--pip", str(fake),
                               "--lock-dir", str(tmp_path), "--keyring", "-e", "."], capture_output=True, text=True)
    r = run("", False)
    assert r.returncode == 0 and "BuildBackendWarning" not in r.stderr and "Please be careful" not in r.stderr
    assert "No broken requirements found." in r.stdout
    r = run("WARNING: outro aviso importante", False)
    assert r.returncode == 0 and "outro aviso importante" in r.stderr and "BuildBackendWarning" not in r.stderr
    r = run("ERROR: falhou de verdade", True)
    assert r.returncode != 0 and "falhou de verdade" in r.stderr and "não consegui instalar" in r.stderr


def test_weekly_lock_check_and_python_matrix():
    """1.10.2: locks instalados do zero toda semana em cada Python suportado; CI de 3.10 a 3.14."""
    import yaml
    sec = yaml.safe_load((ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8"))
    lock = sec["jobs"]["lock"]
    assert lock["strategy"]["matrix"]["python-version"] == ["3.10", "3.11", "3.12", "3.13", "3.14"]
    assert any("lock_deps.sh --check" in (s.get("run") or "") for s in lock["steps"])
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    assert ci["jobs"]["test"]["strategy"]["matrix"]["python-version"] == ["3.10", "3.11", "3.12", "3.13", "3.14"]
