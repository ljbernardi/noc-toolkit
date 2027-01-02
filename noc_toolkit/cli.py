"""Interface de linha de comando do NOC Automation Toolkit. Os comandos ficam em commands/."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .core import i18n
from .core.i18n import gettext as _
from .core.logging_setup import setup_logging
from .core.settings import ConfigError, load_settings, resolve_path
from .commands.backup import cmd_backup
from .commands.collect import cmd_bgp_discover, cmd_ospf_mpls_discover, cmd_run_module
from .commands.common import EXIT_ERROR, EXIT_OK, _load_env, _paths
from .commands.config import cmd_check_config, cmd_identity, cmd_keyring_set, cmd_list_modules
from .commands.inventory import cmd_inventory_import, cmd_list_devices, cmd_tag_fix, cmd_tag_rename
from .commands.parser import build_parser
from .commands.reports import cmd_cleanup, cmd_executive_report, cmd_reports_archive
from .commands.schedule import cmd_schedule
from .commands.ssh import cmd_hostkeys, cmd_ssh_sha1
from .commands.web import cmd_web, cmd_web_firewall, cmd_web_user


def _early_language(argv: list[str]) -> None:
    """Idioma das mensagens e da ajuda antes de montar o parser: --lang, senão general.language do settings.yaml
    (o de --settings, de $NOC_TOOLKIT_SETTINGS ou o padrão). Qualquer erro aqui fica para a validação normal."""
    lang = ""
    settings_arg = None
    for i, a in enumerate(argv):
        if a == "--lang" and i + 1 < len(argv):
            lang = argv[i + 1]
        elif a.startswith("--lang="):
            lang = a.split("=", 1)[1]
        elif a == "--settings" and i + 1 < len(argv):
            settings_arg = argv[i + 1]
        elif a.startswith("--settings="):
            settings_arg = a.split("=", 1)[1]
    if not lang:
        try:
            path = resolve_path(settings_arg, "NOC_TOOLKIT_SETTINGS", "config/settings.yaml")
            if path.is_file():
                from .core.utils import yaml_load
                data = yaml_load(path.read_text(encoding="utf-8")) or {}
                lang = str((data.get("general") or {}).get("language") or "") if isinstance(data, dict) else ""
        except Exception:  # noqa: BLE001 — settings inválido: o comando mostra o erro depois
            lang = ""
    if lang:
        i18n.set_default(lang)


def main(argv: list[str] | None = None) -> int:
    _early_language(list(sys.argv[1:] if argv is None else argv))
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    # Python < 3.12: "schedule run --file X TAREFA" não junta a TAREFA depois da opção aos posicionais (o cron e o
    # painel usam essa ordem) — junta aqui; qualquer outra sobra continua sendo erro, como no parse_args.
    if extra and args.command == "schedule" and not any(x.startswith("-") for x in extra):
        args.jobs = list(args.jobs or []) + extra
    elif extra and args.command == "backup" and getattr(args, "action", None) == "re-encrypt" \
            and not any(x.startswith("-") for x in extra):
        args.files = list(args.files or []) + extra            # "backup re-encrypt --force ARQUIVO" no 3.10/3.11
    elif extra:
        parser.error("unrecognized arguments: " + " ".join(extra))
    if args.command not in ("web", "web-user", "web-firewall", "backup", "restore", "hostkeys"):   # não precisam das senhas
        _load_env(Path.cwd())
    if args.lang and not i18n.normalize(args.lang):
        parser.error(_("--lang: idioma desconhecido '{lang_}' (disponíveis: {available})", lang_=args.lang, available=', '.join(i18n.available())))
    try:
        settings_path, _unused = _paths(args)
        pre = load_settings(settings_path) if args.command not in ("list-modules",) else None
        if pre:
            i18n.configure(pre)
        if args.lang:
            i18n.set_default(args.lang)
        if pre:
            setup_logging(Path(pre["general"]["log_dir"]).expanduser(), pre["general"]["log_level"],
                          args.verbose)
            from .core import audit as _audit
            _audit.configure(pre)
        if args.command == "list-modules":
            return cmd_list_modules()
        if args.command == "check-config":
            return cmd_check_config(args)
        if args.command == "list-devices":
            return cmd_list_devices(args)
        if args.command == "schedule":
            return cmd_schedule(args)
        if args.command == "tag-fix":
            return cmd_tag_fix(args)
        if args.command == "identity":
            return cmd_identity(args)
        if args.command == "web":
            return cmd_web(args)
        if args.command in ("backup", "restore"):
            return cmd_backup(args)
        if args.command == "hostkeys":
            return cmd_hostkeys(args)
        if args.command == "ssh-sha1":
            return cmd_ssh_sha1(args)
        if args.command == "web-user":
            return cmd_web_user(args)
        if args.command == "web-firewall":
            return cmd_web_firewall(args)
        if args.command in ("tag-rename", "tag-remove"):
            return cmd_tag_rename(args)
        if args.command == "keyring-set":
            return cmd_keyring_set(args)
        if args.command == "bgp-discover":
            return cmd_bgp_discover(args)
        if args.command == "ospf-mpls-discover":
            return cmd_ospf_mpls_discover(args)
        if args.command == "executive-report":
            return cmd_executive_report(args)
        if args.command == "cleanup":
            return cmd_cleanup(args)
        if args.command == "reports-archive":
            return cmd_reports_archive(args)
        if args.command == "inventory-import":
            return cmd_inventory_import(args)
        return cmd_run_module(args)
    except ConfigError as exc:
        print(_("ERRO de configuração: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    except KeyError as exc:
        print(_("ERRO: {args}", args=exc.args[0]), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(_("\nInterrompido pelo usuário."), file=sys.stderr)
        return EXIT_ERROR
    except BrokenPipeError:  # saída encadeada com head/less e fechada antes do fim
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
