"""O que toda tela usa: paginação, idioma, dados do topo e do menu, páginas de erro, scripts, fontes e ícone."""
from __future__ import annotations

import hashlib
import secrets
from functools import wraps
from typing import Any

from flask import Flask, Response, abort, g, render_template, request, session

from ...core import fonts as _fonts, i18n, retranslate
from ...core.i18n import gettext as _
from ...core.settings import with_user_theme, identity
from ..auth import ROLES
from ..common import FILTER_LABELS, MODULE_LABELS, PERM_MODULES, REPORT_MODULES, STATUS_LABEL, WEEKDAYS, _crumbs
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    PER_PAGE = ("20", "50", "todos")

    @srv.share
    def paginate(items: list[Any], name: str = "") -> tuple[list[Any], dict[str, Any]]:
        """Página atual da lista + dados do paginador. Escolha de itens por página fica na sessão do usuário."""
        per = request.args.get("pp", "")
        if per in PER_PAGE:
            session["pp"] = per
        else:
            per = session.get("pp", "20") if session.get("pp") in PER_PAGE else "20"
        total = len(items)
        size = (total or 1) if per == "todos" else int(per)
        pages = max(1, -(-total // size))
        try:
            page = min(max(1, int(request.args.get("pg", "1"))), pages)
        except ValueError:
            page = 1
        start = (page - 1) * size
        chunk = items[start:start + size]
        return chunk, {"total": total, "page": page, "pages": pages, "per": per, "start": start + 1 if total else 0,
                       "end": start + len(chunk), "name": name}

    def page_url(**changes: Any) -> str:
        """URL da página atual com os mesmos filtros, trocando só o que for passado (pg, pp...)."""
        from urllib.parse import urlencode
        args = [(k, v) for k, v in request.args.items(multi=True) if k not in changes]
        for k, v in changes.items():
            if v not in (None, ""):
                args.append((k, str(v)))
        return request.path + ("?" + urlencode(args) if args else "")

    app.jinja_env.globals["page_url"] = page_url

    # ------------------------------------------------------------------ idiomas (core/i18n.py)
    app.jinja_env.globals.update(FONT_FACES=_fonts.FACES, font_css=_fonts.embedded_css)
    i18n.install_jinja(app.jinja_env)
    app.jinja_env.filters["crumbs"] = _crumbs

    @srv.share
    def retr(value: Any, lang: str = "") -> str:
        """Texto gravado num relatório (no idioma ``lang``; sem ele, general.language) no idioma de quem está vendo."""
        return retranslate.text(str(value or ""), lang or i18n.default())

    app.jinja_env.filters["retr"] = retr

    @srv.share
    def _pick_lang() -> str:
        """Idioma desta requisição: o do usuário (Minha conta) → o escolhido na tela de login → o do navegador →
        general.language."""
        u = g.get("user") or {}
        pref = (u.get("prefs") or {}).get("language", "") if u.get("role") else ""
        return (i18n.normalize(pref) or i18n.normalize(session.get("lang"))
                or i18n.best_match(request.headers.get("Accept-Language")) or i18n.default())

    def _http_note() -> bool:
        """Aviso para administradores: painel acessado sem HTTPS (fora do próprio servidor)."""
        if request.is_secure or not (g.get("user") or {}).get("role") or not srv.is_admin():
            return False
        if not (srv.settings().get("web") or {}).get("http_notice", True):
            return False
        host = (request.host or "").rsplit(":", 1)[0].strip("[]")
        return host not in ("127.0.0.1", "localhost", "::1")

    def _bk_alarm() -> dict[str, Any] | None:
        """Alarme do teste de restauração (só para administradores)."""
        if not (g.get("user") or {}).get("role") or not srv.is_admin():
            return None
        try:
            from ...core import backup_verify as _bver
            return _bver.alarm(srv.state_dir)
        except Exception:  # noqa: BLE001
            return None

    @app.context_processor
    def _ctx() -> dict[str, Any]:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        try:
            ident = identity(srv.settings(), with_logo=True)
            ident = with_user_theme(ident, ((g.get("user") or {}).get("prefs") or {}).get("color_theme", ""))
        except Exception:  # noqa: BLE001 — o painel abre mesmo com o settings.yaml quebrado
            ident = {"header": "NOC Automation Toolkit", "logo": "", "favicon": "", "organization": ""}
        from ... import __version__
        try:
            from ...core.hostkeys import alerts as _hk_alerts
            hk_alerts = len(_hk_alerts(srv.state_dir)) if (g.get("user") or {}).get("role") else 0
        except Exception:  # noqa: BLE001
            hk_alerts = 0
        try:
            auth_fails = len(srv._authfails().load()) if (g.get("user") or {}).get("role") else 0
        except Exception:  # noqa: BLE001
            auth_fails = 0
        me = g.get("user") if (g.get("user") or {}).get("role") else None    # só usuário que entrou de fato
        # chat com IA: só para quem tem uma IA que possa usar; {"reports": bool, "history": bool}
        ai_chat = srv.ai_store.status(me) if me and not srv.need_enroll(me) else None
        if ai_chat:
            ai_chat["history"] = ai_chat["history"] and srv.can_view("executivo")
        ai_tab = hashlib.sha256(f"chat:{session.get('sid')}".encode()).hexdigest()[:16] if ai_chat else ""
        upd = None
        if srv.is_admin() and (srv.settings().get("web") or {}).get("update_check", True) is not False:
            try:
                upd = srv.updater.status()
            except Exception:  # noqa: BLE001
                upd = None
        from ..clientip import PEER_KEY, SOURCE_KEY, is_loopback
        ip_warn = None
        if srv.is_admin() and srv.web_cfg.get("behind_proxy", True) and request.environ.get(SOURCE_KEY) == "direto" \
                and is_loopback(request.remote_addr or "") and request.environ.get(PEER_KEY) \
                and request.host.split(":")[0].strip("[]") not in ("127.0.0.1", "localhost", "::1"):
            # acesso direto na porta do painel (túnel SSH) não passa pelo nginx: aí 127.0.0.1 é o certo
            ip_warn = request.remote_addr
        from ..manual import help_anchor as _help
        return {"help_anchor": _help(request.endpoint) if g.get("user") else None,
                "csrf": session["csrf"], "me": me, "is_admin": srv.is_admin(), "ident": ident, "upd": upd,
                "ip_warn": ip_warn, "mfa_note": _mfa_note(me),
                "install_root": str(srv.root), "ai_chat": ai_chat, "ai_tab": ai_tab,
                "hk_alerts": hk_alerts, "auth_fails": auth_fails, "bk_alarm": _bk_alarm(), "http_note": _http_note(),
                "REPORT_MODULES": i18n.lazy_dict(REPORT_MODULES), "STATUS_LABEL": i18n.lazy_dict(STATUS_LABEL),
                "FILTER_LABELS": i18n.lazy_dict(FILTER_LABELS),
                "require_2fa_admin": srv.require_2fa_admin, "can_view": srv.can_view, "can_exec": srv.can_exec,
                "PERM_MODULES": PERM_MODULES,
                "version": __version__, "ROLES": i18n.lazy_dict(ROLES), "MODULE_LABELS": i18n.lazy_dict(MODULE_LABELS),
                "WEEKDAYS": [_(d) for d in WEEKDAYS]}

    def _mfa_note(me: dict[str, Any] | None) -> dict[str, Any] | None:
        """Aviso no topo: a própria conta sem 2FA (e, para acesso total, quantos usuários estão sem)."""
        if not me or not srv.web_cfg.get("mfa_notice", True) or request.endpoint in ("mfa_setup", "mfa", "login"):
            return None
        mine = not me.get("totp_enabled")
        others = 0
        if srv.is_admin():
            others = sum(1 for u in srv.users.list() if not u.get("totp_enabled") and u["name"] != me.get("name"))
        if not mine and not others:
            return None
        return {"mine": mine, "others": others}

    @srv.share
    def admin_required(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not srv.is_admin():
                abort(403, _("somente usuários com acesso total"))
            return fn(*a, **kw)
        return wrapper

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(411)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def _err(exc):
        code = getattr(exc, "code", 500)
        msg = getattr(exc, "description", "") or _("erro")
        if code == 413:
            msg = _("arquivo grande demais (limite 2 MB)")
        return render_template("error.html", code=code, msg=msg), code

    @app.get("/static/app.js")
    def app_js():
        return srv._js_response("app_js")

    @app.get("/static/chat.js")
    def chat_js():
        return srv._js_response("chat_js")

    @app.get("/static/fontes/<name>.woff2")
    def font(name: str):
        """Fontes da interface; também na tela de login."""
        data = _fonts.read(name)
        if data is None:
            abort(404)
        resp = Response(data, mimetype="font/woff2")
        resp.headers["Cache-Control"] = "public, max-age=2592000"
        return resp

    @app.get("/favicon.ico")
    def favicon():
        """O navegador pede o ícone sozinho, inclusive na tela de login."""
        try:
            logo = identity(srv.settings(), with_logo=True).get("favicon", "")
        except Exception:  # noqa: BLE001
            logo = ""
        if logo.startswith("data:") and ";base64," in logo:
            import base64
            mime, b64 = logo[5:].split(";base64,", 1)
            resp = Response(base64.b64decode(b64), mimetype=mime)
            resp.headers["Cache-Control"] = "max-age=3600"
            if "svg" in mime:       # SVG aberto direto na mesma origem: nada de script, nem com o arquivo adulterado
                resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
            return resp
        return Response(status=204)

    @app.get("/health")
    def health():
        return {"ok": True}
