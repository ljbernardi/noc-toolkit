"""Limite de logins simultâneos por perfil de credencial: ssh.max_logins_per_credential.

Servidores TACACS/RADIUS podem recusar uma senha certa quando chegam logins demais ao mesmo tempo. Com o limite, no
máximo N logins do mesmo perfil ficam em andamento no servidor inteiro: a conta soma todas as coletas, agendas e
testes do painel, que são processos separados. Sessão já aberta não conta: a vaga vai da conexão até a sessão ficar
pronta para comandos, e o resto da coleta segue com todos os workers.

As vagas são travas flock em state/locks/login-<perfil>-<n>.lock, como as das agendas (core/jobslots.py): se o processo
morrer, a vaga libera sozinha. Se a trava não puder ser usada (permissão, disco), o login segue sem limite.

0 = sem limite (padrão): nada é criado nem esperado.
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import hashlib
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Iterator

from .jobslots import LOCK_DIR

log = logging.getLogger(__name__)
MAX = 200
MAX_WAIT_S = 1800.0          # cada login tem tempo limite; esperar mais que isto indica trava presa num processo parado


def limit(settings: dict[str, Any]) -> int:
    try:
        return max(0, min(MAX, int((settings.get("ssh") or {}).get("max_logins_per_credential") or 0)))
    except (TypeError, ValueError):
        return 0


def _prefix(profile: str) -> str:
    """Nome de arquivo do perfil. O hash separa perfis que ficariam iguais depois de trocar os caracteres."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", profile)[:40]
    return f"login-{safe}-{hashlib.sha256(profile.encode()).hexdigest()[:8]}"


def _open(path: Path, group: str | None) -> int:
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o660)
    except FileExistsError:
        return os.open(path, os.O_RDONLY)          # basta para o flock, mesmo criado por outro usuário
    if group:                                      # painel e coletas podem rodar com usuários diferentes
        with contextlib.suppress(KeyError, OSError):
            os.fchown(fd, -1, grp.getgrnam(group).gr_gid)
    with contextlib.suppress(OSError):
        os.fchmod(fd, 0o660)       # 660 de propósito: painel e coletas com usuários diferentes  # nosec B103
    return fd


def _take(folder: Path, profile: str, n: int, group: str | None) -> int | None:
    """Descritor da vaga ocupada; None = todas ocupadas. OSError = as travas não podem ser usadas."""
    for i in range(1, n + 1):
        fd = _open(folder / f"{_prefix(profile)}-{i}.lock", group)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            os.close(fd)
        except OSError:
            os.close(fd)
            raise
    return None


@contextlib.contextmanager
def slot(settings: dict[str, Any], profile: str, poll: float = 0.1, max_wait: float = MAX_WAIT_S) -> Iterator[None]:
    """Ocupa uma vaga de login do perfil enquanto o bloco roda; espera se todas estiverem ocupadas."""
    n = limit(settings)
    if n <= 0:
        yield
        return
    gen = settings.get("general") or {}
    folder = Path(str(gen.get("state_dir") or "state")).expanduser() / LOCK_DIR
    fd: int | None = None
    t0 = time.monotonic()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        while (fd := _take(folder, profile, n, gen.get("state_group"))) is None:
            if time.monotonic() - t0 >= max_wait:
                log.warning("perfil '%s': nenhuma vaga de login em %.0f s; seguindo sem o limite", profile, max_wait)
                break
            time.sleep(poll)
    except OSError as exc:
        log.warning("limite de logins do perfil '%s' não aplicado: %s", profile, exc)
    waited = time.monotonic() - t0
    if waited >= 1:
        log.debug("perfil '%s': esperou %.1f s por uma vaga de login", profile, waited)
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)                           # fecha = solta a trava
