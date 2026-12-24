"""Equipamentos com falha de autenticação SSH (state/auth_failures.json).

Uma entrada por equipamento (sem duplicados): a coleta que falha no login grava/atualiza a entrada (primeira e
última vez, quantas vezes, módulo, perfil de credencial, jump host, mensagem); a primeira coleta ou teste em que o
login passa remove o equipamento da lista. Nunca guarda senha.

Com general.state_group o arquivo fica 660 com esse grupo (painel e coletas podem rodar com usuários diferentes).
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from . import i18n
from .i18n import N_, msg as _

FILE = "auth_failures.json"
_AUTH_MARKERS = (N_("Falha de autenticação"), N_("Timeout na autenticação"))


def is_auth_error(message: str) -> bool:
    return any(i18n.has_text(message, m) for m in _AUTH_MARKERS)


class AuthFailures:
    def __init__(self, state_dir: Path, group: str | None = None) -> None:
        self.path = Path(state_dir) / FILE
        self.group = group or None

    def load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        items = data.get("devices") if isinstance(data, dict) else None
        return items if isinstance(items, dict) else {}

    @contextlib.contextmanager
    def edit(self) -> Iterator[dict[str, dict[str, Any]]]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path.with_name(FILE + ".lock"), os.O_RDWR | os.O_CREAT, 0o660)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            items = self.load()
            before = json.dumps(items, sort_keys=True)
            yield items
            if json.dumps(items, sort_keys=True) != before:
                self._write(items)
        finally:
            os.close(fd)

    def _write(self, items: dict[str, dict[str, Any]]) -> None:
        tmp = self.path.with_name(f".{FILE}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o660)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "devices": items}, fh, ensure_ascii=False, indent=1)
        if self.group:
            with contextlib.suppress(KeyError, OSError):
                os.chown(tmp, -1, grp.getgrnam(self.group).gr_gid)
        os.chmod(tmp, 0o660)  # 660 de propósito: painel e coletas com usuários diferentes (general.state_group)  # nosec B103
        os.replace(tmp, self.path)

    def record(self, results: list[tuple[Any, str, str]], module: str = "", source: str = "coleta") -> None:
        """results: [(device, credencial, erro_ou_vazio)]. Erro de autenticação grava; login aceito remove."""
        if not results:
            return
        now = datetime.now().isoformat(timespec="seconds")
        with self.edit() as items:
            for dev, cred, error in results:
                name = dev.name
                if error and is_auth_error(error):
                    e = items.get(name) or {"first": now, "count": 0}
                    e.update(host=dev.host, port=dev.port or 22, platform=dev.platform,
                             credential=cred or dev.credential or "default", jump_host=dev.jump_host or "",
                             last=now, count=int(e.get("count", 0)) + 1, message=error[:300],
                             module=module, source=source)
                    items[name] = e
                elif not error or not is_auth_error(error) and _login_passed(error):
                    items.pop(name, None)

    def remove(self, name: str) -> bool:
        with self.edit() as items:
            return items.pop(name, None) is not None


def _login_passed(error: str) -> bool:
    """Erro depois do login (comando, enable, prompt) = a autenticação passou."""
    low = (error or "").lower()
    marks = (N_("login aceito"), N_("sessão aberta"), N_("erro ao interpretar"),
             N_("o equipamento recusou o comando"))
    return any(low.startswith(m) or low.startswith(i18n.gettext(m).lower()) for m in marks)


def store(settings: dict[str, Any]) -> AuthFailures:
    gen = settings.get("general") or {}
    return AuthFailures(Path(str(gen.get("state_dir", "state"))).expanduser(), gen.get("state_group"))
