#!/usr/bin/env python3
"""Confere se a documentação de comandos está em dia com a CLI.

Lê a CLI real (argparse) e verifica se docs/COMANDOS.md e docs/COMANDOS.en.md mencionam:
  - cada comando, com uma seção própria (título com `comando`);
  - cada opção de cada comando, em todas as formas (ex.: -w e --workers);
  - cada valor aceito por opções com escolhas fixas (ex.: plataformas);
  - cada argumento posicional.

Uso:
    python scripts/check_docs.py                  # verifica docs/COMANDOS.md e docs/COMANDOS.en.md
    python scripts/check_docs.py --doc outro.md   # outro arquivo
Saída: 0 = documentação completa · 1 = itens faltando (listados)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from noc_toolkit.commands.parser import build_parser  # noqa: E402

IGNORED_OPTIONS = {"-h", "--help"}


def _mentioned(token: str, text: str) -> bool:
    # fronteiras evitam que "-w" seja encontrado dentro de "--workers" e "--all" dentro de "--allow"
    return re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", text) is not None


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _check_parser(label: str, parser: argparse.ArgumentParser, text: str) -> list[str]:
    missing: list[str] = []
    for action in parser._actions:
        if isinstance(action, (argparse._SubParsersAction, argparse._HelpAction)):
            continue
        if action.option_strings:
            for opt in action.option_strings:
                if opt not in IGNORED_OPTIONS and not _mentioned(opt, text):
                    missing.append(f"{label}: opção {opt}")
        elif not _mentioned(action.dest, text):
            missing.append(f"{label}: argumento posicional '{action.dest}'")
        for choice in action.choices or []:
            if not _mentioned(str(choice), text):
                missing.append(f"{label}: valor '{choice}' de {'/'.join(action.option_strings) or action.dest}")
    return missing


def check(doc_path: Path) -> list[str]:
    text = doc_path.read_text(encoding="utf-8")
    parser = build_parser()
    missing = _check_parser("noc-toolkit", parser, text)
    for name, sub in _subcommands(parser).items():
        if not re.search(rf"^#+ .*`{re.escape(name)}`", text, re.MULTILINE):
            missing.append(f"comando '{name}': sem seção própria (título com `{name}`)")
        missing.extend(_check_parser(name, sub, text))
    return list(dict.fromkeys(missing))  # remove duplicados mantendo a ordem


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--doc", type=Path, action="append",
                    help="arquivo a conferir (repetível; padrão: docs/COMANDOS.md e docs/COMANDOS.en.md)")
    args = ap.parse_args()
    docs = args.doc or [ROOT / "docs" / "COMANDOS.md", ROOT / "docs" / "COMANDOS.en.md"]
    commands = len(_subcommands(build_parser()))
    status = 0
    for doc in docs:
        if not doc.exists():
            print(f"ERRO: {doc} não encontrado", file=sys.stderr)
            status = 1
            continue
        missing = check(doc)
        if missing:
            print(f"{doc}: {len(missing)} item(ns) da CLI sem documentação:")
            for item in missing:
                print(f"  - {item}")
            status = 1
            continue
        print(f"{doc}: OK — {commands} comandos e todas as opções documentados.")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
