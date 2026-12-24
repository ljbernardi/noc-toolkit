#!/usr/bin/env python3
"""Avisa quando uma mudança mexe no toolkit e não mexe no manual nem no README.

É só aviso: correção interna ou ajuste de visual pode não precisar de documentação. Também avisa quando só um dos
idiomas de um documento foi alterado. No GitHub Actions, os avisos aparecem no PR.

    python scripts/check_docs_touched.py                      # compara com origin/main
    python scripts/check_docs_touched.py --base HEAD^1        # outra referência
Saída: 0 com ou sem avisos · 2 = não foi possível comparar
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN_DOCS = ("README.md", "noc_toolkit/web/MANUAL.md")
PAIRS = {"README.md": "README.en.md", "noc_toolkit/web/MANUAL.md": "noc_toolkit/web/MANUAL.en.md",
         "docs/COMANDOS.md": "docs/COMANDOS.en.md"}
DOCS = {*PAIRS, *PAIRS.values()}
CODE = ("noc_toolkit/", "web/", "config/", "inventory/", "scripts/")
IGNORED = {"noc_toolkit/__init__.py", "scripts/check_docs_touched.py"}      # número de versão e este script


def warnings(changed: list[str]) -> list[str]:
    files = set(changed)
    code = sorted(f for f in files if f.startswith(CODE) and f not in DOCS | IGNORED)
    out = []
    if code and not files & {d for m in MAIN_DOCS for d in (m, PAIRS[m])}:
        more = f" e mais {len(code) - 5}" if len(code) > 5 else ""
        out.append(f"O toolkit mudou ({', '.join(code[:5])}{more}), mas o README e o manual não. "
                   "Se a mudança aparece para quem usa, atualize-os.")
    for pt, en in PAIRS.items():
        if (pt in files) != (en in files):
            done, missing = (pt, en) if pt in files else (en, pt)
            out.append(f"{done} mudou e {missing} não: os dois idiomas precisam dizer o mesmo.")
    return out


def changed_files(base: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", "-z", f"{base}...HEAD"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout
    return [f for f in out.split("\0") if f]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main", help="referência para comparar (padrão: origin/main)")
    args = ap.parse_args()
    try:
        found = warnings(changed_files(args.base))
    except subprocess.CalledProcessError as exc:
        print(f"não consegui comparar com {args.base}: {exc.stderr.strip()}", file=sys.stderr)
        return 2
    actions = os.environ.get("GITHUB_ACTIONS") == "true"
    for w in found:
        # % e quebras de linha têm significado no formato de aviso do Actions
        esc = w.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::warning title=Documentação::{esc}" if actions else f"AVISO: {w}")
    if not found:
        print("OK: documentação alterada junto, ou nada que precise dela.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
