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


class FiberhomeOltSSH(CiscoSSHConnection):
    """FiberHome AN5516 (firmware RP1000 ou superior) e AN6000.

    Prompt "Nome>" (usuário) ou "Nome#" (privilegiado). Se a sessão abrir em ">", o driver
    entra no modo privilegiado com `enable` (usa a mesma senha do login, padrão FiberHome)
    e desliga a paginação com `terminal length 0`. Nenhum comando de configuração é enviado.
    """

    def session_preparation(self) -> None:
        self._test_channel_read(pattern=r"[>#]")
        self.set_base_prompt(alt_prompt_terminator=">")
        if self.find_prompt().endswith(">"):
            if not self.secret:
                self.secret = self.password or ""
            try:
                self.enable(cmd="enable", pattern=r"[Pp]assword|#")
            except Exception:  # noqa: BLE001 - segue em modo usuário (show costuma funcionar)
                pass
        try:
            self.send_command_timing("terminal length 0", read_timeout=10)
        except Exception:  # noqa: BLE001
            pass
        self.set_base_prompt(alt_prompt_terminator=">")

    def check_config_mode(self, *args, **kwargs) -> bool:  # pragma: no cover
        return False
