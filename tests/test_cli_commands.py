"""Divisão da CLI (noc_toolkit/commands): todo comando da ajuda tem quem o atenda, e o ponto de entrada não muda."""
import argparse
import ast
from pathlib import Path

import pytest

from noc_toolkit import cli
from noc_toolkit.commands.parser import build_parser
from noc_toolkit.modules import REGISTRY

ROOT = Path(__file__).resolve().parents[1]


def _commands():
    sub = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    return set(sub.choices)


def test_todo_comando_da_ajuda_e_atendido_pelo_main():
    """Comando novo no parser e esquecido no main cairia na coleta de módulo."""
    main = next(n for n in ast.parse(Path(cli.__file__).read_text(encoding="utf-8")).body if getattr(n, "name", "") == "main")
    handled = {c.value for n in ast.walk(main) if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
               and ast.unparse(n.test.left) == "args.command" and isinstance(n.test.ops[0], (ast.Eq, ast.In))
               for c in ast.walk(n.test) if isinstance(c, ast.Constant)}
    assert _commands() - handled == set(REGISTRY)


@pytest.mark.parametrize("cmd", sorted(_commands()))
def test_ajuda_de_cada_comando(cmd, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([cmd, "--help"])
    assert exc.value.code == 0 and "usage" in capsys.readouterr().out.lower()
