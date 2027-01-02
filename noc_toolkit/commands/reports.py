"""Relatório executivo, arquivo mensal e limpeza dos relatórios."""
from __future__ import annotations

import sys
import webbrowser
from pathlib import Path

from ..core.i18n import gettext as _
from ..core.report import write_html
from ..core.settings import load_settings
from ..modules import REGISTRY
from .common import EXIT_ERROR, EXIT_OK, _paths


def cmd_executive_report(args) -> int:
    import dataclasses
    import json
    from datetime import date, datetime, timedelta

    from ..core.executive import build, demo_events, load_events, render

    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    general = settings["general"]
    events_path = Path(general.get("state_dir", "state")).expanduser() / "events.jsonl"
    try:
        until = date.fromisoformat(args.until) if args.until else date.today()
        since = date.fromisoformat(args.since) if args.since else until - timedelta(days=max(1, args.days) - 1)
    except ValueError:
        print(_("Datas devem estar no formato AAAA-MM-DD."), file=sys.stderr)
        return EXIT_ERROR
    if since > until:
        print(_("--since posterior a --until."), file=sys.stderr)
        return EXIT_ERROR
    # período pedido e o anterior, de mesmo tamanho, para comparar (um dia de folga: coletas simultâneas gravam fora de ordem)
    need = since - timedelta(days=(until - since).days + 2)
    events = demo_events(until) if args.demo else load_events(events_path, need)
    from ..core.settings import module_settings
    scfg = module_settings(settings, "system", REGISTRY["system"].default_settings)
    peak_limit = scfg.get("cpu_peak_threshold")
    peak_limit = float(scfg["cpu_critical"] if peak_limit in (None, "") else peak_limit)
    ex = build(events, since, until, args.module, cpu_peak_limit=peak_limit)
    html = render(ex, settings, events_path, bool(events), args.demo)
    output_dir = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    from ..core.report import claim

    def target(when: datetime) -> Path:
        return output_dir / f"executivo_quedas_{since:%Y%m%d}-{until:%Y%m%d}_{when:%Y%m%d_%H%M%S}{'_DEMO' if args.demo else ''}.html"
    with claim(target, datetime.now()) as when:
        html_path = write_html(html, target(when))
    name = html_path.stem
    print(_("Relatório: {resolve}", resolve=html_path.resolve()))
    if args.json:
        from ..core.report import _secure_write
        payload = dataclasses.asdict(ex)
        _secure_write(output_dir / f"{name}.json", json.dumps(payload, default=str, ensure_ascii=False, indent=2))
        print(_("JSON:      {resolve}", resolve=(output_dir / f'{name}.json').resolve()))
    if args.pdf or args.pdf_title:
        from ..core.pdf import PdfError, html_to_pdf, safe_pdf_name
        try:
            title = safe_pdf_name(args.pdf_title) if args.pdf_title else None
            pdf = html_to_pdf(html, output_dir / f"{name}.pdf", settings, title=title)
            print(_("PDF:       {resolve}", resolve=pdf.resolve()))
        except PdfError as exc:
            print(_("ERRO no PDF: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
    prev = "" if ex.previous_total is None else _(" (período anterior: {previous_total})", previous_total=ex.previous_total)
    print(_("Resumo: {total_quedas} quedas{prev} · {objetos_afetados} objetos · {equipamentos_afetados} equipamentos · {n} reincidentes · {execucoes} verificações", total_quedas=ex.total_quedas, prev=prev, objetos_afetados=ex.objetos_afetados, equipamentos_afetados=ex.equipamentos_afetados, n=len(ex.recurrent), execucoes=ex.execucoes))
    if not events:
        print(_("Aviso: nenhum evento em {events_path}. Rode as verificações (sem --no-history) para alimentar o relatório, ou use --demo.", events_path=events_path), file=sys.stderr)
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())
    return EXIT_OK


def cmd_reports_archive(args) -> int:
    from ..core.archive import archive
    from ..core.cleanup import size_label

    settings_path, _unused = _paths(args)
    general = load_settings(settings_path)["general"]
    days = args.days if args.days is not None else int(general.get("archive_after_days") or 90)
    if days < 1:
        print(_("ERRO: --days deve ser ≥ 1"), file=sys.stderr)
        return EXIT_ERROR
    folder = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    res = archive(folder, days, dry_run=args.dry_run)
    for month, m in sorted(res.months.items()):
        if args.dry_run:
            print(_("  {month}: {files} arquivo(s) seriam arquivado(s), {reports} relatório(s) no resumo, {bytes}", month=month, files=m['files'], reports=m['reports'], bytes=size_label(m['bytes'])))
        else:
            print(_("  {month}: {files} arquivo(s) arquivado(s), {reports} relatório(s) no resumo, {bytes}", month=month, files=m['files'], reports=m['reports'], bytes=size_label(m['bytes'])))
    verb = _("seriam arquivados") if args.dry_run else _("arquivados")
    print(_("{folder}: {files} arquivo(s) {verb} em {n} mês(es) — relatórios com mais de {days} dia(s) → {arquivo}", folder=folder, files=res.files, verb=verb, n=len(res.months), days=days, arquivo=folder / 'arquivo'))
    for e in res.errors:
        print(_("  ERRO: {e}", e=e), file=sys.stderr)
    return EXIT_ERROR if res.errors else EXIT_OK


def cmd_cleanup(args) -> int:
    from ..core.cleanup import cleanup, size_label

    settings_path, _unused = _paths(args)
    general = load_settings(settings_path)["general"]
    keep = args.keep_days if args.keep_days is not None else int(general.get("keep_days") or 90)
    demo = args.demo_days if args.demo_days is not None else general.get("keep_demo_days")
    if keep < 1 or (demo is not None and int(demo) < 0):
        print(_("ERRO: --keep-days deve ser ≥ 1 e --demo-days ≥ 0"), file=sys.stderr)
        return EXIT_ERROR
    folder = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    arch_days = int(general.get("archive_after_days") or 0)
    if arch_days and not args.no_archive:
        # antes de apagar: o que já passou do prazo do arquivo vai para o arquivo mensal (Totais mantêm o histórico)
        from ..core.archive import archive
        ar = archive(folder, min(arch_days, keep), dry_run=args.dry_run)
        if ar.files:
            if args.dry_run:
                print(_("{folder}: {files} arquivo(s) seriam arquivado(s) em {arquivo} antes da limpeza ({n} mês(es))", folder=folder, files=ar.files, arquivo=folder / 'arquivo', n=len(ar.months)))
            else:
                print(_("{folder}: {files} arquivo(s) arquivado(s) em {arquivo} antes da limpeza ({n} mês(es))", folder=folder, files=ar.files, arquivo=folder / 'arquivo', n=len(ar.months)))
        for e in ar.errors:
            print(_("  ERRO no arquivo mensal: {e}", e=e), file=sys.stderr)
    res = cleanup(folder, keep, None if demo is None else int(demo), dry_run=args.dry_run)
    verb = _("seriam apagados") if args.dry_run else _("apagados")
    for p in [] if args.quiet else res.removed:
        print("  " + (_("(simulação) ") if args.dry_run else "") + p.name)
    print(_("{folder}: {n} arquivo(s) {verb} ({freed}), {kept} mantido(s) — últimos {keep} dia(s){s}", folder=folder, n=len(res.removed), verb=verb, freed=size_label(res.freed), kept=res.kept, keep=keep, s='' if demo is None else _(', demonstrações {demo} dia(s)', demo=demo)))
    for e in res.errors:
        print(_("  ERRO: {e}", e=e), file=sys.stderr)
    return EXIT_ERROR if res.errors else EXIT_OK
