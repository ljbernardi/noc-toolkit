"""Inventário: lista, importação e tags."""
from __future__ import annotations

import sys
from pathlib import Path

from ..core.i18n import gettext as _
from ..core.inventory import filter_devices, load_inventory
from ..core.settings import load_settings
from .common import EXIT_ERROR, EXIT_OK, _filter_text, _paths
from .ssh import _auto_hostkeys

TAG_LIST_MAX = 40


def _tag_key(tag: str) -> str:
    """Grafias que provavelmente são a mesma tag: Regiao_Sul, regiao-sul, regiao.sul."""
    from ..core.inventory import normalize_tag
    return normalize_tag(tag)


def _check_tags(devices) -> None:
    """Quantos equipamentos por tag e grafias parecidas (erro de digitação na marcação)."""
    counts: dict[str, int] = {}
    for d in devices:
        for t in d.tags:
            counts[t] = counts.get(t, 0) + 1
    untagged = sum(1 for d in devices if not d.tags)
    if not counts:
        print(_("[INFO] tags: nenhum equipamento marcado"))
        return
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    shown = ", ".join(f"{t}: {n}" for t, n in items[:TAG_LIST_MAX])
    more = _(", ... e mais {n}", n=len(items) - TAG_LIST_MAX) if len(items) > TAG_LIST_MAX else ""
    print(_("[OK]  tags ({n}): {shown}{more}", n=len(counts), shown=shown, more=more) + (_(" · sem tag: {untagged}", untagged=untagged) if untagged else ""))
    groups: dict[str, list[str]] = {}
    for t in counts:
        groups.setdefault(_tag_key(t), []).append(t)
    for spellings in groups.values():
        if len(spellings) > 1:
            desc = " × ".join(f"{t} ({counts[t]})" for t in sorted(spellings, key=lambda t: -counts[t]))
            print(_("[AVISO] tags parecidas (erro de digitação?): {desc} — o filtro -t trata como tags diferentes; corrija com: noc-toolkit tag-rename {t} {t2}", desc=desc, t=min(spellings, key=lambda t: counts[t]), t2=max(spellings, key=lambda t: counts[t])))
    _check_bad_tags(devices)


TAG_OK = r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}"


def _check_bad_tags(devices) -> None:
    """Tags com '+', ',', ';', '|' ou espaço no devices.yaml: quase sempre várias tags escritas como uma só
    (ex.: tags: [a+b] ou tags: a, b) — o -t não encontra nenhuma delas."""
    import re

    where: dict[str, list[str]] = {}
    for d in devices:
        for t in d.tags:
            if not re.fullmatch(TAG_OK, t):
                where.setdefault(t, []).append(d.name)
    for tag, names in sorted(where.items()):
        sample = ", ".join(names[:5]) + (_(" e mais {n}", n=len(names) - 5) if len(names) > 5 else "")
        parts = [x for x in re.split(r"[\s,;|+]+", tag) if x]
        if len(parts) > 1:
            print(_("[AVISO] tag \"{tag}\" junta {n} tags numa só ({n2} equipamento(s): {sample}) — o -t {parts} não encontra esses equipamentos. No devices.yaml separe com vírgula dentro dos colchetes: tags: [{parts2}] — ou corrija tudo de uma vez: noc-toolkit tag-fix --dry-run", tag=tag, n=len(parts), n2=len(names), sample=sample, parts=parts[0], parts2=', '.join(parts)))
        else:
            print(_("[AVISO] tag \"{tag}\" com caractere inválido ({n} equipamento(s): {sample}) — use letras, números, '-', '_', '.' ou ':'", tag=tag, n=len(names), sample=sample))


def cmd_tag_fix(args) -> int:
    from ..core.inventory_import import fix_tags
    from ..core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    changes, _unused, _unused = edit_inventory(inventory_path, lambda d: fix_tags(d, args.normalize), dry_run=True)
    if not changes:
        print(_("Nenhuma tag juntada{v} em {inventory_path} — nada alterado.", v=_(' ou fora da grafia padrão') if args.normalize else '', inventory_path=inventory_path))
        return EXIT_OK
    for c in changes:
        print(f"  ~ {c.where:<30} [{', '.join(c.before)}]  →  [{', '.join(c.after)}]")
    total = _("{n} ponto(s) do inventário", n=len(changes))
    if args.dry_run:
        print(_("Prévia: {total} seriam corrigidos (nada foi gravado). Grave sem o --dry-run.", total=total))
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(inventory_path, lambda d: fix_tags(d, args.normalize),
                                  backup=not args.no_backup)
    load_inventory(inventory_path)       # valida o resultado
    print(_("Corrigido: {inventory_path} — {total}.", inventory_path=inventory_path, total=total))
    if backup:
        print(_("Backup:    {backup}", backup=backup))
    return EXIT_OK


def cmd_tag_rename(args) -> int:
    """tag-rename ANTIGA NOVA e tag-remove TAG (NOVA = None)."""
    import re

    from ..core.inventory_import import rename_tag
    from ..core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    old, new = (args.tag, None) if args.command == "tag-remove" else (args.old, args.new)
    if new is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}", new):
        print(_("ERRO: tag nova '{new}' inválida (letras, números, '-', '_', '.', ':')", new=new), file=sys.stderr)
        return EXIT_ERROR
    changes, _unused, _unused = edit_inventory(inventory_path, lambda d: rename_tag(d, old, new, args.exact), dry_run=True)
    if not changes:
        print(_("Nenhuma tag '{old}'{parecida} em {inventory_path} — nada alterado.", old=old, parecida='' if args.exact else ' (nem grafia parecida)', inventory_path=inventory_path))
        return EXIT_ERROR
    for c in changes:
        print(f"  ~ {c.where:<28} {', '.join(c.before)}  →  " + (", ".join(c.after) or _("(sem tags)")))
    total = _("{n} ponto(s) do inventário", n=len(changes))
    if args.dry_run:
        print(_("Prévia: {total} mudariam (nada foi gravado).", total=total))
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(inventory_path, lambda d: rename_tag(d, old, new, args.exact),
                                  backup=not args.no_backup)
    load_inventory(inventory_path)       # valida o resultado
    print(_("Atualizado: {inventory_path} — {total} ", inventory_path=inventory_path, total=total) + (_("com '{new}'.", new=new) if new else _("sem '{old}'.", old=old)))
    if backup:
        print(_("Backup:     {backup}", backup=backup))
    return EXIT_OK


def cmd_list_devices(args) -> int:
    _unused, inventory_path = _paths(args)
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    rows = [(d.name, d.host if d.port == 22 else f"{d.host}:{d.port}", d.platform_label, d.site or "-",
             d.role or "-", ",".join(d.tags) or "-", d.credential) for d in devices]
    head = ("nome", "ip", "plataforma", "site", "funcao", "tags", "credencial")
    if args.format == "csv":
        import csv
        w = csv.writer(sys.stdout, delimiter=";", lineterminator="\n")
        from ..core.utils import csv_row
        w.writerow(head)
        w.writerows(csv_row(r) for r in rows)
        return EXIT_OK
    if rows:
        width = [max(len(str(r[i])) for r in [head, *rows]) for i in range(len(head))]
        width[5] = min(width[5], 60)
        # o CSV mantém os nomes do inventory-import; a tabela mostra os títulos no idioma
        shown = (_("nome"), "ip", _("plataforma"), "site", _("funcao"), "tags", _("credencial"))
        width = [max(w, len(t)) for w, t in zip(width, shown)]
        for r in [shown, *rows]:
            print("  ".join(str(v).ljust(width[i]) for i, v in enumerate(r)).rstrip())
    flt = _filter_text(args)
    print(_("\n{n} equipamento(s)", n=len(rows)) + (_(" com os filtros {flt}", flt=flt) if flt else "") + f" — {inventory_path}")
    return EXIT_OK if rows or not flt else EXIT_ERROR


def cmd_inventory_import(args) -> int:
    from ..core.inventory_import import apply_entries, ensure_inventory, parse_txt
    from ..core.yamledit import edit_inventory

    _unused, inventory_path = _paths(args)
    src = Path(args.file).expanduser()
    if not src.is_file():
        print(_("ERRO: arquivo não encontrado: {src}", src=src), file=sys.stderr)
        return EXIT_ERROR
    if not 1 <= args.default_port <= 65535:
        print(_("ERRO: --default-port deve estar entre 1 e 65535"), file=sys.stderr)
        return EXIT_ERROR
    delim = {"auto": None, "tab": "\t", "space": " "}.get(args.delimiter, args.delimiter)
    from ..core.inventory_import import COLUMN_LABELS, ImportFileError, read_source
    cols = None
    if args.columns:
        by_label = {v: k for k, v in COLUMN_LABELS.items() if k}
        by_label.update({k: k for k in COLUMN_LABELS if k})
        by_label.update({"-": "", "ignorar": "", "": ""})
        try:
            cols = [by_label[c.strip().lower()] for c in args.columns.split(",")]
        except KeyError as exc:
            print(_("ERRO: --columns: coluna desconhecida {exc} — use {k} ou '-'", exc=exc, k=', '.join(v for k, v in COLUMN_LABELS.items() if k)), file=sys.stderr)
            return EXIT_ERROR
    try:
        text, encoding = read_source(src)
        if encoding != "UTF-8":
            print(_("{src}: lido como {encoding}", src=src, encoding=encoding) + (_(" (não é UTF-8)") if "xlsx" not in encoding else ""))
        _st = load_settings(_paths(args)[0])
        jumps = sorted((_st.get("jump_hosts") or {}).keys())
        from ..core.jumphost import chain_errors
        res = parse_txt(text, args.default_port, delim, normalize_tags=not args.no_normalize_tags, columns=cols,
                        jump_hosts=jumps, default_jump=args.jump_host or "", jump_problems=chain_errors(_st))
    except ImportFileError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    shown = {";": _("ponto e vírgula"), ",": _("vírgula"), "|": _("barra vertical"), "\t": _("tabulação"), " ": _("espaços")}
    print(_("{src}: {n} equipamento(s) válido(s) · separador: {delimiter}{v}", src=src, n=len(res.entries), delimiter=shown.get(res.delimiter, res.delimiter), v=_(' · com cabeçalho') if res.header else ''))
    for w in res.warnings:
        print(_("  aviso: {w}", w=w))
    for e in res.errors:
        print(_("  ERRO: {e}", e=e), file=sys.stderr)
    if res.errors and not args.skip_invalid:
        print(_("{n} linha(s) com erro: nada foi gravado (corrija ou use --skip-invalid).", n=len(res.errors)), file=sys.stderr)
        return EXIT_ERROR
    if not res.entries:
        print(_("Nenhum equipamento para importar."), file=sys.stderr)
        return EXIT_ERROR
    from ..core.inventory_import import inventory_tags, new_tags
    try:
        import yaml as _yaml
        existing = inventory_tags(_yaml.safe_load(inventory_path.read_text(encoding="utf-8")) or {}) \
            if inventory_path.exists() else set()
    except (OSError, _yaml.YAMLError):
        existing = set()
    if args.map_tag:
        from ..core.inventory_import import apply_tag_map, parse_tag_map
        try:
            tmap = parse_tag_map(args.map_tag)
        except ImportFileError as exc:
            print(_("ERRO: --map-tag: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        missing = [b for b in tmap.values() if b not in existing]
        if missing:
            print(_("ERRO: --map-tag: a tag de destino não existe no inventário: {missing}", missing=', '.join(missing)), file=sys.stderr)
            return EXIT_ERROR
        used = apply_tag_map(res.entries, tmap)
        for a, b in tmap.items():
            print(_("  tag trocada: {a} → {b} em {a2} equipamento(s) (só nesta importação)", a=a, b=b, a2=used.get(a, 0)))
    nt = new_tags(res.entries, existing)
    if nt:
        print(_("Tags novas (serão criadas): ") + ", ".join(
            f"{t['tag']} ({t['count']})" + (_(" ≈ já existe {similar}", similar=t['similar']) if t["similar"] else "") for t in nt))
        sims = [t for t in nt if t["similar"]]
        if sims:
            print(_("  Parecidas com tags existentes? Para usar a existente: ")
                  + " ".join(f"--map-tag {t['tag']}={t['similar']}" for t in sims))

    created = False
    if not inventory_path.exists():
        if args.dry_run:
            from io import StringIO

            from ..core.inventory_import import NEW_INVENTORY
            from ..core.yamledit import yaml_rt
            y = yaml_rt()
            data = y.load(NEW_INVENTORY)
            rep = apply_entries(data, res.entries, args.only_new, args.replace_tags)
            buf = StringIO()
            y.dump(data, buf)
            text_out = buf.getvalue()
            backup = None
        else:
            created = ensure_inventory(inventory_path)
    if inventory_path.exists():
        rep, backup, text_out = edit_inventory(inventory_path, lambda d: apply_entries(d, res.entries, args.only_new, args.replace_tags),
                                               backup=not args.no_backup and not created, dry_run=args.dry_run)
    for name in rep.added:
        e = next(x for x in res.entries if x.name == name)
        addr = f"{e.host}:{e.port}"
        print(_("  + {v:<24} {addr:<22} {platform:<18} grupo={v2} site={v3}", v=name, addr=addr, platform=e.platform, v2=e.group or '—', v3=e.site or '—')
              + (f" tags={','.join(e.tags)}" if e.tags else "") + (f" credencial={e.credential}" if e.credential else "")
              + (f" jump_host={e.jump_host}" if e.jump_host else ""))
    for name, changes in rep.updated:
        print(f"  ~ {name:<24} " + "; ".join(changes))
    if rep.unchanged:
        print(_("  = {n} sem alteração", n=len(rep.unchanged)))
    if rep.skipped:
        print(_("  · {n} já cadastrado(s), mantido(s) (--only-new): {skipped}", n=len(rep.skipped), skipped=', '.join(rep.skipped)))
    if rep.not_found:
        print(_("  ! {n} não cadastrado(s) — linha só com o nome serve para marcar quem já existe; inclua ip e plataforma para cadastrar: {not_found}", n=len(rep.not_found), not_found=', '.join(rep.not_found)), file=sys.stderr)
    for g in rep.groups_created:
        print(_("  grupo novo '{g}' criado em groups (role: {g}, tags: [{g}]) — ajuste se necessário", g=g))
    summary = (_("{n} adicionado(s), {n2} atualizado(s), {n3} sem alteração", n=len(rep.added), n2=len(rep.updated), n3=len(rep.unchanged))
               + (_(", {n} não cadastrado(s)", n=len(rep.not_found)) if rep.not_found else "")
               + (_(", {n} linha(s) ignorada(s) por erro", n=len(res.errors)) if res.errors else ""))
    if args.dry_run:
        print(_("\n--- devices.yaml (prévia, nada foi gravado) ---"))
        print(text_out)
        print(_("Prévia: {summary}", summary=summary))
        return EXIT_OK
    load_inventory(inventory_path)   # valida o resultado com o mesmo carregador usado nas verificações
    print(_("Criado: {path} — {summary}", path=inventory_path, summary=summary) if created
          else _("Atualizado: {path} — {summary}", path=inventory_path, summary=summary))
    if backup:
        print(_("Backup:     {backup}", backup=backup))
    names = [*rep.added, *[n for n, _unused in rep.updated]]
    if names and not args.no_hostkeys:
        _auto_hostkeys(args, names, _("importação"))
    return EXIT_OK
