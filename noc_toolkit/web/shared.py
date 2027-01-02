"""O que as telas do painel compartilham numa instalação: caminhos, serviços e funções comuns.

``create_app`` cria um ``Shared`` por aplicação e o passa ao ``register`` de cada tela. Quem define algo que outra tela usa publica aqui:
``@srv.share`` numa função ou ``srv.nome = valor``. Quem usa lê ``srv.nome`` na hora do pedido, quando tudo já foi registrado.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable, TypeVar

F = TypeVar("F", bound=Callable[..., Any])


class Shared(SimpleNamespace):
    def __getattr__(self, name: str) -> Any:             # só chamado quando o nome não existe
        raise AttributeError(f"nenhuma tela publicou srv.{name} (use @srv.share ou srv.{name} = ...)")   # i18n: ok

    def share(self, fn: F) -> F:
        """Publica a função com o próprio nome."""
        setattr(self, fn.__name__, fn)
        return fn
