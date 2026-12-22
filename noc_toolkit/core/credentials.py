"""Resolução segura de credenciais.

Ordem de busca para cada perfil:
  1. Variáveis de ambiente (podem vir de um arquivo .env com permissão 600)
  2. Keyring do sistema operacional (opcional: pip install noc-toolkit[keyring])
  3. Prompt interativo (getpass) — só quando há terminal

Senhas nunca são aceitas em arquivos YAML.
"""
from __future__ import annotations

import getpass
import logging
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .settings import ConfigError
from .i18n import gettext as _

KEYRING_SERVICE = "noc-toolkit"
log = logging.getLogger(__name__)


@dataclass
class Credential:
    profile: str
    username: str
    password: str | None = field(default=None, repr=False)
    key_file: str | None = None
    key_passphrase: str | None = field(default=None, repr=False)
    source: str = ""
    # senha do modo privilegiado (enable). None = driver decide (A10: em branco; FiberHome: a do login)
    enable_password: str | None = field(default=None, repr=False)


class SecretRedactor(logging.Filter):
    """Remove segredos conhecidos de qualquer mensagem de log."""

    secrets: set[str] = set()

    @classmethod
    def register(cls, value: str | None) -> None:
        if value and len(value) >= 3:
            cls.secrets.add(value)
            # como aparece nos logs de canal do netmiko (-v): repr de bytes/str, com \\, aspas etc. escapados
            for variant in (repr(value)[1:-1], repr(value.encode("utf-8"))[2:-1]):
                if variant != value:
                    cls.secrets.add(variant)

    def filter(self, record: logging.LogRecord) -> bool:
        if self.secrets:
            msg = record.getMessage()
            for s in sorted(self.secrets, key=len, reverse=True):     # variantes mais longas primeiro
                msg = msg.replace(s, "******")
            record.msg, record.args = msg, ()
        return True


def check_env_file_permissions(path: Path) -> str | None:
    if os.name != "posix" or not path.exists():
        return None
    mode = path.stat().st_mode
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        return _("{path} está legível por outros usuários. Execute: chmod 600 {path}", path=path)
    return None


def _keyring_get(profile: str, username: str) -> str | None:
    try:
        import keyring  # type: ignore
    except ImportError:
        return None
    try:
        return keyring.get_password(KEYRING_SERVICE, f"{profile}:{username}")
    except Exception as exc:  # backend indisponível
        log.debug("keyring indisponível: %s", exc)
        return None


def keyring_set(profile: str, username: str, password: str) -> None:
    try:
        import keyring  # type: ignore
    except ImportError as exc:
        raise ConfigError(_("Pacote 'keyring' não instalado. Rode: pip install 'noc-toolkit[keyring]'")) from exc
    keyring.set_password(KEYRING_SERVICE, f"{profile}:{username}", password)


_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def _check_env_names(profile: str, cfg: dict[str, Any]) -> None:
    """username_env/password_env/key_passphrase_env guardam o NOME de uma variável de ambiente.

    Erro comum: colocar o próprio usuário ou a senha nesses campos. O valor nunca é exibido."""
    for key, example in (("username_env", "NOC_SSH_USER"), ("password_env", "NOC_SSH_PASSWORD"),
                         ("key_passphrase_env", "NOC_SSH_KEY_PASSPHRASE"),
                         ("enable_password_env", "NOC_A10_ENABLE_PASSWORD")):
        name = cfg.get(key)
        if name and not _ENV_NAME.match(str(name)):
            hint = (_("use 'username: seu_usuario' no perfil ou defina a variável no .env")
                    if key == "username_env" else
                    _("a senha vai no arquivo .env (chmod 600) ou no keyring: noc-toolkit keyring-set ") + profile)
            raise ConfigError(
                _("Perfil '{profile}': '{key}' deve conter o NOME de uma variável de ambiente (ex.: {example}), não o valor. Corrija config/settings.yaml — {hint}.", profile=profile, key=key, example=example, hint=hint))


def resolve_credential(profile: str, settings: dict[str, Any], interactive: bool | None = None,
                       env: dict[str, Any] | None = None) -> Credential:
    """env: variáveis lidas do .env sem carregar no processo (painel); vale antes do ambiente."""
    def _ev(name: Any) -> str:
        name = str(name or "")
        return str((env or {}).get(name) or "") if name and env and env.get(name) else os.environ.get(name, "") \
            if name else ""
    if interactive is None:
        interactive = sys.stdin.isatty()
    profiles = settings.get("credentials", {})
    if profile not in profiles:
        raise ConfigError(_("Perfil de credencial '{profile}' não existe em settings.yaml (credentials)", profile=profile))
    cfg = profiles[profile] or {}
    _check_env_names(profile, cfg)

    username = (_ev(cfg.get("username_env")) or str(cfg.get("username", "") or "")).strip()
    if not username:
        if not interactive:
            raise ConfigError(_("Usuário do perfil '{profile}' não definido: use 'username:' no perfil ou a variável {username_env} no .env", profile=profile, username_env=cfg.get('username_env') or 'indicada em username_env'))
        for _unused in range(3):
            username = input(_("Usuário SSH [{profile}]: ", profile=profile)).strip()
            if username:
                break
            print(_("  usuário vazio; digite o usuário SSH"), file=sys.stderr)
        if not username:
            raise ConfigError(_("Usuário SSH do perfil '{profile}' não informado", profile=profile))

    key_file = cfg.get("key_file")
    if key_file:
        key_file = str(Path(key_file).expanduser())
        if not Path(key_file).exists():
            raise ConfigError(_("Chave SSH do perfil '{profile}' não encontrada: {key_file}", profile=profile, key_file=key_file))
    key_pass = _ev(cfg.get("key_passphrase_env")) or None

    source = "env"
    password = _ev(cfg.get("password_env")) or None
    if not password:
        password = _keyring_get(profile, username)
        source = "keyring" if password else source
    if not password and not key_file:
        if not interactive:
            raise ConfigError(
                _("Senha do perfil '{profile}' não encontrada (variável {password_env}, keyring) e não há terminal para solicitar.", profile=profile, password_env=cfg.get('password_env'))
            )
        password = getpass.getpass(_("Senha SSH para {username} [{profile}]: ", username=username, profile=profile))
        source = "prompt"
    if key_file and not password:
        source = "chave SSH"

    # senha de enable: variável do perfil (enable_password_env) ou a mesma do login (enable_password: login).
    # Não informada (sem a chave, ou variável ausente/vazia) → None: o enable vai com a senha EM BRANCO (A10).
    enable_pw = None
    if cfg.get("enable_password_env"):
        enable_pw = _ev(cfg["enable_password_env"]) or None
        if enable_pw is None:
            log.warning("Perfil '%s': variável %s (enable_password_env) não definida ou vazia no .env — "
                        "o enable será enviado com a senha em branco", profile, cfg["enable_password_env"])
    elif str(cfg.get("enable_password", "")).lower() == "login":
        enable_pw = password

    SecretRedactor.register(password)
    SecretRedactor.register(key_pass)
    SecretRedactor.register(enable_pw)
    return Credential(profile=profile, username=username, password=password,
                      key_file=key_file, key_passphrase=key_pass, source=source, enable_password=enable_pw)
