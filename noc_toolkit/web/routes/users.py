"""Usuários e grupos."""
from __future__ import annotations

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ..aistore import AIStoreError
from ..auth import UserError
from ..common import PERM_MODULES, REPORT_MODULES
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    @app.get("/usuarios")
    @srv.admin_required
    def users_page():
        rows = srv.users.list()
        for u in rows:
            u["mfa_groups"] = srv.users.mfa_groups(u)
        return render_template("users.html", rows=rows, groups=srv.users.groups())

    @app.post("/usuarios/<action>")
    @srv.admin_required
    def users_action(action: str):
        name = request.form.get("name", "").strip().lower()
        # dar acesso, trocar senha e mexer no 2FA, inclusive o próprio, pedem a senha de quem altera: com uma sessão
        # copiada não dá para tomar a conta nem criar outra
        if action in ("novo", "senha", "perfil", "2fa", "2fa-desativar") and not srv.reauth(request.form.get("my_password", "")):
            flash(_("Não alterado: confirme com a sua senha do painel (campo Sua senha)."), "error")
            return redirect(url_for("users_page"))
        try:
            if action == "novo":
                if request.form.get("password") != request.form.get("confirm"):
                    raise UserError(_("a confirmação não confere com a senha"))
                srv.users.add(name, request.form.get("password", ""), request.form.get("role", "leitura"))
                msg = _("Usuário {name} criado.", name=name)
            elif action == "senha":
                if request.form.get("password") != request.form.get("confirm"):
                    raise UserError(_("a confirmação não confere com a senha"))
                srv.users.set_password(name, request.form.get("password", ""))
                msg = _("Senha de {v} redefinida (sessões abertas dele foram encerradas).", v=name)
            elif action == "perfil":
                srv.users.set_role(name, request.form.get("role", ""))
                if request.form.get("role") != "admin":
                    srv.ai_store.drop_user(name)             # leitura só usa a IA padrão do sistema
                msg = _("Perfil de {name} alterado.", name=name)
            elif action == "grupos":
                srv.users.set_user_groups(name, request.form.getlist("groups"))
                msg = _("Grupos de {name} atualizados.", name=name)
            elif action == "2fa":
                srv.users.totp_reset(name)
                msg = (_("2FA de {v} redefinido: no próximo login ele cadastra o aplicativo de novo (sessões abertas encerradas).", v=name))
            elif action == "2fa-ativar":
                srv.users.set_mfa_required(name, True)
                msg = (_("2FA ativado para {v}: no próximo acesso ele cadastra o aplicativo autenticador (sessões abertas encerradas).", v=name))
            elif action == "2fa-desativar":
                if srv.require_2fa_admin and (srv.users.get(name) or {}).get("role") == "admin":
                    raise UserError(_("web.require_2fa_admin está ligado: acesso total sempre exige 2FA"))
                srv.users.set_mfa_required(name, False)
                msg = _("2FA desativado para {v}: entra só com a senha (sessões abertas encerradas).", v=name)
            elif action == "apagar":
                if name == g.user["name"]:
                    raise UserError(_("você não pode apagar o próprio usuário"))
                srv.users.delete(name)
                srv.sessions_reg.drop_user(name)
                srv.ai_store.drop_user(name)
                msg = _("Usuário {name} apagado.", name=name)
            else:
                abort(404)
        except (UserError, AIStoreError) as exc:
            flash(_("Não alterado: {exc}.", exc=exc), "error")
            return redirect(url_for("users_page"))
        srv.audit("usuario-" + action, name, role=request.form.get("role"))
        if name == g.user["name"]:
            u = srv.users.get(name)
            if u:
                session["rev"] = u["rev"]
                if action in ("2fa", "2fa-ativar", "2fa-desativar"):
                    session.clear()
                    flash(msg + _(" Entre de novo."), "ok")
                    return redirect(url_for("login"))
        flash(msg, "ok")
        return redirect(url_for("users_page"))

    @app.route("/grupos", methods=["GET", "POST"])
    @srv.admin_required
    def groups_page():
        if request.method == "POST":
            action = request.form.get("action", "salvar")
            name = request.form.get("name", "").strip().lower()
            try:
                if action == "apagar":
                    srv.users.delete_group(name)
                    msg = _("Grupo {name} apagado.", name=name)
                else:
                    perms_ = {m: request.form.get(f"perm_{m}", "nenhum") for m in PERM_MODULES}
                    mfa_on = request.form.get("mfa") == "1"
                    srv.users.set_group(name, request.form.get("desc", ""), perms_, PERM_MODULES, mfa=mfa_on)
                    msg = _("Grupo {name} gravado.", name=name)
                    if mfa_on:
                        pend = [u["name"] for u in srv.users.list()
                                if name in (u.get("groups") or []) and not u.get("totp_enabled")]
                        msg += (_(" 2FA exigido dos membros: {pend} cadastra(m) o aplicativo no próximo acesso.", pend=', '.join(pend)) if pend else _(" 2FA exigido dos membros (todos já têm)."))
            except UserError as exc:
                flash(_("Não alterado: {exc}.", exc=exc), "error")
                return redirect(url_for("groups_page"))
            srv.audit("grupo-" + action, name, perms={m: request.form.get(f"perm_{m}") for m in PERM_MODULES
                                                  if request.form.get(f"perm_{m}") not in (None, "nenhum")},
                  exige_2fa=request.form.get("mfa") == "1" if action != "apagar" else None)
            flash(msg, "ok")
            return redirect(url_for("groups_page"))
        members: dict[str, list[str]] = {}
        no_mfa: dict[str, list[str]] = {}
        for u in srv.users.list():
            for gname in u.get("groups") or []:
                members.setdefault(gname, []).append(u["name"])
                if not u.get("totp_enabled"):
                    no_mfa.setdefault(gname, []).append(u["name"])
        return render_template("groups.html", groups=srv.users.groups(), members=members, no_mfa=no_mfa,
                               labels={**i18n.lazy_dict(REPORT_MODULES), "executivo": _("Relatório executivo")})
