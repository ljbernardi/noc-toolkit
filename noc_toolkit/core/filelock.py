"""Trava entre processos para arquivos compartilhados (painel, coletas, agendas e CLI).

A gravação atômica (arquivo novo + rename) impede um arquivo pela metade, mas não a perda de alteração: dois processos
que leem o mesmo estado, mudam e gravam ficam só com a mudança do último. A trava cobre ler, alterar e gravar.

É um ``flock`` em ``.<nome do arquivo>.lock``, ao lado do arquivo: some sozinha se o processo morrer e exclui também as
outras threads do mesmo processo. A mesma thread pode pegar de novo a trava que já tem (reentrante).
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import os
import stat
import threading
from pathlib import Path
from typing import Iterator

_held = threading.local()          # travas desta thread: {caminho: quantas vezes}


def lock_path(path: Path) -> Path:
    path = Path(path)
    return path.with_name(f".{path.name}.lock")


def _open(path: Path, data: Path, mode: int, group: str | None) -> int:
    """Abre (ou cria) o arquivo da trava. Criado, fica com dono, grupo e permissão do arquivo protegido: quem altera um
    consegue travar o outro, mesmo que o primeiro uso tenha sido do root."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            return os.open(path, os.O_RDWR)
        except PermissionError:
            return os.open(path, os.O_RDONLY)          # basta para o flock
    uid, gid = -1, -1
    try:
        st = data.stat()
        uid, gid, mode = st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode) & 0o660
    except OSError:                                    # ainda não existe: dono da pasta, se for o root criando
        if os.geteuid() == 0:
            with contextlib.suppress(OSError):
                st = data.parent.stat()
                uid, gid = st.st_uid, st.st_gid
        if group:
            with contextlib.suppress(KeyError):
                gid = grp.getgrnam(group).gr_gid
    with contextlib.suppress(OSError):
        os.fchown(fd, uid, gid)
    with contextlib.suppress(OSError):
        os.fchmod(fd, mode | 0o600)
    return fd


@contextlib.contextmanager
def locked(path: Path, mode: int = 0o600, group: str | None = None) -> Iterator[None]:
    """Trava exclusiva do arquivo ``path`` enquanto o bloco roda. ``mode`` e ``group`` só valem para criar a trava antes
    de o arquivo existir."""
    data = Path(path)
    data.parent.mkdir(parents=True, exist_ok=True)
    lock = lock_path(data)
    key = os.path.realpath(lock)
    held: dict[str, int] = _held.__dict__.setdefault("paths", {})
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    fd = _open(lock, data, mode, group)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        held[key] = 1
        try:
            yield
        finally:
            held.pop(key, None)
    finally:
        os.close(fd)                                   # fecha = solta a trava


class FileLock:
    """A mesma trava como atributo: ``self._lock = FileLock(caminho)`` e ``with self._lock:``."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._local = threading.local()

    def __enter__(self) -> "FileLock":
        cm = locked(self.path)
        cm.__enter__()
        self._local.__dict__.setdefault("stack", []).append(cm)
        return self

    def __exit__(self, *exc) -> None:
        self._local.stack.pop().__exit__(None, None, None)
