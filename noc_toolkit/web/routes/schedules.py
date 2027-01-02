"""Agendas: cadastro, instalação no cron, limites e execuções."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ...core.filelock import locked
from .. import cronblock
from ..common import _report_module, _split_list, nice_step
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    def sched_load() -> tuple[list[Any], str | None]:
        from ...core.schedule import ScheduleError, load_schedule
        from ...modules import REGISTRY
        if not srv.schedule_path.exists() or not sched_raw():
            return [], None
        try:
            return load_schedule(srv.schedule_path, REGISTRY), None
        except ScheduleError as exc:
            return [], str(exc)

    def sched_raw(path: Path | None = None) -> list[dict[str, Any]]:
        import yaml
        try:
            data = yaml.safe_load((path or srv.schedule_path).read_text(encoding="utf-8")) or {}
        except OSError:
            return []
        jl = data.get("jobs") if isinstance(data, dict) else None
        return [j for j in jl if isinstance(j, dict)] if isinstance(jl, list) else []

    def sched_validate(p: Path) -> None:
        from ...core.schedule import load_schedule
        from ...modules import REGISTRY
        if sched_raw(p):                  # sem nenhuma agenda também vale (o cron fica sem linhas)
            load_schedule(p, REGISTRY)

    def cron_text(jl: list[Any]) -> str:
        import shutil
        import sys
        from ...core.schedule import crontab
        exe = str(Path(sys.executable).with_name("noc-toolkit"))
        if not Path(exe).exists():
            exe = shutil.which("noc-toolkit") or exe
        logrel = str(srv.log_dir / "schedule.log")
        return crontab(jl, srv.root, exe, srv.schedule_path.resolve(), logrel, srv.base_args, lock_dir=srv.state_dir / "locks")

    _sched_cache: dict[str, Any] = {"at": 0.0, "val": None}

    @srv.share
    def schedule_alerts(force: bool = False) -> dict[str, Any]:
        """Agendas ativas que passaram do horário sem execução registrada (cache de 2 min; lê o crontab)."""
        if not force and _sched_cache["val"] is not None and time.time() - _sched_cache["at"] < 120:
            return _sched_cache["val"]
        from ...core import schedlog
        jl, err = sched_load()
        val: dict[str, Any] = {"missed": [], "cron": "ok", "err": err}
        if jl:
            try:
                installed = cronblock.current_block(cronblock.read_crontab())
                if not installed:
                    val["cron"] = "nao_instalado"
                elif installed != cron_text(jl).strip("\n"):
                    val["cron"] = "desatualizado"
            except (RuntimeError, OSError):
                val["cron"] = "erro"
            slog = schedlog.for_settings(srv.settings(), srv.root)
            try:
                val["missed"] = schedlog.missed(jl, slog.runs(limit=2000), datetime.now(),
                                                schedlog.tracking_since(slog))
            except Exception:  # noqa: BLE001 — o aviso nunca derruba a página
                val["missed"] = []
        _sched_cache.update(at=time.time(), val=val)
        return val

    @app.get("/agendas")
    def schedules():
        jl, err = sched_load()
        try:
            installed = cronblock.current_block(cronblock.read_crontab())
            cron_err = None
        except (RuntimeError, OSError) as exc:
            installed, cron_err = None, str(exc)
        expected = cron_text(jl).strip("\n") if jl else ""
        from ...core import schedlog
        slog = schedlog.for_settings(srv.settings(), srv.root)
        runs = slog.runs(limit=1000)
        for r in runs:
            for m in r["results"]:
                m["status"] = schedlog.EXIT_LABEL.get(m.get("rc", 0), "erro")
                if m.get("report") and not srv.can_view(_report_module(m["report"])):
                    m["report"] = ""
        last = {}
        for r in runs:
            last.setdefault(r.get("job", ""), r)
        sel_job, sel_res = request.args.get("agenda", ""), request.args.get("resultado", "")
        dur_chart = _duration_chart(runs, sel_job)
        shown = [r for r in runs if (not sel_job or r.get("job") == sel_job) and (not sel_res or r["status"] == sel_res)]
        runs_page, runs_P = srv.paginate(shown, _("execução(ões)"))
        return render_template("schedules.html", jobs=jl, err=err, installed=installed, cron_err=cron_err,
                               in_sync=(installed or "") == expected, expected=expected, path=srv.schedule_path,
                               runs=runs_page, P=runs_P,
                               last_runs=last, sel_job=sel_job, sel_res=sel_res,
                               dur=dur_chart, alerts=schedule_alerts(force=True), slots=_slots_view(),
                               run_jobs=sorted({r.get("job", "") for r in runs} | {j.name for j in (jl or [])}))

    def _slots_view() -> dict[str, Any]:
        from ...core import jobslots
        lim = jobslots.limits(srv.settings())
        try:
            busy = jobslots.busy(srv.state_dir, lim.max_parallel)
        except OSError:
            busy = []
        return {"max": lim.max_parallel, "queue": lim.queue_minutes, "busy": busy}

    @app.post("/agendas/limite")
    @srv.admin_required
    def schedule_limits():
        """Execuções simultâneas das agendas (general.schedule_max_parallel / schedule_queue_minutes)."""
        mx, qm = request.form.get("max_parallel", "").strip(), request.form.get("queue_minutes", "").strip()
        if not mx.isdigit() or int(mx) > 64 or not qm.isdigit() or int(qm) > 1440:
            flash(_("Use de 0 a 64 execuções simultâneas (0 = sem limite) e de 0 a 1440 minutos de fila."), "error")
            return redirect(url_for("schedules") + "#limite")

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if not isinstance(data.get("general"), dict):
                data["general"] = CommentedMap()
            data["general"]["schedule_max_parallel"] = int(mx)
            data["general"]["schedule_queue_minutes"] = int(qm)
        try:
            srv.settings_edit(mutate, origin="Agendamentos → execuções simultâneas")
        except Exception as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("schedules") + "#limite")
        srv.audit("agendas-limite", f"{mx} simultânea(s)", fila_minutos=qm)
        flash((_("Sem limite de agendas simultâneas.") if int(mx) == 0 else
               _("Até {mx} agenda(s) ao mesmo tempo; as outras esperam até {qm} min na fila e, depois disso, são puladas (aparecem como PULADA no log).", mx=mx, qm=qm)) + _(" Vale a partir da próxima execução — não precisa reinstalar o cron."), "ok")
        return redirect(url_for("schedules") + "#limite")

    DUR_COLORS = ("#2f6fdf", "#e3832a", "#1f9a6b", "#c23b5a", "#7d5bd6", "#1597a8", "#b2861d", "#6b7280")

    def _duration_chart(runs: list[dict[str, Any]], only: str = "", days: int = 30) -> dict[str, Any] | None:
        """Linha da duração (s) de cada execução concluída, por agenda, nos últimos N dias."""
        since = datetime.now() - timedelta(days=days)
        pts: dict[str, list[tuple[datetime, float, str]]] = {}
        for r in runs:
            if r.get("seconds") is None or r["start_dt"] < since or (only and r.get("job") != only):
                continue
            pts.setdefault(r.get("job", ""), []).append((r["start_dt"], float(r["seconds"]), r["status"]))
        if not pts:
            return None
        jobs_ = sorted(pts, key=lambda j: -len(pts[j]))[:8]
        allp = [p for j in jobs_ for p in pts[j]]
        t0, t1 = min(p[0] for p in allp), max(p[0] for p in allp)
        span = max((t1 - t0).total_seconds(), 3600)
        top = max(p[1] for p in allp) or 1
        step = nice_step(top, (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400))
        top = -(-top // step) * step
        W, H, L, B, T, Rm = 1100, 230, 84, 30, 12, 16
        def X(t: datetime) -> float:
            return round(L + (W - L - Rm) * (t - t0).total_seconds() / span, 1)
        def Y(v: float) -> float:
            return round(H - B - (H - B - T) * v / top, 1)
        def fmt(v: float) -> str:
            v = int(round(v))
            return f"{v // 60} min" + (f" {v % 60} s" if v % 60 else "") if v >= 60 else f"{v} s"
        series = []
        for i, j in enumerate(sorted(jobs_)):
            ps = sorted(pts[j])
            series.append({"job": j, "color": DUR_COLORS[i % len(DUR_COLORS)],
                           "line": " ".join(f"{X(t)},{Y(v)}" for t, v, _unused in ps),
                           "pts": [{"x": X(t), "y": Y(v), "t": t, "v": fmt(v), "st": st} for t, v, st in ps],
                           "avg": fmt(sum(v for _unused, v, _unused in ps) / len(ps)), "max": fmt(max(v for _unused, v, _unused in ps)),
                           "last": fmt(ps[-1][1]), "n": len(ps)})
        ticks = [{"y": Y(v), "label": fmt(v)} for v in range(0, int(top) + 1, int(step))]
        nx = 6
        xt = [{"x": X(t0 + timedelta(seconds=span * k / nx)),
               "label": i18n.fmt_dt(t0 + timedelta(seconds=span * k / nx), "date_short" if span > 2 * 86400 else "datetime_short")}
              for k in range(nx + 1)]
        return {"W": W, "H": H, "L": L, "B": B, "T": T, "series": series, "ticks": ticks, "xt": xt,
                "omitted": max(0, len(pts) - len(jobs_)), "days": days}

    @app.get("/agendas/log")
    @srv.admin_required
    def schedule_log():
        """Últimas linhas da saída das agendas do cron (logs/schedule.log), para conferência."""
        p = srv.log_dir / "schedule.log"
        try:
            with p.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 256 * 1024))
                text = fh.read().decode("utf-8", "replace")
        except OSError as exc:
            text = _("(não foi possível ler {p}: {exc})", p=p, exc=exc.strerror or exc)
        lines = text.splitlines()[-1500:]
        return render_template("schedule_log.html", text="\n".join(lines), path=p)

    def _sched_form() -> dict[str, Any]:
        from ...modules import REGISTRY
        f = request.form
        job: dict[str, Any] = {"name": f.get("name", "").strip()}
        from ...core.schedule import one_line
        desc = one_line(f.get("description", ""))
        if desc:
            job["description"] = desc
        mods = [m for m in f.getlist("modules") if m in REGISTRY]
        if not mods:
            raise ValueError(_("escolha pelo menos um módulo"))
        job["modules"] = mods
        for k in ("tags", "credential", "site", "role", "platform", "device"):
            vals = _split_list(f.get(k, ""))
            if vals:
                job[k] = vals
        if f.get("mode") == "cron":
            job["cron"] = " ".join(f.get("cron", "").split())
        else:
            job["at"] = _split_list(f.get("at", ""))
            days = f.get("days", "").strip()
            if days:
                job["days"] = _split_list(days)
        for flag in ("json", "pdf", "pdf_only_problems"):
            if f.get(flag) == "1":
                job[flag] = True
        lang = i18n.normalize(f.get("lang", ""))
        if lang:
            job["lang"] = lang
        if f.get("enabled") != "1":
            job["enabled"] = False
        return job

    @app.route("/agendas/nova", methods=["GET", "POST"])
    @app.route("/agendas/<name>/editar", methods=["GET", "POST"])
    def schedule_form(name: str | None = None):
        from ...modules import REGISTRY
        cur = next((j for j in sched_raw() if str(j.get("name")) == name), None) if name else None
        if name and cur is None:
            abort(404)
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            try:
                job = _sched_form()
            except ValueError as exc:
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return redirect(request.path)
            if not srv.schedule_path.exists():
                with locked(srv.schedule_path, mode=0o640):
                    if not srv.schedule_path.exists():
                        srv.schedule_path.write_text("# Agendas do NOC Automation Toolkit (editadas pelo painel web)\n"
                                                 "jobs:\n", encoding="utf-8")

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap, CommentedSeq
                if data.get("jobs") is None:
                    data["jobs"] = CommentedSeq()
                items = data["jobs"]
                names = [str(j.get("name")) if isinstance(j, dict) else "" for j in items]
                if job["name"] in names and job["name"] != name:
                    raise ValueError(_("já existe a agenda '{job}'", job=job['name']))
                from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Q
                node = CommentedMap()
                for k, v in job.items():
                    if k in ("at", "cron"):           # "18:00" sem aspas vira número (base 60) no YAML
                        v = [Q(x) for x in v] if isinstance(v, list) else Q(v)
                    if isinstance(v, list):
                        seq = CommentedSeq(v)
                        seq.fa.set_flow_style()
                        v = seq
                    node[k] = v
                if name is None:
                    items.append(node)
                else:
                    old = items[names.index(name)]
                    for k in ("workers", "include_raw"):      # campos que o formulário não mostra
                        if k in old and k not in node:
                            node[k] = old[k]
                    items[names.index(name)] = node
            try:
                srv.yaml_edit(srv.schedule_path, mutate, sched_validate)
            except Exception as exc:  # noqa: BLE001 — ScheduleError, ValueError: mostra e não grava
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return redirect(request.path)
            srv.audit("agenda-" + ("nova" if name is None else "editada"), job["name"])
            flash(_("Agenda {job} gravada. Instale no cron para valer.", job=job['name']), "ok")
            return redirect(url_for("schedules"))
        def lst(v):
            return [] if v is None else [str(x) for x in v] if isinstance(v, list) else [str(v)]
        return render_template("schedule_form.html", name=name, r=cur or {}, lst=lst, modules=list(REGISTRY),
                               meta=srv.inv_meta())

    @app.post("/agendas/<name>/apagar")
    @srv.admin_required
    def schedule_delete(name: str):
        def mutate(data):
            items = data.get("jobs") or []
            for j in list(items):
                if isinstance(j, dict) and str(j.get("name")) == name:
                    items.remove(j)
        srv.yaml_edit(srv.schedule_path, mutate, sched_validate)
        srv.audit("agenda-apagada", name)
        flash(_("Agenda {v} apagada. Reinstale no cron para remover a linha.", v=name), "ok")
        return redirect(url_for("schedules"))

    @app.post("/agendas/instalar")
    @srv.admin_required
    def schedule_install():
        jl, err = sched_load()
        if err:
            flash(_("schedule.yaml com erro: {err}", err=err), "error")
            return redirect(url_for("schedules"))
        try:
            cronblock.install(cron_text(jl) if jl else None, lock_dir=srv.state_dir / "locks")
        except (RuntimeError, OSError) as exc:
            flash(_("crontab não atualizado: {exc}", exc=exc), "error")
            return redirect(url_for("schedules"))
        srv.audit("cron-instalado", f"{len(jl)} agenda(s)")
        flash(_("Crontab atualizado com {n} agenda(s).", n=len(jl)), "ok")
        return redirect(url_for("schedules"))

    @app.post("/agendas/<name>/rodar")
    @srv.admin_required
    def schedule_run(name: str):
        jl, _unused = sched_load()
        if name not in [j.name for j in jl]:
            abort(404)
        try:
            jid = srv.jobs.start(["schedule", "run", "--file", str(srv.schedule_path), name], g.user["name"],
                             _("Agenda {name}", name=name))
        except RuntimeError as exc:
            flash(str(exc), "error")
            return redirect(url_for("schedules"))
        srv.audit("agenda-rodada", name, job=jid)
        return redirect(url_for("run_view", jid=jid))
