"""Drivers SSH para plataformas sem suporte nativo no Netmiko."""
from __future__ import annotations

from netmiko.cisco_base_connection import CiscoSSHConnection


class DatacomDmosSSH(CiscoSSHConnection):
    """Datacom DmOS (DM4xxx, DM4610, DM4770...).

    A CLI do DmOS é baseada em ConfD: o prompt termina em '#' e a paginação é evitada
    com o pipe '| nomore' nos próprios comandos (padrão do módulo). Nenhum comando de
    sessão é enviado: o driver só detecta o prompt.
    """

    def session_preparation(self) -> None:
        self._test_channel_read(pattern=r"[>#]")
        self.set_base_prompt()

    # DmOS não tem modo enable; o toolkit nunca entra em modo de configuração.
    def check_enable_mode(self, *args, **kwargs) -> bool:  # pragma: no cover
        return True

    def enable(self, *args, **kwargs) -> str:  # pragma: no cover
        return ""

    def check_config_mode(self, *args, **kwargs) -> bool:  # pragma: no cover
        return False
