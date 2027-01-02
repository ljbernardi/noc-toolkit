"""O que os comandos compartilham: códigos de saída, caminhos, filtros e a sessão simulada da demonstração."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from ..core.i18n import gettext as _
from ..core.credentials import check_env_file_permissions
from ..core.settings import resolve_path

log = logging.getLogger("noc_toolkit")

EXIT_OK, EXIT_WARNING, EXIT_CRITICAL, EXIT_ERROR = 0, 1, 2, 3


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

        def ssh_info(self) -> dict[str, str]:
            return _demo_ssh_info(self.device)

        def run(self, command: str) -> str:
            from ..core import savedconfig
            from ..core.connection import assert_read_only, split_partition
            assert_read_only(split_partition(command)[1], self.device.platform)   # "[partition P] show ..." (A10)
            if command == savedconfig.COMMAND and command not in outputs[self.device.name]:
                return savedconfig.demo_output(self.device)
            from ..core import mgmtplane
            if command not in outputs[self.device.name] and command in mgmtplane.commands(self.device):
                return mgmtplane.demo_output(self.device, command)
            return outputs[self.device.name][command]

    return ReplaySession


def _demo_ssh_info(device) -> dict[str, str]:
    """Algoritmos SSH simulados na demo: ~1 em 4 equipamentos ainda negocia SHA-1 (estável entre execuções)."""
    import zlib

    if zlib.crc32(device.name.encode()) % 4 == 0:
        return {"kex": "diffie-hellman-group14-sha1", "host_key": "ssh-rsa", "cipher": "aes128-ctr",
                "mac": "hmac-sha1", "server": "SSH-2.0-Comware-7.1.064"}
    return {"kex": "curve25519-sha256", "host_key": "ssh-ed25519", "cipher": "aes256-ctr",
            "mac": "hmac-sha2-256", "server": "SSH-2.0-OpenSSH_8.0"}


def _load_env(cwd: Path) -> None:
    env_file = cwd / ".env"
    if env_file.exists():
        warn = check_env_file_permissions(env_file)
        if warn:
            print(_("AVISO: {warn}", warn=warn), file=sys.stderr)
        from dotenv import load_dotenv
        try:
            load_dotenv(env_file, override=False)
        except OSError as exc:      # ex.: painel web (www-data) gerando o executivo, que não usa as senhas
            print(_("AVISO: não consegui ler {env_file} ({strerror}); seguindo sem ele", env_file=env_file, strerror=exc.strerror), file=sys.stderr)


def _paths(args) -> tuple[Path, Path]:
    settings = resolve_path(args.settings, "NOC_TOOLKIT_SETTINGS", "config/settings.yaml")
    inventory = resolve_path(args.inventory, "NOC_TOOLKIT_INVENTORY", "inventory/devices.yaml")
    return settings, inventory


def _supported(module, devices, quiet: bool = False):
    ok = [d for d in devices if module.supports(d)]
    skipped = [d for d in devices if not module.supports(d)]
    if skipped and not quiet:
        names = ", ".join(f"{d.name} ({d.platform})" for d in skipped)
        print(_("Ignorados — não atendidos por '{module}' (plataforma, série ou função): {names}", module=module.name, names=names), file=sys.stderr)
    return ok


def _filter_text(args) -> str:
    """Filtros informados, para mensagens: "-t regiao-sul -c legado"."""
    parts = []
    for flag, attr in (("-d", "device"), ("-s", "site"), ("-r", "role"), ("-t", "tag"), ("-p", "platform"),
                       ("-c", "credential")):
        for v in getattr(args, attr, None) or []:
            parts.append(f"{flag} {v}")
    return " ".join(parts)
