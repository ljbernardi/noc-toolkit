"""Inventário de equipamentos (YAML) e filtros de seleção."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

import yaml

from .utils import yaml_load

from .models import Device
from .settings import ConfigError, _find_forbidden, deep_merge
from .i18n import gettext as _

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
    # OLTs GPON (módulo gpon)
    "zte": "zte_zxros",              # ZXA10 C300/C320/C600/C650
    "nokia": "nokia_isam",           # ISAM 7360 FX / 7342
    "fiberhome": "fiberhome_olt",    # driver próprio (core/drivers.py)
    # CGNAT dedicado (módulo cgnat); Juniper SRX usa a plataforma juniper com série srx
    "a10": "a10",                    # A10 Thunder CGN (ACOS)
    "hillstone": "hillstone_stoneos",  # Hillstone SG/X-Series (StoneOS)
    "f5": "f5_tmsh",                 # F5 BIG-IP com CGNAT (tmsh)
}
# série que muda o driver do Netmiko (OLT Huawei usa a CLI SmartAX, não a VRP dos roteadores)
SERIES_DEVICE_TYPE: dict[tuple[str, str], str] = {("huawei", "olt"): "huawei_smartax"}
ALIASES = {"junos": "juniper", "juniper_junos": "juniper", "cisco": "cisco_ios", "ios": "cisco_ios",
           "iosxe": "cisco_xe", "iosxr": "cisco_xr", "nxos": "cisco_nxos", "vrp": "huawei",
           "dmos": "datacom", "datacom_dmos": "datacom", "exos": "extreme_exos", "extreme": "extreme_exos",
           "switch_engine": "extreme_exos", "zxan": "zte", "zte_zxan": "zte", "isam": "nokia",
           "nokia_isam": "nokia", "fh": "fiberhome", "acos": "a10", "thunder": "a10", "a10_acos": "a10",
           "stoneos": "hillstone", "hillstone_stoneos": "hillstone", "bigip": "f5", "big-ip": "f5",
           "f5_bigip": "f5", "f5_tmsh": "f5"}

# aliases que também definem a série (linha de produto) do equipamento
SERIES_ALIASES: dict[str, tuple[str, str]] = {
    "huawei_ne": ("huawei", "ne"),        # roteadores NetEngine (NE40E, NE8000, NE20E...)
    "huawei_s": ("huawei", "s"),          # switches linha S / CloudEngine S (S5700, S6700, S12700...)
    "juniper_mx": ("juniper", "mx"),      # roteadores MX
    "juniper_qfx": ("juniper", "qfx"),    # switches QFX
    "juniper_ex": ("juniper", "ex"),      # switches EX
    "juniper_srx": ("juniper", "srx"),    # firewalls SRX (CGNAT: módulo cgnat)
    "srx": ("juniper", "srx"),
    "huawei_olt": ("huawei", "olt"),      # OLT SmartAX MA5600T / MA5800 / EA5800
    "huawei_ma5800": ("huawei", "olt"),
    "zte_c300": ("zte", "c300"),          # ZXA10 C300 / C320 (gpon-onu_1/2/1:1)
    "zte_c600": ("zte", "c600"),          # ZXA10 C600 / C650 / C620 (gpon_onu-1/1/1:1)
    "fiberhome_an5000": ("fiberhome", "an5000"),   # AN5516 com firmware RP1000 ou superior
    "fiberhome_an6000": ("fiberhome", "an6000"),
    "datacom_olt": ("datacom", "olt"),    # DM4610 / DM4612 / DM4615 (DmOS)
}
SERIES = {"huawei": {"ne", "s", "olt"}, "juniper": {"mx", "qfx", "ex", "srx"}, "zte": {"c300", "c600"},
          "fiberhome": {"an5000", "an6000"}, "datacom": {"olt"}}

_DEVICE_FIELDS = {"name", "host", "platform", "port", "site", "role", "tags", "credential", "group", "series",
                  "jump_host"}


class InventoryError(ConfigError):
    pass


def resolve_platform(value: str) -> tuple[str, str]:
    """'huawei_s' -> ('huawei', 's') · 'junos' -> ('juniper', '') · 'huawei' -> ('huawei', '')."""
    p = str(value).strip().lower()
    if p in SERIES_ALIASES:
        return SERIES_ALIASES[p]
    return ALIASES.get(p, p), ""


def _normalize_platform(value: str, where: str) -> str:
    p, _unused = resolve_platform(value)
    if p not in PLATFORMS:
        valid = ", ".join(list(PLATFORMS) + list(SERIES_ALIASES))
        raise InventoryError(_("{where}: plataforma '{value}' inválida. Use: {valid}", where=where, value=value, valid=valid))
    return p


def _normalize_series(platform: str, platform_value: str, series_value: Any, where: str) -> str:
    _unused, from_alias = resolve_platform(platform_value)
    series = str(series_value or from_alias or "").strip().lower()
    if series and series not in SERIES.get(platform, set()):
        valid = ", ".join(sorted(SERIES.get(platform, set()))) or _("(nenhuma)")
        raise InventoryError(_("{where}: série '{series}' inválida para {platform}. Use: {valid}", where=where, series=series, platform=platform, valid=valid))
    return series


def _port(value: Any, where: str) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise InventoryError(_("{where}: porta '{value}' inválida", where=where, value=value)) from None
    if not 1 <= port <= 65535:
        raise InventoryError(_("{where}: porta {port} fora da faixa 1-65535", where=where, port=port))
    return port


def _jump(value: Any, where: str) -> str:
    v = str(value or "").strip()
    if v.lower() in ("", "none", "nenhum", "direto", "-"):
        return ""                      # "direto" no equipamento anula o jump host vindo de defaults/grupo
    if not re.fullmatch(r"[a-z0-9][a-z0-9_\-]{0,31}", v):
        raise InventoryError(_("{where}: jump_host '{v}' inválido", where=where, v=v))
    return v


def load_inventory(path: Path) -> list[Device]:
    if not path.exists():
        raise InventoryError(_("Inventário não encontrado: {path}", path=path))
    with path.open(encoding="utf-8") as fh:
        data = yaml_load(fh) or {}
    bad = _find_forbidden(data)
    if bad:
        raise InventoryError(_("{path}: senhas não são aceitas no inventário ({bad}).", path=path, bad=', '.join(bad)))

    defaults: dict[str, Any] = data.get("defaults") or {}
    groups: dict[str, Any] = data.get("groups") or {}
    devices: list[Device] = []
    seen: set[str] = set()

    for idx, raw in enumerate(data.get("devices") or []):
        where = f"{path.name}: devices[{idx}]"
        if not isinstance(raw, dict):
            raise InventoryError(_("{where}: entrada inválida", where=where))
        group = raw.get("group")
        if group and group not in groups:
            raise InventoryError(_("{where}: grupo '{group}' não definido em 'groups'", where=where, group=group))
        merged = deep_merge(deep_merge(defaults, groups.get(group, {}) if group else {}), raw)
        for req in ("name", "host", "platform"):
            if not merged.get(req):
                raise InventoryError(_("{where}: campo obrigatório '{req}' ausente", where=where, req=req))
        name = str(merged["name"])
        if name in seen:
            raise InventoryError(_("{where}: nome duplicado '{v}'", where=where, v=name))
        seen.add(name)
        # tags somam (defaults + grupo + equipamento): marcar um equipamento não tira as tags do grupo
        tags: list[str] = []
        for src in (defaults, groups.get(group, {}) if group else {}, raw):
            t = (src or {}).get("tags") or []
            for tag in ([t] if isinstance(t, str) else t):
                if str(tag).lower() not in {x.lower() for x in tags}:
                    tags.append(str(tag))
        platform = _normalize_platform(merged["platform"], where)
        devices.append(Device(
            name=name,
            host=str(merged["host"]),
            platform=platform,
            series=_normalize_series(platform, merged["platform"], merged.get("series"), where),
            port=_port(merged.get("port", 22), where),
            site=str(merged.get("site", "")),
            role=str(merged.get("role", "")),
            tags=[str(t) for t in tags],
            credential=str(merged.get("credential", "default")),
            jump_host=_jump(merged.get("jump_host"), where),
            vars={k: v for k, v in merged.items() if k not in _DEVICE_FIELDS},
        ))
    return devices


def normalize_tag(tag: str) -> str:
    """Grafia padrão de uma tag: minúsculas, espaço/'_'/'.' viram '-' (Regiao_Sul → regiao-sul).

    Também é a chave usada para achar grafias parecidas (check-config) e no tag-rename."""
    import re
    return re.sub(r"[\s_.\-]+", "-", str(tag).strip().lower()).strip("-")


def _match(value: str, wanted: Iterable[str] | None) -> bool:
    wanted = [w.lower() for w in (wanted or [])]
    return not wanted or value.lower() in wanted


def filter_devices(devices: list[Device], names=None, sites=None, roles=None, tags=None,
                   platforms=None, credentials=None) -> list[Device]:
    wanted = [resolve_platform(p) for p in (platforms or [])]
    tags_l = [t.lower() for t in (tags or [])]
    out = []
    for d in devices:
        if not _match(d.name, names) or not _match(d.site, sites) or not _match(d.role, roles) \
                or not _match(d.credential, credentials):
            continue
        if wanted and not any(d.platform == p and (not s or d.series == s) for p, s in wanted):
            continue
        if tags_l and not set(tags_l) & {t.lower() for t in d.tags}:
            continue
        out.append(d)
    return out
