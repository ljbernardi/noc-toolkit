"""Sessões SSH (Netmiko) com bloqueio de comandos que não sejam de leitura."""
from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Protocol

from .credentials import Credential
from .i18n import N_, msg as _
from .inventory import PLATFORMS, SERIES_DEVICE_TYPE
from .models import Device

log = logging.getLogger(__name__)

# Huawei: alguns "display" param a cada bloco com "Are you sure to display next [Y/N]:" — a coleta responde "y"
PAGED_CONFIRM_PLATFORMS = {"huawei"}
_YN_PROMPT = re.compile(r"\[\s*Y\s*/\s*N\s*\]\s*:?\s*$", re.I)
_NEXT_PAGE = re.compile(r"display\s+(?:the\s+)?next", re.I)
MAX_PAGES = 200

# ---- Política de comandos: a fonte única do que o toolkit pode enviar a um equipamento ----
# Comando de coleta (do módulo, do settings ou auxiliar) passa por assert_read_only; comando que só prepara a sessão
# (paginação, enable, partição) passa por assert_session_command. Comando novo entra aqui, nunca por fora.
#
# Somente comandos de leitura: show/display (ou "dir" para listar o flash), com até dois
# pipes de filtro/formatação inofensivos. Pipes que gravam ou desviam a saída (save,
# redirect, tee, append, ...) não estão na lista e são bloqueados.
_PIPE = (r"\|\s*(?:display\s+(?:xml|json|set)|no-more|nomore|last\s+\d{1,5}|section\s+[\w .:%\-]+"
         r"|(?:include|match|exclude|except)\s+[\w .:%\-]+)")
# Exceções a show/display/dir, uma a uma e só na plataforma indicada.
SAVED_CONFIG_CMD = "compare configuration"     # Huawei VRP: só compara a running com o arquivo de inicialização
READ_ONLY_EXCEPTIONS: dict[str, frozenset[str]] = {SAVED_CONFIG_CMD: frozenset({"huawei"})}
_TAIL = r"(?:\s*" + _PIPE + r"){0,2}\s*$"
_READ_ONLY = re.compile(r"^(?:(?:show|display)\s+[\w\s.:/\-]+|dir(?:\s+[\w.:/\-]+)?)" + _TAIL, re.IGNORECASE)
_EXCEPTIONS = {cmd: re.compile("^" + r"\s+".join(map(re.escape, cmd.split())) + _TAIL, re.IGNORECASE)
               for cmd in READ_ONLY_EXCEPTIONS}

# Preparação da sessão, por plataforma: os drivers próprios (core/drivers.py) conferem aqui antes de enviar; os do
# Netmiko enviam por conta própria, e tests/test_command_policy.py confere que não mandam nada fora desta lista.
SESSION_COMMANDS: dict[str, frozenset[str]] = {
    "huawei": frozenset({"screen-length 0 temporary"}),
    "huawei_olt": frozenset({"yes", "undo smart", "enable", "infoswitch cli OFF", "disable", "scroll"}),
    "juniper": frozenset({"cli", "set cli screen-width 511", "set cli complete-on-space off", "set cli screen-length 0"}),
    "cisco_ios": frozenset({"terminal width 511", "terminal length 0"}),
    "cisco_xe": frozenset({"terminal width 511", "terminal length 0"}),
    "cisco_xr": frozenset({"terminal width 511", "terminal length 0"}),
    "cisco_nxos": frozenset({"terminal width 511", "terminal length 0"}),
    "datacom": frozenset(),
    "extreme_exos": frozenset({"disable clipaging", "disable cli prompting"}),
    "zte": frozenset({"terminal length 0"}),
    "nokia": frozenset({"environment mode batch", "exit"}),
    "fiberhome": frozenset({"enable", "terminal length 0"}),
    "a10": frozenset({"enable", "terminal length 0"}),       # e active-partition <nome>
    "hillstone": frozenset({"terminal length 0"}),
    # o "modify cli preference" é a preferência de paginação do próprio usuário no tmsh
    "f5": frozenset({"tmsh", 'run /util bash -c "stty cols 255"', "modify cli preference pager disabled display-threshold 0"}),
}
_ACTIVE_PARTITION = re.compile(r"^active-partition [A-Za-z0-9][A-Za-z0-9_.\-]{0,62}$")


# algoritmos SSH com SHA-1 (troca de chaves, assinatura RSA da host key/da chave do cliente e MAC). O paramiko 4 só
# os usa quando o equipamento não oferece nada melhor; com ssh.legacy_algorithms: false eles ficam desligados e só
# os equipamentos (ou grupos) com legacy_ssh: true no inventário continuam podendo usá-los.
LEGACY_SHA1 = {"kex": ["diffie-hellman-group1-sha1", "diffie-hellman-group14-sha1",
                       "diffie-hellman-group-exchange-sha1"],
               "keys": ["ssh-rsa", "ssh-dss"], "pubkeys": ["ssh-rsa", "ssh-dss"],
               "macs": ["hmac-sha1", "hmac-sha1-96"]}


def legacy_disabled(ssh_cfg: dict[str, Any], device: Any = None) -> dict[str, list[str]] | None:
    """disabled_algorithms do paramiko: os do settings + os SHA-1, se o legado estiver desligado para o equipamento."""
    base = {k: list(v) for k, v in (ssh_cfg.get("disabled_algorithms") or {}).items()}
    dev = (getattr(device, "vars", None) or {}).get("legacy_ssh") if device is not None else None
    allow = bool(dev) if dev is not None else bool(ssh_cfg.get("legacy_algorithms", True))
    if not allow:
        for k, v in LEGACY_SHA1.items():
            base[k] = sorted(set(base.get(k, [])) | set(v))
    return base or None


class UnsafeCommandError(Exception):
    pass


# qualquer caractere de controle no comando: \r (Enter no CLI do equipamento, rodaria um 2º comando), \n, tab (o
# CLI completa o comando), \x0b/\x0c, \x03 (Ctrl-C), DEL, os de 8 bits (\x85...) e os separadores de linha Unicode
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def is_read_only(command: str, platform: str = "") -> bool:
    """O comando está na allowlist? Com ``platform``, uma exceção só vale na plataforma dela."""
    if _CTRL.search(command) or ";" in command:
        return False
    cmd = command.strip(" ")
    if _READ_ONLY.match(cmd):
        return True
    return any(rx.match(cmd) and (not platform or platform in READ_ONLY_EXCEPTIONS[name])
               for name, rx in _EXCEPTIONS.items())


def assert_session_command(command: str, platform: str) -> str:
    """Devolve o comando de preparação da sessão se ele estiver na lista da plataforma; senão, bloqueia."""
    if command in SESSION_COMMANDS.get(platform, ()) or (platform == "a10" and _ACTIVE_PARTITION.match(command)
                                                         and not _CTRL.search(command)):
        return command
    raise UnsafeCommandError(_("Comando de sessão bloqueado (fora da lista de {platform}): {command!r}",
                               platform=platform, command=command))


def assert_read_only(command: str, platform: str = "") -> None:
    if not is_read_only(command, platform):
        raise UnsafeCommandError(_("Comando bloqueado (apenas show/display/dir, compare configuration e pipes de filtro são permitidos): {command!r}", command=command))


# A10 (ACOS): comandos dentro de uma partição L3V vêm como "[partition NOME] show ..." — a sessão troca de
# contexto com `active-partition NOME` (só muda o contexto da CLI, não altera configuração) antes do show.
PARTITION_CMD = re.compile(r"^\[partition ([A-Za-z0-9][A-Za-z0-9_.\-]{0,62})\] (.+)$")
_PARTITION_ERR = re.compile(r"(?:does not exist|not exist|invalid|unrecognized|not found|error)", re.I)


class PartitionError(RuntimeError):
    """Não foi possível entrar na partição (inexistente, sem permissão) — o comando não é executado."""


def split_partition(command: str) -> tuple[str | None, str]:
    m = PARTITION_CMD.match(command)
    return (m[1], m[2]) if m else (None, command)


_AUTHZ_FAILED = re.compile(r"command authori[sz]ation failed|authori[sz]ation (?:failed|denied)", re.I)

# comando negado ao usuário, na saída do próprio comando. Só linha de erro da CLI ("Error: ...", "% ..."): um log ou uma
# descrição que fale de permissão não conta
_DENIED = re.compile(r"^\s*(?:error\s*:|%)[^\n]*(?:\bpermission\b|not authori[sz]ed|authori[sz]ation\s+(?:has\s+)?"
                     r"(?:failed|denied)|insufficient privilege)[^\n]*", re.I | re.M)
_DENIED_MAX_LINES = 8           # a recusa é curta; saída longa é dado


def permission_denied(output: str | None) -> str:
    """Linha em que o equipamento nega o comando por falta de permissão; vazio = não é esse o caso."""
    lines = [ln for ln in (output or "").splitlines() if ln.strip()]
    if len(lines) > _DENIED_MAX_LINES:
        return ""
    m = _DENIED.search("\n".join(lines))
    return m[0].strip()[:200] if m else ""


# plataformas com autenticação lenta: tempos de espera de login com piso de 30 s
SLOW_AUTH_PLATFORMS = frozenset({"a10"})


_libs_lock = threading.Lock()


def _load_ssh_libs() -> None:
    """Carrega Netmiko, paramiko e os drivers, uma thread por vez. A carga é tardia (a CLI inicia mais rápido) e os
    módulos do Netmiko se importam em círculo: workers entrando por módulos diferentes ao mesmo tempo dão _DeadlockError."""
    with _libs_lock:
        import netmiko.ssh_dispatcher  # noqa: F401

        from . import drivers, sshauth  # noqa: F401
        from .sshinfo import install_kex_hook
        install_kex_hook()                 # para o relatório saber qual kex foi negociado


class Session(Protocol):
    def __enter__(self) -> "Session": ...
    def __exit__(self, *exc: Any) -> None: ...
    def run(self, command: str) -> str: ...


class SSHSession:
    def __init__(self, device: Device, credential: Credential, ssh_cfg: dict[str, Any],
                 settings: dict[str, Any] | None = None):
        self.device = device
        self.credential = credential
        self.cfg = ssh_cfg
        self.settings = settings if settings is not None else {"ssh": ssh_cfg}
        self.conn = None
        self.jump_key = ""             # host key do equipamento pelo jump host: conhecida/aprendida/...

    def _params(self) -> dict[str, Any]:
        cred, cfg = self.credential, self.cfg
        params: dict[str, Any] = {
            "device_type": SERIES_DEVICE_TYPE.get((self.device.platform, self.device.series),
                                                  PLATFORMS[self.device.platform]),
            "host": self.device.host,
            "port": self.device.port,
            "username": cred.username,
            "conn_timeout": cfg.get("conn_timeout", 15),
            "auth_timeout": cfg.get("auth_timeout", 20),
            "banner_timeout": cfg.get("banner_timeout", 20),
            "fast_cli": False,
            "session_log": None,  # nunca grava sessão (poderia conter dados sensíveis)
        }
        if cred.password:
            params["password"] = cred.password
        if cred.enable_password is not None:
            params["secret"] = cred.enable_password       # senha do enable (A10, FiberHome...)
        if cred.key_file:
            params.update(use_keys=True, key_file=cred.key_file)
            if cred.key_passphrase:
                params["passphrase"] = cred.key_passphrase
        else:
            params["use_keys"] = False
            params["allow_agent"] = False
        if cfg.get("strict_host_key_checking", True):
            params["ssh_strict"] = True
            params["system_host_keys"] = True
            kh = cfg.get("known_hosts_file")
            if kh and Path(kh).expanduser().exists():
                params["alt_host_keys"] = True
                params["alt_key_file"] = str(Path(kh).expanduser())
        if self.device.platform in SLOW_AUTH_PLATFORMS:
            # A10: o 1º pedido de autenticação de cada conexão leva ~15 s (descartado pelo equipamento)
            params["auth_timeout"] = max(int(params["auth_timeout"]), 30)
            params["banner_timeout"] = max(int(params["banner_timeout"]), 30)
        dis = legacy_disabled(cfg, self.device)
        if dis:
            params["disabled_algorithms"] = dis
        return params

    def __enter__(self) -> "SSHSession":
        log.debug("Conectando em %s (%s:%s)", self.device.name, self.device.host, self.device.port)
        _load_ssh_libs()
        from . import loginslots
        # a vaga vem antes do jump host: o canal aberto por ele não pode ficar parado esperando
        with loginslots.slot(dict(self.settings, ssh=self.cfg), self.credential.profile):
            self._connect()
        return self

    def _connect(self) -> None:
        params = self._params()
        if self.device.jump_host:
            from . import jumphost
            settings = dict(self.settings, ssh=self.cfg)
            self.jump_key = jumphost.ensure_device_key(self.device.jump_host, settings, self.device.host,
                                                       self.device.port)
            params["sock"] = jumphost.open_channel(self.device.jump_host, settings, self.device.host,
                                                   self.device.port, timeout=float(params["conn_timeout"]))
            log.debug("%s: via jump host %s (host key: %s)", self.device.name, self.device.jump_host, self.jump_key)
        if self.device.platform in ("datacom", "fiberhome", "a10", "juniper"):  # drivers próprios (core/drivers.py)
            from .drivers import A10AcosSSH, DatacomDmosSSH, FiberhomeOltSSH, JunosSSH

            cls = {"datacom": DatacomDmosSSH, "fiberhome": FiberhomeOltSSH, "a10": A10AcosSSH,
                   "juniper": JunosSSH}[self.device.platform]
        else:
            from netmiko.ssh_dispatcher import CLASS_MAPPER

            cls = CLASS_MAPPER[params["device_type"]]
        mode = self.cfg.get("keyboard_interactive", True)
        if mode and self.credential.password:
            from .sshauth import KBD_FIRST_PLATFORMS, with_kbd_interactive

            # true = fallback (password, depois keyboard-interactive) — exceto nas plataformas que exigem
            # keyboard-interactive primeiro (A10); "first" = keyboard-interactive primeiro em todas
            first = str(mode).lower() == "first" or self.device.platform in KBD_FIRST_PLATFORMS
            cls = with_kbd_interactive(cls, first)
        self.conn = cls(**params)

    def __exit__(self, *exc: Any) -> None:
        if self.conn is not None:
            try:
                self.conn.disconnect()
            except Exception:  # pragma: no cover
                pass

    def ssh_info(self) -> dict[str, str]:
        """Algoritmos que a conexão negociou (troca de chaves, host key, cifra, MAC, versão do SSH remoto)."""
        from .sshinfo import transport_info

        client = getattr(self.conn, "remote_conn_pre", None)
        get = getattr(client, "get_transport", None)
        return transport_info(get() if callable(get) else None)

    _partition: str = "shared"

    def _enter_partition(self, name: str) -> None:
        if self.device.platform != "a10":
            raise UnsafeCommandError(_("Partições só existem em A10: {v!r}", v=name))
        if name == self._partition:
            return
        log.debug("%s: active-partition %s", self.device.name, name)
        out = self.conn.send_command(assert_session_command(f"active-partition {name}", self.device.platform),
                                     read_timeout=self.cfg.get("read_timeout", 90))
        if _PARTITION_ERR.search(out) or _AUTHZ_FAILED.search(out):
            raise PartitionError(_("não foi possível entrar na partição {v}: {out}", v=name, out=out.strip()[:200]))
        self._partition = name
        # o prompt do ACOS muda com a partição (ex.: "host[cgn-res]-Active#"): reaprende para os próximos comandos
        try:
            self.conn.set_base_prompt()
        except Exception as exc:          # noqa: BLE001 — se não der, segue com o prompt anterior
            log.debug("%s: set_base_prompt após active-partition falhou: %s", self.device.name, exc)

    def run(self, command: str) -> str:
        part, command = split_partition(command)
        assert_read_only(command, self.device.platform)
        if part is not None or self._partition != "shared":
            try:
                self._enter_partition(part or "shared")   # comando sem partição depois de uma: volta ao shared
            except PartitionError as exc:
                return f"% {exc}"                 # vira nota no relatório; a coleta segue nas outras partições
        log.debug("%s: %s", self.device.name, command)
        if self.device.platform in PAGED_CONFIRM_PLATFORMS and self.device.series != "olt":
            return self._run_paged(command)
        out = self.conn.send_command(command, read_timeout=self.cfg.get("read_timeout", 90))
        if _AUTHZ_FAILED.search(out[:300]):
            # TACACS recusou a autorização (o A10 recusa o 1º pedido às vezes): repete uma vez
            log.debug("%s: autorização recusada para %r; repetindo", self.device.name, command)
            time.sleep(1.0)
            out = self.conn.send_command(command, read_timeout=self.cfg.get("read_timeout", 90))
        return out


    def recover(self, timeout: float = 20.0) -> bool:
        """Depois de um comando sem resposta: Ctrl-C interrompe a saída (ou sai do paginador) e a sessão volta ao
        prompt. Se o prompt não voltar, abre outra sessão. False = nem uma nem outra: não dá para seguir."""
        return self._interrupt(timeout) or self._reopen()

    def _reopen(self) -> bool:
        log.debug("%s: abrindo outra sessão", self.device.name)
        self.__exit__(None, None, None)
        self.conn, self._partition = None, "shared"
        try:
            self.__enter__()
            return True
        except Exception as exc:          # noqa: BLE001 — quem chamou decide com o erro original
            log.debug("%s: não consegui abrir outra sessão: %s", self.device.name, exc)
            return False

    def _interrupt(self, timeout: float) -> bool:
        base = getattr(self.conn, "base_prompt", "") or ""
        if not base:
            return False
        try:
            self.conn.write_channel("\x03\n")      # Junos: Ctrl-C com o prompt vazio não mostra nada; o Enter mostra
            self.conn.read_until_pattern(pattern=re.escape(base) + r"[^\n]*[>\]#%]\s*$", read_timeout=timeout)
            return base in self.conn.find_prompt()
        except Exception as exc:          # noqa: BLE001
            log.debug("%s: a sessão não voltou ao prompt depois do Ctrl-C: %s", self.device.name, exc)
            return False

    def _run_paged(self, command: str) -> str:
        """Comando que pode parar perguntando "Are you sure to display next [Y/N]" (Huawei, ex.:
        display radius-server configuration): responde "y" e junta as páginas. Outra pergunta [Y/N] recebe
        "n" (nunca confirma nada além de mostrar a próxima página)."""
        rt = self.cfg.get("read_timeout", 90)
        base = getattr(self.conn, "base_prompt", "") or ""
        pat = (re.escape(base) + r"[^\n]*[>\]#]\s*$|" if base else r"[>\]#]\s*$|") + _YN_PROMPT.pattern
        out = self.conn.send_command(command, expect_string=pat, read_timeout=rt)
        if _AUTHZ_FAILED.search(out[:300]):
            log.debug("%s: autorização recusada para %r; repetindo", self.device.name, command)
            time.sleep(1.0)
            out = self.conn.send_command(command, expect_string=pat, read_timeout=rt)
        for _unused in range(MAX_PAGES):
            if not _YN_PROMPT.search(out[-300:]):
                break
            answer = "y" if _NEXT_PAGE.search(out[-300:]) else "n"
            log.debug("%s: %r pediu confirmação; respondendo %s", self.device.name, command, answer)
            more = self.conn.send_command(answer, expect_string=pat, read_timeout=rt, strip_command=False,
                                          cmd_verify=False)
            out = out.rstrip() + answer + "\n" + more.lstrip("\r\n").removeprefix(answer).lstrip("\r\n")
            if answer == "n":
                break
        return out


_METHOD = {"password": N_("senha (método password)"), "keyboard-interactive": N_("senha (keyboard-interactive)")}


def _auth_info(exc: BaseException) -> dict[str, Any] | None:
    """Tentativas registradas pelo KbdInteractiveSSHClient (procura na cadeia: o Netmiko embrulha a exceção)."""
    seen = 0
    cur: BaseException | None = exc
    while cur is not None and seen < 10:
        info = getattr(cur, "noc_auth", None)
        if info:
            return info
        cur = cur.__cause__ or cur.__context__
        seen += 1
    return None


def auth_failure_text(exc: BaseException) -> str:
    """Mensagem de falha de login dizendo o que foi tentado de fato: método, tipo da chave, resultado e se a
    conexão foi encerrada pelo equipamento."""
    info = _auth_info(exc)
    tail = _("sem acesso: login recusado, nenhum comando executado; confira usuário e senha ou chave do perfil e o motivo no "
             "TACACS/RADIUS (conta bloqueada, demora ou excesso de logins)")
    if not info or not info.get("attempts"):
        return _("Falha de autenticação ({tail})", tail=tail)
    parts: list[str] = []
    tried_password = False
    closed_by_device = False
    for a in info["attempts"]:
        m, r = a.get("method"), a.get("result")
        if r == "not_sent":
            continue
        if m == "publickey":
            what = _("chave {kind}", kind=(a.get('key_type') or 'SSH').removeprefix('ssh-'))
        else:
            what = _(_METHOD[m]) if m in _METHOD else (m or "?")
            tried_password = True
        if r == "ok":
            continue
        if r == "partial":
            parts.append(_("{what} aceita, mas o equipamento pediu outro fator", what=what))
        elif r == "not_allowed":
            allowed = ", ".join(a.get("allowed") or []) or _("nenhum")
            parts.append(_("{what} não aceita pelo equipamento (métodos aceitos: {allowed})", what=what, allowed=allowed))
        elif r == "closed":
            parts.append(_("{what} recusada", what=what))
            closed_by_device = True
        else:
            parts.append(_("{what} recusada", what=what))
    if info.get("closed") and not closed_by_device and parts:
        closed_by_device = True
    text = "; ".join(parts) if parts else _("nenhum método aceito")
    if closed_by_device:
        text += _(" e conexão encerrada pelo equipamento")
    if info.get("has_password") and not tried_password:
        text += _("; senha não tentada")
        if closed_by_device:
            text += _(" (o equipamento desconectou antes; use um perfil sem chave para quem entra por senha)")
    return _("Falha de autenticação: {text} ({tail})", text=text, tail=tail)


def is_read_timeout(exc: BaseException) -> bool:
    """O equipamento não mostrou o prompt (ou o eco do comando) no tempo limite, com a conexão ainda aberta."""
    return type(exc).__name__ == "ReadTimeout" or "pattern not detected" in str(exc).lower()


def classify_error(exc: BaseException, stage: str = "") -> str:
    """Mensagem curta para o relatório. `stage` vazio = falhou ao abrir a sessão (conexão, login, preparação
    da sessão — enable, paginação); preenchido = falhou durante um comando, com a sessão já aberta."""
    name = type(exc).__name__
    text = str(exc)
    low = text.lower()
    first = text.strip().splitlines()[0] if text.strip() else ""
    if isinstance(exc, UnsafeCommandError):
        return str(exc)
    if name == "CommandRejected":
        return _("O equipamento recusou {stage} ({err}): o usuário do toolkit não tem permissão para ele, ou o comando "
                 "não existe nesta versão", stage=stage, err=first)
    if "no acceptable kex" in low or "incompatible ssh peer" in low or "no matching key exchange" in low:
        import paramiko
        old = int(paramiko.__version__.split(".")[0]) >= 5
        return (_("Algoritmos SSH incompatíveis: o equipamento só aceita algoritmos antigos (SHA-1, ex.: "
                  "diffie-hellman-group14-sha1)")
                + (_(" e o paramiko {version} não os suporta mais — rode 'pip install -e .' para voltar ao "
                     "paramiko 4.x", version=paramiko.__version__) if old else
                   _(" — atualize o SSH do equipamento ou habilite algoritmos SHA-2")))
    import paramiko
    if isinstance(exc, paramiko.ChannelException) and not stage:
        return _("Login aceito, mas o equipamento não abriu a sessão ({err}): usuário sem autorização de sessão (nível no "
                 "TACACS/RADIUS) ou limite de sessões SSH", err=first)
    if isinstance(exc, paramiko.BadHostKeyException):
        return _("HOST KEY TROCADA: a chave SSH do equipamento não é a gravada no known_hosts (troca de equipamento, "
                 "reset/atualização do SSH ou ataque). Conexão recusada — revise em Host keys no painel "
                 "ou 'noc-toolkit hostkeys list'.")
    if "known_hosts" in text or "not found in known_hosts" in text:
        return _("Host key desconhecida. Valide a fingerprint e adicione ao known_hosts "
                 "(veja README: 'Host keys').")
    if "authentication timeout" in low:
        return _("Timeout na autenticação — o equipamento não concluiu o login a tempo (aumente ssh.auth_timeout)")
    if "Authentication" in name or "authentication" in low:
        return auth_failure_text(exc)
    if "failed to enter enable mode" in low:
        if "autoriza" in low:
            return _("Login aceito, mas o enable foi recusado pela autorização de comandos (TACACS) — libere o "
                     "enable para o usuário ou ajuste a autorização para usuários locais")
        if "senha" in low:
            return _("Login aceito, mas a senha do enable foi recusada — configure 'enable_password_env' no perfil "
                     "de credencial (settings.yaml) com a senha de enable do equipamento")
        return _("Login aceito, mas o modo enable foi recusado — rode com -v para ver o diálogo")
    if is_read_timeout(exc):
        if stage:
            return _("Sessão aberta, mas o equipamento parou de responder durante {stage} — saída muito grande "
                     "(aumente ssh.read_timeout) ou prompt diferente do esperado; rode com -v para ver o diálogo",
                     stage=stage)
        return _("Login aceito, mas o equipamento não mostrou o prompt esperado ao preparar a sessão (enable / "
                 "paginação) — rode com -v para ver o diálogo")
    if name == "EOFError" or "socket is closed" in low or "connection reset" in low:
        return _("O equipamento encerrou a conexão SSH{when} — tempo de login esgotado, limite de sessões SSH, "
                 "usuário sem autorização de sessão (TACACS/RADIUS) ou política do equipamento; rode com -v",
                 when=_(" durante {stage}", stage=stage) if stage else _(" logo após o login"))
    if "tcp connection to device failed" in low:
        return _("Timeout na conexão TCP — equipamento inalcançável ou porta SSH bloqueada")
    if "Connection refused" in text:
        return _("Conexão recusada na porta SSH")
    if "Timeout" in name or "timed out" in low or "timeout" in low:
        if stage:
            return _("Timeout durante {stage}, com a sessão já aberta — rode com -v para ver o diálogo", stage=stage)
        if "banner" in low:
            return _("Timeout esperando o banner SSH — o equipamento aceitou a conexão mas não respondeu")
        return _("Timeout — equipamento inalcançável ou porta SSH bloqueada")
    return f"{name}: {first}" if first else _("{name}: erro desconhecido", name=name)
