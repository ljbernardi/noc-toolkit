"""Login, 2FA, saída, Minha conta, manual e Sobre."""
from __future__ import annotations

import secrets
import tempfile
import time
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ...core.settings import COLOR_THEMES, color_theme, theme_css, identity
from ..auth import UserError
from ..safeurl import local_path
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        first = not srv.users.list()
        if request.method == "POST" and not first:
            name = request.form.get("user", "").strip().lower()[:64]
            pw = request.form.get("password", "")
            ip = request.remote_addr or "?"
            from ..auth import USER_MAX_FAILS
            # trava por usuário + IP (5 erros): quem erra de outro IP não trava o usuário legítimo; o usuário
            # inteiro só trava com muitas falhas somadas de todos os IPs (ataque distribuído)
            wait = srv.throttle.locked(f"u:{name}|{ip}") or srv.throttle.locked(f"ug:{name}", limit=USER_MAX_FAILS)
            if wait:
                flash(_("Muitas tentativas. Tente de novo em {wait} min.", wait=wait // 60 + 1), "error")
                return render_template("login.html", first=first), 429
            u = srv.users.verify(name, pw)
            if not u:
                srv.throttle.fail(f"u:{name}|{ip}", f"ug:{name}")
                srv.audit("login-falhou", name, who=name)
                if srv._fw_fail(ip, name, "senha"):
                    return redirect(url_for("login"))
                flash(_("Usuário ou senha inválidos."), "error")
                return render_template("login.html", first=first), 401
            srv.throttle.ok(f"u:{name}|{ip}")
            nxt = local_path(request.args.get("next", ""), url_for("index"))
            session.clear()
            session.permanent = True
            if u["totp_enabled"]:                    # senha certa: falta o código do aplicativo
                session.update(pending=u["name"], prev=u["rev"], pts=int(time.time()), nxt=nxt,
                               csrf=secrets.token_urlsafe(32))
                return redirect(url_for("mfa"))
            session.update(user=u["name"], rev=u["rev"], csrf=secrets.token_urlsafe(32), sid=srv._start_session(u["name"]))
            srv.users.touch_login(u["name"])
            srv.fw.ok(ip)
            g.user = u
            srv.audit("login", metodo="senha")
            return redirect(url_for("mfa_setup") if srv.need_enroll(u) else nxt)
        return render_template("login.html", first=first)

    @app.route("/2fa", methods=["GET", "POST"])
    def mfa():
        name = session.get("pending")
        if not name or time.time() - session.get("pts", 0) > srv.PENDING_TTL:
            session.clear()
            flash(_("Tempo esgotado: entre de novo."), "error")
            return redirect(url_for("login"))
        if request.method == "POST":
            ip = request.remote_addr or "?"
            wait = srv.throttle.locked(f"2fa:{name}")
            if wait:
                flash(_("Muitas tentativas. Tente de novo em {wait} min.", wait=wait // 60 + 1), "error")
                return render_template("mfa.html"), 429
            u = srv.users.get(name)
            how = srv.users.totp_check(name, request.form.get("code", "")) if u and u["rev"] == session.get("prev") \
                else None
            if not how:
                srv.throttle.fail(f"2fa:{name}")
                srv.audit("2fa-falhou", name, who=name)
                if srv._fw_fail(ip, name, "2fa"):
                    session.clear()
                    return redirect(url_for("login"))
                flash(_("Código inválido ou já usado."), "error")
                return render_template("mfa.html"), 401
            srv.throttle.ok(f"2fa:{name}")
            srv.fw.ok(ip)
            nxt = local_path(session.get("nxt"), url_for("index"))
            session.clear()
            session.permanent = True
            session.update(user=name, rev=u["rev"], mfa=True, csrf=secrets.token_urlsafe(32), sid=srv._start_session(name))
            srv.users.touch_login(name)
            g.user = u
            srv.audit("login", metodo="senha+2fa" if how == "totp" else "senha+recuperacao")
            if how == "recuperacao":
                left = srv.users.get(name)["recovery_left"]
                flash(_("Você entrou com um código de recuperação (restam {left}). Se perdeu o celular, peça a um administrador para redefinir o 2FA e cadastre de novo.", left=left), "error")
            return redirect(nxt)
        return render_template("mfa.html")

    @app.route("/2fa/ativar", methods=["GET", "POST"])
    def mfa_setup():
        from ..totp import qr_data_uri, uri
        name = g.user["name"]
        if g.user.get("totp_enabled"):
            flash(_("O login em dois fatores já está ativo."), "ok")
            return redirect(url_for("account"))
        secret = srv.users.totp_begin(name)
        if request.method == "POST":
            try:
                codes = srv.users.totp_confirm(name, request.form.get("code", ""))
            except UserError as exc:
                flash(_("Não ativado: {exc}.", exc=exc), "error")
            else:
                session["mfa"] = True
                srv.audit("2fa-ativado", name)
                return render_template("mfa_codes.html", codes=codes)
        issuer = (identity(srv.settings()).get("organization") or "NOC Toolkit")[:40]
        otp = uri(secret, name, f"{issuer} NOC")
        return render_template("mfa_setup.html", qr=qr_data_uri(otp), uri=otp,
                               secret=" ".join(secret[i:i + 4] for i in range(0, len(secret), 4)),
                               required=srv.need_enroll(g.user))

    @app.post("/2fa/desativar")
    def mfa_disable():
        if srv.need_enroll({**g.user, "totp_enabled": False}):
            abort(403, _("o 2FA da sua conta é obrigatório (definido por um administrador, por um grupo seu ou web.require_2fa_admin)"))
        if not srv.reauth(request.form.get("password", ""), request.form.get("code", "")):
            flash(_("Senha ou código incorreto."), "error")
            return redirect(url_for("account"))
        srv.users.totp_reset(g.user["name"])
        srv.audit("2fa-desativado", g.user["name"])
        session.clear()
        flash(_("Login em dois fatores desativado. Entre de novo."), "ok")
        return redirect(url_for("login"))

    @app.post("/logout")
    def logout():
        srv.audit("logout")
        srv.ai_jobs.drop(str(session.get("sid")))
        srv.ai_files.drop(str(session.get("sid")))
        srv.sessions_reg.drop(session.get("sid"))     # o cookie (mesmo copiado) deixa de valer na hora
        session.clear()
        return redirect(url_for("login"))

    @app.get("/manual")
    def manual_page():
        """Manual de operação (noc_toolkit/web/MANUAL.md), para qualquer usuário logado."""
        from .. import manual as _manual
        try:
            body, heads = _manual.load()
        except OSError as exc:
            from markupsafe import Markup, escape
            body, heads = Markup(_("<div class=\"flash error\">Manual não encontrado: {exc}</div>", exc=escape(str(exc)))), []  # texto escapado  # nosec B704
        return render_template("manual.html", body=body, heads=[h for h in heads if h[0] == 2])

    @app.get("/sobre")
    def about_page():
        """Versão, autor, licença e repositório do toolkit, para qualquer usuário logado."""
        from ... import AUTHOR_URL, LICENSE_NAME, LICENSE_URL, REPO_URL, __author__
        return render_template("about.html", author=__author__, author_url=AUTHOR_URL, repo_url=REPO_URL,
                               license_name=LICENSE_NAME, license_url=LICENSE_URL)

    @app.get("/manual.pdf")
    def manual_pdf():
        """Manual em PDF (Chromium do servidor), com a identificação da empresa no topo."""
        from ...core.pdf import PdfError, html_to_pdf
        from ...core.report import report_theme
        from .. import manual as _manual
        from ... import __version__
        s = srv.settings()
        try:
            body, heads = _manual.load()
        except OSError as exc:
            flash(_("Manual não encontrado: {exc}", exc=exc), "error")
            return redirect(url_for("manual_page"))
        html = render_template("manual_export.html", body=body, org=identity(s, with_logo=True), now=datetime.now(),
                               version=__version__, theme_default=report_theme(s))
        with tempfile.TemporaryDirectory(prefix="noc-manual-") as td:
            try:
                data = html_to_pdf(html, Path(td) / "manual.pdf", s, portrait=True).read_bytes()
            except PdfError as exc:
                flash(_("PDF não gerado: {exc}", exc=exc), "error")
                return redirect(url_for("manual_page"))
        srv.audit("manual-pdf", "manual de operação")
        name = f"manual-noc-toolkit-v{__version__}.pdf"
        return Response(data, mimetype="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.route("/conta", methods=["GET", "POST"])
    def account():
        if request.method == "POST" and request.form.get("action") == "encerrar-outras":
            n = srv.sessions_reg.drop_user(g.user["name"], keep=session.get("sid"))
            srv.audit("sessoes-encerradas", g.user["name"], quantas=n)
            flash(_("{n} outra(s) sessão(ões) encerrada(s).", n=n) if n else _("Nenhuma outra sessão aberta."), "ok")
            return redirect(url_for("account") + "#sessoes")
        if request.method == "POST":
            if not srv.reauth(request.form.get("current", "")):
                flash(_("Senha atual incorreta."), "error")
            elif request.form.get("new") != request.form.get("confirm"):
                flash(_("A confirmação não confere com a senha nova."), "error")
            else:
                try:
                    srv.users.set_password(g.user["name"], request.form.get("new", ""))
                except UserError as exc:
                    flash(_("Senha não alterada: {exc}.", exc=exc), "error")
                else:
                    srv.audit("senha-propria")
                    session["rev"] = srv.users.get(g.user["name"])["rev"]
                    flash(_("Senha alterada."), "ok")
                    return redirect(url_for("account"))
        return render_template("account.html", my_lang=(g.user.get("prefs") or {}).get("language", ""),
                               sys_lang=i18n.available().get(i18n.default(), i18n.default()), THEMES=COLOR_THEMES, org_theme=color_theme(srv.settings())[0],
                               THEME_CSS={k: theme_css(k, "panel") for k in COLOR_THEMES},
                               my_theme=(g.user.get("prefs") or {}).get("color_theme", ""),
                               my_sessions=srv.sessions_reg.of_user(g.user["name"]), my_sid=session.get("sid"),
                               fromts=lambda t: i18n.fmt_dt(datetime.fromtimestamp(float(t))))
