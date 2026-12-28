"""Drivers SSH para plataformas sem suporte nativo no Netmiko."""
from __future__ import annotations

import logging
import re
import time

from netmiko.a10.a10_ssh import A10SSH
from netmiko.cisco_base_connection import CiscoSSHConnection
from netmiko.exceptions import ReadTimeout
from netmiko.f5.f5_tmsh_ssh import F5TmshSSH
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


class F5TmosSSH(F5TmshSSH):
    """F5 BIG-IP (tmsh), sem alterar nada no equipamento.

    O driver do Netmiko desliga a paginação com `modify cli preference`, que grava uma preferência na conta do usuário,
    e ajusta a largura pelo bash. Aqui nenhum dos dois é enviado: a largura já vem do terminal pedido no SSH, e a
    paginação é respondida na leitura (espaço no `less`, "y" em "Display all N items? (y/n)"). Só entra no tmsh se a
    conta cair no bash, com `-q`, que evita a pergunta.
    """

    _PAGER = r"-*\(less[^)\n]*\)-*|\(END\)"
    _ASK = r"Display all \d+ items\?\s*\(y(?:/| or )n\)"
    MAX_PAGES = 2000

    def session_preparation(self) -> None:
        self.ansi_escape_codes = True             # o less redesenha a linha do prompt dele
        self._config_mode = False
        self._test_channel_read(pattern=r"#\s*$")
        self.set_base_prompt()
        if "(tmos" not in self.base_prompt:
            self.write_channel(self.normalize_cmd(assert_session_command("tmsh -q", "f5")))
            self.read_until_pattern(pattern=r"\(tmos[^\n]*#\s*$", read_timeout=30)
            self.set_base_prompt()

    def send_command(self, command_string: str, read_timeout: float = 90.0, **kwargs):  # type: ignore[override]
        prompt = re.escape(self.base_prompt) + r"#\s*$"
        stop = rf"(?:{prompt}|(?:{self._PAGER}|{self._ASK})\s*$)"
        out = super().send_command(command_string, expect_string=stop, read_timeout=read_timeout, strip_prompt=False,
                                   **kwargs)
        for _unused in range(self.MAX_PAGES):
            tail = out[-200:]
            if re.search(rf"(?:{self._ASK})\s*$", tail):
                out = re.sub(rf"(?:{self._ASK})\s*$", "", out)
                more = self._answer_yes(stop, read_timeout)
            elif m := re.search(rf"(?:{self._PAGER})\s*$", tail):
                out = out[:len(out) - len(tail) + m.start()]
                self.write_channel("q" if "END" in m[0] or "100%" in m[0] else " ")
                more = self.read_until_pattern(pattern=stop, read_timeout=read_timeout)
                more = more.removeprefix("\n")     # o "\r" que apaga a linha do less chega como quebra de linha
            else:
                return re.sub(prompt, "", out).rstrip("\n")
            out += more
        self.write_channel("q")
        raise ReadTimeout(_("F5: a saída de '{cmd}' não terminou em {n} páginas", cmd=command_string, n=self.MAX_PAGES))

    def _answer_yes(self, stop: str, read_timeout: float) -> str:
        """Conforme a versão, a pergunta aceita a tecla sozinha ou espera o Enter."""
        self.write_channel("y")
        try:
            first = self.read_until_pattern(pattern=rf"(?:\n|{stop})", read_timeout=5)
        except ReadTimeout:
            self.write_channel(self.RETURN)
            first = self.read_until_pattern(pattern=rf"(?:\n|{stop})", read_timeout=read_timeout)
        if not re.search(stop, first):
            first += self.read_until_pattern(pattern=stop, read_timeout=read_timeout)
        return re.sub(r"^y?\s*\n", "", first)
