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
