"""Descoberta de peers BGP e gravação automática em expected_peers do devices.yaml.

Regra de status:
  - disabled: sessão sem conexão (fora de Established) há mais de N dias (padrão 30)
  - enabled:  todos os demais (inclusive sessões down há menos tempo ou com tempo desconhecido)
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ...core.utils import format_duration, normalize_ip
from .parsers import BgpPeer
from ...core.i18n import msg as _

DISCOVER_AFIS = ("ipv4", "ipv6", "vpnv4", "vpnv6")
UNKNOWN_AFI = "—"  # Juniper: peer down não informa a RIB


@dataclass
class DiscoveredPeer:
    address: str
    vrf: str
    remote_as: str
    description: str = ""
    afis: list[str] = field(default_factory=list)
    established: bool = False
    state: str = ""
    down_seconds: int | None = None
    status: str = "enabled"
    reason: str = ""


def discover(peers: list[BgpPeer], disable_after_days: int = 30) -> list[DiscoveredPeer]:
    """Agrupa as linhas por (endereço, VRF) e aplica a regra enabled/disabled."""
    groups: dict[tuple[str, str], DiscoveredPeer] = {}
    for p in peers:
        if p.afi not in DISCOVER_AFIS and p.afi != UNKNOWN_AFI:
            continue  # evpn, labeled-unicast, l2vpn... fora do escopo
        key = (normalize_ip(p.address), p.vrf or "default")
        d = groups.get(key)
        if d is None:
            d = groups[key] = DiscoveredPeer(address=key[0], vrf=key[1], remote_as=p.remote_as, state=p.state)
        if p.afi != UNKNOWN_AFI and p.afi not in d.afis:
            d.afis.append(p.afi)
        if not d.description and p.description:
            d.description = p.description
        if p.established:
            d.established, d.state = True, p.state
        elif not d.established:
            d.state = p.state
            # várias AFs down: usa o menor tempo (mudança de estado mais recente) = conservador
            if p.uptime_seconds is not None:
                d.down_seconds = p.uptime_seconds if d.down_seconds is None else min(d.down_seconds, p.uptime_seconds)

    limit = disable_after_days * 86_400
    for d in groups.values():
        d.afis.sort(key=lambda a: DISCOVER_AFIS.index(a))
        if d.established:
            d.status, d.reason = "enabled", "Established"
        elif d.down_seconds is None:
            d.status, d.reason = "enabled", _("{state}, tempo down desconhecido", state=d.state)
        elif d.down_seconds > limit:
            d.status, d.reason = "disabled", _("{state} há {t}", state=d.state, t=format_duration(d.down_seconds))
        else:
            d.status, d.reason = "enabled", _("{state} há {t}", state=d.state, t=format_duration(d.down_seconds))
    return sorted(groups.values(), key=lambda d: (d.vrf != "default", d.vrf, _ip_key(d.address)))


def _ip_key(address: str) -> tuple[int, int, str]:
    try:
        ip = ipaddress.ip_address(address)
        return ip.version, int(ip), ""
    except ValueError:
        return 9, 0, address


# --------------------------------------------------------------------------- escrita no YAML
@dataclass
class MergeReport:
    device: str
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    status_changed: list[str] = field(default_factory=list)
    pinned: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)


def _yaml():
    from ruamel.yaml import YAML

    y = YAML()  # round-trip: preserva comentários, ordem e formatação
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 200
    return y


def _label(address: str, vrf: str | None) -> str:
    return address if not vrf or vrf == "default" else f"{address} (vrf {vrf})"


def _build_entry(d: DiscoveredPeer, today: str):
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    e = CommentedMap()
    e["address"] = d.address
    if d.vrf != "default":
        e["vrf"] = d.vrf
    e["remote_as"] = int(d.remote_as) if d.remote_as.isdigit() else d.remote_as
    if d.description:
        e["description"] = d.description
    if d.afis:
        afi = CommentedSeq(d.afis)
        afi.fa.set_flow_style()
        e["afi"] = afi
    e["status"] = d.status
    e["discovery"] = f"{d.reason} ({today})"
    return e


def _update_entry(entry, d: DiscoveredPeer, today: str, report: MergeReport) -> None:
    from ruamel.yaml.comments import CommentedSeq

    label = _label(d.address, d.vrf)
    entry["remote_as"] = int(d.remote_as) if d.remote_as.isdigit() else d.remote_as
    if d.description and not entry.get("description"):
        entry["description"] = d.description
    if d.afis:
        current = entry.get("afi")
        current = [current] if isinstance(current, str) else list(current or [])
        merged = sorted(set(current) | set(d.afis),
                        key=lambda a: DISCOVER_AFIS.index(a) if a in DISCOVER_AFIS else 99)
        afi = CommentedSeq(merged)
        afi.fa.set_flow_style()
        entry["afi"] = afi
    if entry.get("pin_status"):
        report.pinned.append(label)
    elif entry.get("status") != d.status:
        report.status_changed.append(f"{label}: {entry.get('status', '—')} → {d.status}")
        entry["status"] = d.status
    entry["discovery"] = f"{d.reason} ({today})"
    report.updated.append(label)


def merge_device(device_node, discovered: list[DiscoveredPeer], today: str) -> MergeReport:
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    report = MergeReport(device=str(device_node.get("name")))
    bgp = device_node.get("bgp")
    if bgp is None:
        bgp = device_node["bgp"] = CommentedMap()
    peers = bgp.get("expected_peers")
    if peers is None:
        peers = bgp["expected_peers"] = CommentedSeq()

    index: dict[tuple[str, str], int] = {}
    for i, item in enumerate(list(peers)):
        if isinstance(item, str):  # forma curta "- 10.0.0.1" vira mapa
            peers[i] = item = CommentedMap(address=item)
        index[(normalize_ip(str(item["address"])), str(item.get("vrf") or "default"))] = i

    seen: set[tuple[str, str]] = set()
    for d in discovered:
        key = (d.address, d.vrf)
        seen.add(key)
        if key in index:
            _update_entry(peers[index[key]], d, today, report)
        else:
            peers.append(_build_entry(d, today))
            report.added.append(f"{_label(d.address, d.vrf)} [{d.status}]")

    for key in index:
        if key not in seen:
            report.not_found.append(_label(*key))
    return report


def update_inventory(path: Path, results: dict[str, list[DiscoveredPeer]], backup: bool = True,
                     dry_run: bool = False) -> tuple[list[MergeReport], Path | None, str]:
    """Aplica a descoberta no arquivo. Retorna (relatórios, caminho do backup, YAML resultante)."""
    from contextlib import nullcontext

    from ...core.filelock import locked
    with nullcontext() if dry_run else locked(path):
        return _update_inventory(path, results, backup, dry_run)


def _update_inventory(path: Path, results: dict[str, list[DiscoveredPeer]], backup: bool,
                      dry_run: bool) -> tuple[list[MergeReport], Path | None, str]:
    import io

    y = _yaml()
    with path.open(encoding="utf-8") as fh:
        data = y.load(fh)
    devices = {str(d.get("name")): d for d in data.get("devices") or []}
    today = datetime.now().strftime("%Y-%m-%d")
    reports = []
    for name, discovered in results.items():
        if name not in devices:
            raise KeyError(_("Equipamento '{v}' não existe em {path}", v=name, path=path))
        reports.append(merge_device(devices[name], discovered, today))

    buf = io.StringIO()
    y.dump(data, buf)
    text = buf.getvalue()
    if dry_run:
        return reports, None, text

    backup_path = None
    if backup:
        backup_path = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
        shutil.copy2(path, backup_path)
    mode = path.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".devices-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:  # escrita atômica: nunca deixa o arquivo pela metade
        fh.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return reports, backup_path, text


def render_snippet(name: str, discovered: list[DiscoveredPeer]) -> str:
    """YAML do bloco bgp de um equipamento (usado em --demo / pré-visualização)."""
    import io

    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    today = datetime.now().strftime("%Y-%m-%d")
    node = CommentedMap(name=name)
    node["bgp"] = CommentedMap(expected_peers=CommentedSeq(_build_entry(d, today) for d in discovered))
    buf = io.StringIO()
    _yaml().dump([node], buf)
    return buf.getvalue()
