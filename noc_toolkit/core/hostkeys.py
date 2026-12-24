"""Host keys SSH dos equipamentos: busca, conferência com o known_hosts e alerta de troca.

- ``scan``: abre só o transporte SSH (sem autenticar, sem comandos) e devolve a host key do equipamento.
- ``verify``: para cada equipamento, sem entrada no known_hosts → grava (com ``add=True``); com entrada → confere
  usando os mesmos tipos de chave que a coleta negocia; diferente → **alerta** em ``state/hostkeys.json``. O
  known_hosts nunca é alterado para um equipamento com chave já conhecida.
- ``replace``: troca a chave de um equipamento em alerta, só se a chave vista de novo agora for a mesma do alerta
  (quem aprovou viu exatamente aquela fingerprint). Cópia ``known_hosts.bak-<data>`` antes.
- ``record_mismatch``: a coleta caiu em ``BadHostKeyException`` → o mesmo alerta.
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import hmac
import json
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

from .models import Device
from .sshinfo import host_lookup_key, known_hosts_files
from .i18n import gettext as _

STATE_FILE = "hostkeys.json"
# tipo gravado no known_hosts → algoritmos que o negociam (RSA: assinatura SHA-2 ou SHA-1)
FAMILY = {
    "ssh-ed25519": ["ssh-ed25519"],
    "ecdsa-sha2-nistp256": ["ecdsa-sha2-nistp256"],
    "ecdsa-sha2-nistp384": ["ecdsa-sha2-nistp384"],
    "ecdsa-sha2-nistp521": ["ecdsa-sha2-nistp521"],
    "ssh-rsa": ["rsa-sha2-512", "rsa-sha2-256", "ssh-rsa"],
    "ssh-dss": ["ssh-dss"],
}


class HostKeyError(Exception):
    pass


# ---------------------------------------------------------------------------------------------- fingerprints
def fingerprints(key_type: str, b64: str) -> dict[str, str]:
    raw = base64.b64decode(b64)
    sha = base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    md5 = hashlib.md5(raw, usedforsecurity=False).hexdigest()  # noqa: S324 — só exibição (Huawei/Cisco mostram MD5)
    return {"type": key_type, "sha256": f"SHA256:{sha}", "md5": "MD5:" + ":".join(md5[i:i + 2] for i in range(0, 32, 2))}


def _key_dict(key) -> dict[str, str]:
    return {"type": key.get_name(), "b64": key.get_base64(), **{k: v for k, v in
                                                               fingerprints(key.get_name(), key.get_base64()).items()
                                                               if k != "type"}}


# ---------------------------------------------------------------------------------------------- busca
def scan(host: str, port: int = 22, key_types: list[str] | None = None, timeout: float = 8.0,
         disabled_algorithms: dict | None = None, sock: Any = None):
    """Host key do equipamento (paramiko PKey). Só a troca de chaves: não autentica nem roda comandos.
    sock: canal já aberto até o equipamento (jump host)."""
    import paramiko

    if sock is None:
        sock = socket.create_connection((host, int(port)), timeout=timeout)
    t = paramiko.Transport(sock, disabled_algorithms=disabled_algorithms or None)
    t.banner_timeout = timeout
    try:
        if key_types:
            sec = t.get_security_options()
            wanted = [k for k in key_types if k in sec.key_types]
            if not wanted:
                raise HostKeyError(_("tipos de chave não suportados: {key_types}", key_types=', '.join(key_types)))
            sec.key_types = wanted
        t.start_client(timeout=timeout)
        return t.get_remote_server_key()
    finally:
        t.close()
        sock.close()


# ---------------------------------------------------------------------------------------------- known_hosts
def target_file(ssh_cfg: dict[str, Any]) -> Path:
    """Onde o toolkit grava: ssh.known_hosts_file (padrão ~/.ssh/known_hosts)."""
    return Path(str(ssh_cfg.get("known_hosts_file") or "~/.ssh/known_hosts")).expanduser()


def load_known(ssh_cfg: dict[str, Any]):
    import paramiko

    keys = paramiko.HostKeys()
    for f in known_hosts_files(ssh_cfg):
        if f.is_file():
            try:
                keys.load(str(f))
            except (OSError, UnicodeDecodeError):
                continue
    return keys


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name("." + path.name + ".lock")
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _ensure(path: Path) -> None:
    if not path.parent.exists():
        path.parent.mkdir(parents=True)
        os.chmod(path.parent, 0o700)
    if not path.exists():
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))


def append_key(ssh_cfg: dict[str, Any], name: str, key_type: str, b64: str, note: str = "") -> Path:
    path = target_file(ssh_cfg)
    with _locked(path):
        _ensure(path)
        text = path.read_text(encoding="utf-8", errors="replace") if path.stat().st_size else ""
        with path.open("a", encoding="utf-8") as fh:
            if text and not text.endswith("\n"):
                fh.write("\n")
            if note:
                fh.write(f"# {' '.join(note.split())}\n")
            fh.write(f"{name} {key_type} {b64}\n")
    return path


def _host_matches(field: str, name: str) -> bool:
    for h in field.split(","):
        if h.startswith("|1|"):
            try:
                salt, digest = (base64.b64decode(x) for x in h[3:].split("|", 1))
            except (ValueError, TypeError):
                continue
            if hmac.compare_digest(hmac.new(salt, name.encode(), hashlib.sha1).digest(), digest):
                return True
        elif h == name:
            return True
    return False


def remove_host(path: Path, name: str) -> int:
    """Tira as linhas do host (texto ou com hash) do arquivo, no próprio arquivo, com cópia antes."""
    if not path.is_file():
        return 0
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    keep, n = [], 0
    for ln in lines:
        parts = ln.split()
        if parts and not ln.lstrip().startswith("#"):
            field = parts[1] if parts[0].startswith("@") and len(parts) > 1 else parts[0]
            if _host_matches(field, name):
                n += 1
                continue
        keep.append(ln)
    if n:
        bak = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
        fd = os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.writelines(lines)
        with path.open("r+", encoding="utf-8") as fh:            # no próprio arquivo: mantém dono e permissão
            fh.write("".join(keep))
            fh.truncate()
    return n


# ---------------------------------------------------------------------------------------------- alertas
def _state_path(state_dir: Path) -> Path:
    return Path(state_dir) / STATE_FILE


def load_state(state_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads(_state_path(state_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state_dir: Path, data: dict[str, Any]) -> None:
    p = _state_path(state_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


@contextmanager
def _state(state_dir: Path) -> Iterator[dict[str, Any]]:
    with _locked(_state_path(state_dir)):
        data = load_state(state_dir)
        yield data
        _save_state(state_dir, data)


def alerts(state_dir: Path) -> list[dict[str, Any]]:
    """Trocas de host key pendentes (as mais recentes primeiro)."""
    rows = [{"key": k, **v} for k, v in (load_state(state_dir).get("changed") or {}).items()]
    return sorted(rows, key=lambda r: r.get("seen", ""), reverse=True)


def _set_alert(state_dir: Path, device: Device, old: list[dict], new: dict, source: str) -> bool:
    """Grava/atualiza o alerta; True quando é novo ou a chave nova mudou."""
    name = host_lookup_key(device)
    now = datetime.now().isoformat(timespec="seconds")
    with _state(state_dir) as st:
        ch = st.setdefault("changed", {})
        cur = ch.get(name)
        fresh = not cur or (cur.get("new") or {}).get("b64") != new.get("b64")
        ch[name] = {"device": device.name, "host": device.host, "port": int(device.port or 22),
                    "old": old, "new": new, "first": (cur or {}).get("first", now) if not fresh else now,
                    "seen": now, "source": source}
    return fresh


def _clear_alert(state_dir: Path, name: str) -> None:
    with _state(state_dir) as st:
        (st.get("changed") or {}).pop(name, None)


def record_mismatch(state_dir: Path, device: Device, got, expected) -> None:
    """A coleta recusou a conexão (BadHostKeyException): vira alerta para o administrador revisar."""
    old = [_key_dict(expected)] if expected is not None else []
    _set_alert(state_dir, device, old, _key_dict(got), "coleta")


def _scan_dev(device: Device, settings: dict[str, Any] | None, timeout: float, dis: dict | None,
              key_types: list[str] | None = None):
    """scan direto ou, com jump_host (e settings), por um canal aberto no jump host."""
    sock = None
    if getattr(device, "jump_host", "") and settings is not None:
        from . import jumphost
        sock = jumphost.open_channel(device.jump_host, settings, device.host, device.port or 22, timeout=timeout)
    return scan(device.host, device.port or 22, key_types=key_types, timeout=timeout, disabled_algorithms=dis,
                sock=sock)


def _stored(known, name: str) -> list[dict[str, str]]:
    entry = known.lookup(name)
    return [_key_dict(k) for k in entry.values()] if entry else []


# ---------------------------------------------------------------------------------------------- conferência
def check_device(device: Device, ssh_cfg: dict[str, Any], known, timeout: float = 8.0,
                 settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """{"status": ok|added|changed|fail|new, ...} sem gravar nada. Com jump_host (e settings), busca pelo jump
    host; chave nova é comparada com a que o jump host conhece ("jump": confere | desconhecida; outra = fail)."""
    name = host_lookup_key(device)
    old = _stored(known, name)
    from .connection import legacy_disabled
    dis = legacy_disabled(ssh_cfg, device)
    jh = getattr(device, "jump_host", "") if settings is not None else ""
    if jh:
        settings = dict(settings, ssh=ssh_cfg)
    scan = lambda **kw: _scan_dev(device, settings, timeout, dis, **kw)  # noqa: E731
    try:
        if not old:
            key = scan()
            r = {"status": "new", "name": name, "new": _key_dict(key), "old": []}
            if jh:
                from . import jumphost
                r["via"] = jh
                try:
                    jk = jumphost._jump_known(jh, settings, device.host, device.port or 22)
                except Exception:  # noqa: BLE001
                    jk = []
                same_type = [b for t, b in jk if t == key.get_name()]
                r["jump"] = "confere" if key.get_base64() in same_type else "desconhecida"
                if same_type and r["jump"] != "confere":
                    return {"status": "fail", "name": name, "via": jh, "old": [],
                            "error": _("o jump host {jh} conhece OUTRA chave {get_name} para este equipamento (apresentada: {sha256}) — nada gravado; confira", jh=jh, get_name=key.get_name(), sha256=r['new']['sha256'])}
            return r
        types = [a for o in old for a in FAMILY.get(o["type"], [o["type"]])]
        import paramiko
        try:
            key = scan(key_types=types)
        except (paramiko.SSHException, HostKeyError) as exc:
            if not isinstance(exc, HostKeyError) and "host key" not in str(exc).lower():
                raise
            # o equipamento não oferece mais os tipos gravados: chave (e tipo) trocados
            key = scan()
            return {"status": "changed", "name": name, "new": _key_dict(key), "old": old}
        got = _key_dict(key)
        same = any(o["type"] == got["type"] and o["b64"] == got["b64"] for o in old)
        return {"status": "ok" if same else "changed", "name": name, "new": got, "old": old}
    except Exception as exc:  # noqa: BLE001 — sem resposta, porta fechada, algoritmo...
        return {"status": "fail", "name": name, "error": f"{type(exc).__name__}: {exc}".strip()[:200], "old": old}


def verify(devices: Iterable[Device], ssh_cfg: dict[str, Any], state_dir: Path, add: bool = True,
           workers: int = 10, timeout: float = 8.0, source: str = "verificação",
           settings: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Confere todos; grava as chaves novas (add) e registra/limpa os alertas. Devolve um resultado por equipamento.
    settings: necessário para buscar pelos jump hosts dos equipamentos que têm jump_host."""
    import paramiko  # noqa: F401 — antes das threads: a primeira carga em paralelo pode dar _DeadlockError
    devs = list(devices)
    known = load_known(ssh_cfg)
    try:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 32))) as ex:
            results = list(ex.map(lambda d: check_device(d, ssh_cfg, known, timeout, settings), devs))
    finally:
        if settings is not None and any(getattr(d, "jump_host", "") for d in devs):
            from . import jumphost
            jumphost.close_all()
    for d, r in zip(devs, results):
        r["device"] = d.name
        if r["status"] == "new":
            if add:
                note = ""
                if r.get("via"):
                    note = (_("aprendida pelo jump host {via} ({sha256})", via=r['via'], sha256=r['new']['sha256']) if r.get("jump") == "confere"
                            else _("gravada via jump host {via}, sem confirmação do jump host ({sha256})", via=r['via'], sha256=r['new']['sha256']))
                append_key(ssh_cfg, r["name"], r["new"]["type"], r["new"]["b64"], note=note)
                r["status"] = "added"
        elif r["status"] == "changed":
            r["fresh"] = _set_alert(state_dir, d, r["old"], r["new"], source)
        elif r["status"] == "ok":
            _clear_alert(state_dir, r["name"])
    with _state(state_dir) as st:
        st["last_check"] = datetime.now().isoformat(timespec="seconds")
    return results


def replace(device: Device, ssh_cfg: dict[str, Any], state_dir: Path, expected_b64: str,
            timeout: float = 8.0, settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Aceita a chave nova do alerta: confere de novo e só troca se for a mesma que o administrador viu."""
    name = host_lookup_key(device)
    cur = (load_state(state_dir).get("changed") or {}).get(name)
    if not cur:
        raise HostKeyError(_("{device}: não há troca de host key pendente", device=device.name))
    if cur["new"]["b64"] != expected_b64:
        raise HostKeyError(_("{device}: o alerta mudou desde que a página foi aberta — confira de novo", device=device.name))
    try:
        jset = dict(settings, ssh=ssh_cfg) if settings is not None else None
        from .connection import legacy_disabled
        key = _scan_dev(device, jset, timeout, legacy_disabled(ssh_cfg, device),
                        key_types=FAMILY.get(cur["new"]["type"], [cur["new"]["type"]]))
    except Exception as exc:  # noqa: BLE001
        raise HostKeyError(_("{device}: sem resposta SSH para conferir a chave ({exc})", device=device.name, exc=exc)) from exc
    got = _key_dict(key)
    if got["b64"] != expected_b64:
        _set_alert(state_dir, device, cur.get("old") or [], got, _("conferência na troca"))
        raise HostKeyError(_("{device}: o equipamento apresentou OUTRA chave agora ({sha256}) — nada foi trocado; confira o alerta atualizado", device=device.name, sha256=got['sha256']))
    removed = 0
    for f in known_hosts_files(ssh_cfg):
        if f.is_file() and os.access(f, os.W_OK):
            with _locked(f):
                removed += remove_host(f, name)
    via = getattr(device, "jump_host", "") if settings is not None else ""
    path = append_key(ssh_cfg, name, got["type"], got["b64"],
                      note=_("trocada via jump host {via} ({sha256})", via=via, sha256=got['sha256']) if via else "")
    if via:
        from . import jumphost
        jumphost.close_all()
    _clear_alert(state_dir, name)
    return {"name": name, "removed": removed, "file": str(path), "old": cur.get("old") or [], "new": got}


def dismiss_missing(state_dir: Path, valid_names: set[str]) -> None:
    """Tira alertas de equipamentos que saíram do inventário."""
    with _state(state_dir) as st:
        ch = st.get("changed") or {}
        for k in [k for k, v in ch.items() if v.get("device") not in valid_names]:
            ch.pop(k)
