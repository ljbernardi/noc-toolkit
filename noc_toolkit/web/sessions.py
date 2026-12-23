"""Sessões do painel registradas no servidor (state/web_sessions.json, 600).

O cookie de sessão do Flask é assinado, mas vale sozinho: sem um registro no servidor, um cookie copiado continuaria
valendo até expirar, mesmo depois do "Sair". Aqui cada login ganha um identificador aleatório (sid) guardado no
cookie e neste arquivo; o painel só aceita a sessão se o sid existir. "Sair" apaga o sid (o cookie copiado deixa de
valer na hora) e "Encerrar as outras sessões" apaga os demais do usuário. Guarda só quando e de onde (IP e navegador
resumido), nunca senha nem token.
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from ..core.i18n import _

FILE = "web_sessions.json"
TOUCH_EVERY = 300           # grava o "último acesso" no máximo a cada 5 min por sessão
MAX_PER_USER = 50


class SessionRegistry:
    def __init__(self, state_dir: Path, lifetime_s: float) -> None:
        self.path = Path(state_dir) / FILE
        self.lifetime = float(lifetime_s)
        self._lock = threading.Lock()
        self._cache: dict[str, dict[str, Any]] = {}
        self._mtime: float = -1.0

    # ------------------------------------------------------------------ arquivo
    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            m = self.path.stat().st_mtime
        except FileNotFoundError:
            self._cache, self._mtime = {}, -1.0
            return self._cache
        if m != self._mtime:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._cache = {k: v for k, v in (data.get("sessions") or {}).items() if isinstance(v, dict)}
            except (OSError, ValueError):
                self._cache = {}
            self._mtime = m
        return self._cache

    def _edit(self, fn) -> Any:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name("." + FILE + ".lock")
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self._mtime = -1.0
            data = dict(self._load())
            now = time.time()
            data = {k: v for k, v in data.items() if now - float(v.get("created", 0)) < self.lifetime}
            out = fn(data, now)
            tmp = self.path.with_suffix(".tmp")
            f2 = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(f2, "w", encoding="utf-8") as fh:
                json.dump({"sessions": data}, fh, ensure_ascii=False)
            os.replace(tmp, self.path)
            self._cache, self._mtime = data, self.path.stat().st_mtime
            return out
        finally:
            os.close(fd)

    # ------------------------------------------------------------------ operações
    def new(self, user: str, ip: str = "", agent: str = "") -> str:
        sid = secrets.token_urlsafe(24)

        def fn(data: dict[str, Any], now: float) -> None:
            mine = sorted((k for k, v in data.items() if v.get("user") == user), key=lambda k: data[k]["created"])
            for k in mine[:max(0, len(mine) - MAX_PER_USER + 1)]:
                data.pop(k, None)
            data[sid] = {"user": user, "created": now, "last": now, "ip": ip[:64], "agent": _agent(agent)}
        with self._lock:
            self._edit(fn)
        return sid

    def valid(self, sid: str | None, user: str, ip: str = "") -> bool:
        if not sid:
            return False
        with self._lock:
            rec = self._load().get(sid)
            if not rec or rec.get("user") != user or time.time() - float(rec.get("created", 0)) >= self.lifetime:
                return False
            if time.time() - float(rec.get("last", 0)) > TOUCH_EVERY:
                def fn(data: dict[str, Any], now: float) -> None:
                    if sid in data:
                        data[sid]["last"] = now
                        if ip:
                            data[sid]["ip"] = ip[:64]
                try:
                    self._edit(fn)
                except OSError:
                    pass
            return True

    def drop(self, sid: str | None) -> bool:
        if not sid:
            return False
        with self._lock:
            return bool(self._edit(lambda data, now: data.pop(sid, None)))

    def drop_user(self, user: str, keep: str | None = None) -> int:
        def fn(data: dict[str, Any], now: float) -> int:
            gone = [k for k, v in data.items() if v.get("user") == user and k != keep]
            for k in gone:
                data.pop(k, None)
            return len(gone)
        with self._lock:
            return int(self._edit(fn))

    def of_user(self, user: str) -> list[dict[str, Any]]:
        with self._lock:
            now = time.time()
            rows = [dict(v, sid=k) for k, v in self._load().items()
                    if v.get("user") == user and now - float(v.get("created", 0)) < self.lifetime]
        return sorted(rows, key=lambda r: r.get("last", 0), reverse=True)


def _agent(ua: str) -> str:
    """Navegador e sistema resumidos (o User-Agent inteiro não serve para nada aqui)."""
    ua = ua or ""
    browser = next((n for k, n in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                   ("Chrome/", "Chrome"), ("Safari/", "Safari"), ("curl/", "curl")) if k in ua), "")
    osn = next((n for k, n in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"),
                               ("Mac OS", "macOS"), ("Linux", "Linux")) if k in ua), "")
    return " · ".join(x for x in (browser, osn) if x) or _("navegador desconhecido")
