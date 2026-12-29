"""Integrações de IA do painel: chaves de API do sistema e de cada usuário, e qual integração vale para quem.

``state/web_ai.json`` (600) guarda as chaves cifradas (Fernet) com ``state/web_ai.key`` (600). A chave de cifra não vai
nos backups: um backup que sai do servidor não leva chave de API utilizável. Restaurado em outro servidor, as chaves
precisam ser cadastradas de novo; no mesmo servidor, continuam valendo.

Quem usa o quê (``resolve``): usuário de leitura usa só o padrão do sistema. Quem tem acesso total pode escolher outra
integração do sistema ou cadastrar uma própria. A regra é aplicada aqui, a cada uso, pelo perfil atual do usuário.

Relatórios (``reports``): a IA só recebe dados do painel se quem tem acesso total autorizou no cadastro dela. As chaves
próprias dependem de uma autorização só, do sistema (``own_reports``). Tudo começa desligado. A autorização inclui
o histórico de quedas (``history``); a dada na 1.23.0, que não o tinha, segue sem ele até alguém clicar em Incluir histórico.

Arquivos (``files``): anexar no chat também começa desligado, por IA do sistema e, para as chaves próprias, uma autorização só
(``own_files``).

Modelo de imagem (``look``): o visual padrão das imagens de tabela (cores, letra, bordas, regras de cor e, como exemplo, título,
rodapé e colunas). Há um do sistema e um por usuário de acesso total; vale o do usuário, senão o do sistema. A imagem que serviu
de modelo não é guardada.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from ..core.filelock import FileLock
from ..core.i18n import gettext as _

PROVIDERS: dict[str, str] = {"claude": "Claude (Anthropic)", "gemini": "Gemini (Google)", "openai": "ChatGPT (OpenAI)",
                             "nvidia": "NVIDIA"}
SYSTEM, OWN = "system", "own"
# só ASCII visível: a chave vai num cabeçalho HTTP (sem espaço nem quebra de linha)
KEY_RE = re.compile(r"[\x21-\x7e]{16,400}")


class AIStoreError(ValueError):
    pass


_HEX = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
_COLORS = ("background", "text", "border", "title", "title_background", "header_background", "header_text", "row_background", "row_alternate")


def clean_look(raw: Any) -> dict[str, Any]:
    """Só os campos conhecidos, com cor em #hex e texto curto; ``logo``: falso tira o logotipo do provedor. AIStoreError se não houver nenhum estilo."""
    def items(v: Any, n: int) -> list[Any]:
        return v[:n] if isinstance(v, list) else []

    def text(v: Any, n: int) -> str:
        return " ".join(str(v).split())[:n] if isinstance(v, (str, int, float)) else ""

    def colors(d: dict[str, Any], names: tuple[str, ...]) -> dict[str, str]:
        return {k: d[k].strip() for k in names if isinstance(d.get(k), str) and _HEX.fullmatch(d[k].strip())}
    raw = raw if isinstance(raw, dict) else {}
    st = raw["style"] if isinstance(raw.get("style"), dict) else {}
    style: dict[str, Any] = colors(st, _COLORS)
    if not style:
        raise AIStoreError(_("a imagem não tem um visual para guardar"))
    for k, ok in (("font", ("sans", "serif", "mono")), ("grid", ("rows", "full", "none")), ("title_align", ("left", "center"))):
        if st.get(k) in ok:
            style[k] = st[k]
    style["header_uppercase"] = st.get("header_uppercase") is True
    if type(st.get("radius")) in (int, float) and 0 <= st["radius"] <= 24:
        style["radius"] = st["radius"]
    two = ("background", "text")
    out: dict[str, Any] = {"style": style, "logo": raw.get("logo") is not False}
    out["rules"] = [{"column": text(q.get("column"), 60), "contains": text(q.get("contains"), 60), **colors(q, two)}
                    for q in items(raw.get("rules"), 20) if isinstance(q, dict) and text(q.get("contains"), 60)]
    out["cards"] = [{"label": text(c.get("label"), 80), **colors(c, two)} for c in items(raw.get("cards"), 8) if isinstance(c, dict)]
    out["columns"] = [text(c, 60) for c in items(raw.get("columns"), 30)]
    out.update({k: text(raw.get(k), 200) for k in ("title", "subtitle", "footer")})
    return out


class AIStore:
    def __init__(self, state_dir: Path) -> None:
        self.path = Path(state_dir) / "web_ai.json"
        self.key_path = Path(state_dir) / "web_ai.key"
        self._lock = FileLock(self.path)

    # ---------------------------------------------------------------- arquivos
    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as exc:
            raise AIStoreError(_("{path} inválido", path=self.path)) from exc
        if not isinstance(data, dict):
            raise AIStoreError(_("{path} inválido", path=self.path))
        data.setdefault("system", {}).setdefault("providers", {})
        data["system"].setdefault("default", "")
        data["system"].setdefault("own_reports", False)
        data.setdefault("users", {})
        return data

    @staticmethod
    def _write(path: Path, raw: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")     # já nasce 600
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise

    def _save(self, data: dict[str, Any]) -> None:
        self._write(self.path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))

    def _fernet(self, create: bool = False) -> Fernet | None:
        """Cifra das chaves; ``create`` só dentro da trava. None = não há chave de cifra (ou está inválida)."""
        try:
            return Fernet(self.key_path.read_bytes().strip())
        except (FileNotFoundError, ValueError):
            if not create:
                return None
        raw = Fernet.generate_key()
        self._write(self.key_path, raw)
        return Fernet(raw)

    def _decrypt(self, rec: dict[str, Any] | None) -> str | None:
        f = self._fernet() if rec else None
        if f is None or rec is None:
            return None
        try:
            return f.decrypt(str(rec.get("key", "")).encode("ascii")).decode("ascii")
        except (InvalidToken, ValueError):
            return None

    # ---------------------------------------------------------------- escopos
    @staticmethod
    def _user_node(data: dict[str, Any], user: dict[str, Any], create: bool = False) -> dict[str, Any]:
        """Dados do usuário. Conta apagada e criada de novo com o mesmo nome não herda as chaves da anterior."""
        node = data["users"].get(user["name"])
        if not isinstance(node, dict) or node.get("created") != user.get("created"):
            node = {"created": user.get("created"), "providers": {}, "default": ""}
            if create:
                data["users"][user["name"]] = node
        return node

    def _scope(self, data: dict[str, Any], scope: str, user: dict[str, Any], create: bool = False) -> dict[str, Any]:
        if user.get("role") != "admin":
            raise AIStoreError(_("somente usuários com acesso total"))
        if scope == SYSTEM:
            return data["system"]
        if scope == OWN:
            return self._user_node(data, user, create)
        raise AIStoreError(_("integração inválida"))

    # ---------------------------------------------------------------- alterações (só acesso total)
    def set_key(self, scope: str, provider: str, key: str, user: dict[str, Any], reports: bool = False, files: bool = False) -> None:
        """Grava a chave. ``reports`` e ``files`` só valem para integração nova do sistema; trocar a chave mantém a autorização."""
        key = key.strip()
        if provider not in PROVIDERS:
            raise AIStoreError(_("integração inválida"))
        if not KEY_RE.fullmatch(key):
            raise AIStoreError(_("chave de API inválida: cole a chave inteira, sem espaços"))
        with self._lock:
            data = self._load()
            node = self._scope(data, scope, user, create=True)
            f = self._fernet(create=True)
            assert f is not None
            old = node["providers"].get(provider)
            rec = {"key": f.encrypt(key.encode("ascii")).decode("ascii"), "by": user["name"],
                   "at": datetime.now().isoformat(timespec="seconds")}
            if scope == SYSTEM:
                rec["reports"] = bool(old.get("reports")) if old else bool(reports)
                rec["history"] = bool(old.get("history")) if old else bool(reports)
                rec["files"] = bool(old.get("files")) if old else bool(files)
            node["providers"][provider] = rec
            if scope == SYSTEM and node["default"] not in node["providers"]:
                node["default"] = provider                # a primeira cadastrada já fica como padrão
            self._save(data)

    def remove_key(self, scope: str, provider: str, user: dict[str, Any]) -> str:
        """Apaga a integração. No sistema, devolve a que passou a ser a padrão ("" se não mudou ou não sobrou)."""
        with self._lock:
            data = self._load()
            node = self._scope(data, scope, user)
            if provider not in node["providers"]:
                raise AIStoreError(_("integração não cadastrada"))
            del node["providers"][provider]
            new = ""
            if scope == SYSTEM and node["default"] == provider:
                new = node["default"] = next((p for p in PROVIDERS if p in node["providers"]), "")
            self._save(data)
            return new

    def set_reports(self, scope: str, provider: str, allow: bool, user: dict[str, Any]) -> None:
        """Autoriza ou não a consulta aos relatórios e ao histórico: uma IA do sistema ou, com ``OWN``, todas as chaves próprias."""
        with self._lock:
            data = self._load()
            system = self._scope(data, SYSTEM, user)
            if scope == OWN:
                system["own_reports"] = system["own_history"] = bool(allow)
            elif scope == SYSTEM and provider in system["providers"]:
                system["providers"][provider].update(reports=bool(allow), history=bool(allow))
            else:
                raise AIStoreError(_("integração não cadastrada"))
            self._save(data)

    def set_files(self, scope: str, provider: str, allow: bool, user: dict[str, Any]) -> None:
        """Liga ou desliga o envio de arquivos no chat: uma IA do sistema ou, com ``OWN``, todas as chaves próprias."""
        with self._lock:
            data = self._load()
            system = self._scope(data, SYSTEM, user)
            if scope == OWN:
                system["own_files"] = bool(allow)
            elif scope == SYSTEM and provider in system["providers"]:
                system["providers"][provider]["files"] = bool(allow)
            else:
                raise AIStoreError(_("integração não cadastrada"))
            self._save(data)

    def set_look(self, scope: str, look: Any, user: dict[str, Any]) -> None:
        """Guarda o modelo de imagem do sistema ou do usuário; None apaga."""
        rec = None if look is None else {**clean_look(look), "by": user["name"], "at": datetime.now().isoformat(timespec="seconds")}
        with self._lock:
            data = self._load()
            node = self._scope(data, scope, user, create=True)
            if rec is None:
                node.pop("look", None)
            else:
                node["look"] = rec
            self._save(data)

    @staticmethod
    def _saved_look(node: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return clean_look(node.get("look"))
        except AIStoreError:
            return None

    def _look(self, data: dict[str, Any], user: dict[str, Any]) -> dict[str, Any] | None:
        own = self._saved_look(self._user_node(data, user)) if user.get("role") == "admin" else None
        return own or self._saved_look(data["system"])

    def look(self, user: dict[str, Any]) -> dict[str, Any] | None:
        """Modelo de imagem que vale para o usuário agora."""
        return self._look(self._load(), user)

    def set_system_default(self, provider: str, user: dict[str, Any]) -> None:
        with self._lock:
            data = self._load()
            node = self._scope(data, SYSTEM, user)
            if provider not in node["providers"]:
                raise AIStoreError(_("integração não cadastrada"))
            node["default"] = provider
            self._save(data)

    def set_user_default(self, choice: str, user: dict[str, Any]) -> None:
        """``choice``: "" = o padrão do sistema; "system:claude", "own:gemini"..."""
        with self._lock:
            data = self._load()
            node = self._scope(data, OWN, user, create=True)
            if choice and self._pick(data, node, choice) is None:
                raise AIStoreError(_("integração não cadastrada"))
            node["default"] = choice
            self._save(data)

    def drop_user(self, name: str) -> None:
        """Usuário apagado ou que perdeu o acesso total: as chaves dele saem do arquivo."""
        with self._lock:
            data = self._load()
            if data["users"].pop(name, None) is not None:
                self._save(data)

    # ---------------------------------------------------------------- consulta
    @staticmethod
    def _pick(data: dict[str, Any], node: dict[str, Any], choice: str) -> tuple[str, str] | None:
        scope, _sep, provider = str(choice).partition(":")
        src = {SYSTEM: data["system"], OWN: node}.get(scope)
        return (scope, provider) if src and provider in src["providers"] else None

    def _choose(self, data: dict[str, Any], user: dict[str, Any]) -> tuple[str, str] | None:
        """(escopo, fornecedor) que vale para o usuário agora, ou None."""
        sysdef = self._pick(data, {}, f"{SYSTEM}:{data['system']['default']}")
        if user.get("role") != "admin":
            return sysdef
        node = self._user_node(data, user)
        own = next(((OWN, p) for p in PROVIDERS if p in node["providers"]), None)
        return self._pick(data, node, node["default"]) or sysdef or own

    @staticmethod
    def _reports(data: dict[str, Any], hit: tuple[str, str]) -> bool:
        scope, provider = hit
        return data["system"]["own_reports"] is True if scope == OWN else data["system"]["providers"][provider].get("reports") is True

    @classmethod
    def _history(cls, data: dict[str, Any], hit: tuple[str, str]) -> bool:
        src = data["system"].get("own_history") if hit[0] == OWN else data["system"]["providers"][hit[1]].get("history")
        return src is True and cls._reports(data, hit)

    @staticmethod
    def _files(data: dict[str, Any], hit: tuple[str, str]) -> bool:
        return (data["system"].get("own_files") if hit[0] == OWN else data["system"]["providers"][hit[1]].get("files")) is True

    def status(self, user: dict[str, Any]) -> dict[str, Any] | None:
        """Para o ícone do chat: None = nenhuma IA que o usuário possa usar; senão, o que ela consulta."""
        try:
            data = self._load()
            hit = self._choose(data, user)
            return {"id": ":".join(hit), "reports": self._reports(data, hit), "history": self._history(data, hit),
                    "files": self._files(data, hit), "look": self._look(data, user)} if hit else None
        except AIStoreError:
            return None

    def reports(self, scope: str, provider: str) -> bool:
        data = self._load()
        return (scope == OWN or provider in data["system"]["providers"]) and self._reports(data, (scope, provider))

    def history(self, scope: str, provider: str) -> bool:
        data = self._load()
        return (scope == OWN or provider in data["system"]["providers"]) and self._history(data, (scope, provider))

    def files(self, scope: str, provider: str) -> bool:
        data = self._load()
        return (scope == OWN or provider in data["system"]["providers"]) and self._files(data, (scope, provider))

    def resolve(self, user: dict[str, Any]) -> tuple[str, str, str] | None:
        """(escopo, fornecedor, chave de API) para o usuário. None = nenhuma IA configurada para ele."""
        data = self._load()
        hit = self._choose(data, user)
        if hit is None:
            return None
        return (*hit, self._key(data, *hit, user))

    def key(self, scope: str, provider: str, user: dict[str, Any]) -> str:
        """Chave de uma integração (teste na tela de configuração)."""
        data = self._load()
        self._scope(data, scope, user)
        return self._key(data, scope, provider, user)

    def _key(self, data: dict[str, Any], scope: str, provider: str, user: dict[str, Any]) -> str:
        src = data["system"] if scope == SYSTEM else self._user_node(data, user)
        rec = src["providers"].get(provider)
        if rec is None:
            raise AIStoreError(_("integração não cadastrada"))
        key = self._decrypt(rec)
        if key is None:
            raise AIStoreError(_("a chave de API gravada não pode mais ser lida (backup de outro servidor?): cadastre de novo em Configurações → Integração com IA"))
        return key

    def view(self, user: dict[str, Any]) -> dict[str, Any]:
        """Dados da tela de configuração, sem nenhuma chave."""
        data = self._load()
        node = self._user_node(data, user)

        def rows(src: dict[str, Any]) -> list[dict[str, Any]]:
            out = []
            for p, label in PROVIDERS.items():
                rec = src["providers"].get(p)
                out.append({"id": p, "label": label, "set": rec is not None, "by": (rec or {}).get("by", ""),
                            "at": (rec or {}).get("at", ""), "broken": rec is not None and self._decrypt(rec) is None,
                            "reports": bool((rec or {}).get("reports")), "history": bool((rec or {}).get("history")),
                            "files": bool((rec or {}).get("files"))})
            return out
        return {"system": rows(data["system"]), "own": rows(node), "system_default": data["system"]["default"],
                "own_reports": data["system"]["own_reports"] is True, "own_history": data["system"].get("own_history") is True,
                "own_files": data["system"].get("own_files") is True,
                "looks": [{"scope": s, "look": self._saved_look(n), "by": (n.get("look") or {}).get("by", ""),
                           "at": (n.get("look") or {}).get("at", "")} for s, n in ((SYSTEM, data["system"]), (OWN, node))],
                "choice": node["default"] if self._pick(data, node, node["default"]) else "",
                "active": self._choose(data, user)}
