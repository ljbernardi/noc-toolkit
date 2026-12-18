"""Chave que assina os cookies de sessão do painel, com rotação automática.

``state/web_secret.key`` (600) é a chave atual; a cada ``web.session_key_rotation_days`` dias (padrão 30; 0 desliga)
o painel gera outra. A anterior vai para ``state/web_secret.prev.key`` e continua aceita (só para conferir cookies,
nunca para assinar) até ``web.session_hours`` depois da troca: ninguém é deslogado na rotação, e um cookie assinado
com uma chave que vazou deixa de valer no máximo uma rotação + session_hours depois. Requer Flask >= 3.1
(``SECRET_KEY_FALLBACKS``); em versão mais velha a troca só encerra as sessões abertas.

Vários processos do painel: a troca usa trava de arquivo (``flock``) e cada processo relê a chave quando o arquivo
muda (conferido a cada ``CHECK_EVERY`` segundos, num pedido qualquer).
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

CURRENT = "web_secret.key"
PREVIOUS = "web_secret.prev.key"
LOCK = ".web_secret.lock"
CHECK_EVERY = 300.0
MIN_LEN = 32


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class SessionKeys:
    def __init__(self, state_dir: Path, rotation_days: float = 30, session_hours: float = 8) -> None:
        self.dir = Path(state_dir)
        self.cur, self.prev, self.lock = self.dir / CURRENT, self.dir / PREVIOUS, self.dir / LOCK
        self.rotation = max(0.0, float(rotation_days or 0)) * 86400
        self.grace = max(0.0, float(session_hours or 0)) * 3600
        self._mtime = -1.0
        self._checked = 0.0
        self._mx = threading.Lock()

    # ---------------------------------------------------------------- leitura
    def _read(self, path: Path) -> bytes | None:
        try:
            key = path.read_bytes()
            if path.stat().st_mode & 0o077:
                os.chmod(path, 0o600)
            return key if len(key) >= MIN_LEN else None
        except OSError:
            return None

    def keys(self) -> tuple[bytes, list[bytes]]:
        """(chave atual, chaves ainda aceitas para conferir). Cria a atual se faltar."""
        cur = self._read(self.cur)
        if cur is None:
            self.dir.mkdir(parents=True, exist_ok=True)
            with self._flock():
                cur = self._read(self.cur)
                if cur is None:
                    cur = secrets.token_bytes(48)
                    _write(self.cur, cur)
        fallbacks: list[bytes] = []
        prev = self._read(self.prev)
        try:
            fresh = prev is not None and time.time() - self.prev.stat().st_mtime < self.grace
        except OSError:
            fresh = False
        if prev and fresh and prev != cur:
            fallbacks.append(prev)
        return cur, fallbacks

    def age_days(self) -> float:
        try:
            return (time.time() - self.cur.stat().st_mtime) / 86400
        except OSError:
            return 0.0

    def next_rotation(self) -> float | None:
        """Timestamp da próxima troca (None se desligada)."""
        if not self.rotation:
            return None
        try:
            return self.cur.stat().st_mtime + self.rotation
        except OSError:
            return None

    # ---------------------------------------------------------------- troca
    def _flock(self):
        import contextlib
        import fcntl

        @contextlib.contextmanager
        def cm():
            self.dir.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.lock, os.O_WRONLY | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                os.close(fd)
        return cm()

    def due(self) -> bool:
        if not self.rotation:
            return False
        try:
            return time.time() - self.cur.stat().st_mtime >= self.rotation
        except OSError:
            return False

    def rotate(self, force: bool = False) -> bool:
        """Troca a chave (se vencida, ou sempre com force). True se trocou neste processo."""
        with self._flock():
            if not force and not self.due():          # outro processo pode ter trocado enquanto esperava a trava
                return False
            cur = self._read(self.cur)
            if cur:
                _write(self.prev, cur)                 # mtime da anterior = hora da troca (conta o prazo de aceite)
            _write(self.cur, secrets.token_bytes(48))
        return True

    # ---------------------------------------------------------------- no Flask
    def apply(self, app: Any) -> None:
        cur, fb = self.keys()
        app.secret_key = cur
        app.config["SECRET_KEY_FALLBACKS"] = fb
        try:
            self._mtime = self.cur.stat().st_mtime
        except OSError:
            self._mtime = -1.0

    def tick(self, app: Any, now: float | None = None) -> bool:
        """Chamado a cada pedido: no máximo a cada CHECK_EVERY s, troca a chave vencida ou relê a trocada por outro
        processo; também tira a anterior quando o prazo de aceite acaba. True se ESTE processo trocou."""
        now = time.time() if now is None else now
        if now - self._checked < CHECK_EVERY:
            return False
        with self._mx:
            if now - self._checked < CHECK_EVERY:
                return False
            self._checked = now
            rotated = self.rotate() if self.due() else False
            try:
                mtime = self.cur.stat().st_mtime
            except OSError:
                mtime = -1.0
            if rotated or mtime != self._mtime or app.config.get("SECRET_KEY_FALLBACKS"):
                self.apply(app)                        # nova chave, ou expirou o aceite da anterior
            return rotated

    def drop_all(self) -> bool:
        """Apaga a atual e a anterior (restauração de backup): todas as sessões e cookies antigos deixam de valer."""
        had = False
        for p in (self.cur, self.prev):
            try:
                p.unlink()
                had = True
            except FileNotFoundError:
                pass
        return had
