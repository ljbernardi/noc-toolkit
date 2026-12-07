"""Inventário de equipamentos (YAML) e filtros de seleção."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import yaml

from .models import Device
from .settings import ConfigError, _find_forbidden, deep_merge

# plataforma do toolkit -> device_type do Netmiko
PLATFORMS: dict[str, str] = {
    "huawei": "huawei",
    "juniper": "juniper_junos",
    "cisco_ios": "cisco_ios",
    "cisco_xe": "cisco_xe",
    "cisco_xr": "cisco_xr",
    "cisco_nxos": "cisco_nxos",
    "datacom": "datacom_dmos",       # driver próprio (core/drivers.py)
    "extreme_exos": "extreme_exos",
}
ALIASES = {"junos": "juniper", "juniper_junos": "juniper", "cisco": "cisco_ios", "ios": "cisco_ios",
           "iosxe": "cisco_xe", "iosxr": "cisco_xr", "nxos": "cisco_nxos", "vrp": "huawei",
           "dmos": "datacom", "datacom_dmos": "datacom", "exos": "extreme_exos", "extreme": "extreme_exos",
           "switch_engine": "extreme_exos"}

_DEVICE_FIELDS = {"name", "host", "platform", "port", "site", "role", "tags", "credential", "group"}


class InventoryError(ConfigError):
    pass


def _normalize_platform(value: str, where: str) -> str:
    p = str(value).strip().lower()
    p = ALIASES.get(p, p)
    if p not in PLATFORMS:
        raise InventoryError(f"{where}: plataforma '{value}' inválida. Use: {', '.join(PLATFORMS)}")
    return p


def load_inventory(path: Path) -> list[Device]:
    if not path.exists():
        raise InventoryError(f"Inventário não encontrado: {path}")
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    bad = _find_forbidden(data)
    if bad:
        raise InventoryError(f"{path}: senhas não são aceitas no inventário ({', '.join(bad)}).")

    defaults: dict[str, Any] = data.get("defaults") or {}
    groups: dict[str, Any] = data.get("groups") or {}
    devices: list[Device] = []
    seen: set[str] = set()

    for idx, raw in enumerate(data.get("devices") or []):
        where = f"{path.name}: devices[{idx}]"
        if not isinstance(raw, dict):
            raise InventoryError(f"{where}: entrada inválida")
        group = raw.get("group")
        if group and group not in groups:
            raise InventoryError(f"{where}: grupo '{group}' não definido em 'groups'")
        merged = deep_merge(deep_merge(defaults, groups.get(group, {}) if group else {}), raw)
        for req in ("name", "host", "platform"):
            if not merged.get(req):
                raise InventoryError(f"{where}: campo obrigatório '{req}' ausente")
        name = str(merged["name"])
        if name in seen:
            raise InventoryError(f"{where}: nome duplicado '{name}'")
        seen.add(name)
        tags = merged.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        devices.append(Device(
            name=name,
            host=str(merged["host"]),
            platform=_normalize_platform(merged["platform"], where),
            port=int(merged.get("port", 22)),
            site=str(merged.get("site", "")),
            role=str(merged.get("role", "")),
            tags=[str(t) for t in tags],
            credential=str(merged.get("credential", "default")),
            vars={k: v for k, v in merged.items() if k not in _DEVICE_FIELDS},
        ))
    return devices


def _match(value: str, wanted: Iterable[str] | None) -> bool:
    wanted = [w.lower() for w in (wanted or [])]
    return not wanted or value.lower() in wanted


def filter_devices(devices: list[Device], names=None, sites=None, roles=None, tags=None,
                   platforms=None) -> list[Device]:
    platforms = [ALIASES.get(p.lower(), p.lower()) for p in (platforms or [])]
    tags_l = [t.lower() for t in (tags or [])]
    out = []
    for d in devices:
        if not _match(d.name, names) or not _match(d.site, sites) or not _match(d.role, roles):
            continue
        if platforms and d.platform not in platforms:
            continue
        if tags_l and not set(tags_l) & {t.lower() for t in d.tags}:
            continue
        out.append(d)
    return out
