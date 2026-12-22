"""Parsers de SR-TE policies e EVPN.

SR-TE
  - Cisco IOS-XR `show segment-routing traffic-eng policy` ("Color: 10, End-point: X" + "Name:")
  - Cisco IOS-XE `show segment-routing traffic-eng policy all` ("Name: X (Color: 10 End-point: Y)")
  - Huawei NE `display sr-te policy` (blocos "PolicyName : X" / "Policy State : Up")  [a validar]
  - Junos `show spring-traffic-engineering lsp` (tabela To / State / LSPname)            [a validar]
  Estado: "Admin: up, Operational: up for 1w2d"; candidate path ativo vs. maior preferência.
EVPN
  - Junos `show evpn instance extensive` ("Instance: X", "Number of local interfaces: N (M up)")
  - Huawei/Cisco: sessões BGP EVPN (plano de controle) via parsers do módulo BGP
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ...core.models import Severity
from ...core.utils import looks_like_ip, parse_duration
from ..bgp.parsers import parse_cisco_summary, parse_huawei_peers
from .parsers import _Flaggable
from ...core.i18n import msg as _


# =========================================================================== SR-TE
@dataclass
class SrtePolicy(_Flaggable):
    name: str
    color: str = ""
    endpoint: str = ""
    admin: str = ""                 # UP / DOWN
    state: str = "DOWN"             # UP / DOWN
    state_raw: str = ""
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    active_preference: int | None = None
    best_preference: int | None = None
    flaps: int | None = None
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state == "UP"

    @property
    def key(self) -> str:
        return self.name or f"c{self.color}-{self.endpoint}"


_ST = re.compile(r"Admin:\s*(\w+),?\s+Operational:\s*(\w+)(?:\s+for\s+(\S+))?", re.I)
_PREF = re.compile(r"^\s*Preference:?\s*(\d+)", re.I)


def parse_cisco_srte(output: str) -> list[SrtePolicy]:
    out: list[SrtePolicy] = []
    cur: SrtePolicy | None = None
    last_pref: int | None = None
    for line in output.splitlines():
        m_xe = re.match(r"^\s*Name:\s*(\S+)\s*\(Color:\s*(\d+)\s+End-point:\s*(\S+?)\)", line, re.I)
        m_xr = re.match(r"^\s*Color:\s*(\d+),\s*End-point:\s*(\S+)", line, re.I)
        if m_xe:
            cur = SrtePolicy(name=m_xe.group(1), color=m_xe.group(2), endpoint=m_xe.group(3))
            out.append(cur)
            last_pref = None
            continue
        if m_xr:
            cur = SrtePolicy(name="", color=m_xr.group(1), endpoint=m_xr.group(2))
            out.append(cur)
            last_pref = None
            continue
        if not cur:
            continue
        if not cur.name and (m := re.match(r"^\s*Name:\s*(\S+)\s*$", line)):
            cur.name = m.group(1)
        if m := _ST.search(line):
            cur.admin = m.group(1).upper()
            cur.state_raw = m.group(2)
            cur.state = "UP" if m.group(2).lower() == "up" else "DOWN"
            if m.group(3):
                cur.uptime_raw = m.group(3)
                cur.uptime_seconds = parse_duration(m.group(3)) if cur.state == "UP" else None
        if m := _PREF.match(line):
            last_pref = int(m.group(1))
            cur.best_preference = max(cur.best_preference or 0, last_pref)
        if "(active)" in line.lower() and last_pref is not None and cur.active_preference is None:
            cur.active_preference = last_pref
    return out


def parse_huawei_srte(output: str) -> list[SrtePolicy]:
    out: list[SrtePolicy] = []
    cur: SrtePolicy | None = None
    for line in output.splitlines():
        for key, val in re.findall(r"([A-Za-z][A-Za-z -]*?)\s*:\s*(\S+)", line):
            k = key.strip().lower()
            if k in ("policyname", "policy name"):
                cur = SrtePolicy(name=val)
                out.append(cur)
            elif cur is None:
                continue
            elif k == "endpoint":
                cur.endpoint = val
            elif k == "color":
                cur.color = val
            elif k == "policy state":
                cur.state_raw, cur.state = val, ("UP" if val.lower() == "up" else "DOWN")
            elif k == "admin state":
                cur.admin = val.upper()
            elif k in ("candidate-path preference", "preference"):
                if val.isdigit():
                    cur.best_preference = max(cur.best_preference or 0, int(val))
    return out


def parse_junos_srte(output: str) -> list[SrtePolicy]:
    out = []
    for line in output.splitlines():
        tokens = line.split()
        if len(tokens) < 3:
            continue
        m = re.match(r"^(\d+\.\d+\.\d+\.\d+)(?:-(\d+)<c>)?$", tokens[0])
        if not m or tokens[1].lower() not in {"up", "dn", "down"}:
            continue
        out.append(SrtePolicy(name=tokens[2], endpoint=m.group(1), color=m.group(2) or "",
                              state="UP" if tokens[1].lower() == "up" else "DOWN", state_raw=tokens[1]))
    return out


def parse_srte(platform: str, output: str) -> list[SrtePolicy]:
    if re.search(r"Admin:\s*\w+,?\s+Operational:", output, re.I):
        return parse_cisco_srte(output)
    if re.search(r"Policy\s*Name\s*:", output, re.I):
        return parse_huawei_srte(output)
    return parse_junos_srte(output)


# =========================================================================== EVPN
@dataclass
class EvpnItem(_Flaggable):
    name: str
    kind: str                       # instance | bgp
    state: str = "UP"               # UP / DOWN / DEGRADED
    state_raw: str = ""
    intf_total: int | None = None
    intf_up: int | None = None
    irb_total: int | None = None
    irb_up: int | None = None
    macs_local: int | None = None
    macs_remote: int | None = None
    down_interfaces: list[str] = field(default_factory=list)
    uptime_seconds: int | None = None
    flaps: int | None = None
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state != "DOWN"


def parse_junos_evpn_instance(output: str) -> list[EvpnItem]:
    out: list[EvpnItem] = []
    cur: EvpnItem | None = None
    section = ""
    for line in output.splitlines():
        if m := re.match(r"^\s*Instance:\s*(\S+)", line):
            cur = EvpnItem(name=m.group(1), kind="instance")
            out.append(cur)
            section = ""
            continue
        if not cur:
            continue
        if m := re.search(r"Total MAC addresses:\s*(\d+)\s+(\d+)", line):
            cur.macs_local, cur.macs_remote = int(m.group(1)), int(m.group(2))
        elif m := re.search(r"Number of local interfaces:\s*(\d+)\s*\((\d+) up\)", line):
            cur.intf_total, cur.intf_up = int(m.group(1)), int(m.group(2))
            section = "local"
        elif m := re.search(r"Number of IRB interfaces:\s*(\d+)\s*\((\d+) up\)", line):
            cur.irb_total, cur.irb_up = int(m.group(1)), int(m.group(2))
            section = "irb"
        elif re.search(r"Number of (bridge domains|protect interfaces|neighbors)", line):
            section = ""
        elif section == "local":
            tokens = line.split()
            if len(tokens) >= 3 and re.match(r"^[a-z][\w\-/]*\.\d+$", tokens[0]) and ":" in tokens[1] \
                    and tokens[-1].lower() != "up":
                cur.down_interfaces.append(tokens[0])
    for i in out:
        total = (i.intf_total or 0) + (i.irb_total or 0)
        up = (i.intf_up or 0) + (i.irb_up or 0)
        if total and up == 0:
            i.state, i.state_raw = "DOWN", f"0/{total} interfaces up"
        elif total and up < total:
            i.state, i.state_raw = "DEGRADED", f"{up}/{total} interfaces up"
        else:
            i.state_raw = _("{up}/{total} interfaces up", up=up, total=total) if total else _("sem interfaces locais")
    return out


def parse_bgp_evpn_peers(platform: str, output: str) -> list[EvpnItem]:
    """Sessões BGP EVPN (plano de controle) a partir de `display bgp evpn peer` / `show bgp l2vpn evpn summary`."""
    if platform == "huawei":
        peers, _unused = parse_huawei_peers(output, "evpn")
    else:
        peers, _unused = parse_cisco_summary(output)
    return [EvpnItem(name=p.address, kind="bgp", state="UP" if p.established else "DOWN", state_raw=p.state,
                     uptime_seconds=p.uptime_seconds) for p in peers if not p.admin_down]


def parse_evpn(platform: str, output: str) -> list[EvpnItem]:
    if re.search(r"^\s*Instance:\s*\S+", output, re.M):
        return parse_junos_evpn_instance(output)
    return parse_bgp_evpn_peers(platform, output)


def looks_like_ip_token(t: str) -> bool:  # reexport p/ testes
    return looks_like_ip(t)
