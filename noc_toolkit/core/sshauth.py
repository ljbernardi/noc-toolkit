"""Autenticação SSH com fallback para keyboard-interactive.

Alguns equipamentos (ex.: A10 ACOS com autenticação externa, alguns firewalls) anunciam o método `password`
mas só aceitam a senha por `keyboard-interactive` (o equipamento pergunta "Password:" depois do handshake).
O OpenSSH tenta os dois métodos sozinho; o paramiko só cai para keyboard-interactive quando o servidor nem
oferece `password`. Aqui, se a senha for recusada pelo método `password`, tenta-se uma vez por
keyboard-interactive, respondendo a senha às perguntas do equipamento. Desligável com
`ssh.keyboard_interactive: false`.
"""
from __future__ import annotations

import logging
from typing import Any

import paramiko

log = logging.getLogger(__name__)


class KbdInteractiveSSHClient(paramiko.SSHClient):
    """SSHClient que, com a senha recusada pelo método `password`, tenta `keyboard-interactive`."""

    def connect(self, hostname: str, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        self._noc_user = kwargs.get("username")
        self._noc_password = kwargs.get("password")
        return super().connect(hostname, *args, **kwargs)

    def _auth(self, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        try:
            return super()._auth(*args, **kwargs)
        except paramiko.AuthenticationException as first:
            password = getattr(self, "_noc_password", None)
            transport = self.get_transport()
            if not password or transport is None or not transport.is_active() or transport.is_authenticated():
                raise
            log.debug("senha recusada pelo método 'password'; tentando keyboard-interactive")

            def handler(title: str, instructions: str, prompts: list[tuple[str, bool]]) -> list[str]:
                return [password for _prompt, _echo in prompts]

            try:
                transport.auth_interactive(self._noc_user, handler)
            except paramiko.SSHException:
                raise first from None
            if not transport.is_authenticated():
                raise first
            log.debug("autenticado por keyboard-interactive")


class KbdInteractiveMixin:
    """Mixin para classes do Netmiko: usa o KbdInteractiveSSHClient na conexão SSH."""

    def _get_ssh_client_instance(self) -> paramiko.SSHClient:
        return KbdInteractiveSSHClient()


_CACHE: dict[type, type] = {}


def with_kbd_interactive(cls: type) -> type:
    """Subclasse da classe de conexão do Netmiko com o fallback para keyboard-interactive."""
    if cls not in _CACHE:
        _CACHE[cls] = type(f"Kbd{cls.__name__}", (KbdInteractiveMixin, cls), {})
    return _CACHE[cls]
