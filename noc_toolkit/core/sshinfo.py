"""Algoritmos SSH negociados e conferência do known_hosts.

- ``transport_info``: o que a conexão negociou (troca de chaves, tipo de host key, cifra, MAC e a versão do SSH
  do equipamento), lido do ``paramiko.Transport`` depois do login. Vai para o relatório de cada módulo.
- ``legacy_reasons``: o que ainda depende de SHA-1 — troca de chaves ``*-sha1`` e host key ``ssh-rsa``/``ssh-dss``.
  São os algoritmos que o paramiko 5 removeu e que o OpenSSH novo desliga por padrão: equipamentos que só
  falam isso param de conectar quando o cliente for atualizado (ver ``requirements.lock``).
- ``missing_host_keys``: equipamentos do inventário sem entrada no known_hosts (``check-config``), para pegar o
  "Host key desconhecida" antes de rodar.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from .models import Device
from .i18n import N_, msg as _

# ordem estável dos campos no relatório/JSON
FIELDS = ("kex", "host_key", "cipher", "mac", "server")
LEGACY_HOST_KEYS = {"ssh-rsa": N_("host key ssh-rsa (assinatura SHA-1)"), "ssh-dss": "host key ssh-dss (DSA/SHA-1)"}


_KEX_ATTR = "noc_kex_name"


def install_kex_hook() -> None:
    """O paramiko descarta o kex_engine assim que a troca de chaves termina (_parse_newkeys), então depois do login
    não há como saber qual kex foi usado. Este gancho guarda o nome no próprio Transport logo que o kex é escolhido.
    Idempotente; se a versão do paramiko não tiver o método, não faz nada (o campo kex fica vazio, como antes)."""
    try:
        import paramiko
    except ImportError:  # pragma: no cover
        return
    T = paramiko.Transport
    orig = getattr(T, "_parse_kex_init", None)
    if orig is None or getattr(orig, "_noc_hook", False):
        return

    def _parse_kex_init(self: Any, m: Any) -> Any:
        r = orig(self, m)
        try:
            setattr(self, _KEX_ATTR, _kex_name(self))
        except Exception:  # noqa: BLE001 — informação auxiliar, nunca derruba a conexão  # nosec B110
            pass
        return r
    _parse_kex_init._noc_hook = True  # type: ignore[attr-defined]
    T._parse_kex_init = _parse_kex_init  # type: ignore[method-assign]


def _kex_name(transport: Any) -> str:
    """Nome do algoritmo de troca de chaves: o paramiko guarda só a instância, então volta pelo mapa nome → classe
    (durante a troca) ou pelo nome guardado pelo install_kex_hook (depois dela)."""
    engine = getattr(transport, "kex_engine", None)
    if engine is None:
        return str(getattr(transport, _KEX_ATTR, "") or "")
    names = [n for n, cls in getattr(type(transport), "_kex_info", {}).items() if type(engine) is cls]
    if not names:
        return type(engine).__name__
    return sorted(names, key=lambda n: ("@" in n, n))[0]   # curve25519-sha256 antes do alias @libssh.org


def transport_info(transport: Any) -> dict[str, str]:
    """Algoritmos negociados numa conexão paramiko ativa ({} se não houver transporte)."""
    if transport is None:
        return {}
    info = {
        "kex": _kex_name(transport),
        "host_key": str(getattr(transport, "host_key_type", "") or ""),
        "cipher": str(getattr(transport, "local_cipher", "") or ""),
        "mac": str(getattr(transport, "local_mac", "") or ""),
        "server": str(getattr(transport, "remote_version", "") or ""),
    }
    return {k: v for k, v in info.items() if v}


def legacy_reasons(info: dict[str, str] | None) -> list[str]:
    """Motivos pelos quais a conexão ainda depende de SHA-1 (lista vazia = nada a atualizar)."""
    if not info:
        return []
    out = []
    kex = info.get("kex", "")
    if kex.endswith("sha1") or "-sha1@" in kex:
        out.append(_("troca de chaves {kex}", kex=kex))
    if info.get("host_key") in LEGACY_HOST_KEYS:
        out.append(_(LEGACY_HOST_KEYS[info["host_key"]]))
    if info.get("mac", "").startswith("hmac-sha1") or info.get("mac") == "hmac-md5":
        out.append(f"MAC {info['mac']}")
    return out


def known_hosts_files(ssh_cfg: dict[str, Any]) -> list[Path]:
    """Arquivos consultados na conexão: o known_hosts do usuário e o ``ssh.known_hosts_file`` (se diferente)."""
    files = [Path("~/.ssh/known_hosts").expanduser()]
    extra = ssh_cfg.get("known_hosts_file")
    if extra:
        p = Path(str(extra)).expanduser()
        if p not in files:
            files.append(p)
    return files


def host_lookup_key(device: Device) -> str:
    """Como o OpenSSH/paramiko gravam o host no known_hosts: ``host`` na porta 22, ``[host]:porta`` nas demais."""
    return device.host if int(device.port or 22) == 22 else f"[{device.host}]:{device.port}"


def write_missing_list(devices: Iterable[Device], path: Path, inventory: Path | str = "", filters: str = "") -> Path:
    """Lista para o ``scripts/add_known_hosts.sh``: ``ip`` ou ``[ip]:porta`` por linha, com o nome em comentário."""
    import os
    from datetime import datetime

    lines = [_("# Equipamentos de {rio} sem host key no known_hosts — gerado por 'noc-toolkit check-config --write-missing' em {now:%Y-%m-%d %H:%M}.", rio=inventory or 'inventário', now=datetime.now()),
             _("# Uso: scripts/add_known_hosts.sh -f {path}", path=path)]
    if filters:
        lines.insert(1, _("# Filtros: {filters}", filters=filters))
    for d in devices:
        lines.append(f"{host_lookup_key(d):<40} # {d.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def missing_host_keys(devices: Iterable[Device], ssh_cfg: dict[str, Any]) -> tuple[list[Device], list[Path]]:
    """Equipamentos sem host key conhecida e os arquivos lidos. Entende entradas com hash (``HashKnownHosts``)."""
    import paramiko

    keys = paramiko.HostKeys()
    used = []
    for f in known_hosts_files(ssh_cfg):
        if f.is_file():
            try:
                keys.load(str(f))
                used.append(f)
            except (OSError, UnicodeDecodeError):
                continue
    missing = [d for d in devices if keys.lookup(host_lookup_key(d)) is None]
    return missing, used
