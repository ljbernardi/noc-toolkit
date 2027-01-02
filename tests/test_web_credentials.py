"""Painel web — Credenciais e gravação do .env."""
import stat

import pytest

pytest.importorskip("flask")

from noc_toolkit.web import envfile  # noqa: E402
from webfake import inst, login, post  # noqa: E402,F401


def test_credentials_never_shown(inst):
    root, app = inst
    c = login(app)
    r = post(c, "/credenciais/novo", name="senha-nova", username="noc-ro", password="S3gr3d0'x\"y")
    assert r.status_code == 302
    env = root / ".env"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert "NOC_SENHA_NOVA_PASSWORD" in envfile.defined(env)
    from dotenv import dotenv_values
    assert dotenv_values(env)["NOC_SENHA_NOVA_PASSWORD"] == "S3gr3d0'x\"y"
    page = c.get("/credenciais").get_data(as_text=True)
    assert "S3gr3d0" not in page and "definida" in page
    assert "username: noc-ro" in (root / "config" / "settings.yaml").read_text()
    post(c, "/credenciais/senha-nova/senha", password="outra-senha", confirm="outra-senha")
    assert dotenv_values(env)["NOC_SENHA_NOVA_PASSWORD"] == "outra-senha"
    post(c, "/credenciais/default/apagar")           # em uso: não apaga
    assert "default:" in (root / "config" / "settings.yaml").read_text()
    post(c, "/credenciais/senha-nova/apagar")
    assert "senha-nova" not in (root / "config" / "settings.yaml").read_text()
    assert "NOC_SENHA_NOVA_PASSWORD" not in env.read_text()
    assert "S3gr3d0" not in (root / "logs" / "web-audit.log").read_text()


def test_envfile_rejects_newline(tmp_path):
    with pytest.raises(ValueError):
        envfile.set_var(tmp_path / ".env", "NOC_X_PASSWORD", "a\nb")
    with pytest.raises(ValueError):
        envfile.set_var(tmp_path / ".env", "bad name", "x")
