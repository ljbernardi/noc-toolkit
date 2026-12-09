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
