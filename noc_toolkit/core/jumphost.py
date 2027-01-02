"""Jump host (gateway SSH / bastion): o equipamento é acessado através de outro servidor SSH.

Definição em ``settings.yaml``::

    jump_hosts:
      bastiao-sul:
        host: 10.20.0.5
        port: 22
        credential: jump          # perfil de credencial (senha no .env/keyring, como os outros)
        learn_host_keys: true     # aceita a chave do equipamento que o jump host já conhece (ver abaixo)
        description: Bastião da regional Sul
      pop-norte:
        host: 172.16.9.10
        credential: jump
        via: bastiao-sul          # só é alcançável a partir do bastiao-sul (encadeado, como ssh -J a,b)

e no inventário, por equipamento (ou em ``defaults``/``groups``): ``jump_host: bastiao-sul``.

Encadeamento: ``via`` indica o jump host pelo qual este é alcançado. O equipamento continua apontando só para o
último (``jump_host: pop-norte``); o caminho completo sai da cadeia de ``via`` (``bastiao-sul → pop-norte``), com no
máximo ``MAX_HOPS`` (5) jump hosts. Cada salto é um canal ``direct-tcpip`` aberto no anterior, com login e host key
conferidos ponta a ponta daqui, como no ``ssh -J a,b,c``.

A conexão com o equipamento é um canal ``direct-tcpip`` aberto no jump host (como o ``ssh -J``): a autenticação
e a verificação da host key do equipamento continuam ponta a ponta, feitas por aqui. Uma conexão por jump host é
reaproveitada por todos os equipamentos da coleta (vários canais na mesma sessão).

Host keys pelo jump host (com ``ssh.strict_host_key_checking: true``):

1. a chave do **jump host** precisa estar no known_hosts deste servidor (o painel mostra a fingerprint e grava
   com um clique, em Configurações → Jump hosts → Testar);
2. a chave do **equipamento** é aceita se já estiver no known_hosts deste servidor (pelo IP/nome do inventário);
3. se não estiver e ``learn_host_keys`` estiver ligado, pergunta ao jump host (``ssh-keygen -F``, no
   ``~/.ssh/known_hosts`` do usuário e no ``/etc/ssh/ssh_known_hosts``) — se o jump host já conhece o
   equipamento **com a mesma chave** que ele apresentou agora, a chave é gravada aqui e a conexão segue.
   Requisito: ``ssh-keygen`` (pacote openssh-client) no jump host e permissão de executar comando. Sem ele (ou sem
   exec, só SFTP), o toolkit lê esses dois arquivos por SFTP e procura o equipamento com o paramiko (entende os
   nomes com hash, ``HashKnownHosts yes``); sem exec e sem SFTP, não aprende;
4. fora isso, a conexão é recusada como antes (chave desconhecida).
"""
from __future__ import annotations

import logging
import re
import shlex
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from .i18n import gettext as _

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,31}$")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-:]{0,252}$")
MAX_HOPS = 5                 # jump hosts encadeados até o equipamento (o mesmo limite no painel e no check-config)

_pool: dict[str, Any] = {}
_lock = threading.RLock()    # só protege os dicionários; nunca fica preso durante uma conexão
_conn_locks: dict[str, Any] = {}      # uma trava por jump host: um bastião fora do ar não segura os equipamentos dos outros
_failed: dict[str, tuple[float, str]] = {}      # jump host → (quando falhou, motivo)
RETRY_S = 30.0               # depois de uma falha, os outros equipamentos dele recebem o mesmo erro sem esperar o timeout


class JumpHostError(RuntimeError):
    pass


@dataclass
class JumpSpec:
    name: str
    host: str
    port: int = 22
    credential: str = "default"
    learn_host_keys: bool = True
    description: str = ""
    via: str = ""


def specs(settings: dict[str, Any]) -> dict[str, JumpSpec]:
    out: dict[str, JumpSpec] = {}
    for name, raw in ((settings or {}).get("jump_hosts") or {}).items():
        raw = raw or {}
        try:
            port = int(raw.get("port", 22) or 22)
        except (TypeError, ValueError):
            port = 22
        out[str(name)] = JumpSpec(str(name), str(raw.get("host", "")).strip(), port,
                                  str(raw.get("credential", "default") or "default"),
                                  raw.get("learn_host_keys", True) is not False, str(raw.get("description", "")),
                                  str(raw.get("via", "") or "").strip())
    return out


def chain(name: str, settings: dict[str, Any], sp: dict[str, JumpSpec] | None = None) -> list[str]:
    """Caminho até o jump host, do primeiro salto (alcançado direto daqui) até ele: [primeiro, ..., name]."""
    sp = specs(settings) if sp is None else sp
    path: list[str] = []
    cur = name
    while cur:
        if cur not in sp:
            raise JumpHostError(_("jump host '{cur}' não existe em jump_hosts (settings.yaml)", cur=cur)
                                + (f" (via de '{path[0]}')" if path else ""))
        if cur in path:
            raise JumpHostError(_("jump host '{v}': caminho em laço ({cur})", v=name, cur=' → '.join(reversed(path + [cur]))))
        path.append(cur)
        if len(path) > MAX_HOPS:
            raise JumpHostError(_("jump host '{v}': mais de {max_hops} jump hosts encadeados ({path} …)", v=name, max_hops=MAX_HOPS, path=' → '.join(reversed(path))))
        cur = sp[cur].via
    return list(reversed(path))


def chain_errors(settings: dict[str, Any]) -> dict[str, str]:
    """Jump hosts cujo caminho não funciona (via inexistente, laço ou mais de MAX_HOPS): nome → motivo."""
    sp = specs(settings)
    out: dict[str, str] = {}
    for n in sp:
        try:
            chain(n, settings, sp)
        except JumpHostError as exc:
            out[n] = str(exc)
    return out


def chain_text(name: str, settings: dict[str, Any]) -> str:
    try:
        return " → ".join(chain(name, settings))
    except JumpHostError as exc:
        return _("(caminho inválido: {exc})", exc=exc)

def problems(settings: dict[str, Any], devices: list[Any] | None = None) -> list[str]:
    """Erros de configuração (check-config): jump host sem host/credencial, equipamento com jump inexistente."""
    out = []
    sp = specs(settings)
    creds = (settings or {}).get("credentials") or {}
    for s in sp.values():
        if not NAME_RE.match(s.name):
            out.append(_("jump_hosts.{s}: nome inválido (minúsculas, números, - ou _)", s=s.name))
        if not s.host or not HOST_RE.match(s.host):
            out.append(_("jump_hosts.{s}: host vazio ou inválido", s=s.name))
        if not 1 <= s.port <= 65535:
            out.append(_("jump_hosts.{s}: porta inválida", s=s.name))
        if s.credential not in creds:
            out.append(_("jump_hosts.{s}: perfil de credencial '{credential}' não existe em credentials", s=s.name, credential=s.credential))
        if s.via == s.name:
            out.append(_("jump_hosts.{s}: via aponta para ele mesmo", s=s.name))
        elif s.via:
            try:
                chain(s.name, settings, sp)
            except JumpHostError as exc:
                out.append(f"jump_hosts.{s.name}: {exc}")
    for d in devices or []:
        j = getattr(d, "jump_host", "")
        if j and j not in sp:
            out.append(_("{d}: jump host '{j}' não existe em jump_hosts", d=d.name, j=j))
    return out


def _known_hosts_files(ssh_cfg: dict[str, Any]) -> list[Path]:
    files = [Path("~/.ssh/known_hosts").expanduser()]
    kh = ssh_cfg.get("known_hosts_file")
    if kh:
        p = Path(str(kh)).expanduser()
        if p not in files:
            files.append(p)
    return files


_hk_lock = threading.Lock()
_hk_cache: dict[tuple[str, ...], tuple[Any, Any]] = {}


def _host_keys(ssh_cfg: dict[str, Any]):
    """known_hosts já interpretado, só para consulta. Relido quando um dos arquivos muda: interpretar mil chaves a cada
    equipamento custava perto de um minuto de CPU numa coleta grande."""
    files = _known_hosts_files(ssh_cfg)

    def sign(f: Path) -> Any:
        try:
            st = f.stat()
        except OSError:
            return None
        return st.st_ino, st.st_mtime_ns, st.st_size
    key = tuple(map(str, files))
    with _hk_lock:
        sig = [sign(f) for f in files]         # antes da leitura: mudança no meio faz reler na próxima
        hit = _hk_cache.get(key)
        if hit is None or hit[0] != sig:
            hit = _hk_cache[key] = (sig, _read_host_keys(ssh_cfg))
        return hit[1]


def _read_host_keys(ssh_cfg: dict[str, Any]):
    import paramiko
    hk = paramiko.HostKeys()
    for f in _known_hosts_files(ssh_cfg):
        if f.exists():
            try:
                hk.load(str(f))
            except (OSError, paramiko.SSHException) as exc:   # linha estragada não impede o resto
                log.warning("known_hosts %s: %s", f, exc)
    return hk


def hostspec(host: str, port: int) -> str:
    return host if int(port) == 22 else f"[{host}]:{port}"


def fingerprint(key: Any) -> str:
    import base64
    import hashlib
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def save_known_host(ssh_cfg: dict[str, Any], host: str, port: int, key: Any, note: str = "") -> Path:
    """Acrescenta a chave ao known_hosts usado pela coleta (o de ssh.known_hosts_file, ou ~/.ssh/known_hosts)."""
    target = _known_hosts_files(ssh_cfg)[-1]
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    line = f"{hostspec(host, port)} {key.get_name()} {key.get_base64()}"
    from .filelock import locked
    with locked(target), target.open("a", encoding="utf-8") as fh:
        if note:
            fh.write(f"# {note}\n")
        fh.write(line + "\n")
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def key_notes(ssh_cfg: dict[str, Any]) -> dict[str, str]:
    """host do known_hosts → comentário "... jump host ..." gravado logo antes da linha da chave (origem)."""
    out: dict[str, str] = {}
    for f in _known_hosts_files(ssh_cfg):
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines() if f.is_file() else []
        except OSError:
            continue
        note = ""
        for ln in lines:
            ln = ln.strip()
            if ln.startswith("#"):
                note = ln.lstrip("# ").strip() if "jump host" in ln else ""
                continue
            if ln and note:
                for h in ln.split()[0].split(","):
                    out[h] = note
            note = ""
    return out


def server_key(host: str, port: int, timeout: float = 10, sock: Any = None, key_type: str | None = None,
               ssh_cfg: dict[str, Any] | None = None) -> Any:
    """Chave pública que o servidor SSH apresenta (sem autenticar)."""
    import socket

    import paramiko
    own = sock is None
    if own:
        sock = socket.create_connection((host, port), timeout=timeout)
    t = paramiko.Transport(sock, disabled_algorithms=(ssh_cfg or {}).get("disabled_algorithms"))
    try:
        if key_type:
            opts = t.get_security_options()
            if key_type in opts.key_types:
                opts.key_types = [key_type]
        t.banner_timeout = timeout
        t.start_client(timeout=timeout)
        return t.get_remote_server_key()
    finally:
        t.close()
        if own:
            try:
                sock.close()
            except OSError:
                pass


def _connect(spec: JumpSpec, settings: dict[str, Any], env: dict[str, Any] | None = None) -> Any:
    import paramiko

    from .credentials import resolve_credential
    from .sshauth import KbdInteractiveSSHClient
    ssh_cfg = settings.get("ssh") or {}
    if env is None:
        env = settings.get("_env")      # painel: variáveis do .env só desta ação (não entram no ambiente)
    cred = resolve_credential(spec.credential, settings, interactive=False, env=env)
    c = KbdInteractiveSSHClient(kbd_first=False)
    if ssh_cfg.get("strict_host_key_checking", True):
        for f in _known_hosts_files(ssh_cfg):
            if f.exists():
                try:
                    c.load_system_host_keys(str(f))
                except (OSError, paramiko.SSHException) as exc:
                    log.warning("known_hosts %s: %s", f, exc)
        c.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())  # só com ssh.strict_host_key_checking: false (escolha explícita do admin)  # nosec B507
    kw: dict[str, Any] = {"username": cred.username, "timeout": ssh_cfg.get("conn_timeout", 15),
                          "auth_timeout": ssh_cfg.get("auth_timeout", 20),
                          "banner_timeout": ssh_cfg.get("banner_timeout", 20), "allow_agent": False,
                          "look_for_keys": False}
    if cred.password:
        kw["password"] = cred.password
    if cred.key_file:
        kw["key_filename"] = cred.key_file
        if cred.key_passphrase:
            kw["passphrase"] = cred.key_passphrase
    if ssh_cfg.get("disabled_algorithms"):
        kw["disabled_algorithms"] = ssh_cfg["disabled_algorithms"]
    if spec.via:                               # salto encadeado: canal aberto no jump host anterior
        kw["sock"] = open_channel(spec.via, settings, spec.host, spec.port,
                                  timeout=float(ssh_cfg.get("conn_timeout", 15)), env=env)
    try:
        c.connect(spec.host, port=spec.port, **kw)
    except paramiko.BadHostKeyException:
        raise JumpHostError(_("jump host {spec} ({host}): HOST KEY TROCADA — a chave do jump host não é a gravada no known_hosts", spec=spec.name, host=spec.host)) from None
    except paramiko.SSHException as exc:
        if "not found in known_hosts" in str(exc):
            raise JumpHostError(_("jump host {spec} ({host}): chave SSH do jump host desconhecida — confira e grave em Configurações → Jump hosts → Testar", spec=spec.name, host=spec.host)) from None
        raise JumpHostError(f"jump host {spec.name} ({spec.host}): {exc}") from None
    except OSError as exc:
        raise JumpHostError(_("jump host {spec} ({host}:{port}) inacessível: {exc}", spec=spec.name, host=spec.host, port=spec.port, exc=exc)) from None
    tr = c.get_transport()
    if tr is not None:
        tr.set_keepalive(30)
    return c


def client(name: str, settings: dict[str, Any], env: dict[str, Any] | None = None) -> Any:
    """Sessão SSH com o jump host (uma por nome, reaproveitada entre equipamentos e threads)."""
    all_sp = specs(settings)
    sp = all_sp.get(name)
    if sp is None:
        raise JumpHostError(_("jump host '{v}' não existe em jump_hosts (settings.yaml)", v=name))
    chain(name, settings, all_sp)              # laço, salto inexistente ou mais de MAX_HOPS: erro antes de conectar
    if (c := _active(name)) is not None:
        return c
    with _lock:
        mine = _conn_locks.setdefault(name, threading.RLock())
    with mine:                                 # salto encadeado pega a trava do anterior; sem laço, não há impasse
        if (c := _active(name)) is not None:
            return c
        with _lock:
            when, why = _failed.get(name, (0.0, ""))
        if why and time.monotonic() - when < RETRY_S:
            raise JumpHostError(why)
        try:
            c = _connect(sp, settings, env)
        except JumpHostError as exc:
            with _lock:
                _failed[name] = (time.monotonic(), str(exc))
            raise
        with _lock:
            _failed.pop(name, None)
            _pool[name] = c
        return c


def _active(name: str) -> Any:
    """Sessão aberta com o jump host, ou None."""
    with _lock:
        c = _pool.get(name)
    tr = c.get_transport() if c is not None else None
    return c if tr is not None and tr.is_active() else None


def open_channel(name: str, settings: dict[str, Any], host: str, port: int, timeout: float = 15,
                 env: dict[str, Any] | None = None) -> Any:
    tr = client(name, settings, env).get_transport()
    try:
        return tr.open_channel("direct-tcpip", (host, int(port)), ("127.0.0.1", 0), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 — paramiko.ChannelException, SSHException, EOFError
        raise JumpHostError(_("jump host {v}: não abriu o caminho até {host}:{port} ({exc}) — o jump host alcança o equipamento? O AllowTcpForwarding está liberado?", v=name, host=host, port=port, exc=exc or type(exc).__name__)) from None


def hop_key(name: str, settings: dict[str, Any], timeout: float = 15) -> Any:
    """Chave que o jump host apresenta, alcançando-o pelo salto anterior (via) quando encadeado. Sem login nele."""
    sp = specs(settings).get(name)
    if sp is None:
        raise JumpHostError(_("jump host '{v}' não existe em jump_hosts (settings.yaml)", v=name))
    chain(name, settings)
    ssh_cfg = settings.get("ssh") or {}
    sock = open_channel(sp.via, settings, sp.host, sp.port, timeout=timeout) if sp.via else None
    return server_key(sp.host, sp.port, timeout=timeout, sock=sock, ssh_cfg=ssh_cfg)


def test_chain(name: str, settings: dict[str, Any], env: dict[str, Any] | None = None,
               timeout: float = 15) -> dict[str, Any]:
    """Testa o caminho inteiro até o jump host, salto por salto, e para no primeiro que falhar.

    Em cada salto: alcança (direto ou por canal no salto anterior), confere a host key no known_hosts e faz o login
    com o perfil dele. Só leitura: não grava chave nem roda comando. Devolve {"path", "hops": [{n, name, host, port,
    via, etapa, ok, msg}], "ok", "stopped": nome do salto que parou ou ""}. Fecha as sessões no fim."""
    try:
        path = chain(name, settings)
    except JumpHostError as exc:
        return {"path": [], "hops": [], "ok": False, "stopped": name, "error": str(exc)}
    sp = specs(settings)
    ssh_cfg = settings.get("ssh") or {}
    strict = ssh_cfg.get("strict_host_key_checking", True)
    if env is not None:
        settings = dict(settings, _env=env)
    hops: list[dict[str, Any]] = []
    out = {"path": path, "hops": hops, "ok": False, "stopped": ""}
    close_all()
    try:
        for i, hn in enumerate(path, 1):
            h = sp[hn]
            row = {"n": i, "name": hn, "host": h.host, "port": h.port, "via": h.via, "ok": False}
            hops.append(row)
            where = _("pelo {via}", via=h.via) if h.via else _("direto deste servidor")
            # 1) alcançar e ler a chave
            row["etapa"] = "rede"
            try:
                sock = open_channel(h.via, settings, h.host, h.port, timeout=timeout) if h.via else None
            except Exception as exc:  # noqa: BLE001
                row["msg"] = _("o {via} não abriu o canal até {host}:{port}: {exc}", via=h.via, host=h.host, port=h.port, exc=exc)
                out["stopped"] = hn
                return out
            try:
                key = server_key(h.host, h.port, timeout=timeout, sock=sock, ssh_cfg=ssh_cfg)
            except Exception as exc:  # noqa: BLE001
                row["msg"] = _("sem resposta SSH em {host}:{port} ({where}): {exc}", host=h.host, port=h.port, where=where, exc=exc)
                out["stopped"] = hn
                return out
            fp = fingerprint(key)
            row["fp"] = f"{key.get_name()} {fp}"
            # 2) host key
            row["etapa"] = "host key"
            known = _host_keys(ssh_cfg).lookup(hostspec(h.host, h.port))
            if known and not any(k.asbytes() == key.asbytes() for k in known.values()):
                row["msg"] = (_("chave {get_name} {fp} DIFERENTE da gravada no known_hosts (troca de servidor ou ataque): confira antes de qualquer coisa", get_name=key.get_name(), fp=fp))
                out["stopped"] = hn
                return out
            if not known and strict:
                row["msg"] = (_("chave {get_name} {fp} ainda não está no known_hosts: use Testar e Confiar no {hn}", get_name=key.get_name(), fp=fp, hn=hn))
                out["stopped"] = hn
                return out
            # 3) login
            row["etapa"] = "login"
            try:
                client(hn, settings, env)
            except Exception as exc:  # noqa: BLE001
                row["msg"] = _("login com o perfil {credential} recusado ou falhou: {exc}", credential=h.credential, exc=exc)
                out["stopped"] = hn
                return out
            row["ok"] = True
            row["msg"] = (_("alcançado {where}, chave conferida{desligada}, login com o perfil {credential} aceito", where=where, desligada='' if known else _(' (verificação desligada)'), credential=h.credential))
        out["ok"] = True
        return out
    finally:
        close_all()


def users_of(name: str, settings: dict[str, Any]) -> list[str]:
    """Jump hosts que passam por este (via = name)."""
    return sorted(n for n, s in specs(settings).items() if s.via == name)


NO_KEYGEN = "#NOCTK-SEM-SSH-KEYGEN"
KNOWN_FILES = (".ssh/known_hosts", "/etc/ssh/ssh_known_hosts")    # relativo = na pasta do usuário (SFTP)
MAX_KNOWN_BYTES = 4 * 1024 * 1024


def lookup_known_lines(lines: list[str], spec: str) -> list[tuple[str, str]]:
    """(tipo, base64) de ``spec`` (host ou [host]:porta) em linhas de known_hosts, pelo paramiko: entende nomes com
    hash (|1|...) e curingas como o ssh-keygen -F. Linhas @revoked/@cert-authority são ignoradas."""
    import os
    import tempfile

    import paramiko
    from paramiko.hostkeys import HostKeyEntry
    keep = []
    for ln in (x.strip() for x in lines):
        if not ln or ln.startswith(("#", "@")):
            continue
        try:                                   # linha estragada não derruba as outras
            if HostKeyEntry.from_line(ln) is not None:
                keep.append(ln)
        except Exception:  # noqa: BLE001
            continue
    if not keep:
        return []
    fd, tmp = tempfile.mkstemp(prefix=".noctk-kh-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(keep) + "\n")
        hk = paramiko.HostKeys()
        try:
            hk.load(tmp)
        except Exception:  # noqa: BLE001 — linha que o paramiko não entende: as outras valem
            return []
        found = hk.lookup(spec)
        return [(k, v.get_base64()) for k, v in (found or {}).items()]
    finally:
        os.unlink(tmp)


def _sftp_known(c: Any, name: str, host: str, port: int) -> list[tuple[str, str]]:
    """Fallback sem ssh-keygen (ou sem exec): lê o known_hosts do jump host por SFTP (só leitura)."""
    try:
        sftp = c.open_sftp()
    except Exception as exc:  # noqa: BLE001 — sem SFTP também: não aprende
        log.info("jump host %s: sem ssh-keygen e sem SFTP (%s); não dá para aprender chaves", name, exc)
        return []
    lines: list[str] = []
    try:
        for path in KNOWN_FILES:
            try:
                with sftp.open(path, "r") as fh:
                    lines += fh.read(MAX_KNOWN_BYTES).decode("utf-8", "replace").splitlines()
            except OSError:
                continue
    finally:
        sftp.close()
    return lookup_known_lines(lines, hostspec(host, port))


def _jump_known(name: str, settings: dict[str, Any], host: str, port: int) -> list[tuple[str, str]]:
    """(tipo, base64) que o jump host tem no known_hosts dele para o equipamento: ``ssh-keygen -F``; sem ele (ou sem
    exec), leitura dos arquivos por SFTP e busca pelo paramiko."""
    if not HOST_RE.match(host):
        return []
    spec = shlex.quote(hostspec(host, port))
    cmd = (f"ssh-keygen -F {spec} 2>/dev/null; ssh-keygen -F {spec} -f /etc/ssh/ssh_known_hosts 2>/dev/null; "
           f"command -v ssh-keygen >/dev/null 2>&1 || echo '{NO_KEYGEN}'")
    c = client(name, settings)
    try:
        _in, out, _err = c.exec_command(cmd, timeout=15)  # host validado (HOST_RE) e passado por shlex.quote  # nosec B601
        text = out.read(256 * 1024).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 — bastião sem shell/exec: tenta por SFTP
        log.info("jump host %s: sem exec (%s); lendo o known_hosts dele por SFTP", name, exc)
        return _sftp_known(c, name, host, port)
    if NO_KEYGEN in text:
        log.info("jump host %s: sem ssh-keygen; lendo o known_hosts dele por SFTP", name)
        return _sftp_known(c, name, host, port)
    keys = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split()
        if parts and parts[0].startswith("@"):
            if parts[0] == "@revoked":
                continue
            parts = parts[1:]
        if len(parts) >= 3:
            keys.append((parts[1], parts[2]))
    return keys


def ensure_device_key(name: str, settings: dict[str, Any], host: str, port: int) -> str:
    """Antes de conectar no equipamento pelo jump host: "conhecida" | "aprendida" | "desconhecida" | "sem-verificar"."""
    ssh_cfg = settings.get("ssh") or {}
    if not ssh_cfg.get("strict_host_key_checking", True):
        return "sem-verificar"
    hk = _host_keys(ssh_cfg)
    if hk.lookup(hostspec(host, port)):
        return "conhecida"
    sp = specs(settings).get(name)
    if sp is None or not sp.learn_host_keys:
        return "desconhecida"
    known = _jump_known(name, settings, host, port)
    if not known:
        return "desconhecida"
    tried: set[str] = set()
    for ktype, b64 in known:
        if ktype in tried:
            continue
        tried.add(ktype)
        try:
            key = server_key(host, port, sock=open_channel(name, settings, host, port), key_type=ktype,
                             ssh_cfg=ssh_cfg)
        except Exception as exc:  # noqa: BLE001
            log.debug("jump %s: chave %s de %s: %s", name, ktype, host, exc)
            continue
        if (key.get_name(), key.get_base64()) in known:
            path = save_known_host(ssh_cfg, host, port, key,
                                   note=_("aprendida pelo jump host {via} ({sha256})", via=name, sha256=fingerprint(key)))
            log.info("%s: host key %s aceita — o jump host %s já conhecia (gravada em %s)", host, fingerprint(key),
                     name, path)
            return "aprendida"
        log.warning("%s: a chave apresentada pelo jump host %s NÃO confere com a que o jump host conhece — "
                    "não foi aceita", host, name)
        return "desconhecida"
    return "desconhecida"


def close_all() -> None:
    with _lock:
        for c in reversed(list(_pool.values())):   # o último salto antes: fecha os canais antes das sessões de baixo
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
        _pool.clear()
        _failed.clear()
