"""Agendas: lista, crontab e execução."""
from __future__ import annotations

import contextlib
import sys
from pathlib import Path

from ..core import i18n
from ..core.i18n import gettext as _
from ..core.inventory import filter_devices, load_inventory
from ..core.settings import ConfigError, load_settings, resolve_path
from ..modules import REGISTRY
from .common import EXIT_ERROR, EXIT_OK, _paths, log


def cmd_schedule(args) -> int:
    import shutil
    from datetime import datetime

    from ..core.schedule import ScheduleError, crontab, load_schedule

    settings_path, inventory_path = _paths(args)
    sched_path = resolve_path(args.file, "NOC_TOOLKIT_SCHEDULE", "config/schedule.yaml")
    try:
        jobs = load_schedule(sched_path, REGISTRY)
    except ScheduleError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    if args.action == "list":
        devices = load_inventory(inventory_path)
        for j in jobs:
            n = len(filter_devices(devices, j.filters.get("device"), j.filters.get("site"), j.filters.get("role"),
                                   j.filters.get("tags"), j.filters.get("platform"), j.filters.get("credential")))
            print(_("{j:<22} {desativada}  {modules:<28} {filter_text} ({n} equipamento(s))", j=j.name, desativada=_('ativa ') if j.enabled else _('DESATIVADA'), modules=', '.join(j.modules), filter_text=j.filter_text, n=n))
            for expr in j.cron:
                print(_("{v:<22}   quando: {expr}", v='', expr=expr))
        print(_("\n{n} tarefa(s) — {sched_path}", n=len(jobs), sched_path=sched_path))
        return EXIT_OK
    globals_ = ["--settings", str(settings_path), "--inventory", str(inventory_path)]
    if args.action == "crontab":
        exe = shutil.which("noc-toolkit") or str(Path(sys.executable).with_name("noc-toolkit"))
        st = Path(str(load_settings(settings_path)["general"].get("state_dir", "state"))).expanduser()
        sys.stdout.write(crontab(jobs, Path.cwd(), exe, sched_path.resolve(), args.log,
                                 ["--settings", str(settings_path.resolve()),
                                  "--inventory", str(inventory_path.resolve())],
                                 lock_dir=(st if st.is_absolute() else Path.cwd() / st) / "locks"))
        return EXIT_OK
    # run
    by_name = {j.name.lower(): j for j in jobs}
    if args.all:
        selected = [j for j in jobs if j.enabled]
    else:
        missing = [n for n in args.jobs if n.lower() not in by_name]
        if not args.jobs or missing:
            print(_(_("ERRO: informe as tarefas (ou --all)")) + (_(_("; não existem: {missing}"), missing=', '.join(missing)) if missing else "")
                  + _(". Tarefas: {names}", names=', '.join(j.name for j in jobs)), file=sys.stderr)
            return EXIT_ERROR
        selected = [by_name[n.lower()] for n in args.jobs]
    worst = EXIT_OK
    from ..core import schedlog
    try:
        settings = load_settings(settings_path)
    except ConfigError:
        settings = {}
    slog = None if args.dry_run else schedlog.for_settings(settings)
    out_dir = Path((settings.get("general") or {}).get("output_dir", "reports")).expanduser()
    from ..core import jobslots
    lim = jobslots.limits(settings) if not args.dry_run else jobslots.Limits(0)
    state_dir = Path(str((settings.get("general") or {}).get("state_dir", "state"))).expanduser()
    for j in selected:
        started = datetime.now()
        rid = None
        if slog:
            try:
                rid = slog.start(j.name, list(j.modules), j.filter_text)
            except OSError as exc:
                log.warning("registro das agendas (state/schedule_runs.jsonl): %s", exc)

        def waiting(busy, _j=j):
            names = ", ".join(_("{job} (desde {since})", job=b.get('job', '?'), since=str(b.get('since', ''))[11:16]) for b in busy)
            print(_("\n... {j}: as {max_parallel} vaga(s) de execução simultânea estão ocupadas ({o}); aguardando até {queue_minutes:g} min na fila", j=_j.name, max_parallel=lim.max_parallel, o=names or _('outra execução'), queue_minutes=lim.queue_minutes), flush=True)
        try:
            with jobslots.slot(state_dir, lim, j.name, on_wait=waiting) as vaga:
                if vaga:
                    print(_("\n{j}: vaga {vaga} de {max_parallel} (general.schedule_max_parallel)", j=j.name, vaga=vaga, max_parallel=lim.max_parallel),
                          flush=True)
                worst = _run_job(j, globals_, args, out_dir, slog, rid, started, worst)
        except jobslots.NoSlot as exc:
            print(_("\n{j}: PULADA — {exc}. Ajuste general.schedule_max_parallel / schedule_queue_minutes ou os horários das agendas.", j=j.name, exc=exc), file=sys.stderr, flush=True)
            worst = max(worst, EXIT_ERROR)
            if slog and rid:
                with contextlib.suppress(OSError):
                    slog.skipped(rid, j.name, _("sem vaga: {exc}", exc=exc), started)
    print(_("\nAgendamento: {n} tarefa(s) concluída(s), pior código de saída {worst}", n=len(selected), worst=worst))
    return worst


def _run_job(j, globals_, args, out_dir, slog, rid, started, worst):
    """Roda os módulos de uma tarefa (já com a vaga ocupada) e grava o fim no log das agendas."""
    from datetime import datetime

    from ..cli import main              # aqui dentro: o cli importa este módulo
    results = []
    for mod in j.modules:
        argv = globals_ + j.argv(mod) + (["--dry-run"] if args.dry_run else [])
        print(f"\n=== {j.name} · {mod} · {j.filter_text} — {i18n.fmt_dt(datetime.now(), 'datetime_s')}", flush=True)
        print("    noc-toolkit " + " ".join(argv), flush=True)
        t0 = datetime.now()
        rc = main(argv)
        worst = max(worst, rc)
        rep = ""
        with contextlib.suppress(OSError):
            cands = [p for p in out_dir.glob(f"{mod}_health_*.html")
                     if p.stat().st_mtime >= t0.timestamp() - 1]
            rep = max(cands, key=lambda p: p.stat().st_mtime).name if cands else ""
        results.append({"module": mod, "rc": rc, "report": rep,
                        "seconds": round((datetime.now() - t0).total_seconds(), 1)})
    if slog and rid:
        try:
            slog.end(rid, j.name, results, started)
        except OSError as exc:
            log.warning("registro das agendas (state/schedule_runs.jsonl): %s", exc)
    return worst
