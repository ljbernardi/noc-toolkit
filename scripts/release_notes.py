#!/usr/bin/env python3
"""Notas de release de uma versão, para o fluxo .github/workflows/release.yml.

Uso:
  python scripts/release_notes.py              # versão atual (pyproject.toml)
  python scripts/release_notes.py 0.15.1       # versão específica
  python scripts/release_notes.py --check      # só confere se a versão está igual nos 3 arquivos

Ordem: .github/release-notes/vX.Y.Z.md (texto escrito à mão, ex.: release que junta várias versões)
ou a seção "## [X.Y.Z]" do CHANGELOG.md. Sai com erro se a versão não estiver no CHANGELOG — assim
uma versão nunca é publicada sem notas.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def versions() -> dict[str, str]:
    """Versão declarada em cada arquivo que a carrega."""
    found = {}
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    found["pyproject.toml"] = m[1] if m else ""
    m = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "noc_toolkit/__init__.py").read_text(encoding="utf-8"))
    found["noc_toolkit/__init__.py"] = m[1] if m else ""
    m = re.search(r"const VERSION\s*=\s*'([^']+)'", (ROOT / "web/index.php").read_text(encoding="utf-8"))
    found["web/index.php"] = m[1] if m else ""
    return found


def changelog_section(version: str) -> str | None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.M | re.S)
    if not m:
        return None
    body = re.sub(r"\n-{3,}\s*$", "", m[1].strip()).strip()
    return body or None


def notes(version: str) -> str:
    manual = ROOT / ".github" / "release-notes" / f"v{version}.md"
    if manual.exists():
        return manual.read_text(encoding="utf-8").strip() + "\n"
    body = changelog_section(version)
    if body is None:
        raise SystemExit(f"CHANGELOG.md não tem a seção [{version}] — escreva as notas antes de publicar.")
    return (f"## NOC Automation Toolkit v{version}\n\n{body}\n\n"
            f"Atualizar: `cd /opt/noc-toolkit && git pull && pip install -e .`\n\n"
            f"Histórico completo no [CHANGELOG.md](CHANGELOG.md).\n")


def main(argv: list[str]) -> int:
    vs = versions()
    if len(set(vs.values())) != 1 or not all(vs.values()):
        print("Versões diferentes entre os arquivos: " + ", ".join(f"{k}={v or '?'}" for k, v in vs.items()),
              file=sys.stderr)
        return 1
    if argv and argv[0] == "--check":
        print(next(iter(vs.values())))
        return 0
    version = argv[0].lstrip("v") if argv else next(iter(vs.values()))
    sys.stdout.write(notes(version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
