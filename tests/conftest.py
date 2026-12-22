"""Fixtures comuns a todos os testes."""
import pytest


@pytest.fixture(autouse=True)
def _i18n_isolation():
    """Cada teste começa e termina no idioma-fonte (um teste que liga general.language: en não vaza para os outros)."""
    from noc_toolkit.core import i18n
    i18n.set_default(None)
    i18n.reset()
    yield
    i18n.set_default(None)
    i18n.reset()
