"""Aviso de documentação esquecida (scripts/check_docs_touched.py)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_docs_touched", ROOT / "scripts/check_docs_touched.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
README = ["README.md", "README.en.md"]
MANUAL = ["noc_toolkit/web/MANUAL.md", "noc_toolkit/web/MANUAL.en.md"]


def test_codigo_sem_documentacao_avisa():
    w = mod.warnings(["noc_toolkit/core/runner.py", "CHANGELOG.md", "docs/COMANDOS.md", "docs/COMANDOS.en.md"])
    assert len(w) == 1 and "noc_toolkit/core/runner.py" in w[0]


def test_readme_ou_manual_junto_basta():
    assert mod.warnings(["noc_toolkit/core/runner.py", *README]) == []
    assert mod.warnings(["web/index.php", *MANUAL]) == []


def test_so_um_idioma_avisa():
    w = mod.warnings(["noc_toolkit/core/runner.py", "README.md"])
    assert len(w) == 1 and "README.en.md não" in w[0]
    assert "MANUAL.md não" in mod.warnings([MANUAL[1]])[0]


def test_sem_mudanca_no_toolkit_nao_avisa():
    assert mod.warnings(["tests/test_web_home.py", "CHANGELOG.md", ".github/workflows/ci.yml",
                         "noc_toolkit/__init__.py", "pyproject.toml"]) == []


def test_documentos_existem():
    assert all((ROOT / f).is_file() for f in mod.DOCS)
