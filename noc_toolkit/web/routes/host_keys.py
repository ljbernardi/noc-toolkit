"""Host keys SSH dos equipamentos."""
from __future__ import annotations

from flask import Flask, abort, flash, redirect, render_template, request, url_for

from ...core.i18n import gettext as _
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    @app.route("/host-keys", methods=["GET", "POST"])
    @srv.admin_required
    def ssh_keys():
        from ...core import hostkeys as hk
        from ...core.sshinfo import host_lookup_key, missing_host_keys
        s = srv.settings()
        devs, inv_err = srv.devices_safe()
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            action = request.form.get("action", "")
            if action == "verificar":
                names = [n for n in request.form.getlist("name") if n]
                if request.form.get("only_missing") == "1":
                    names = [d.name for d in missing_host_keys(devs, s["ssh"])[0]]
                    if not names:
                        flash(_("Todos os equipamentos já têm host key gravada."), "ok")
                        return redirect(url_for("ssh_keys"))
                jid = srv.start_hostkeys(names or None, "manual")
                srv.audit("hostkeys-verificacao", ",".join(names)[:300] or "todos")
                return redirect(url_for("run_view", jid=jid) if jid else url_for("ssh_keys"))
            if action == "aceitar":
                name = request.form.get("name", "")
                dev = next((d for d in devs if d.name == name), None)
                if dev is None:
                    abort(404)
                if not srv.reauth(request.form.get("password", "")):
                    srv.audit("hostkey-senha-incorreta", name)
                    flash(_("Senha incorreta: nada foi trocado."), "error")
                    return redirect(url_for("ssh_keys"))
                try:
                    res = hk.replace(dev, s["ssh"], srv.state_dir, request.form.get("b64", ""),
                                     timeout=float(s["ssh"].get("conn_timeout", 15)), settings=s)
                except hk.HostKeyError as exc:
                    srv.audit("hostkey-troca-recusada", name, motivo=str(exc)[:200])
                    flash(_("Não trocada: {exc}", exc=exc), "error")
                    return redirect(url_for("ssh_keys"))
                srv.audit("hostkey-trocada", name, host=res["name"], nova=res["new"]["sha256"],
                      antiga=",".join(o["sha256"] for o in res["old"]))
                flash(_("{v}: host key trocada para {sha256} ({removed} entrada(s) antiga(s) removida(s); cópia known_hosts.bak-* criada). As próximas coletas já usam a chave nova.", v=name, sha256=res['new']['sha256'], removed=res['removed']), "ok")
                return redirect(url_for("ssh_keys"))
            abort(400)
        valid = {d.name for d in devs}
        if devs:
            hk.dismiss_missing(srv.state_dir, valid)
        rows = hk.alerts(srv.state_dir)
        missing, used = missing_host_keys(devs, s["ssh"])
        in_alert = {r["device"] for r in rows}
        missing = [d for d in missing if d.name not in in_alert]
        st = hk.load_state(srv.state_dir)
        from ...core import jumphost as _jh
        notes = _jh.key_notes(s["ssh"]) if any(d.jump_host for d in devs) else {}
        miss_names = {d.name for d in missing}
        jrows = []
        for d in devs:
            if not d.jump_host:
                continue
            k = host_lookup_key(d)
            state = "troca" if d.name in in_alert else "falta" if d.name in miss_names else "gravada"
            jrows.append({"name": d.name, "key": k, "jump": d.jump_host, "state": state,
                          "origin": notes.get(k, "") if state == "gravada" else ""})
        via = {d.name: d.jump_host for d in devs if d.jump_host}
        return render_template("hostkeys.html", rows=rows, missing=missing, total=len(devs), files=used,
                               target=hk.target_file(s["ssh"]), last=st.get("last_check"), inv_err=inv_err,
                               auto=s["ssh"].get("auto_hostkeys", True), key_of=host_lookup_key, jrows=jrows,
                               via=via)
