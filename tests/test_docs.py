"""Falha se a CLI ganhar comando/opção que não esteja em docs/COMANDOS.md."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts" / "check_docs.py")
check_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_docs)


def test_comandos_md_cobre_toda_a_cli():
    missing = check_docs.check(ROOT / "docs" / "COMANDOS.md")
    assert not missing, "Atualize docs/COMANDOS.md:\n" + "\n".join(missing)


def test_detecta_opcao_faltando(tmp_path):
    doc = tmp_path / "C.md"
    doc.write_text((ROOT / "docs" / "COMANDOS.md").read_text().replace("--include-raw", "--x"))
    assert any("--include-raw" in m for m in check_docs.check(doc))
