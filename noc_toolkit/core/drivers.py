"""Drivers SSH para plataformas sem suporte nativo no Netmiko."""
from __future__ import annotations

import logging
import re
import time

from netmiko.a10.a10_ssh import A10SSH
from netmiko.cisco_base_connection import CiscoSSHConnection
from netmiko.juniper.juniper import JuniperSSH
from .connection import assert_session_command
from .i18n import gettext as _

log = logging.getLogger(__name__)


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
                self.enable(cmd=assert_session_command("enable", "fiberhome"), pattern=r"[Pp]assword|#")
            except Exception:  # noqa: BLE001 - segue em modo usuário (show costuma funcionar)
                pass
        try:
            self.send_command_timing(assert_session_command("terminal length 0", "fiberhome"), read_timeout=10)
        except Exception:  # noqa: BLE001
            pass
        self.set_base_prompt(alt_prompt_terminator=">")

    def check_config_mode(self, *args, **kwargs) -> bool:  # pragma: no cover
        return False


AUTHZ_FAILED = re.compile(r"command authori[sz]ation failed|authori[sz]ation (?:failed|denied)", re.I)


class CommandRejected(RuntimeError):
    """O equipamento recusou o comando enquanto ele era digitado (sem permissão ou inexistente)."""


class JunosSSH(JuniperSSH):
    """Junos: a CLI confere cada palavra ao receber o espaço. Se o usuário não tem permissão para o comando (ou ele
    não existe), ela mostra o erro, apaga o espaço e redesenha a linha a cada palavra: o eco nunca aparece inteiro e
    o Netmiko esperaria o tempo limite. Aqui a recusa é reconhecida na hora."""

    _REJECTED = r"(?:syntax error|unknown command)[^\n]*\n"

    def command_echo_read(self, cmd: str, read_timeout: float) -> str:
        out = self.read_until_pattern(pattern=rf"(?:{re.escape(cmd)}|{self._REJECTED})", read_timeout=read_timeout)
        m = re.search(self._REJECTED, out)
        if m and cmd not in out:
            self.clear_buffer()            # o resto das palavras recusadas; a sessão continua utilizável
            raise CommandRejected(m[0].strip())
        self._read_buffer = out + self._read_buffer
        return super().command_echo_read(cmd, read_timeout)


class A10AcosSSH(A10SSH):
    """A10 Thunder (ACOS) com autorização de comandos por TACACS.

    O `enable` (senha em branco no ACOS) é necessário para os `show` de CGNAT. Com TACACS, o 1º pedido de
    autorização da sessão pode falhar ("% Command authorization failed") ou demorar; o driver padrão esperava o
    eco do comando e travava. Aqui: lê até o prompt ou o pedido de senha com espera longa, e repete o `enable`
    se a autorização falhar. A paginação também é desligada com nova tentativa. Nenhum comando de configuração
    é enviado.
    """

    enable_attempts = 3
    enable_timeout = 40.0         # a autorização TACACS do A10 pode levar ~15 s

    def session_preparation(self) -> None:
        self._test_channel_read(pattern=r"[>#]")
        self.set_base_prompt()
        self.a10_enable()
        self.a10_paging()

    def _prompt_or(self, extra: str) -> str:
        return rf"(?:{re.escape(self.base_prompt)}[^\n]*[>#]\s*$|{extra})"

    def a10_enable(self) -> None:
        if self.check_enable_mode():
            return
        last, asked_pw = "", False
        for attempt in range(1, self.enable_attempts + 1):
            self.write_channel(self.normalize_cmd(assert_session_command("enable", "a10")))
            out = self.read_until_pattern(pattern=self._prompt_or(r"[Pp]assword:?\s*$"),
                                          read_timeout=self.enable_timeout, re_flags=re.M)
            if re.search(r"[Pp]assword:?\s*$", out, re.M):
                asked_pw = True
                self.write_channel(self.normalize_cmd(self.secret or ""))      # ACOS: senha de enable em branco
                out += self.read_until_pattern(pattern=self._prompt_or(r"$^"), read_timeout=self.enable_timeout,
                                               re_flags=re.M)
            last = out
            if self.check_enable_mode():
                log.debug("A10: enable ok (tentativa %d)", attempt)
                return
            log.debug("A10: enable sem sucesso (tentativa %d): %s", attempt,
                      "autorização recusada" if AUTHZ_FAILED.search(out) else out.strip()[-80:])
            time.sleep(1.0)
        if AUTHZ_FAILED.search(last):
            reason = _("autorização do comando recusada (TACACS)")
        elif asked_pw:
            reason = (_("senha do enable recusada") + ("" if self.secret else _(" (foi enviada em branco)")))
        else:
            reason = _("prompt não mudou para #")
        raise ValueError(f"Failed to enter enable mode after {self.enable_attempts} attempts: {reason}")

    def a10_paging(self) -> None:
        for _unused in range(2):
            self.write_channel(self.normalize_cmd(assert_session_command("terminal length 0", "a10")))
            out = self.read_until_pattern(pattern=self._prompt_or(r"$^"), read_timeout=self.enable_timeout,
                                          re_flags=re.M)
            if not AUTHZ_FAILED.search(out):
                return
            time.sleep(1.0)
        log.warning("A10: 'terminal length 0' não autorizado — saídas longas podem vir paginadas")
