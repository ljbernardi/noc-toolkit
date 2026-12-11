"""Usuários do painel web: arquivo JSON (600) com hash scrypt, dois perfis e bloqueio por tentativas."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

ROLES = {"admin": "Acesso total", "leitura": "Leitura"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]{1,31}$")
MIN_PASSWORD = 10
MAX_FAILS = 5
LOCK_SECONDS = 15 * 60
# hash fixo para comparar mesmo quando o usuário não existe (o tempo de resposta não revela quem existe)
_DUMMY = generate_password_hash("noc-toolkit-dummy-password", method="scrypt")


class UserError(ValueError):
    pass


def check_password_policy(password: str, username: str = "") -> None:
    if len(password) < MIN_PASSWORD:
        raise UserError(f"a senha precisa ter pelo menos {MIN_PASSWORD} caracteres")
    if len(password) > 256:
        raise UserError("senha longa demais (máximo 256 caracteres)")
    if username and username.lower() in password.lower():
        raise UserError("a senha não pode conter o nome do usuário")
    if len(set(password)) < 4:
        raise UserError("senha fraca demais (caracteres repetidos)")


class UserStore:
    """state/web_users.json: {"users": {nome: {hash, role, rev, created, last_login}}} — permissão 600."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ arquivo
    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"users": {}}
        if not isinstance(data, dict) or not isinstance(data.get("users"), dict):
            raise UserError(f"{self.path} inválido")
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    # ------------------------------------------------------------------ consulta
    def list(self) -> list[dict[str, Any]]:
        users = self._load()["users"]
        return [{"name": n, **{k: v for k, v in u.items() if k != "hash"}} for n, u in sorted(users.items())]

    def get(self, name: str) -> dict[str, Any] | None:
        u = self._load()["users"].get(name)
        return None if u is None else {"name": name, **{k: v for k, v in u.items() if k != "hash"}}

    def count_admins(self) -> int:
        return sum(1 for u in self._load()["users"].values() if u.get("role") == "admin")

    def verify(self, name: str, password: str) -> dict[str, Any] | None:
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                check_password_hash(_DUMMY, password)
                return None
            if not check_password_hash(u["hash"], password):
                return None
            u["last_login"] = datetime.now().isoformat(timespec="seconds")
            self._save(data)
            return {"name": name, **{k: v for k, v in u.items() if k != "hash"}}

    # ------------------------------------------------------------------ alteração
    def add(self, name: str, password: str, role: str) -> None:
        name = name.strip().lower()
        if not NAME_RE.match(name):
            raise UserError("nome de usuário: 2 a 32 caracteres, letras minúsculas, números, ponto, - ou _")
        if role not in ROLES:
            raise UserError(f"perfil inválido: use {', '.join(ROLES)}")
        check_password_policy(password, name)
        with self._lock:
            data = self._load()
            if name in data["users"]:
                raise UserError(f"usuário '{name}' já existe")
            data["users"][name] = {"hash": generate_password_hash(password, method="scrypt"), "role": role,
                                   "rev": 1, "created": datetime.now().isoformat(timespec="seconds"),
                                   "last_login": None}
            self._save(data)

    def set_password(self, name: str, password: str) -> None:
        check_password_policy(password, name)
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(f"usuário '{name}' não existe")
            u["hash"] = generate_password_hash(password, method="scrypt")
            u["rev"] = int(u.get("rev", 1)) + 1          # derruba as sessões abertas
            self._save(data)

    def set_role(self, name: str, role: str) -> None:
        if role not in ROLES:
            raise UserError(f"perfil inválido: use {', '.join(ROLES)}")
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(f"usuário '{name}' não existe")
            if u.get("role") == "admin" and role != "admin" and \
                    sum(1 for x in data["users"].values() if x.get("role") == "admin") <= 1:
                raise UserError("não dá para tirar o acesso total do último administrador")
            u["role"] = role
            u["rev"] = int(u.get("rev", 1)) + 1
            self._save(data)

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(f"usuário '{name}' não existe")
            if u.get("role") == "admin" and \
                    sum(1 for x in data["users"].values() if x.get("role") == "admin") <= 1:
                raise UserError("não dá para apagar o último administrador")
            del data["users"][name]
            self._save(data)


class Throttle:
    """Bloqueio de login: MAX_FAILS erros seguidos (por usuário e por IP) travam por LOCK_SECONDS."""

    def __init__(self):
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        return [t for t in self._fails.get(key, []) if now - t < LOCK_SECONDS]

    def locked(self, *keys: str) -> int:
        now = time.time()
        with self._lock:
            worst = 0
            for k in keys:
                r = self._recent(k, now)
                if len(r) >= MAX_FAILS:
                    worst = max(worst, int(LOCK_SECONDS - (now - r[-MAX_FAILS])))
            return worst

    def fail(self, *keys: str) -> None:
        now = time.time()
        with self._lock:
            for k in keys:
                self._fails[k] = self._recent(k, now) + [now]

    def ok(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)
