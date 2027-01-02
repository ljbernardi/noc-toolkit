"""Divisão do painel em telas (web/routes): o que uma tela lê de outra precisa existir, e as rotas não mudam de nome."""
import ast
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.web import routes  # noqa: E402
from noc_toolkit.web.ratelimit import DEFAULTS, EXEMPT  # noqa: E402
from test_web import inst  # noqa: E402,F401

WEB = Path(routes.__file__).resolve().parents[1]
FILES = [WEB / "app.py", *sorted((WEB / "routes").glob("*.py"))]


def _srv(files):
    """(publicados, lidos): srv.nome = ..., @srv.share e todo srv.nome usado, com o arquivo."""
    given, read = {}, {}
    for f in files:
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.FunctionDef) and any(ast.unparse(d) == "srv.share" for d in n.decorator_list):
                given.setdefault(n.name, []).append(f.name)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "srv" and n.attr != "share":
                (given if isinstance(n.ctx, ast.Store) else read).setdefault(n.attr, []).append(f.name)
    return given, read


def test_tudo_que_uma_tela_le_de_outra_e_publicado_uma_vez():
    """srv.nome só é lido na hora do pedido: um nome errado passaria despercebido até alguém abrir aquela tela."""
    given, read = _srv(FILES)
    assert not set(read) - set(given), {k: read[k] for k in set(read) - set(given)}
    assert not {k: v for k, v in given.items() if len(v) > 1}
    assert not set(given) - set(read), "publicado e não usado por outra tela"


def test_toda_tela_esta_registrada():
    assert {m.__name__.rsplit(".", 1)[1] for m in routes.SECTIONS} == {f.stem for f in (WEB / "routes").glob("*.py")} - {"__init__"}


def test_limites_de_pedidos_apontam_para_rotas_que_existem(inst):  # noqa: F811
    _, app = inst
    ends = {r.endpoint for r in app.url_map.iter_rules()}
    assert {k.split(":")[0] for k in DEFAULTS} <= ends and EXEMPT - {"static"} <= ends
    assert not any("." in e for e in ends)            # sem prefixo de Blueprint: os nomes estão no settings.yaml de quem usa


def test_srv_explica_nome_que_ninguem_publicou():
    from noc_toolkit.web.shared import Shared
    with pytest.raises(AttributeError, match="srv.nada"):
        Shared().nada
