"""Usuários do painel web: arquivo JSON (600) com hash scrypt, dois perfis e bloqueio por tentativas."""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash
from ..core.filelock import FileLock
from ..core.i18n import N_, gettext as _

ROLES = {"admin": N_("Acesso total"), "leitura": N_("Leitura")}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]{1,31}$")
MIN_PASSWORD = 10
MAX_FAILS = 5
LOCK_SECONDS = 15 * 60
# senha errada vinda de vários IPs para o mesmo usuário (ataque distribuído): trava o usuário só com muitas falhas,
# para que alguém de outro IP não consiga travar o administrador legítimo com 5 tentativas
USER_MAX_FAILS = 50
# hash fixo para comparar mesmo quando o usuário não existe (o tempo de resposta não revela quem existe)
_DUMMY = generate_password_hash("noc-toolkit-dummy-password", method="scrypt")


SECRET_FIELDS = {"hash", "totp_secret", "totp_pending", "recovery"}


class UserError(ValueError):
    pass


def _public(name: str, u: dict[str, Any]) -> dict[str, Any]:
    out = {"name": name, **{k: v for k, v in u.items() if k not in SECRET_FIELDS}}
    out["totp_enabled"] = bool(u.get("totp_secret"))
    out["recovery_left"] = len(u.get("recovery") or [])
    out["mfa_required"] = bool(u.get("mfa_required"))
    return out


def check_password_policy(password: str, username: str = "") -> None:
    if len(password) < MIN_PASSWORD:
        raise UserError(_("a senha precisa ter pelo menos {min_password} caracteres", min_password=MIN_PASSWORD))
    if len(password) > 256:
        raise UserError(_("senha longa demais (máximo 256 caracteres)"))
    if username and username.lower() in password.lower():
        raise UserError(_("a senha não pode conter o nome do usuário"))
    if len(set(password)) < 4:
        raise UserError(_("senha fraca demais (caracteres repetidos)"))


PERM_LEVELS = ("nenhum", "ver", "executar")
GROUP_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]{1,31}$")


class GroupMixin:
    """Grupos de acesso por módulo: {"groups": {nome: {"desc": str, "perms": {modulo: ver|executar}}}}.

    Usuário de leitura sem grupo vê todos os módulos (como antes); com grupo(s), só o que os grupos liberam
    (a soma deles). "executar" inclui "ver". Quem tem acesso total ignora os grupos."""

    def groups(self) -> dict[str, dict[str, Any]]:
        return dict(sorted((self._load().get("groups") or {}).items()))

    def set_group(self, name: str, desc: str, perms: dict[str, str], modules: list[str], mfa: bool = False) -> None:
        name = name.strip().lower()
        if not GROUP_RE.match(name):
            raise UserError(_("nome do grupo: 2 a 32 caracteres, minúsculas, números, ponto, - ou _"))
        clean = {m: lv for m, lv in perms.items() if m in modules and lv in ("ver", "executar")}
        with self._lock:
            data = self._load()
            data.setdefault("groups", {})[name] = {"desc": desc.strip()[:120], "perms": clean, "mfa": bool(mfa)}
            self._save(data)

    def delete_group(self, name: str) -> None:
        with self._lock:
            data = self._load()
            if name not in (data.get("groups") or {}):
                raise UserError(_("grupo '{v}' não existe", v=name))
            # sem nenhum grupo, o usuário de leitura vê todos os módulos: apagar o grupo não pode dar esse acesso
            alone = sorted(n for n, u in data["users"].items() if u.get("role") != "admin" and u.get("groups") == [name])
            if alone:
                raise UserError(_("'{v}' é o único grupo de {names}, que passaria a ver todos os módulos. Antes, troque o grupo desses usuários em Usuários", v=name, names=", ".join(alone)))
            del data["groups"][name]
            for u in data["users"].values():
                if name in (u.get("groups") or []):
                    u["groups"] = [x for x in u["groups"] if x != name]
            self._save(data)

    def set_user_groups(self, user: str, groups: list[str]) -> None:
        with self._lock:
            data = self._load()
            u = data["users"].get(user)
            if u is None:
                raise UserError(_("usuário '{user}' não existe", user=user))
            known = set(data.get("groups") or {})
            bad = [x for x in groups if x not in known]
            if bad:
                raise UserError(_("grupo(s) inexistente(s): {names}", names=', '.join(bad)))
            u["groups"] = sorted(set(groups))
            self._save(data)

    def mfa_groups(self, user: dict[str, Any]) -> list[str]:
        """Grupos do usuário que exigem 2FA dos membros (vale para qualquer perfil, inclusive acesso total)."""
        groups = self._load().get("groups") or {}
        return [gname for gname in (user.get("groups") or []) if (groups.get(gname) or {}).get("mfa")]

    def permissions(self, user: dict[str, Any], modules: list[str]) -> dict[str, str]:
        """{módulo: nenhum|ver|executar} para o usuário."""
        if user.get("role") == "admin":
            return {m: "executar" for m in modules}
        gnames = user.get("groups") or []
        if not gnames:                                   # leitura sem grupo: vê tudo, gera executivo e PDF
            return {m: ("executar" if m == "executivo" else "ver") for m in modules}
        groups = self._load().get("groups") or {}
        out = {m: "nenhum" for m in modules}
        for gname in gnames:
            for m, lv in ((groups.get(gname) or {}).get("perms") or {}).items():
                if m in out and PERM_LEVELS.index(lv) > PERM_LEVELS.index(out[m]):
                    out[m] = lv
        return out


class UserStore(GroupMixin):
    """state/web_users.json: {"users": {nome: {hash, role, rev, created, last_login}}} — permissão 600."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = FileLock(path)      # entre processos: painel e noc-toolkit web-user alteram o mesmo arquivo

    # ------------------------------------------------------------------ arquivo
    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"users": {}}
        if not isinstance(data, dict) or not isinstance(data.get("users"), dict):
            raise UserError(_("{path} inválido", path=self.path))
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
        return [_public(n, u) for n, u in sorted(users.items())]

    def get(self, name: str) -> dict[str, Any] | None:
        u = self._load()["users"].get(name)
        return None if u is None else _public(name, u)

    def count_admins(self) -> int:
        return sum(1 for u in self._load()["users"].values() if u.get("role") == "admin")

    def verify(self, name: str, password: str) -> dict[str, Any] | None:
        u = self._load()["users"].get(name)        # só leitura (a troca do arquivo é atômica): não precisa da trava
        if u is None:
            check_password_hash(_DUMMY, password)
            return None
        return _public(name, u) if check_password_hash(u["hash"], password) else None

    def set_pref(self, name: str, key: str, value: str) -> None:
        """Preferência do usuário no painel (theme = auto|light|dark; color_theme = tema de cores ou "" = o da
        empresa) — vale em qualquer computador."""
        from ..core import i18n
        from ..core.settings import COLOR_THEMES
        ok = {"theme": ("auto", "light", "dark"), "color_theme": ("", *COLOR_THEMES),
              "language": ("", *i18n.available())}
        if key not in ok or value not in ok[key]:
            raise UserError(_("preferência inválida"))
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            u.setdefault("prefs", {})[key] = value
            self._save(data)

    def save_filter(self, name: str, label: str, query: str) -> None:
        """Filtro salvo da tela Relatórios (nome → query string), por usuário; mesmo nome substitui."""
        label = " ".join(label.split())[:40]
        if not label or len(query) > 2000:
            raise UserError(_("nome do filtro vazio ou filtro grande demais"))
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            f = u.setdefault("prefs", {}).setdefault("filters", {})
            if label not in f and len(f) >= 30:
                raise UserError(_("limite de 30 filtros salvos — apague algum antes"))
            f[label] = query
            self._save(data)

    def delete_filter(self, name: str, label: str) -> bool:
        with self._lock:
            data = self._load()
            f = ((data["users"].get(name) or {}).get("prefs") or {}).get("filters") or {}
            if label not in f:
                return False
            del f[label]
            self._save(data)
            return True

    def touch_login(self, name: str) -> None:
        with self._lock:
            data = self._load()
            if name in data["users"]:
                data["users"][name]["last_login"] = datetime.now().isoformat(timespec="seconds")
                self._save(data)

    # ------------------------------------------------------------------ dois fatores (TOTP)
    def totp_begin(self, name: str) -> str:
        """Gera (ou reaproveita) o segredo pendente; só vale depois do totp_confirm com um código certo."""
        from .totp import new_secret
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            if not u.get("totp_pending"):
                u["totp_pending"] = new_secret()
                self._save(data)
            return u["totp_pending"]

    def totp_confirm(self, name: str, code: str) -> list[str]:
        """Ativa o 2FA se o código bater com o segredo pendente; devolve os códigos de recuperação (só agora)."""
        from .totp import hash_recovery, new_recovery_codes, verify
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None or not u.get("totp_pending"):
                raise UserError(_("comece a ativação de novo"))
            step = verify(u["totp_pending"], code)
            if step is None:
                raise UserError(_("código incorreto — confira a hora do celular e digite o código atual"))
            codes = new_recovery_codes()
            u["totp_secret"] = u.pop("totp_pending")
            u["totp_last_step"] = step
            u["recovery"] = [hash_recovery(c) for c in codes]
            u["totp_since"] = datetime.now().isoformat(timespec="seconds")
            self._save(data)
            return codes

    def totp_check(self, name: str, code: str) -> str | None:
        """'totp' ou 'recuperacao' se o código vale (cada um só uma vez), senão None."""
        from .totp import hash_recovery, verify
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None or not u.get("totp_secret"):
                return None
            step = verify(u["totp_secret"], code, int(u.get("totp_last_step", -1)))
            if step is not None:
                u["totp_last_step"] = step
                self._save(data)
                return "totp"
            h = hash_recovery(code)
            rec = u.get("recovery") or []
            if any(hmac.compare_digest(h, x) for x in rec) and "-" in code:
                u["recovery"] = [x for x in rec if not hmac.compare_digest(h, x)]
                self._save(data)
                return "recuperacao"
            return None

    def set_mfa_required(self, name: str, on: bool) -> None:
        """2FA do usuário pelo administrador: ligado = cadastra o aplicativo no próximo acesso; desligado = só senha
        (apaga o cadastro do aplicativo e os códigos de recuperação). Encerra as sessões abertas dele."""
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            if not on:
                req = [x for x in (u.get("groups") or []) if ((data.get("groups") or {}).get(x) or {}).get("mfa")]
                if req:
                    raise UserError(_("o grupo {req} exige 2FA dos membros — tire o usuário do grupo ou desmarque a exigência no grupo", req=', '.join(req)))
            u["mfa_required"] = bool(on)
            if not on:
                for k in ("totp_secret", "totp_pending", "totp_last_step", "recovery", "totp_since"):
                    u.pop(k, None)
            u["rev"] = int(u.get("rev", 1)) + 1
            self._save(data)

    def totp_reset(self, name: str) -> None:
        """Desliga o 2FA (perdeu o celular): no próximo login, quem tem acesso total cadastra de novo."""
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            for k in ("totp_secret", "totp_pending", "totp_last_step", "recovery", "totp_since"):
                u.pop(k, None)
            u["rev"] = int(u.get("rev", 1)) + 1
            self._save(data)

    # ------------------------------------------------------------------ alteração
    def add(self, name: str, password: str, role: str) -> None:
        name = name.strip().lower()
        if not NAME_RE.match(name):
            raise UserError(_("nome de usuário: 2 a 32 caracteres, letras minúsculas, números, ponto, - ou _"))
        if role not in ROLES:
            raise UserError(_("perfil inválido: use {roles}", roles=', '.join(ROLES)))
        check_password_policy(password, name)
        with self._lock:
            data = self._load()
            if name in data["users"]:
                raise UserError(_("usuário '{v}' já existe", v=name))
            data["users"][name] = {"hash": generate_password_hash(password, method="scrypt"), "role": role,
                                   # começa num número sorteado: conta recriada com o mesmo nome não aceita o
                                   # cookie da anterior
                                   "rev": secrets.randbelow(2 ** 31) + 1, "created": datetime.now().isoformat(timespec="seconds"),
                                   "last_login": None}
            self._save(data)

    def set_password(self, name: str, password: str) -> None:
        check_password_policy(password, name)
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            u["hash"] = generate_password_hash(password, method="scrypt")
            u["rev"] = int(u.get("rev", 1)) + 1          # derruba as sessões abertas
            self._save(data)

    def set_role(self, name: str, role: str) -> None:
        if role not in ROLES:
            raise UserError(_("perfil inválido: use {roles}", roles=', '.join(ROLES)))
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            if u.get("role") == "admin" and role != "admin" and \
                    sum(1 for x in data["users"].values() if x.get("role") == "admin") <= 1:
                raise UserError(_("não dá para tirar o acesso total do último administrador"))
            u["role"] = role
            u["rev"] = int(u.get("rev", 1)) + 1
            self._save(data)

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._load()
            u = data["users"].get(name)
            if u is None:
                raise UserError(_("usuário '{v}' não existe", v=name))
            if u.get("role") == "admin" and \
                    sum(1 for x in data["users"].values() if x.get("role") == "admin") <= 1:
                raise UserError(_("não dá para apagar o último administrador"))
            del data["users"][name]
            self._save(data)


class Throttle:
    """Bloqueio por tentativas: MAX_FAILS erros (por chave: usuário + IP, usuário...) em LOCK_SECONDS travam.

    Com ``path`` (o painel usa ``state/web_throttle.json``, 600), os erros ficam em arquivo com trava (``flock``):
    sobrevivem a reiniciar o serviço e valem para todos os processos do painel. Sem ``path``, só na memória."""

    MAX_KEYS = 5000                  # proteção contra arquivo gigante (muitos IPs/usuários inventados)

    def __init__(self, path: Path | None = None):
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self.path = Path(path) if path else None

    @staticmethod
    def _recent_of(times: Any, now: float) -> list[float]:
        if not isinstance(times, list):
            return []
        return [float(t) for t in times if isinstance(t, (int, float)) and 0 <= now - float(t) < LOCK_SECONDS]

    def _recent(self, key: str, now: float) -> list[float]:
        return self._recent_of(self._fails.get(key, []), now)

    # ---------------------------------------------------------------- arquivo
    def _read(self) -> dict[str, list[float]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))   # type: ignore[union-attr]
        except (OSError, ValueError):
            return {}
        fails = data.get("fails") if isinstance(data, dict) else None
        return fails if isinstance(fails, dict) else {}

    def _edit(self, fn) -> None:
        import fcntl
        assert self.path is not None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path.with_name("." + self.path.name + ".lock"), os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            now = time.time()
            data = {k: r for k, v in self._read().items() if (r := self._recent_of(v, now))}
            fn(data, now)
            if len(data) > self.MAX_KEYS:                       # fica com as chaves de erro mais recente
                for k in sorted(data, key=lambda k: data[k][-1])[:len(data) - self.MAX_KEYS]:
                    data.pop(k, None)
            tmp = self.path.with_name(self.path.name + ".tmp")
            f2 = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(f2, "w", encoding="utf-8") as fh:
                json.dump({"fails": data}, fh)
            os.replace(tmp, self.path)
        finally:
            os.close(fd)

    def _snapshot(self) -> dict[str, list[float]]:
        if self.path is None:
            return self._fails
        snap = self._read()
        for k, v in self._fails.items():          # erros que não couberam no arquivo (state sem gravação)
            snap[k] = (snap.get(k) or []) + v if isinstance(snap.get(k), list) else list(v)
        return snap

    # ---------------------------------------------------------------- operações
    def locked(self, *keys: str, limit: int = MAX_FAILS) -> int:
        now = time.time()
        with self._lock:
            snap = self._snapshot()
            worst = 0
            for k in keys:
                r = self._recent_of(snap.get(k, []), now)
                if len(r) >= limit:
                    worst = max(worst, int(LOCK_SECONDS - (now - r[-limit])))
            return worst

    def fail(self, *keys: str) -> None:
        with self._lock:
            if self.path is None:
                now = time.time()
                for k in keys:
                    self._fails[k] = self._recent(k, now) + [now]
                return

            def fn(data: dict[str, list[float]], now: float) -> None:
                for k in keys:
                    data[k] = (data.get(k) or [])[-(USER_MAX_FAILS * 2):] + [now]
            try:
                self._edit(fn)
            except OSError:                       # sem gravar no state: ao menos conta na memória deste processo
                now = time.time()
                for k in keys:
                    self._fails[k] = self._recent(k, now) + [now]

    def ok(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)
            if self.path is not None:
                def fn(data: dict[str, list[float]], now: float) -> None:
                    for k in keys:
                        data.pop(k, None)
                try:
                    self._edit(fn)
                except OSError:
                    pass
