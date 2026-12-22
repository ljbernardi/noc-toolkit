"""Limite de execuções simultâneas das agendas (cron): general.schedule_max_parallel.

Cada ``noc-toolkit schedule run`` ocupa uma "vaga" por tarefa enquanto roda. As vagas são N arquivos de trava
(state/locks/agenda-vaga-<n>.lock) com flock: a trava some sozinha se o processo morrer (sem vaga presa). Sem vaga
livre, a tarefa **espera na fila** (general.schedule_queue_minutes) e, passado o prazo, é **pulada** — registrada no
log das agendas como "pulada" para aparecer no painel.

0 = sem limite (comportamento antigo).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from .i18n import gettext as _

LOCK_DIR = "locks"
PREFIX = "agenda-vaga-"


class NoSlot(Exception):
    """Todas as vagas ocupadas durante todo o prazo da fila."""


@dataclass
class Limits:
    max_parallel: int = 0
    queue_minutes: float = 30.0


def limits(settings: dict[str, Any]) -> Limits:
    g = settings.get("general") or {}
    try:
        n = max(0, min(64, int(g.get("schedule_max_parallel") or 0)))
    except (TypeError, ValueError):
        n = 0
    try:
        q = max(0.0, min(24 * 60.0, float(g.get("schedule_queue_minutes", 30) or 0)))
    except (TypeError, ValueError):
        q = 30.0
    return Limits(n, q)


def _dir(state_dir: Path) -> Path:
    return Path(state_dir) / LOCK_DIR


@contextlib.contextmanager
def slot(state_dir: Path, lim: Limits, job: str, on_wait: Any = None, poll: float = 5.0) -> Iterator[int]:
    """Ocupa uma vaga enquanto o bloco roda; devolve o número da vaga (0 = sem limite)."""
    if lim.max_parallel <= 0:
        yield 0
        return
    d = _dir(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + lim.queue_minutes * 60
    warned = False
    while True:
        for i in range(1, lim.max_parallel + 1):
            path = d / f"{PREFIX}{i}.lock"
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o660)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                continue
            try:
                os.ftruncate(fd, 0)
                os.write(fd, json.dumps({"job": job, "pid": os.getpid(),
                                         "since": datetime.now().isoformat(timespec="seconds")}).encode())
                yield i
            finally:
                with contextlib.suppress(OSError):
                    os.ftruncate(fd, 0)
                os.close(fd)                 # fecha = solta a trava
            return
        if time.monotonic() >= deadline:
            raise NoSlot(_("as {max_parallel} vaga(s) de execução simultânea ficaram ocupadas por {queue_minutes:g} min", max_parallel=lim.max_parallel, queue_minutes=lim.queue_minutes))
        if on_wait and not warned:
            on_wait(busy(state_dir, lim.max_parallel))
            warned = True
        time.sleep(min(poll, max(0.05, deadline - time.monotonic())))


def busy(state_dir: Path, max_parallel: int) -> list[dict[str, Any]]:
    """Vagas ocupadas agora: [{"slot", "job", "pid", "since"}]. Confere a trava de verdade (sem dono = livre)."""
    out: list[dict[str, Any]] = []
    d = _dir(state_dir)
    n = max(max_parallel, len(list(d.glob(f"{PREFIX}*.lock"))) if d.is_dir() else 0)
    for i in range(1, n + 1):
        path = d / f"{PREFIX}{i}.lock"
        if not path.exists():
            continue
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
                continue                      # conseguiu: ninguém segura esta vaga
            except OSError:
                pass
            try:
                info = json.loads(path.read_text(encoding="utf-8") or "{}")
            except (OSError, ValueError):
                info = {}
            out.append({"slot": i, **info})
        finally:
            os.close(fd)
    return out
