"""Coletas dos módulos e descoberta de peers e vizinhos (bgp-discover, ospf-mpls-discover)."""
from __future__ import annotations

import contextlib
import functools
import sys
import webbrowser
from pathlib import Path
from typing import Any

from ..core.connection import SSHSession
from ..core.i18n import gettext as _
from ..core.credentials import Credential, resolve_credential
from ..core import filelock
from ..core.history import HistoryStore
from ..core.inventory import filter_devices, load_inventory
from ..core.models import Severity
from ..core.report import claim_run, render_html, report_path, write_html, write_json
from ..core.runner import run_module
from ..core.settings import load_settings
from ..modules import REGISTRY
from ..modules.base import BaseModule
from .common import EXIT_CRITICAL, EXIT_ERROR, EXIT_OK, EXIT_WARNING, _demo_session_factory, _paths, _supported, log


def cmd_run_module(args) -> int:
    module = args.module
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    general = settings["general"]
    workers = args.workers or int(general.get("workers", 10))
    output_dir = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    module.configure(args, settings)
    filters = {k: v for k, v in {"device": args.device, "site": args.site, "role": args.role,
                                 "tag": args.tag, "platform": args.platform,
                                 "credential": args.credential}.items() if v}

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role,
                                 args.tag, args.platform, args.credential)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {}

    devices = _supported(module, devices, args.quiet)
    if not devices:
        print(_("Nenhum equipamento corresponde aos filtros."), file=sys.stderr)
        return EXIT_ERROR

    if args.dry_run:
        print(_("{n} alvo(s) para '{title}':", n=len(devices), title=module.title))
        for d in devices:
            from ..core import savedconfig
            cmds = "; ".join(module.commands_for(d, settings)
                             + ([savedconfig.COMMAND] if savedconfig.applies(d, settings) else []))
            addr = d.host if d.port == 22 else f"{d.host}:{d.port}"
            print(f"  {d.name:<24} {addr:<22} {d.platform_label:<14} cred={d.credential:<10} {cmds}")
        if type(module).followup_commands is not BaseModule.followup_commands:
            print(_("  (+ 2ª rodada durante a coleta: comandos por porta/PON descobertas nas saídas acima)"))
        return EXIT_OK

    if not args.demo:
        for profile in sorted({d.credential for d in devices}):
            credentials[profile] = resolve_credential(profile, settings)
            log.info("Credencial '%s' carregada via %s", profile, credentials[profile].source)

    run = run_module(module, devices, credentials, settings, factory, workers, filters,
                     demo=args.demo, quiet=args.quiet)

    with claim_run(output_dir, run) as html_target:
        keep_history = not args.demo and not args.no_history
        history_path = Path(general.get("state_dir", "state")).expanduser() / "history.json"
        # do carregamento ao save(): outra coleta pode terminar ao mesmo tempo e gravar o mesmo history.json
        with filelock.locked(history_path) if keep_history else contextlib.nullcontext():
            store = HistoryStore(history_path, group=general.get("state_group"), archive_days=int(general.get("events_archive_days") or 0)) if keep_history else None
            state = (store.module_state(module.name) if store else
                     module.demo_state(run.started_at) if args.demo else None)
            module.post_run(run, settings, state)

            from ..core import marks as _marks
            try:
                mk = _marks.store_for(settings).apply(run, html_target.name)
            except OSError as exc:
                log.warning("Tratativas não aplicadas (state/tratativas.json): %s", exc)
            else:
                if not args.quiet and any(mk.values()):
                    print(_("Tratativas: {ignored} ignorado(s), {severity} com criticidade alterada, {validated} resolvido(s) validado(s), {not_validated} não validado(s)", ignored=mk['ignored'], severity=mk['severity'], validated=mk['validated'], not_validated=mk['not_validated']),
                          file=sys.stderr)

            if store:
                n = store.apply(module, run)
                store.record_run(module, run, module.summarize(run))
                store.record_metrics(module, run)
                store.save()
                if n and not args.quiet:
                    print(_("Histórico: {n} mudança(s) desde a última verificação", n=n), file=sys.stderr)

        from ..core import descsuggest, savedconfig
        desc_path = descsuggest.write(module, run, settings, html_target)
        html = render_html(module, run, settings, include_raw=args.include_raw,
                           extra={"desc_file": desc_path.name if desc_path else None})
        html_path = write_html(html, html_target)
    _precache_totals(html_path, settings)
    print(_("\nRelatório: {resolve}", resolve=html_path.resolve()))
    if desc_path:
        print(_("Comandos de descrição sugeridos: {resolve}", resolve=desc_path.resolve()))
    if module.name in savedconfig.REPORT_MODULES:
        unsaved = savedconfig.write_unsaved_report(run, settings, output_dir, source=html_path.name)
        if unsaved:
            print(_("Config não salva: {resolve}", resolve=unsaved.resolve()))
    if args.json:
        json_path = write_json(run, report_path(output_dir, run, "json"), include_raw=args.include_raw)
        print(_("JSON:      {resolve}", resolve=json_path.resolve()))
    pdf_failed = False
    if getattr(args, "pdf", False) or getattr(args, "pdf_only_problems", False) or getattr(args, "pdf_title", None):
        from ..core.pdf import PdfError, html_to_pdf, safe_pdf_name
        try:
            title = safe_pdf_name(args.pdf_title) if getattr(args, "pdf_title", None) else None
            pdf = html_to_pdf(html, html_path.with_suffix(".pdf"), settings, title=title,
                              only_problems=bool(getattr(args, "pdf_only_problems", False)))
            print(_("PDF:       {resolve}", resolve=pdf.resolve()))
        except PdfError as exc:
            print(_("ERRO no PDF: {exc}", exc=exc), file=sys.stderr)
            pdf_failed = True

    print(_("Resumo: {summary}", summary=module.summary_line(module.summarize(run))))
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())

    sev = run.severity
    if pdf_failed and sev < Severity.WARNING:
        return EXIT_ERROR
    return EXIT_CRITICAL if sev == Severity.CRITICAL else EXIT_WARNING if sev == Severity.WARNING else EXIT_OK


def _precache_totals(html_path: Path, settings: dict[str, Any]) -> None:
    """Lê o relatório recém-gerado para o cache dos Totais do servidor (o painel não precisa ler depois)."""
    try:
        from ..web import totals as _tot
        sd = Path(str(settings["general"].get("state_dir", "state"))).expanduser()
        _tot.configure(sd / "cache" / "relatorios")
        _tot.parse_report(html_path, html_path.stat().st_mtime)
        group = settings["general"].get("state_group") or ""
        if group:                                   # painel com outro usuário: lê pelo grupo
            import grp
            import shutil
            cache = _tot._disk_path(html_path)
            if cache is not None and cache.exists():
                shutil.chown(cache, group=grp.getgrnam(group).gr_name)
                cache.chmod(0o640)
    except Exception:  # noqa: BLE001 — cache é opcional: o painel lê o HTML se faltar
        pass


def cmd_bgp_discover(args) -> int:
    from ..core.settings import module_settings
    from ..modules.bgp.discovery import discover, render_snippet, update_inventory

    module = REGISTRY["bgp"]
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    cfg = module_settings(settings, "bgp", module.default_settings)
    days = args.days if args.days is not None else int(cfg.get("discover_disable_after_days", 30))
    workers = args.workers or int(settings["general"].get("workers", 10))
    has_filter = any([args.device, args.site, args.role, args.tag, args.platform, args.credential])
    filters = {k: v for k, v in {"device": args.device, "site": args.site, "role": args.role,
                                 "tag": args.tag, "platform": args.platform,
                                 "credential": args.credential}.items() if v}

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        if not has_filter and not args.all:
            print(_("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário."), file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform, args.credential), args.quiet)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print(_("Nenhum equipamento corresponde aos filtros."), file=sys.stderr)
        return EXIT_ERROR

    run = run_module(module, devices, credentials, settings, factory, workers, filters,
                     demo=args.demo, quiet=args.quiet)

    results = {}
    failed = []
    for r in run.results:
        if r.error:
            failed.append(f"{r.device.name}: {r.error}")
            continue
        found = discover(r.data.get("peers", []), days)
        results[r.device.name] = found
        en = sum(1 for d in found if d.status == "enabled")
        print(_("\n{device}: {n} peers ({en} enabled, {n2} disabled; disabled = sem conexão há mais de {days} dias)", device=r.device.name, n=len(found), en=en, n2=len(found) - en, days=days))
        for d in found:
            vrf = "" if d.vrf == "default" else f" vrf {d.vrf}"
            afi = ",".join(d.afis) or "AF?"
            print(_("  {status:<8} {address:<28} AS{remote_as:<8} {afi:<20}{vrf:<18} {reason}", status=d.status, address=d.address, remote_as=d.remote_as, afi=afi, vrf=vrf, reason=d.reason))

    for f in failed:
        print(_("\nFALHA {f} — equipamento não atualizado", f=f), file=sys.stderr)
    if not results:
        return EXIT_ERROR

    if args.demo:
        print(_("\n--- YAML gerado (demo, nada foi gravado) ---"))
        for name, found in results.items():
            print(render_snippet(name, found))
        return EXIT_OK

    reports, backup, _unused = update_inventory(inventory_path, results, backup=not args.no_backup,
                                          dry_run=args.dry_run)
    for rep in reports:
        print(_("\n[{device}] adicionados: {n} · atualizados: {n2} · mudança de status: {n3}", device=rep.device, n=len(rep.added), n2=len(rep.updated), n3=len(rep.status_changed)))
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(_("   = {line} (pin_status: mantido)", line=line))
        for line in rep.not_found:
            print(_("   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)", line=line))
    if args.dry_run:
        print(_("\n--dry-run: nenhuma alteração gravada."))
    else:
        print(_("\nInventário atualizado: {inventory_path}", inventory_path=inventory_path) + (_(" (backup: {backup})", backup=backup.name) if backup else ""))
    return EXIT_WARNING if failed else EXIT_OK


def cmd_ospf_mpls_discover(args) -> int:
    from ..core.settings import module_settings
    from ..core.yamledit import MergeReport, dump_snippet, edit_inventory
    from ..modules.ospf_mpls.discovery import SECTIONS, apply_to_device, discover

    module = REGISTRY["ospf-mpls"]
    module.configure(args, {})
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    cfg = module_settings(settings, module.name, module.default_settings)
    days = args.days if args.days is not None else int(cfg.get("discover_disable_after_days", 30))
    workers = args.workers or int(settings["general"].get("workers", 10))
    has_filter = any([args.device, args.site, args.role, args.tag, args.platform, args.credential])

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        if not has_filter and not args.all:
            print(_("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário."), file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform, args.credential), args.quiet)
        factory = functools.partial(SSHSession, settings=settings)
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print(_("Nenhum equipamento corresponde aos filtros."), file=sys.stderr)
        return EXIT_ERROR

    run = run_module(module, devices, credentials, settings, factory, workers, {}, demo=args.demo, quiet=args.quiet)
    found_by_dev: dict[str, dict] = {}
    failed = []
    for r in run.results:
        if r.error:
            failed.append(f"{r.device.name}: {r.error}")
            continue
        found = discover(r.data, days)
        found_by_dev[r.device.name] = found
        print(f"\n{r.device.name} ({r.device.platform_label}):")
        for section, _unused, _unused, label in SECTIONS:
            items = found.get(section, [])
            if items:
                dis = sum(1 for e in items if e.get("status") == "disabled")
                print(_("  {label:<7} {n:>3} item(ns){v}", label=label.strip(), n=len(items), v=f' ({dis} disabled)' if dis else ''))
    for f in failed:
        print(_("\nFALHA {f} — equipamento não atualizado", f=f), file=sys.stderr)
    if not found_by_dev:
        return EXIT_ERROR

    if args.demo:
        from ruamel.yaml.comments import CommentedMap

        nodes = []
        for name, found in found_by_dev.items():
            node = CommentedMap(name=name)
            apply_to_device(node, found, MergeReport(name))
            nodes.append(node)
        print(_("\n--- YAML gerado (demo, nada foi gravado) ---"))
        print(dump_snippet(nodes))
        return EXIT_OK

    def mutate(data):
        devs = {str(d.get("name")): d for d in data.get("devices") or []}
        reports = []
        for name, found in found_by_dev.items():
            if name not in devs:
                raise KeyError(_("Equipamento '{v}' não existe em {inventory_path}", v=name, inventory_path=inventory_path))
            rep = MergeReport(name)
            apply_to_device(devs[name], found, rep)
            reports.append(rep)
        return reports

    reports, backup, _unused = edit_inventory(inventory_path, mutate, backup=not args.no_backup, dry_run=args.dry_run)
    for rep in reports:
        print(_("\n[{device}] adicionados: {n} · atualizados: {n2} · mudança de status: {n3}", device=rep.device, n=len(rep.added), n2=len(rep.updated), n3=len(rep.status_changed)))
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(_("   = {line} (pin_status: mantido)", line=line))
        for line in rep.not_found:
            print(_("   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)", line=line))
    if args.dry_run:
        print(_("\n--dry-run: nenhuma alteração gravada."))
    else:
        print(_("\nInventário atualizado: {inventory_path}", inventory_path=inventory_path) + (_(" (backup: {backup})", backup=backup.name) if backup else ""))
    return EXIT_WARNING if failed else EXIT_OK
