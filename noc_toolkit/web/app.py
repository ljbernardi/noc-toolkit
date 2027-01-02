"""Painel web com login: relatórios, inventário, credenciais, tags, identificação, coletas e agendas.

Dois perfis: "leitura" (vê tudo, não altera nem executa) e "admin" (acesso total, inclusive usuários). Roda como o
dono do toolkit (systemd) em 127.0.0.1, atrás do nginx. As senhas dos equipamentos só são gravadas no .env (600),
nunca exibidas; as alterações de YAML mantêm comentários, criam backup e são validadas antes de gravar.

Aqui o painel é montado: serviços, sessão e firewall. As telas ficam em routes/, um arquivo por assunto.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

from flask import Flask, Response, render_template, request, session

from ..core.i18n import gettext as _
from ..core.settings import load_settings
from . import envfile
from .aistore import AIStore
from .auth import Throttle, UserStore
from .jobs import JobManager
from .common import _try_settings
from .routes import SECTIONS
from .shared import Shared


def create_app(root: Path, settings_path: Path, inventory_path: Path, schedule_path: Path | None = None,
               global_args: list[str] | None = None) -> Flask:
    srv = Shared()
    root = root.resolve()
    srv.root = root
    settings_path = settings_path if settings_path.is_absolute() else root / settings_path
    srv.settings_path = settings_path
    inventory_path = inventory_path if inventory_path.is_absolute() else root / inventory_path
    srv.inventory_path = inventory_path
    schedule_path = schedule_path or root / "config" / "schedule.yaml"
    srv.schedule_path = schedule_path
    boot = load_settings(settings_path)
    gen = boot["general"]
    srv.gen = gen
    web_cfg = boot.get("web") or {}
    srv.web_cfg = web_cfg

    @srv.share
    def rel(p: str) -> Path:
        q = Path(str(p)).expanduser()
        return q if q.is_absolute() else root / q

    state_dir = rel(gen.get("state_dir", "state"))
    srv.state_dir = state_dir
    from .. import __version__ as _cur_version
    from .update_check import UpdateChecker
    updater = UpdateChecker(root, state_dir / "update_check.json", _cur_version)
    srv.updater = updater
    log_dir = rel(gen.get("log_dir", "logs"))
    srv.log_dir = log_dir
    env_path = root / ".env"
    srv.env_path = env_path
    if envfile.needs_repair(env_path):                # formato de versão anterior (ver envfile._repair)
        try:
            envfile.set_var(env_path, None, None)
            logging.getLogger("noc_toolkit.web").warning(".env: senha terminada em barra invertida regravada no formato certo")
        except OSError as exc:
            logging.getLogger("noc_toolkit.web").warning(".env com senha gravada no formato errado, e não consegui regravar: %s", exc)

    from ..core import audit as _audit_mod
    _audit_mod.configure(_s0 if (_s0 := _try_settings(settings_path)) else None)
    app = Flask(__name__, template_folder=str(Path(__file__).with_name("templates")), static_folder=None)
    from .sessionkey import SessionKeys
    skeys = SessionKeys(state_dir, float(web_cfg.get("session_key_rotation_days", 30) or 0),
                        float(web_cfg.get("session_hours", 8)))
    srv.skeys = skeys
    skeys.apply(app)                  # chave atual + a anterior (aceita até session_hours depois da troca)
    cs = str(web_cfg.get("cookie_secure", "auto")).strip().lower()
    cookie_mode = "always" if cs in ("true", "1", "yes", "sim") else "never" if cs in ("false", "0", "no", "nao", "não") \
        else "auto"
    from flask.sessions import SecureCookieSessionInterface

    class _Sessions(SecureCookieSessionInterface):
        def get_cookie_secure(self, app_: Flask) -> bool:     # auto: Secure quando o acesso chegou por HTTPS
            return cookie_mode == "always" or (cookie_mode == "auto" and request.is_secure)

        def get_cookie_name(self, app_: Flask) -> str:
            # Nome próprio no HTTPS: o navegador não deixa uma página HTTP trocar um cookie Secure de mesmo nome,
            # e quem entrou por HTTPS não conseguiria mais entrar por HTTP no mesmo endereço.
            name = str(app_.config["SESSION_COOKIE_NAME"])
            return name + "_https" if cookie_mode == "auto" and request.is_secure else name
    app.session_interface = _Sessions()
    app.config.update(
        SESSION_COOKIE_NAME="noc_session", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=cookie_mode == "always",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=float(web_cfg.get("session_hours", 8))),
        MAX_CONTENT_LENGTH=1024 * 1024 * 1024,        # 1 GB: só a restauração de backup; o resto é limitado a 2 MB
    )
    if web_cfg.get("behind_proxy", True):
        from werkzeug.middleware.proxy_fix import ProxyFix
        from .clientip import ClientIP
        # IP do cliente: X-Forwarded-For ou X-Real-IP, só vindos do nginx (loopback/web.trusted_proxies)
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)  # type: ignore[method-assign]
        app.wsgi_app = ClientIP(app.wsgi_app, web_cfg.get("trusted_proxies") or [],  # type: ignore[method-assign]
                                int(web_cfg.get("proxy_hops", 1) or 1))

    users = UserStore(state_dir / "web_users.json")
    srv.users = users
    require_2fa_admin = bool(web_cfg.get("require_2fa_admin", False))
    srv.require_2fa_admin = require_2fa_admin
    PENDING_TTL = 300
    srv.PENDING_TTL = PENDING_TTL
    ai_store = AIStore(state_dir)
    srv.ai_store = ai_store

    @srv.share
    def need_enroll(u: dict[str, Any]) -> bool:
        """Precisa cadastrar o aplicativo: 2FA ligado para o usuário (Usuários → Ativar 2FA) ou, com
        web.require_2fa_admin, todo acesso total."""
        if u.get("totp_enabled"):
            return False
        return bool(u.get("mfa_required")) or (require_2fa_admin and u.get("role") == "admin") or \
            bool(u.get("groups") and users.mfa_groups(u))
    throttle = Throttle(state_dir / "web_throttle.json")   # erros de login/confirmação: valem após reiniciar
    srv.throttle = throttle
    from .sessions import SessionRegistry
    sessions_reg = SessionRegistry(state_dir, float(web_cfg.get("session_hours", 8)) * 3600)
    srv.sessions_reg = sessions_reg
    from .ratelimit import RateLimiter
    limiter = RateLimiter(web_cfg.get("rate_limit") or {})
    _rl_state: dict[str, Any] = {"cfg": repr(web_cfg.get("rate_limit") or {})}

    @srv.share
    def _rate_limit() -> Response | None:
        """Limite de pedidos por endpoint (web.rate_limit; mudanças no settings.yaml valem sem reiniciar)."""
        try:
            cur = (srv.settings().get("web") or {}).get("rate_limit") or {}
            if repr(cur) != _rl_state["cfg"]:
                _rl_state["cfg"] = repr(cur)
                for p in limiter.configure(cur):
                    logging.getLogger("noc_toolkit.web").warning("%s", p)
        except Exception:  # noqa: BLE001 — settings quebrado: segue com os limites carregados
            pass
        ep = request.endpoint
        who = f"u:{session['user']}" if session.get("user") and ep not in ("login", "mfa") \
            else f"ip:{request.remote_addr or '?'}"
        ok, wait, rule = limiter.hit(ep, request.method, who)
        if ok:
            return None
        key = f"{rule}|{who}"
        if _rl_state.get(key, 0) < time.time():                 # uma linha de auditoria por janela, não por pedido
            _rl_state[key] = time.time() + wait
            srv.audit("limite-requisicoes", ep or "", who=session.get("user") or f"ip {request.remote_addr}",
                  regra=rule, metodo=request.method)
        msg = _("muitos pedidos para esta função ({rule}): tente de novo em {wait} s", rule=rule, wait=wait)
        wants_json = "application/json" in request.headers.get("Accept", "") or \
            (ep or "").startswith("marks_") or request.path.endswith((".json", ".csv"))
        if wants_json:
            resp = Response(json.dumps({"ok": False, "error": msg}, ensure_ascii=False), status=429,
                            mimetype="application/json")
        else:
            resp = Response(render_template("error.html", code=429, msg=msg), status=429)
        resp.headers["Retry-After"] = str(wait)
        return resp

    @srv.share
    def _start_session(name: str) -> str:
        return sessions_reg.new(name, request.remote_addr or "", request.headers.get("User-Agent", ""))
    from .firewall import (Firewall, parse_policy)
    from .geo import CountryLookup, GeoAllow
    _polc: dict[str, Any] = {}

    @srv.share
    def fw_policy_full() -> tuple[dict[str, Any], list[str]]:
        """Política do settings.yaml, relida quando o arquivo muda (vale sem reiniciar)."""
        try:
            mt = settings_path.stat().st_mtime_ns
        except OSError:
            mt = 0
        if _polc.get("mt") != mt:
            pol, warns = parse_policy((srv.settings().get("web") or {}).get("firewall"))
            _polc.update(mt=mt, pol=pol, warns=warns)
            try:
                fw.sync_geo(pol)
            except OSError:
                pass
        return _polc["pol"], _polc["warns"]

    @srv.share
    def fw_policy() -> dict[str, Any]:
        return fw_policy_full()[0]
    fw = Firewall(state_dir / "web_firewall.json", fw_policy, ban_log=log_dir / "web-firewall.log")
    srv.fw = fw
    geo = GeoAllow(state_dir / "geoip")
    srv.geo = geo
    geo_cc = CountryLookup(state_dir / "geoip")
    srv.geo_cc = geo_cc

    @srv.share
    def fw_summary() -> dict[str, Any]:
        """Resumo do firewall com o país de cada IP (quando a base de países existe)."""
        s = fw.summary()
        for r in s["recent"]:
            r["cc"] = geo_cc.country(r["ip"])
        for b in s["blocks"]:
            b["cc"] = geo_cc.country(b["key"]) if "/" not in b["key"] else None
        return s
    base_args = list(global_args or [])
    srv.base_args = base_args
    jobs = JobManager(root, state_dir / "web_jobs", base_args)
    srv.jobs = jobs
    app.extensions["noc"] = {"users": users, "jobs": jobs, "root": root, "firewall": fw, "updater": updater, "throttle": throttle}
    for section in SECTIONS:
        section.register(app, srv)
    return app
