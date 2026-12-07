"""Parsers de RSVP-TE (túneis/LSPs de cabeceira) e SR-MPLS (prefix-SIDs na tabela de rótulos)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ...core.models import Severity
from ...core.utils import looks_like_ip, parse_duration
from .common import xml_root, xt
from .parsers import _Flaggable


@dataclass
class TeLsp(_Flaggable):
    name: str
    state: str                      # UP / DOWN / ADMINDOWN
    state_raw: str = ""
    destination: str = ""
    active_path: str = ""
    on_secondary: bool = False      # primário indisponível: usando secundário/hot-standby
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    flaps: int | None = None
    description: str = ""
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state == "UP"


def _te_state(raw: str) -> str:
    s = raw.strip().lower()
    if "admin" in s:
        return "ADMINDOWN"
    if s in {"up", "up/up", "enabled"} or s.endswith("is up"):
        return "UP"
    return "DOWN"


# --------------------------------------------------------------------------- Huawei
def parse_huawei_te(output: str) -> list[TeLsp]:
    """`display mpls te tunnel-interface` (blocos "Tunnel Name : ...")."""
    out: list[TeLsp] = []
    cur: TeLsp | None = None
    for line in output.splitlines():
        if m := re.match(r"^\s*Tunnel Name\s*:\s*(\S+)", line, re.I):
            cur = TeLsp(name=m.group(1), state="")
            out.append(cur)
            continue
        if not cur:
            continue
        if m := re.search(r"Egress LSR ID\s*:\s*(\S+)", line, re.I):
            cur.destination = m.group(1)
        if m := re.search(r"Oper State\s*:\s*(\S+)", line, re.I):
            cur.state_raw = m.group(1)
            cur.state = _te_state(m.group(1))
        if (m := re.search(r"Admin State\s*:\s*(\S+)", line, re.I)) and m.group(1).lower() == "down":
            cur.state, cur.state_raw = "ADMINDOWN", "admin down"
        if (m := re.search(r"Tunnel State Desc\s*:\s*(.+?)\s*$", line, re.I)) and not cur.state:
            cur.state_raw = m.group(1)
            cur.state = _te_state(m.group(1))
        if m := re.search(r"Active LSP\s*:\s*(.+?)\s*$", line, re.I):
            cur.active_path = m.group(1)
            cur.on_secondary = bool(re.search(r"hot-standby|ordinary|best-effort|backup", m.group(1), re.I))
    for t in out:
        t.state = t.state or "DOWN"
    return out


# --------------------------------------------------------------------------- Juniper
def parse_juniper_te_xml(output: str) -> list[TeLsp]:
    """`show mpls lsp ingress | display xml`."""
    root = xml_root(output)
    out = []
    for lsp in root.iter("mpls-lsp"):
        state = xt(lsp, "lsp-state")
        active = xt(lsp, "active-path")
        primary = lsp.find("is-primary") is not None
        t = TeLsp(name=xt(lsp, "name"), state=_te_state(state), state_raw=state,
                  destination=xt(lsp, "destination-address"), active_path=active)
        t.on_secondary = t.is_up and bool(active) and active not in {"(primary)", "-"} and not primary
        out.append(t)
    return out


# --------------------------------------------------------------------------- Cisco
_STATE_PROT = re.compile(r"^(up|down|admin-down)/(up|down)$", re.I)


def parse_cisco_te_brief(output: str) -> list[TeLsp]:
    """IOS/XE/NX-OS (`TUNNEL NAME DESTINATION UP IF DOWN IF STATE/PROT`, só cabeceiras)
    e IOS-XR (`TUNNEL NAME DESTINATION STATUS STATE`)."""
    out = []
    for line in output.splitlines():
        tokens = line.split()
        if len(tokens) < 3 or "=" in line:
            continue
        ip_idx = next((i for i, t in enumerate(tokens) if looks_like_ip(t)), None)
        if ip_idx is None or ip_idx == 0:
            continue
        name = tokens[ip_idx - 1]
        rest = tokens[ip_idx + 1:]
        sp = next((t for t in rest if _STATE_PROT.match(t)), None)
        if sp:                                    # IOS/XE/NX-OS
            if len(rest) >= 1 and rest[0] != "-":  # UP IF preenchida = midpoint/tail, não é cabeceira
                continue
            admin, oper = sp.lower().split("/")
            state = "ADMINDOWN" if admin == "admin-down" else ("UP" if admin == "up" and oper == "up" else "DOWN")
            out.append(TeLsp(name=name, destination=tokens[ip_idx], state=state, state_raw=sp))
        elif len(rest) >= 2 and all(t.lower() in {"up", "down", "admin-down", "recovering"} for t in rest[:2]):
            status, st = rest[0].lower(), rest[1].lower()   # IOS-XR
            state = "ADMINDOWN" if "admin" in status else ("UP" if st == "up" else "DOWN")
            out.append(TeLsp(name=name, destination=tokens[ip_idx], state=state, state_raw=f"{status}/{st}"))
    return out


def parse_table_te(output: str) -> list[TeLsp]:
    """Genérico (Extreme EXOS `show mpls rsvp-te lsp`, Datacom): nome + destino + estado."""
    out = []
    states = {"up", "down", "enabled", "disabled", "admin-down"}
    for line in output.splitlines():
        tokens = line.split()
        ip = next((t for t in tokens if looks_like_ip(t)), None)
        st = next((t for t in tokens if t.lower() in states), None)
        if not ip or not st or looks_like_ip(tokens[0]):
            continue
        up = next((t for t in tokens if re.match(r"^\d+[ywdhms]", t)), "")
        out.append(TeLsp(name=tokens[0], destination=ip, state=_te_state(st), state_raw=st,
                         uptime_raw=up, uptime_seconds=parse_duration(up) if up else None))
    return out


def parse_te(platform: str, output: str) -> list[TeLsp]:
    if "<rpc-reply" in output:
        return parse_juniper_te_xml(output)
    if re.search(r"^\s*Tunnel Name\s*:", output, re.M | re.I):
        return parse_huawei_te(output)
    if re.search(r"TUNNEL NAME", output):
        return parse_cisco_te_brief(output)
    return parse_table_te(output)


# =========================================================================== SR-MPLS
@dataclass
class SrPrefix:
    prefix: str
    label: int | None = None
    source: str = ""


_PREFIX = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})\b")
_JUNOS_SR_LINE = re.compile(r"^(\S+/\d+)\s+.*\[(L-ISIS|L-OSPF|SPRING-TE|L-OSPF3)/", re.I)


def parse_sr(platform: str, output: str, srgb: tuple[int, int] = (16000, 23999)) -> list[SrPrefix]:
    """Prefixos com SID na tabela de rótulos.

    - Junos (`show route table inet.3`): rotas L-ISIS/L-OSPF (protocolos SR); rótulo do 'Push N'.
    - Demais (Huawei `display segment-routing prefix mpls forwarding`, IOS-XR
      `show isis segment-routing label table`, IOS-XE `show mpls forwarding-table`):
      linha com prefixo + rótulo dentro do SRGB (descarta rótulos LDP/dinâmicos).
    """
    found: dict[str, SrPrefix] = {}
    if re.search(r"\[(L-ISIS|L-OSPF|SPRING-TE)/", output, re.I):
        cur: SrPrefix | None = None
        for line in output.splitlines():
            if m := _JUNOS_SR_LINE.match(line):
                cur = found.setdefault(m.group(1), SrPrefix(m.group(1), source=m.group(2).upper()))
            elif re.match(r"^\S+/\d+", line):
                cur = None
            elif cur and (p := re.search(r"Push (\d+)", line)) and cur.label is None:
                cur.label = int(p.group(1))
        return list(found.values())
    lo, hi = srgb
    for line in output.splitlines():
        prefixes = _PREFIX.findall(line)
        labels = [int(t) for t in re.findall(r"\b(\d{4,7})\b", line) if lo <= int(t) <= hi]
        if prefixes and labels:
            found.setdefault(prefixes[0], SrPrefix(prefixes[0], labels[0]))
    return list(found.values())
