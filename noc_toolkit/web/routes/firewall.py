"""Firewall da aplicação: bloqueios, lista branca e países."""
from __future__ import annotations

import time
from datetime import datetime

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ..firewall import MANUAL_CHOICES, FirewallError, human, policy_text, server_status, stage_label
    from ..geo import SOURCE_V4 as GEO_V4
    from ..geo import SOURCE_V6 as GEO_V6
    from ..geo import LOOKUP_SOURCE as GEO_LOOKUP
    from ..geo import GeoError
    from ..geo import update as geo_update
    from ..geo import record_run as geo_record_run
    from ..geo import runs_status as geo_runs_status
    from ..geo import update_lookup as geo_update_lookup

    @app.route("/firewall", methods=["GET", "POST"])
    @srv.admin_required
    def firewall_page():
        me_ip = request.remote_addr or ""
        if request.method == "POST":
            action, key = request.form.get("action", ""), request.form.get("key", "").strip()
            try:
                if action == "desbloquear":
                    in_server = key in srv.fw.server_bans()
                    if srv.fw.unblock(key):
                        srv.audit("firewall-desbloqueio", key)
                        flash(_("{key} desbloqueado.", key=key), "ok")
                        meth = srv.fw.policy["server"]["method"]
                        if in_server and meth == "fail2ban":
                            flash(_("{key} também estava bloqueado no fail2ban, que não lê desbloqueios: no servidor, sudo fail2ban-client set noc-toolkit unbanip {key}", key=key), "error")
                        elif in_server and meth == "nftables":
                            flash(_("No nftables sai na próxima sincronização (até 1 min)."), "ok")
                elif action == "bloquear":
                    dur = request.form.get("duration", "1h")
                    if dur not in MANUAL_CHOICES:
                        abort(400)
                    k = srv.fw.block(key, MANUAL_CHOICES[dur], g.user["name"], request.form.get("note", ""),
                                 protect=me_ip)
                    srv.audit("firewall-bloqueio-manual", k, duracao=dur, nota=request.form.get("note", "")[:200])
                    flash(_("{k} bloqueado", k=k) + (_(" sem prazo.") if MANUAL_CHOICES[dur] is None
                                             else _(" por {dur}.", dur=human(MANUAL_CHOICES[dur]))), "ok")
                elif action == "liberar":
                    k = srv.fw.allow(key, g.user["name"], request.form.get("note", ""))
                    srv.audit("firewall-lista-branca-add", k, nota=request.form.get("note", "")[:200])
                    flash(_("{k} na lista branca: nunca é bloqueado (as falhas continuam na auditoria).", k=k), "ok")
                elif action == "geo-update":
                    pol = srv.fw_policy()
                    notes: list[str] = []
                    ok_all = True
                    if pol["geo"]["countries"]:
                        try:
                            res = geo_update(srv.state_dir / "geoip", pol["geo"]["countries"],
                                             pol["geo"]["source_v4"] or GEO_V4, pol["geo"]["source_v6"] or GEO_V6)
                            srv.audit("firewall-paises-atualizado", ",".join(res["countries"]), ipv4=res["total_v4"],
                                  ipv6=res["total_v6"])
                            flash(_("Redes de {countries} atualizadas: {total_v4} IPv4 e {total_v6} IPv6.", countries=', '.join(res['countries']), total_v4=res['total_v4'], total_v6=res['total_v6']), "ok")
                            notes.append(_("redes de {countries}: {v4} IPv4, {v6} IPv6",
                                           countries=', '.join(res['countries']), v4=res['total_v4'], v6=res['total_v6']))
                        except GeoError as exc:
                            srv.audit("firewall-paises-falhou", ",".join(pol["geo"]["countries"]), erro=str(exc)[:200])
                            flash(_("Lista de redes não atualizada: {exc}.", exc=exc), "error")
                            notes.append(_("ERRO nas redes: {exc}", exc=exc))
                            ok_all = False
                    if pol["geo"]["lookup"]:
                        try:
                            m = geo_update_lookup(srv.state_dir / "geoip", pol["geo"]["lookup_source"] or GEO_LOOKUP,
                                                  force=request.form.get("force") == "1")
                            if m:
                                srv.audit("firewall-base-paises", m["source"], ipv4=m["v4"], ipv6=m["v6"])
                                flash(_("Base de países atualizada: {v4} faixas IPv4 e {v6} IPv6.", v4=m['v4'], v6=m['v6']), "ok")
                                notes.append(_("base de países: {v4} faixas IPv4, {v6} IPv6", v4=m['v4'], v6=m['v6']))
                            else:
                                flash(_("Base de países já é deste mês."), "ok")
                                notes.append(_("base de países já era deste mês"))
                        except GeoError as exc:
                            flash(_("Base de países não atualizada: {exc}.", exc=exc), "error")
                            notes.append(_("ERRO na base de países: {exc}", exc=exc))
                            ok_all = False
                    try:
                        geo_record_run(srv.state_dir / "geoip", _("painel ({user})", user=g.user['name']), ok_all,
                                       notes or [_("nada a atualizar")])
                    except OSError:
                        pass
                elif action == "remover":
                    if srv.fw.disallow(key):
                        srv.audit("firewall-lista-branca-remove", key)
                        flash(_("{key} saiu da lista branca.", key=key), "ok")
                else:
                    abort(400)
            except FirewallError as exc:
                flash(f"{exc}.", "error")
            return redirect(url_for("firewall_page"))
        pol, warns = srv.fw_policy_full()
        gmeta = srv.geo.loaded()
        return render_template("firewall.html", s=srv.fw_summary(), me_ip=me_ip, now=time.time(), human=human,
                               ccmeta=srv.geo_cc.meta(), gruns=geo_runs_status(srv.state_dir / "geoip"),
                               gmeta=gmeta, me_geo=srv.geo.allowed(me_ip) if pol["geo"]["countries"] else None,
                               sync=server_status(srv.fw, pol, gmeta),
                               stage_label=lambda n: stage_label(pol, n), pol=pol, pol_text=policy_text(pol),
                               pol_warns=warns, white_me=srv.fw.whitelisted(me_ip),
                               ts=lambda t: i18n.fmt_dt(datetime.fromtimestamp(t), "datetime_short"))
