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
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

FILE = "ssh_algos.json"
INCOMPATIBLE = "Algoritmos SSH incompatíveis"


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
                elif INCOMPATIBLE in err:
                    data[dev.name] = {"host": dev.host, "legacy": ["só aceita algoritmos SHA-1 (conexão recusada)"],
                                      "when": now, "module": module, "refused": True, "error": err[:300]}


def store(settings: dict[str, Any]) -> SshAlgos:
    gen = settings.get("general") or {}
    return SshAlgos(Path(str(gen.get("state_dir", "state"))).expanduser(), gen.get("state_group"))
