"""Entrada de cada pedido: sessão, bloqueio por IP, limite de pedidos, CSRF e cabeçalhos de segurança."""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from datetime import datetime

from flask import Flask, Response, abort, flash, g, redirect, request, session, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ..auth import UserError
from ..safeurl import local_path
from ..common import JS_SOURCES, PANEL_CSP, _blocked_page
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ..firewall import human

    @app.before_request
    def _auth():
        g.user = None
        try:
            if srv.skeys.tick(app):
                srv.audit("chave-sessao-rotacionada", "state/web_secret.key", who="sistema",
                      dias=srv.web_cfg.get("session_key_rotation_days", 30))
        except OSError as exc:                     # state sem gravação: segue com a chave atual
            logging.getLogger("noc_toolkit.web").warning("rotação da chave de sessão falhou: %s", exc)
        i18n.configure(srv.settings())
        i18n.set_lang(srv._pick_lang())
        res = _auth_inner()
        if g.get("user"):
            i18n.set_lang(srv._pick_lang())
        return res

    @app.teardown_request
    def _lang_reset(exc: BaseException | None = None) -> None:
        i18n.reset()       # o idioma do usuário não vaza para o que roda depois na mesma thread

    @app.get("/idioma/<lang>")
    def set_language(lang: str):
        """Troca de idioma pela tela de login (fica na sessão) ou, logado, grava na conta."""
        code = i18n.normalize(lang)
        if not code:
            abort(404)
        if (g.get("user") or {}).get("role"):
            try:
                srv.users.set_pref(g.user["name"], "language", code)
            except UserError:
                abort(400)
        session["lang"] = code
        return redirect(local_path(request.args.get("next", ""), url_for("index")))

    def _auth_inner():
        if (request.content_length or 0) > 2 * 1024 * 1024 and request.path != "/backup":
            abort(413)
        if request.method in ("POST", "PUT", "PATCH") and request.content_length is None \
                and "chunked" in request.headers.get("Transfer-Encoding", "").lower() and request.path != "/backup":
            abort(411)              # corpo sem tamanho declarado escaparia do limite de 2 MB acima
        blk = srv.fw.blocked(request.remote_addr or "")
        if blk and request.endpoint not in ("health", "favicon"):
            until = _("sem prazo (bloqueio manual)") if blk["until"] is None else \
                i18n.fmt_dt(datetime.fromtimestamp(blk["until"]))
            return _blocked_page(request.remote_addr or "?", until,
                                 human(blk["until"] - time.time()) if blk["until"] else "", blk["kind"] == "manual")
        ccs = srv.fw_policy()["geo"]["countries"]
        if ccs and request.endpoint not in ("health", "favicon") and srv.geo.allowed(request.remote_addr or "") is False \
                and not srv.fw.whitelisted(request.remote_addr or ""):
            return _blocked_page(request.remote_addr or "?", "", "", False, countries=ccs)
        limited = srv._rate_limit()
        if limited is not None:
            return limited
        if request.endpoint in ("login", "app_js", "font", "health", "mfa", "favicon", "set_language"):
            if request.endpoint == "set_language":
                name = session.get("user")
                u = srv.users.get(name) if name else None
                if u and u.get("rev") == session.get("rev") and (not u.get("totp_enabled") or session.get("mfa")) \
                        and srv.sessions_reg.valid(session.get("sid"), name, request.remote_addr or ""):
                    g.user = u
                return None
            if request.method == "POST" and not _csrf_ok():
                # página de login aberta antes de reiniciar o serviço, ou o cookie não voltou: renova e explica
                session.clear()
                flash(_cookie_hint(), "error")
                return redirect(request.full_path if request.query_string else request.path)
            return None
        name = session.get("user")
        if name:
            u = srv.users.get(name)
            if u and u.get("rev") == session.get("rev") and (not u.get("totp_enabled") or session.get("mfa")) \
                    and srv.sessions_reg.valid(session.get("sid"), name, request.remote_addr or ""):
                g.user = u
        if request.endpoint == "backup_gate":              # consulta do nginx: só 204, 401 ou 403 (redirecionar viraria erro 500)
            return Response(status=401 if g.user is None else 204 if srv.is_admin() and not srv.need_enroll(g.user) else 403)
        if g.user is None:
            if session.get("pending") and request.method == "GET":   # senha certa, falta o código
                return redirect(url_for("mfa"))
            # tira só o login: o token do formulário (csrf) fica — senão um pedido paralelo do navegador
            # (ex.: /favicon.ico) troca o token e o login que está na tela falha
            for k in ("user", "rev", "mfa", "sid"):
                session.pop(k, None)
            if request.method == "GET":
                return redirect(url_for("login", next=request.full_path if request.query_string else request.path))
            abort(401)
        if request.method == "POST":
            _check_csrf()
        if srv.need_enroll(g.user) and request.endpoint not in ("mfa_setup", "logout"):
            if request.method == "GET":
                return redirect(url_for("mfa_setup"))
            abort(403, _("ative o login em dois fatores antes de continuar"))
        return None

    def _csrf_ok() -> bool:
        tok = session.get("csrf")
        sent = request.form.get("csrf", "")
        return bool(tok) and hmac.compare_digest(str(tok), str(sent))

    def _cookie_hint() -> str:
        if app.config["SESSION_COOKIE_SECURE"] and request.scheme != "https":
            return (_("O navegador não guardou o cookie da sessão: web.cookie_secure está ligado e o acesso é por HTTP. Use HTTPS ou ponha web.cookie_secure: false no config/settings.yaml e reinicie o serviço."))
        if not request.cookies.get(app.session_interface.get_cookie_name(app)):
            return (_("Sessão renovada: entre de novo. Se repetir, o navegador está bloqueando o cookie deste endereço — libere cookies para ele."))
        return _("A página estava aberta havia muito tempo (ou o serviço reiniciou): entre de novo.")

    def _check_csrf() -> None:
        if not _csrf_ok():
            abort(400, _("sessão expirada ou formulário inválido — recarregue a página"))

    CACHEABLE = ("font", "favicon", "app_js", "chat_js", "marks_js")       # definem o próprio Cache-Control

    _js_cache: dict[tuple[str, str], tuple[bytes, str]] = {}

    def _js(endpoint: str, lang: str) -> tuple[bytes, str]:
        """(script no idioma, hash curto do conteúdo). Montado uma vez por idioma: só muda reiniciando o serviço."""
        hit = _js_cache.get((endpoint, lang))
        if hit is None:
            body = JS_SOURCES[endpoint](lang).encode("utf-8")
            hit = _js_cache[(endpoint, lang)] = (body, hashlib.sha256(body).hexdigest()[:12])
        return hit

    @srv.share
    def js_url(endpoint: str) -> str:
        lang = i18n.get()
        return url_for(endpoint, l=lang, v=_js(endpoint, lang)[1])

    @srv.share
    def _js_response(endpoint: str) -> Response:
        """Com o hash certo na URL, o navegador guarda por um ano; versão nova muda a URL."""
        body, tag = _js(endpoint, i18n.normalize(request.args.get("l")) or i18n.get())
        resp = Response(body, mimetype="application/javascript")
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable" if request.args.get("v") == tag else "no-cache"
        resp.set_etag(tag)
        return resp.make_conditional(request)

    app.jinja_env.globals["js_url"] = js_url

    @app.after_request
    def _headers(resp: Response) -> Response:
        resp.headers.setdefault("Content-Security-Policy", PANEL_CSP)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if resp.status_code != 200 or request.endpoint not in CACHEABLE:
            resp.headers["Cache-Control"] = "no-store"
        if request.is_secure and srv.web_cfg.get("hsts", True):
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp
