"""Coletas disparadas pelo painel."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from ...core.i18n import gettext as _
from ..common import FIELD_RE, MODULE_LABELS, REPORT_NAME, _split_list
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    @app.route("/coletas", methods=["GET", "POST"])
    def runs():
        from ...modules import REGISTRY
        if request.method == "POST":
            mod = request.form.get("module", "")
            if mod not in REGISTRY and mod != "executive-report":
                abort(400)
            if not srv.can_exec(mod):
                abort(403, _("seu grupo não pode executar este módulo"))
            args = [mod]
            label = _(MODULE_LABELS.get(mod, mod))
            if mod != "executive-report":
                for field_, opt in (("device", "-d"), ("site", "-s"), ("role", "-r"), ("tag", "-t"),
                                    ("platform", "-p"), ("credential", "-c")):
                    for v in _split_list(request.form.get(field_, "")):
                        if not FIELD_RE.match(v) or " " in v:
                            flash(_("Filtro inválido: {v}", v=v), "error")
                            return redirect(url_for("runs"))
                        args += [opt, v]
                for flag in ("json", "pdf"):
                    if request.form.get(flag) == "1":
                        args.append(f"--{flag}")
            else:
                days = request.form.get("days", "7").strip()
                if not days.isdigit() or not 1 <= int(days) <= 366:
                    abort(400)
                args += ["--days", days]
            if len(args) > 1:
                label += " (" + " ".join(args[1:]) + ")"
            try:
                jid = srv.jobs.start(args, g.user["name"], label)
            except RuntimeError as exc:
                if srv._wants_json():
                    return {"ok": False, "error": str(exc)}, 409
                flash(str(exc), "error")
                return redirect(url_for("runs"))
            srv.audit("coleta", " ".join(args), job=jid)
            if srv._wants_json():
                return {"ok": True, "state": url_for("run_state", jid=jid), "log": url_for("run_view", jid=jid)}
            return redirect(url_for("run_view", jid=jid))
        return render_template("runs.html", modules=[(k, _(MODULE_LABELS.get(k, k))) for k in REGISTRY if srv.can_exec(k)],
                               jobs=visible_jobs(50),
                               meta=srv.inv_meta(), running=srv.jobs.running(), exec_exec=srv.can_exec("executivo"))

    def job_visible(meta: dict[str, Any]) -> bool:
        args = meta.get("args") or [""]
        if args[0] == "schedule":
            return srv.is_admin() or all(v != "nenhum" for v in srv.perms().values())
        if args[0] == "hostkeys":
            return srv.is_admin()
        return srv.can_view(args[0])

    @srv.share
    def visible_jobs(n: int) -> list[dict[str, Any]]:
        return [m for m in srv.jobs.list(300) if job_visible(m)][:n]

    @app.get("/coletas/<jid>/estado")
    def run_state(jid: str):
        """Andamento de uma coleta, para o painel lateral da tela Rede."""
        meta, log = srv.jobs.get(jid)
        if meta is None:
            abort(404)
        if not job_visible(meta):
            abort(403)
        lines = [x.strip() for x in log.splitlines() if x.strip()]
        return {"status": meta.get("status", ""), "running": meta.get("status") == "rodando",
                "failed": meta.get("status") in ("erro", "interrompida"),   # i18n: ok
                "last": lines[-1][:200] if lines else ""}

    @app.get("/coletas/<jid>")
    def run_view(jid: str):
        meta, log = srv.jobs.get(jid)
        if meta is None:
            abort(404)
        if not job_visible(meta):
            abort(403, _("seu grupo não tem acesso a este módulo"))
        files = []
        for m in re.finditer(r"^([^:\n]{2,60}):[ \t]+(/[^\n]+?)[ \t]*$", log, re.M):       # rótulo no idioma da execução
            fname = Path(m.group(2)).name
            if REPORT_NAME.match(fname) and fname not in [x[1] for x in files] and (srv.reports_dir() / fname).is_file():
                files.append((m.group(1), fname))
        return render_template("run.html", job=meta, log=log, files=files)
