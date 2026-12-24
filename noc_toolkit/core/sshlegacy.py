"""Algoritmos SSH negociados por equipamento na última coleta (state/ssh_algos.json).

Cada coleta grava, por equipamento, o que a conexão negociou (troca de chaves, host key, cifra, MAC, versão do SSH)
e o que ainda depende de SHA-1. Equipamento que recusou a conexão por algoritmo incompatível também entra (é o que
acontece com ssh.legacy_algorithms: false num equipamento que só fala SHA-1). O painel usa isso em
Equipamentos → SSH com SHA-1, para liberar o legado só onde precisa.
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator
from . import i18n
from .i18n import N_, msg as _

FILE = "ssh_algos.json"
_probe_log = logging.getLogger("noc_toolkit.sshprobe")
_probe_log.propagate = False                   # o paramiko loga a recusa com traceback: aqui é resultado esperado
_probe_log.addHandler(logging.NullHandler())
INCOMPATIBLE = N_("Algoritmos SSH incompatíveis")


class SshAlgos:
    def __init__(self, state_dir: Path, group: str | None = None) -> None:
        self.path = Path(state_dir) / FILE
        self.group = group or None

    def load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    @contextlib.contextmanager
    def _edit(self) -> Iterator[dict[str, dict[str, Any]]]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path.with_name("." + FILE + ".lock"), os.O_RDWR | os.O_CREAT, 0o660)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            data = self.load()
            yield data
            tmp = self.path.with_name(f".{FILE}.{os.getpid()}.tmp")
            f2 = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o660)
            with os.fdopen(f2, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
            if self.group:
                with contextlib.suppress(KeyError, OSError):
                    os.chown(tmp, -1, grp.getgrnam(self.group).gr_gid)
            os.chmod(tmp, 0o660)  # painel e coletas com usuários diferentes (general.state_group)  # nosec B103
            os.replace(tmp, self.path)
        finally:
            os.close(fd)

    def record(self, results: Iterable[Any], module: str = "") -> None:
        """results: DeviceResult (device, ssh, ssh_legacy, error). Só atualiza quem conectou ou recusou por algoritmo."""
        now = datetime.now().isoformat(timespec="seconds")
        with self._edit() as data:
            for r in results:
                dev = getattr(r, "device", None)
                if dev is None:
                    continue
                err = getattr(r, "error", "") or ""
                info = dict(getattr(r, "ssh", None) or {})
                info.pop("jump_key", None)
                if info.get("kex") or info.get("host_key"):
                    data[dev.name] = {"host": dev.host, **info, "legacy": list(getattr(r, "ssh_legacy", []) or []),
                                      "when": now, "module": module, "refused": False}
                elif i18n.has_text(err, INCOMPATIBLE):
                    data[dev.name] = {"host": dev.host, "legacy": [_("só aceita algoritmos SHA-1 (conexão recusada)")],
                                      "when": now, "module": module, "refused": True, "error": err[:300]}


def store(settings: dict[str, Any]) -> SshAlgos:
    gen = settings.get("general") or {}
    return SshAlgos(Path(str(gen.get("state_dir", "state"))).expanduser(), gen.get("state_group"))


# ------------------------------------------------------------------------------------------- verificação sem login
PROBE_MODULE = "verificação"


def _handshake(device: Any, settings: dict[str, Any], disabled: dict | None, timeout: float) -> dict[str, str]:
    """Só a troca de chaves SSH (como o hostkeys scan): não autentica nem roda comandos."""
    import socket

    import paramiko

    from .sshinfo import install_kex_hook, transport_info
    install_kex_hook()
    sock = None
    if getattr(device, "jump_host", ""):
        from . import jumphost
        sock = jumphost.open_channel(device.jump_host, settings, device.host, device.port or 22, timeout=timeout)
    else:
        sock = socket.create_connection((device.host, int(device.port or 22)), timeout=timeout)
    t = paramiko.Transport(sock, disabled_algorithms=disabled or None)
    t.banner_timeout = timeout
    t.set_log_channel("noc_toolkit.sshprobe")   # recusa por algoritmo é resultado esperado, não traceback na tela
    try:
        t.start_client(timeout=timeout)
        return transport_info(t)
    finally:
        t.close()
        sock.close()


def _incompatible(exc: BaseException) -> bool:
    return "incompatible" in str(exc).lower() or "no acceptable" in str(exc).lower()


def probe(device: Any, settings: dict[str, Any], timeout: float = 8.0) -> dict[str, Any]:
    """Descobre se o equipamento PRECISA de SHA-1: tenta primeiro sem nenhum algoritmo SHA-1; só se o equipamento
    recusar, tenta de novo com eles para registrar o que ele negocia. Devolve {"status": "atual"|"sha1"|"erro", ...}."""
    from .connection import LEGACY_SHA1
    from .sshinfo import legacy_reasons
    ssh_cfg = settings.get("ssh") or {}
    base = {k: list(v) for k, v in (ssh_cfg.get("disabled_algorithms") or {}).items()}
    strict = {k: sorted(set(base.get(k, [])) | set(v)) for k, v in LEGACY_SHA1.items()}
    strict.update({k: v for k, v in base.items() if k not in strict})
    try:
        info = _handshake(device, settings, strict, timeout)
        return {"status": "atual", "info": info, "legacy": legacy_reasons(info)}
    except Exception as exc:  # noqa: BLE001 — timeout, recusa, jump host: vira status
        if not _incompatible(exc):
            return {"status": "erro", "error": str(exc)[:200] or type(exc).__name__}
    try:
        info = _handshake(device, settings, base or None, timeout)
    except Exception as exc:  # noqa: BLE001
        return {"status": "erro", "error": str(exc)[:200] or type(exc).__name__}
    reasons = legacy_reasons(info) or [_("só negocia com algoritmos SHA-1")]
    return {"status": "sha1", "info": info, "legacy": reasons}


def scan(devices: list[Any], settings: dict[str, Any], workers: int = 10, timeout: float = 8.0,
         progress: Any = None, state_dir: Path | None = None) -> dict[str, Any]:
    """Verifica vários equipamentos em paralelo e grava em state/ssh_algos.json. progress(feitos, total)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    import paramiko  # noqa: F401 — antes das threads: a primeira carga em paralelo pode dar _DeadlockError
    results: dict[str, dict[str, Any]] = {}
    total = len(devices)
    with ThreadPoolExecutor(max_workers=max(1, min(int(workers or 10), 50))) as ex:
        futs = {ex.submit(probe, d, settings, timeout): d for d in devices}
        for n, f in enumerate(as_completed(futs), 1):
            results[futs[f].name] = f.result()
            if progress:
                progress(n, total)
    now = datetime.now().isoformat(timespec="seconds")
    st = SshAlgos(state_dir, (settings.get("general") or {}).get("state_group")) if state_dir else store(settings)
    by_name = {d.name: d for d in devices}
    with st._edit() as data:
        for name, r in results.items():
            if r["status"] == "erro":
                continue                    # sem resposta: mantém o que a última coleta registrou
            data[name] = {"host": by_name[name].host, **r["info"], "legacy": r["legacy"], "when": now,
                          "module": PROBE_MODULE, "refused": False}
    return {"total": total, "results": results,
            "sha1": sorted(n for n, r in results.items() if r["status"] == "sha1"),
            "atual": sorted(n for n, r in results.items() if r["status"] == "atual"),
            "erro": sorted(n for n, r in results.items() if r["status"] == "erro")}
