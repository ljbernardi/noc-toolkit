"""Funções comuns das telas: configuração e inventário em cache, edição dos YAML, auditoria e permissões."""
from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from flask import Flask, abort, flash, g, redirect, request, session, url_for

from ...core.inventory import InventoryError, load_inventory
from ...core.i18n import gettext as _
from ...core.settings import load_settings
from ...core.filelock import locked
from ...core.yamledit import edit_inventory
from ...core.utils import yaml_load
from ..common import PERM_ALIAS, PERM_MODULES
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    _file_cache: dict[str, tuple[Any, Any]] = {}

    @srv.share
    def _cached(kind: str, path: Path, loader: Callable[[], Any]) -> Any:
        """Lê de novo só quando o arquivo muda (mtime/tamanho); devolve uma cópia (quem chama pode alterar)."""
        try:
            st = path.stat()
            sig: Any = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        hit = _file_cache.get(kind)
        if hit is None or hit[0] != sig or sig is None:
            val = loader()                       # exceções sobem como antes (nada fica em cache)
            _file_cache[kind] = (sig, val)
            hit = _file_cache[kind]
        return copy.deepcopy(hit[1])

    @srv.share
    def settings() -> dict[str, Any]:
        return _cached("settings", srv.settings_path, lambda: load_settings(srv.settings_path))

    @srv.share
    def reports_dir() -> Path:
        return srv.rel(settings()["general"].get("output_dir", "reports"))

    @srv.share
    def _kh() -> Path:
        from ...core.hostkeys import target_file
        return target_file(settings()["ssh"])

    @srv.share
    def start_hostkeys(names: list[str] | None, reason: str) -> str | None:
        """Busca as host keys (grava as novas, alerta as trocadas) numa tarefa de fundo; None = desligado/sem vaga."""
        if not settings()["ssh"].get("auto_hostkeys", True) and reason != "manual":
            return None
        args = ["hostkeys", "scan"]
        for n in names or []:
            args += ["-d", n]
        label = (_("Host keys SSH ({reason}, {n} equipamento(s))", reason=reason, n=len(names)) if names
                 else _("Host keys SSH ({reason}, todos)", reason=reason))
        try:
            return srv.jobs.start(args, g.user["name"], label)
        except RuntimeError as exc:
            flash(_("Verificação de host keys não iniciada: {exc}. Rode depois em Host keys.", exc=exc), "error")
            return None

    @srv.share
    def _fw_fail(ip: str, name: str, kind: str) -> bool:
        """Conta a falha no firewall; True quando ela bloqueou o IP agora (auditado)."""
        blk = srv.fw.fail(ip, name, kind)
        if blk:
            audit("firewall-bloqueio", ip, who=name, tempo=blk["label"], estagio=blk["stage"],
                  ate=datetime.fromtimestamp(blk["until"]).isoformat(timespec="seconds"),
                  servidor=srv.fw.policy["server"]["method"] if blk["server"] else "não")
        return bool(blk)

    @srv.share
    def reauth(password: str, code: str | None = None) -> bool:
        """Confirmação de senha (e código 2FA) de quem já está logado: trocar senha, backup, host key, desligar 2FA.

        Mesmo limite do login (5 erros por usuário + IP em 15 min; 50 do usuário somando todos os IPs): sem isso, quem
        tivesse um cookie de sessão copiado poderia testar senhas à vontade. No 5º erro a sessão é encerrada (o
        cookie deixa de valer) e o registro vai para a auditoria; enquanto durar o bloqueio, a confirmação é recusada
        com 429, sem testar a senha."""
        from ..auth import USER_MAX_FAILS
        name = g.user["name"]
        key, gkey = f"re:{name}|{request.remote_addr or '?'}", f"reg:{name}"
        wait = srv.throttle.locked(key) or srv.throttle.locked(gkey, limit=USER_MAX_FAILS)
        if wait:
            abort(429, _("muitas confirmações de senha erradas: tente de novo em {wait} min", wait=wait // 60 + 1))
        if srv.users.verify(name, password or "") and (code is None or srv.users.totp_check(name, code or "")):
            srv.throttle.ok(key)
            return True
        srv.throttle.fail(key, gkey)
        audit("reautenticacao-falhou", name, endpoint=request.endpoint or "")
        if srv.throttle.locked(key) or srv.throttle.locked(gkey, limit=USER_MAX_FAILS):
            audit("reautenticacao-bloqueada", name, endpoint=request.endpoint or "")
            srv.sessions_reg.drop(session.get("sid"))
            session.clear()
            flash(_("Muitas confirmações de senha erradas: a sessão foi encerrada por segurança. Entre de novo daqui a 15 minutos."), "error")
            abort(redirect(url_for("login")))
        return False

    @srv.share
    def audit(action: str, target: str = "", who: str | None = None, **extra: Any) -> None:
        """who: nome tentado no login/2FA que falhou — sem logar ninguém (g.user fica vazio)."""
        from ...core import audit as _audit
        _audit.write(srv.log_dir, who or (getattr(g, "user", None) or {}).get("name"), request.remote_addr, action,
                     target, **extra)

    @srv.share
    def devices_safe() -> tuple[list[Any], str | None]:
        try:
            return _cached("inventory", srv.inventory_path, lambda: load_inventory(srv.inventory_path)), None
        except InventoryError as exc:
            return [], str(exc)

    @srv.share
    def yaml_edit(path: Path, mutate: Callable[[Any], Any], validate: Callable[[Path], Any] | None,
                  pre_text: Callable[[str], str] | None = None) -> Any:
        """Prévia → valida uma cópia → grava (com backup, mantendo dono e ACL). Erro de validação não grava nada.

        Tudo sob a mesma trava entre processos: o que foi validado é o que é gravado."""
        with locked(path):
            return _yaml_edit(path, mutate, validate, pre_text)

    def _yaml_edit(path: Path, mutate: Callable[[Any], Any], validate: Callable[[Path], Any] | None,
                   pre_text: Callable[[str], str] | None) -> Any:
        result, _unused, text = edit_inventory(path, mutate, dry_run=True, pre_text=pre_text)
        g._last_backup = None
        if validate is not None:
            fd, tmp = tempfile.mkstemp(prefix=".web-check-", suffix=".yaml", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                validate(Path(tmp))
            finally:
                os.unlink(tmp)
        _unused, bak, _unused = edit_inventory(path, mutate, backup=True, pre_text=pre_text)
        g._last_backup = bak
        return result

    @srv.share
    def inv_edit(mutate: Callable[[Any], Any]) -> Any:
        from ...core.inventory_import import ensure_inventory
        ensure_inventory(srv.inventory_path)
        return yaml_edit(srv.inventory_path, mutate, load_inventory)

    @srv.share
    def settings_edit(mutate: Callable[[Any], Any], pre_text: Callable[[str], str] | None = None,
                      origin: str = "") -> Any:
        res = yaml_edit(srv.settings_path, mutate, load_settings, pre_text)
        _backup_meta(getattr(g, "_last_backup", None), origin)
        return res

    @srv.share
    def _bak_meta_path() -> Path:
        return srv.state_dir / "settings_backups.json"

    @srv.share
    def _backup_meta(bak: Path | None, origin: str = "") -> None:
        """Quem gerou cada settings.yaml.bak-… (a cópia é do arquivo ANTES dessa gravação)."""
        if bak is None:
            return
        try:
            with locked(_bak_meta_path()):
                _write_backup_meta(bak, origin)
        except OSError:
            pass

    def _write_backup_meta(bak: Path, origin: str) -> None:
        try:
            meta = json.loads(_bak_meta_path().read_text(encoding="utf-8")) if _bak_meta_path().exists() else {}
        except (OSError, ValueError):
            meta = {}
        meta[bak.name] = {"user": (getattr(g, "user", None) or {}).get("name", ""), "ip": request.remote_addr or "",
                          "origin": origin or (request.endpoint or ""), "path": request.path,
                          "when": datetime.now().isoformat(timespec="seconds")}
        if len(meta) > 400:
            for k in sorted(meta)[:-400]:
                meta.pop(k, None)
        tmp = _bak_meta_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _bak_meta_path())

    @srv.share
    def raw_inventory() -> dict[str, Any]:
        try:
            return _cached("raw_inventory", srv.inventory_path,
                           lambda: yaml_load(srv.inventory_path.read_text(encoding="utf-8")) or {})
        except OSError:
            return {}

    @srv.share
    def is_admin() -> bool:
        return bool(getattr(g, "user", None)) and g.user.get("role") == "admin"

    @srv.share
    def perms() -> dict[str, str]:
        if not getattr(g, "user", None):
            return {}
        if "_perms" not in g:
            g._perms = srv.users.permissions(g.user, PERM_MODULES)
        return g._perms

    @srv.share
    def can_view(module: str) -> bool:
        m = PERM_ALIAS.get(module, module)
        p = perms()
        if m not in p:                                    # módulo fora da lista (ex.: "outro"): quem vê tudo
            return all(v != "nenhum" for v in p.values())
        return p[m] in ("ver", "executar")

    @srv.share
    def can_exec(module: str) -> bool:
        return perms().get(PERM_ALIAS.get(module, module)) == "executar"
