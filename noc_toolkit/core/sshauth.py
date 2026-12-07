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
import time
from typing import Any

import paramiko

log = logging.getLogger(__name__)


class KbdInteractiveSSHClient(paramiko.SSHClient):
    """SSHClient que usa `keyboard-interactive` além de `password`.

    kbd_first=False: tenta `password`; se recusada, tenta keyboard-interactive (fallback).
    kbd_first=True: faz como o OpenSSH — pedido 'none' (lista de métodos), keyboard-interactive e só depois
    `password`. Necessário no A10, que descarta o 1º pedido de autenticação de cada conexão (~15 s e recusa,
    qualquer método) e só aceita a senha por keyboard-interactive.
    """

    def __init__(self, kbd_first: bool = False) -> None:
        super().__init__()
        self.kbd_first = kbd_first

    def connect(self, hostname: str, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        self._noc_user = kwargs.get("username")
        self._noc_password = kwargs.get("password")
        return super().connect(hostname, *args, **kwargs)

    def _kbd(self, transport: paramiko.Transport) -> bool:
        password = self._noc_password

        def handler(title: str, instructions: str, prompts: list[tuple[str, bool]]) -> list[str]:
            return [password for _prompt, _echo in prompts]

        transport.auth_interactive(self._noc_user, handler)
        return transport.is_authenticated()

    def _auth(self, *args: Any, **kwargs: Any) -> None:  # type: ignore[override]
        password = getattr(self, "_noc_password", None)
        transport = self.get_transport()
        if self.kbd_first and password and transport is not None:
            # Como o OpenSSH: o 1º pedido de autenticação é 'none' (só pergunta os métodos aceitos). O A10 descarta
            # o 1º pedido de cada conexão (demora ~15 s e recusa, qualquer método); sem o 'none', a senha seria
            # gasta nele.
            try:
                t0 = time.monotonic()
                transport.auth_none(self._noc_user)
                log.debug("autenticado sem senha (método none)")
                return
            except paramiko.BadAuthenticationType as e:
                log.debug("métodos aceitos: %s (%.1fs)", ", ".join(e.allowed_types), time.monotonic() - t0)
            except paramiko.SSHException:
                log.debug("pedido 'none' recusado; seguindo")
            try:
                if self._kbd(transport):
                    log.debug("autenticado por keyboard-interactive")
                    return
            except paramiko.BadAuthenticationType:
                log.debug("equipamento não oferece keyboard-interactive; tentando password")
            except paramiko.AuthenticationException:
                log.debug("keyboard-interactive recusado; tentando password")
        try:
            return super()._auth(*args, **kwargs)
        except paramiko.AuthenticationException as first:
            if (self.kbd_first or not password or transport is None or not transport.is_active()
                    or transport.is_authenticated()):
                raise
            log.debug("senha recusada pelo método 'password'; tentando keyboard-interactive")
            try:
                ok = self._kbd(transport)
            except paramiko.SSHException:
                raise first from None
            if not ok:
                raise first
            log.debug("autenticado por keyboard-interactive")


# plataformas que preferem keyboard-interactive antes de password (o A10 fecha a conexão após senha recusada)
KBD_FIRST_PLATFORMS = frozenset({"a10"})


class KbdInteractiveMixin:
    """Mixin para classes do Netmiko: usa o KbdInteractiveSSHClient na conexão SSH."""

    kbd_first = False

    def _get_ssh_client_instance(self) -> paramiko.SSHClient:
        return KbdInteractiveSSHClient(kbd_first=self.kbd_first)


_CACHE: dict[tuple[type, bool], type] = {}


def with_kbd_interactive(cls: type, first: bool = False) -> type:
    """Subclasse da classe de conexão do Netmiko com keyboard-interactive (fallback ou primeiro)."""
    key = (cls, first)
    if key not in _CACHE:
        _CACHE[key] = type(f"Kbd{'First' if first else ''}{cls.__name__}", (KbdInteractiveMixin, cls),
                           {"kbd_first": first})
    return _CACHE[key]
