"""Interface de linha de comando do NOC Automation Toolkit."""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
import webbrowser
from pathlib import Path

from . import __version__
from .core.connection import SSHSession
from .core.credentials import Credential, check_env_file_permissions, keyring_set, resolve_credential
from .core.history import HistoryStore
from .core.inventory import PLATFORMS, SERIES_ALIASES, filter_devices, load_inventory
from .core.logging_setup import setup_logging
from .core.models import Severity
from .core.report import render_html, report_path, write_html, write_json
from .core.runner import run_module
from .core.settings import ConfigError, load_settings, resolve_path
from .modules import REGISTRY

log = logging.getLogger("noc_toolkit")

EXIT_OK, EXIT_WARNING, EXIT_CRITICAL, EXIT_ERROR = 0, 1, 2, 3


# --------------------------------------------------------------------------- demo
class DemoTimeoutException(Exception):
    pass


def _demo_session_factory(outputs: dict[str, dict[str, str]], unreachable: set[str]):
    class ReplaySession:
        def __init__(self, device, credential, ssh_cfg):
            self.device = device

        def __enter__(self):
            if self.device.name in unreachable:
                raise DemoTimeoutException("timed out (simulado)")
            return self

        def __exit__(self, *exc):
            return None

        def run(self, command: str) -> str:
            from .core.connection import assert_read_only
            assert_read_only(command)
            return outputs[self.device.name][command]

    return ReplaySession


# --------------------------------------------------------------------------- helpers
def _load_env(cwd: Path) -> None:
    env_file = cwd / ".env"
    if env_file.exists():
        warn = check_env_file_permissions(env_file)
        if warn:
            print(f"AVISO: {warn}", file=sys.stderr)
        from dotenv import load_dotenv
        load_dotenv(env_file, override=False)


def _paths(args) -> tuple[Path, Path]:
    settings = resolve_path(args.settings, "NOC_TOOLKIT_SETTINGS", "config/settings.yaml")
    inventory = resolve_path(args.inventory, "NOC_TOOLKIT_INVENTORY", "inventory/devices.yaml")
    return settings, inventory


def _add_filters(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("seleção de equipamentos (filtros podem ser repetidos)")
    g.add_argument("-d", "--device", action="append", help="nome do equipamento")
    g.add_argument("-s", "--site", action="append", help="site/POP")
    g.add_argument("-r", "--role", action="append", help="função (core, borda, pe...)")
    g.add_argument("-t", "--tag", action="append", help="tag")
    g.add_argument("-p", "--platform", action="append", choices=list(PLATFORMS) + list(SERIES_ALIASES),
                   help="plataforma ou plataforma+série (ex.: huawei_s, juniper_qfx)")


def _global_options(in_subcommand: bool) -> argparse.ArgumentParser:
    """Opções aceitas antes OU depois do comando.

    Nos subcomandos o padrão é SUPPRESS: se a opção não for informada ali, o valor dado
    antes do comando (ou o padrão do parser principal) é preservado.
    """
    p = argparse.ArgumentParser(add_help=False)
    g = p.add_argument_group("opções globais (antes ou depois do comando)")
    unset = argparse.SUPPRESS
    g.add_argument("--settings", default=unset if in_subcommand else None,
                   help="settings.yaml (padrão: config/settings.yaml)")
    g.add_argument("--inventory", default=unset if in_subcommand else None,
                   help="inventário (padrão: inventory/devices.yaml)")
    g.add_argument("-v", "--verbose", action="store_true", default=unset if in_subcommand else False,
                   help="logs detalhados no console")
    return p


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="noc-toolkit", description="NOC Automation Toolkit",
                                     parents=[_global_options(False)])
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    common = [_global_options(True)]

    for name, module in REGISTRY.items():
        p = sub.add_parser(name, help=module.description, description=f"{module.title}: {module.description}",
                           parents=common)
        _add_filters(p)
        p.add_argument("-w", "--workers", type=int, help="conexões simultâneas")
        p.add_argument("-o", "--output-dir", help="diretório dos relatórios")
        p.add_argument("--json", action="store_true", help="também exporta JSON (base p/ histórico)")
        p.add_argument("--include-raw", action="store_true", help="inclui saídas brutas no relatório")
        p.add_argument("--open", action="store_true", help="abre o relatório no navegador")
        p.add_argument("--dry-run", action="store_true", help="lista os alvos sem conectar")
        p.add_argument("--demo", action="store_true", help="gera relatório com dados de exemplo (sem SSH)")
        p.add_argument("-q", "--quiet", action="store_true", help="sem progresso no terminal")
        p.add_argument("--no-history", action="store_true",
                       help="não compara nem grava o histórico entre execuções")
        module.add_arguments(p)
        p.set_defaults(module=module)

    dp = sub.add_parser("bgp-discover", help="descobre peers BGP e grava em expected_peers do inventário",
                        description="Coleta peers IPv4/IPv6/VPNv4/VPNv6 e atualiza bgp.expected_peers no "
                                    "devices.yaml (enabled/disabled conforme tempo sem conexão).",
                        parents=common)
    _add_filters(dp)
    dp.add_argument("--all", action="store_true", help="permite rodar em todo o inventário sem filtros")
    dp.add_argument("--days", type=int, help="dias sem conexão para marcar disabled (padrão 30)")
    dp.add_argument("--dry-run", action="store_true", help="mostra o que mudaria, sem gravar")
    dp.add_argument("--no-backup", action="store_true", help="não cria devices.yaml.bak-<data>")
    dp.add_argument("--demo", action="store_true", help="usa dados de exemplo e só exibe o YAML gerado")
    dp.add_argument("-w", "--workers", type=int, help="conexões simultâneas")
    dp.add_argument("-q", "--quiet", action="store_true", help="sem progresso no terminal")

    sub.add_parser("list-modules", help="lista módulos disponíveis", parents=common)
    sub.add_parser("check-config", help="valida settings, inventário e credenciais sem conectar",
                   parents=common)
    kr = sub.add_parser("keyring-set", help="grava a senha de um perfil no keyring do sistema", parents=common)
    kr.add_argument("profile", help="nome do perfil em credentials (ex.: default)")
    return parser


def _supported(module, devices, quiet: bool = False):
    ok = [d for d in devices if module.supports(d)]
    skipped = [d for d in devices if not module.supports(d)]
    if skipped and not quiet:
        names = ", ".join(f"{d.name} ({d.platform})" for d in skipped)
        print(f"Ignorados — plataforma não suportada por '{module.name}': {names}", file=sys.stderr)
    return ok


# --------------------------------------------------------------------------- comandos
def cmd_list_modules() -> int:
    for name, m in REGISTRY.items():
        print(f"{name:<12} {m.title} — {m.description}")
    return EXIT_OK


def cmd_check_config(args) -> int:
    settings_path, inventory_path = _paths(args)
    ok = True
    settings = load_settings(settings_path)
    print(f"[OK]  settings: {settings['_source']}")
    devices = load_inventory(inventory_path)
    by_platform: dict[str, int] = {}
    for d in devices:
        by_platform[d.platform] = by_platform.get(d.platform, 0) + 1
    print(f"[OK]  inventário: {inventory_path} — {len(devices)} equipamentos "
          f"({', '.join(f'{k}: {v}' for k, v in sorted(by_platform.items()))})")
    for profile in sorted({d.credential for d in devices}):
        cfg = settings["credentials"].get(profile)
        if cfg is None:
            print(f"[ERRO] perfil '{profile}' usado no inventário não existe em settings.yaml")
            ok = False
            continue
        user_ok = bool(os.environ.get(cfg.get("username_env", "")) or cfg.get("username"))
        pass_ok = bool(os.environ.get(cfg.get("password_env", "")) or cfg.get("key_file"))
        status = "OK " if user_ok and pass_ok else "AVISO"
        print(f"[{status}] perfil '{profile}': usuário {'definido' if user_ok else 'ausente'}, "
              f"senha/chave {'definida' if pass_ok else 'ausente (keyring ou prompt será usado)'}")
    ssh = settings["ssh"]
    if ssh.get("strict_host_key_checking", True):
        kh = Path(ssh.get("known_hosts_file", "~/.ssh/known_hosts")).expanduser()
        print(f"[{'OK ' if kh.exists() else 'AVISO'}] verificação de host key ativa — known_hosts: {kh}"
              f"{'' if kh.exists() else ' (não existe)'}")
    else:
        print("[AVISO] strict_host_key_checking desativado: vulnerável a MITM")
    return EXIT_OK if ok else EXIT_ERROR


def cmd_keyring_set(args) -> int:
    settings_path, _ = _paths(args)
    settings = load_settings(settings_path)
    cfg = settings["credentials"].get(args.profile)
    if cfg is None:
        raise ConfigError(f"Perfil '{args.profile}' não existe em settings.yaml")
    username = os.environ.get(cfg.get("username_env", ""), "") or cfg.get("username") or input("Usuário: ").strip()
    p1 = getpass.getpass(f"Senha para {username} [{args.profile}]: ")
    p2 = getpass.getpass("Confirme a senha: ")
    if not p1 or p1 != p2:
        print("Senhas vazias ou diferentes.", file=sys.stderr)
        return EXIT_ERROR
    keyring_set(args.profile, username, p1)
    print(f"Senha gravada no keyring (serviço 'noc-toolkit', conta '{args.profile}:{username}').")
    return EXIT_OK


def cmd_run_module(args) -> int:
    module = args.module
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    general = settings["general"]
    workers = args.workers or int(general.get("workers", 10))
    output_dir = Path(args.output_dir or general.get("output_dir", "reports")).expanduser()
    module.configure(args, settings)
    filters = {k: v for k, v in {"device": args.device, "site": args.site, "role": args.role,
                                 "tag": args.tag, "platform": args.platform}.items() if v}

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role,
                                 args.tag, args.platform)
        factory = SSHSession
        credentials = {}

    devices = _supported(module, devices, args.quiet)
    if not devices:
        print("Nenhum equipamento corresponde aos filtros.", file=sys.stderr)
        return EXIT_ERROR

    if args.dry_run:
        print(f"{len(devices)} alvo(s) para '{module.title}':")
        for d in devices:
            cmds = "; ".join(module.commands_for(d, settings))
            print(f"  {d.name:<24} {d.host:<16} {d.platform_label:<14} cred={d.credential:<10} {cmds}")
        return EXIT_OK

    if not args.demo:
        for profile in sorted({d.credential for d in devices}):
            credentials[profile] = resolve_credential(profile, settings)
            log.info("Credencial '%s' carregada via %s", profile, credentials[profile].source)

    run = run_module(module, devices, credentials, settings, factory, workers, filters,
                     demo=args.demo, quiet=args.quiet)

    if not args.demo and not args.no_history:
        store = HistoryStore(Path(general.get("state_dir", "state")).expanduser() / "history.json")
        n = store.apply(module, run)
        store.save()
        if n and not args.quiet:
            print(f"Histórico: {n} mudança(s) desde a última verificação", file=sys.stderr)

    html = render_html(module, run, settings, include_raw=args.include_raw)
    html_path = write_html(html, report_path(output_dir, run, "html"))
    print(f"\nRelatório: {html_path.resolve()}")
    if args.json:
        json_path = write_json(run, report_path(output_dir, run, "json"), include_raw=args.include_raw)
        print(f"JSON:      {json_path.resolve()}")

    print(f"Resumo: {module.summary_line(module.summarize(run))}")
    if args.open:
        webbrowser.open(html_path.resolve().as_uri())

    sev = run.severity
    return EXIT_CRITICAL if sev == Severity.CRITICAL else EXIT_WARNING if sev == Severity.WARNING else EXIT_OK


def cmd_bgp_discover(args) -> int:
    from .core.settings import module_settings
    from .modules.bgp.discovery import discover, render_snippet, update_inventory

    module = REGISTRY["bgp"]
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    cfg = module_settings(settings, "bgp", module.default_settings)
    days = args.days if args.days is not None else int(cfg.get("discover_disable_after_days", 30))
    workers = args.workers or int(settings["general"].get("workers", 10))
    has_filter = any([args.device, args.site, args.role, args.tag, args.platform])
    filters = {k: v for k, v in {"device": args.device, "site": args.site, "role": args.role,
                                 "tag": args.tag, "platform": args.platform}.items() if v}

    if args.demo:
        devices, outputs, unreachable = module.demo()
        devices = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform)
        factory = _demo_session_factory(outputs, unreachable)
        credentials = {d.credential: Credential(d.credential, "demo", source="demo") for d in devices}
    else:
        if not has_filter and not args.all:
            print("Informe um filtro (-d/-s/-r/-t/-p) ou --all para atualizar todo o inventário.", file=sys.stderr)
            return EXIT_ERROR
        devices = _supported(module, filter_devices(load_inventory(inventory_path), args.device, args.site,
                                                    args.role, args.tag, args.platform), args.quiet)
        factory = SSHSession
        credentials = {p: resolve_credential(p, settings) for p in sorted({d.credential for d in devices})}
    if not devices:
        print("Nenhum equipamento corresponde aos filtros.", file=sys.stderr)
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
        print(f"\n{r.device.name}: {len(found)} peers ({en} enabled, {len(found) - en} disabled; "
              f"disabled = sem conexão há mais de {days} dias)")
        for d in found:
            vrf = "" if d.vrf == "default" else f" vrf {d.vrf}"
            afi = ",".join(d.afis) or "AF?"
            print(f"  {d.status:<8} {d.address:<28} AS{d.remote_as:<8} {afi:<20}{vrf:<18} {d.reason}")

    for f in failed:
        print(f"\nFALHA {f} — equipamento não atualizado", file=sys.stderr)
    if not results:
        return EXIT_ERROR

    if args.demo:
        print("\n--- YAML gerado (demo, nada foi gravado) ---")
        for name, found in results.items():
            print(render_snippet(name, found))
        return EXIT_OK

    reports, backup, _ = update_inventory(inventory_path, results, backup=not args.no_backup,
                                          dry_run=args.dry_run)
    for rep in reports:
        print(f"\n[{rep.device}] adicionados: {len(rep.added)} · atualizados: {len(rep.updated)} · "
              f"mudança de status: {len(rep.status_changed)}")
        for line in rep.added:
            print(f"   + {line}")
        for line in rep.status_changed:
            print(f"   ~ {line}")
        for line in rep.pinned:
            print(f"   = {line} (pin_status: mantido)")
        for line in rep.not_found:
            print(f"   ? {line} está no inventário mas não foi encontrado no equipamento (mantido)")
    if args.dry_run:
        print("\n--dry-run: nenhuma alteração gravada.")
    else:
        print(f"\nInventário atualizado: {inventory_path}" + (f" (backup: {backup.name})" if backup else ""))
    return EXIT_WARNING if failed else EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _load_env(Path.cwd())
    try:
        settings_path, _ = _paths(args)
        pre = load_settings(settings_path) if args.command not in ("list-modules",) else None
        if pre:
            setup_logging(Path(pre["general"]["log_dir"]).expanduser(), pre["general"]["log_level"],
                          args.verbose)
        if args.command == "list-modules":
            return cmd_list_modules()
        if args.command == "check-config":
            return cmd_check_config(args)
        if args.command == "keyring-set":
            return cmd_keyring_set(args)
        if args.command == "bgp-discover":
            return cmd_bgp_discover(args)
        return cmd_run_module(args)
    except ConfigError as exc:
        print(f"ERRO de configuração: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyError as exc:
        print(f"ERRO: {exc.args[0]}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário.", file=sys.stderr)
        return EXIT_ERROR
    except BrokenPipeError:  # saída encadeada com head/less e fechada antes do fim
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
