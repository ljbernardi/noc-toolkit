"""Relatório executivo."""
from __future__ import annotations

import re
from datetime import datetime

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from ...core.i18n import gettext as _
from ..common import MODULE_LABELS
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    @app.route("/executivo", methods=["GET", "POST"])
    def executive():
        """Relatório executivo de quedas a partir do histórico (sem acessar a rede) — qualquer perfil."""
        from ...modules import REGISTRY
        if not srv.can_view("executivo"):
            abort(403, _("seu grupo não tem acesso ao relatório executivo"))
        if request.method == "POST":
            if not srv.can_exec("executivo"):
                abort(403, _("seu grupo pode ver, mas não gerar o relatório executivo"))
            f = request.form
            args = ["executive-report"]
            if f.get("mode") == "dates":
                for key, opt in (("since", "--since"), ("until", "--until")):
                    v = f.get(key, "").strip()
                    if v:
                        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                            flash(_("Data inválida (use o calendário)."), "error")
                            return redirect(url_for("executive"))
                        args += [opt, v]
                if "--since" not in args:
                    flash(_("Informe a data de início."), "error")
                    return redirect(url_for("executive"))
            else:
                days = f.get("days", "7").strip()
                if not days.isdigit() or not 1 <= int(days) <= 366:
                    flash(_("Período: 1 a 366 dias."), "error")
                    return redirect(url_for("executive"))
                args += ["--days", days]
            for m in f.getlist("modules"):
                if m in REGISTRY:
                    args += ["-m", m]
            if f.get("json") == "1":
                args.append("--json")
            title = f.get("pdf_title", "").strip()
            if title:
                from ...core.pdf import PdfError, safe_pdf_name
                try:
                    args += ["--pdf-title", safe_pdf_name(title)]
                except PdfError as exc:
                    flash(str(exc), "error")
                    return redirect(url_for("executive"))
            elif f.get("pdf") == "1":
                args.append("--pdf")
            try:
                jid = srv.jobs.start(args, g.user["name"], _("Relatório executivo (") + " ".join(args[1:]) + ")")
            except RuntimeError as exc:
                flash(str(exc), "error")
                return redirect(url_for("executive"))
            srv.audit("executivo", " ".join(args[1:]), job=jid)
            return redirect(url_for("run_view", jid=jid))
        rows = [r for r in srv.list_reports() if r["module"] == "executivo"][:50]
        return render_template("executive.html", rows=rows, modules=[(k, _(MODULE_LABELS.get(k, k))) for k in REGISTRY],
                               today=datetime.now().strftime("%Y-%m-%d"))
