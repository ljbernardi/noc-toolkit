"""Parsers de IGP (OSPFv2, OSPFv3, IS-IS) e LDP (sessões e adjacências).

Formatos reconhecidos automaticamente pela própria saída:
  IGP
    - XML Junos: ospf-neighbor / ospf3-neighbor / isis-adjacency
    - Blocos Huawei `display ospf peer` ("Router ID: ... State: ...")
    - Blocos "Neighbor X[, interface address Y]" (Cisco IOS/XE/XR/NX-OS e Extreme EXOS, v2 e v3)
    - Tabelas com cabeçalho (Huawei `display ospfv3 peer` / `display isis peer`, Cisco/EXOS sem detail,
      IOS-XR/NX-OS `show isis adjacency`, IOS `show clns neighbors detail`, Datacom DmOS)
  LDP
    - Huawei `display mpls ldp session` / `display mpls ldp adjacency`
    - XML Junos `show ldp session` / `show ldp neighbor`
    - Blocos "Peer LDP Ident(ifier)" (Cisco IOS/XE/XR e Datacom), com fontes de descoberta (interfaces)
    - Tabelas com identificador a.b.c.d:n (Extreme EXOS `show mpls ldp peer` e fallback)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ...core.models import Severity
from ...core.utils import looks_like_ip, parse_duration
from .common import (DURATION_TOKEN, ParseError, looks_like_iface, xml_root, xml_seconds,  # noqa: F401
                     xt)

OSPF_STATES = {"FULL", "2WAY", "INIT", "EXSTART", "EXCHANGE", "LOADING", "DOWN", "ATTEMPT"}
ISIS_STATES = {"UP", "INIT", "INITIALIZING", "DOWN", "FAILED"}
LDP_OPERATIONAL = {"OPERATIONAL", "OPER", "OPR"}
LDP_STATES = LDP_OPERATIONAL | {"INITIALIZED", "NONEXISTENT", "OPENSENT", "OPENREC", "OPENRECV",
                                "NONEXIST", "CLOSED", "DOWN"}


def norm_ospf_state(raw: str) -> str:
    """'FULL/DR' -> FULL · '2-Way' -> 2WAY · 'ExStart' -> EXSTART · 'INIT,38' -> INIT · 'Up' -> UP."""
    head = re.split(r"[/,\s]", raw.strip(), maxsplit=1)[0]
    return re.sub(r"[^A-Za-z0-9]", "", head).upper()


def norm_ldp_state(raw: str) -> str:
    s = re.sub(r"[^A-Za-z]", "", raw).upper()
    return "OPERATIONAL" if s in LDP_OPERATIONAL else s


class _Flaggable:
    severity: Severity
    issues: list

    def flag(self, severity: Severity, message: str) -> None:
        self.issues.append((severity, message))
        self.severity = max(self.severity, severity)


@dataclass
class OspfNeighbor(_Flaggable):
    """Adjacência de IGP. Apesar do nome (compatibilidade), cobre OSPFv2, OSPFv3 e IS-IS."""
    router_id: str                  # router-id (OSPF) ou system-id/hostname (IS-IS)
    state: str                      # normalizado: FULL, 2WAY, INIT... / UP, INIT, DOWN (IS-IS)
    state_raw: str = ""
    address: str = ""
    interface: str = ""
    area: str = ""                  # área OSPF ou nível IS-IS (L1/L2/L12)
    role: str = ""                  # DR / BDR / DROTHER
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    description: str = ""
    protocol: str = "ospf"          # ospf | ospfv3 | isis
    flaps: int | None = None
    ldp_peer: bool | None = None    # sessão LDP com o mesmo router-id (OSPFv2)
    ldp_adjacency: bool | None = None  # adjacência LDP na mesma interface
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def full(self) -> bool:
        return self.state == ("UP" if self.protocol == "isis" else "FULL")

    @property
    def is_up(self) -> bool:
        return self.full


@dataclass
class LdpSession(_Flaggable):
    peer: str                       # LSR-ID do vizinho (sem ':0')
    state: str
    state_raw: str = ""
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    interfaces: list[str] = field(default_factory=list)
    description: str = ""
    flaps: int | None = None
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def operational(self) -> bool:
        return self.state == "OPERATIONAL"

    @property
    def is_up(self) -> bool:
        return self.operational


@dataclass
class LdpAdjacency:
    peer: str                       # LSR-ID
    interface: str
    address: str = ""


def _strip_label_space(ident: str) -> str:
    return ident.split(":")[0] if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", ident) else ident


# =========================================================================== OSPF (blocos)
_HW_RID = re.compile(r"OSPF Process \S+ with Router ID (\S+)", re.I)
_HW_AREA = re.compile(r"Area (\S+) interface (\S+?)\((\S+?)\)'s neighbors", re.I)
_HW_NBR = re.compile(r"Router ID:\s*(\S+)\s+Address:\s*(\S+)", re.I | re.M)
_HW_STATE = re.compile(r"^\s*State:\s*(\S+)", re.I)
_UP_FOR = re.compile(r"Neighbor is up for\s+(.+?)\s*$", re.I)


def parse_huawei_ospf(output: str) -> tuple[list[OspfNeighbor], dict[str, str]]:
    meta: dict[str, str] = {}
    nbrs: list[OspfNeighbor] = []
    area = iface = ""
    cur: OspfNeighbor | None = None
    for line in output.splitlines():
        if m := _HW_RID.search(line):
            meta.setdefault("router_id", m.group(1))
        elif m := _HW_AREA.search(line):
            area, iface = m.group(1), m.group(3)
        elif m := _HW_NBR.search(line):
            cur = OspfNeighbor(router_id=m.group(1), address=m.group(2), state="", area=area, interface=iface)
            nbrs.append(cur)
        elif cur and (m := _HW_STATE.match(line)):
            cur.state_raw = m.group(1)
            cur.state = norm_ospf_state(m.group(1))
        elif cur and (m := _UP_FOR.search(line)):
            cur.uptime_raw = m.group(1)
            cur.uptime_seconds = parse_duration(m.group(1))
    return nbrs, meta


_DET_START = re.compile(r"^\s*Neighbor\s+(\d+\.\d+\.\d+\.\d+)(?:,\s+interface address\s+(\S+))?\s*$", re.I | re.M)
_DET_AREA = re.compile(r"\barea\s+(\S+?)\s+via interface\s+(\S+)", re.I)
_DET_STATE = re.compile(r"State is\s+([A-Za-z0-9-]+)", re.I)
_DET_ROLE = re.compile(r"State is\s+[A-Za-z0-9-]+/(\w+)", re.I)
_DET_LAST = re.compile(r"last (?:state )?change\s+(\S+?),?\s*$", re.I)
_DET_LL = re.compile(r"link-local address\s+(\S+)", re.I)


def parse_detail_ospf(output: str, protocol: str = "ospf") -> tuple[list[OspfNeighbor], dict[str, str]]:
    """Cisco IOS/XE/XR/NX-OS e Extreme EXOS (`... neighbor detail`, OSPFv2 e OSPFv3)."""
    nbrs: list[OspfNeighbor] = []
    meta: dict[str, str] = {}
    cur: OspfNeighbor | None = None
    for line in output.splitlines():
        if m := re.search(r"Router ID\s+(\d+\.\d+\.\d+\.\d+)", line):
            meta.setdefault("router_id", m.group(1))
        if m := _DET_START.match(line):
            cur = OspfNeighbor(router_id=m.group(1), address=(m.group(2) or "").rstrip(","), state="",
                               protocol=protocol)
            nbrs.append(cur)
            continue
        if not cur:
            continue
        if m := _DET_AREA.search(line):
            cur.area, cur.interface = m.group(1).rstrip(","), m.group(2).rstrip(",")
        if (m := _DET_LL.search(line)) and not cur.address:
            cur.address = m.group(1).rstrip(",")
        if m := _DET_STATE.search(line):
            cur.state_raw = m.group(1)
            cur.state = norm_ospf_state(m.group(1))
            if r := _DET_ROLE.search(line):
                cur.role = r.group(1).upper()
            if (last := _DET_LAST.search(line)) and cur.uptime_seconds is None:
                cur.uptime_raw = last.group(1)
                cur.uptime_seconds = parse_duration(last.group(1))
        if m := _UP_FOR.search(line):
            cur.uptime_raw = m.group(1)
            cur.uptime_seconds = parse_duration(m.group(1))
    return nbrs, meta


def parse_juniper_ospf_xml(output: str, protocol: str = "ospf") -> tuple[list[OspfNeighbor], dict[str, str]]:
    root = xml_root(output)
    nbrs = []
    for n in root.iter():
        if n.tag not in ("ospf-neighbor", "ospf3-neighbor"):
            continue
        raw, sec = xml_seconds(n, "neighbor-adjacency-time", "neighbor-up-time")
        state = xt(n, "ospf-neighbor-state", "ospf3-neighbor-state")
        nbrs.append(OspfNeighbor(
            router_id=xt(n, "neighbor-id"), address=xt(n, "neighbor-address"),
            interface=xt(n, "interface-name"), area=xt(n, "ospf-area", "ospf3-area"),
            state=norm_ospf_state(state), state_raw=state, uptime_raw=raw, uptime_seconds=sec,
            protocol="ospfv3" if n.tag == "ospf3-neighbor" else protocol,
        ))
    return nbrs, {}


def parse_table_ospf(output: str, protocol: str = "ospf") -> tuple[list[OspfNeighbor], dict[str, str]]:
    """Tabela genérica (Huawei `display ospfv3 peer`, Datacom, Cisco/EXOS sem 'detail'...).

    Linha válida: começa com o router-id do vizinho e contém um estado OSPF conhecido.
    Uptime só é lido quando o cabeçalho tem coluna 'Up' (ex.: 'Up Time', 'Uptime', 'Up/Dead').
    """
    nbrs: list[OspfNeighbor] = []
    header = ""
    for line in output.splitlines():
        low = line.lower()
        if "state" in low and ("neighbor" in low or re.search(r"\bid\b", low) or "router" in low):
            header = low
            continue
        tokens = line.split()
        if len(tokens) < 2 or not looks_like_ip(tokens[0]):
            continue
        state_idx = next((i for i, t in enumerate(tokens[1:], 1) if norm_ospf_state(t) in OSPF_STATES), None)
        if state_idx is None:
            continue
        state_tok = tokens[state_idx]
        role = ""
        if "/" in state_tok:
            role = state_tok.split("/", 1)[1].strip("-").upper()
        elif state_idx + 1 < len(tokens) and tokens[state_idx + 1].startswith("/"):
            role = tokens[state_idx + 1].strip("/").upper()   # EXOS: "FULL      /BDR"
        rest = tokens[state_idx + 1:]
        ips = [t for t in rest if looks_like_ip(t)]
        durations = [t.split("/")[0] for t in rest if DURATION_TOKEN.match(t.split("/")[0])]
        uptime_raw = ""
        if header and re.search(r"\bup", header) and durations:
            up_pos, dead_pos = header.find("up"), header.find("dead")
            uptime_raw = durations[0] if dead_pos == -1 or up_pos < dead_pos else (durations[1:2] or [""])[0]
        tail = [t for t in rest if not looks_like_ip(t) and not DURATION_TOKEN.match(t.split("/")[0])
                and not t.startswith("/") and not t.isdigit() and t.lower() not in {"none", "active", "-"}]
        nbrs.append(OspfNeighbor(
            router_id=tokens[0], state=norm_ospf_state(state_tok), state_raw=state_tok, role=role,
            address=ips[0] if ips else "", interface=tail[-1] if tail else "", protocol=protocol,
            uptime_raw=uptime_raw, uptime_seconds=parse_duration(uptime_raw) if uptime_raw else None,
        ))
    return nbrs, {}


def parse_ospf(platform: str, output: str, protocol: str = "ospf") -> tuple[list[OspfNeighbor], dict[str, str]]:
    if "<rpc-reply" in output:
        return parse_juniper_ospf_xml(output, protocol)
    if _HW_NBR.search(output):
        n, m = parse_huawei_ospf(output)
        for x in n:
            x.protocol = protocol
        return n, m
    if _DET_START.search(output):
        return parse_detail_ospf(output, protocol)
    return parse_table_ospf(output, protocol)


# =========================================================================== IS-IS
_LEVEL = re.compile(r"^(L1|L2|L12|L1L2|L1/L2|Level-?[12]|Level-1-2)$", re.I)


def parse_juniper_isis_xml(output: str) -> list[OspfNeighbor]:
    root = xml_root(output)
    out = []
    for a in root.iter("isis-adjacency"):
        state = xt(a, "adjacency-state")
        raw, sec = xml_seconds(a, contains=("up-time", "transition-time", "last-transition"))
        lvl = xt(a, "level")
        out.append(OspfNeighbor(
            router_id=xt(a, "system-name"), interface=xt(a, "interface-name"), state=norm_ospf_state(state),
            state_raw=state, area=f"L{lvl}" if lvl.isdigit() else lvl, address=xt(a, "ip-address"),
            uptime_raw=raw, uptime_seconds=sec, protocol="isis",
        ))
    return out


def parse_table_isis(output: str) -> list[OspfNeighbor]:
    """Tabelas IS-IS (Huawei, IOS clns detail, IOS-XR, NX-OS, EXOS, Datacom).

    Linha válida: contém um estado IS-IS conhecido (Up/Init/Down...). A ordem System/Interface
    vem do cabeçalho. Uptime: coluna 'Changed'/'Uptime'/'Up Time' ou linha 'Uptime: X' (detail).
    """
    out: list[OspfNeighbor] = []
    header = ""
    iface_first = False
    cur: OspfNeighbor | None = None
    for line in output.splitlines():
        low = line.lower()
        if "system" in low and "state" in low:
            header = low
            iface_first = 0 <= low.find("interface") < low.find("system")
            continue
        if cur and (m := re.match(r"^\s+(?:Uptime|Up time|State Changed):\s*(\S+)", line, re.I)):
            cur.uptime_raw, cur.uptime_seconds = m.group(1), parse_duration(m.group(1))
            continue
        if cur and (m := re.match(r"^\s+IP(?:v4)? Address(?:\(es\))?:\s*(\d+\.\d+\.\d+\.\d+)", line, re.I)):
            cur.address = m.group(1)
            continue
        if not header:
            continue
        tokens = line.split()
        state_tok = next((t for t in tokens if norm_ospf_state(t) in ISIS_STATES), None)
        if len(tokens) < 3 or not state_tok or tokens[0].endswith(":"):
            continue
        if iface_first:
            iface, system = tokens[0], tokens[1]
        else:
            system = tokens[0]
            iface = next((t for t in tokens[1:] if looks_like_iface(t)), "")
        level = next((t for t in tokens if _LEVEL.match(t)), "")
        if not level and "level" in header:
            level = next((f"L{t}" for t in tokens if t in {"1", "2"}), "")
        uptime_raw = ""
        if re.search(r"changed|uptime|up time", header):
            after = tokens[tokens.index(state_tok) + 1:]
            durs = [t for t in after if DURATION_TOKEN.match(t) and not t.isdigit()]
            uptime_raw = durs[-1] if durs else ""
        ips = [t.rstrip("*") for t in tokens if looks_like_ip(t.rstrip("*"))]
        cur = OspfNeighbor(
            router_id=system, interface=iface, state=norm_ospf_state(state_tok), state_raw=state_tok,
            area=level.upper(), address=ips[0] if ips else "", protocol="isis",
            uptime_raw=uptime_raw, uptime_seconds=parse_duration(uptime_raw) if uptime_raw else None,
        )
        out.append(cur)
    return out


def parse_isis(platform: str, output: str) -> list[OspfNeighbor]:
    if "<rpc-reply" in output:
        return parse_juniper_isis_xml(output)
    return parse_table_isis(output)


# =========================================================================== LDP sessões
_HW_LDP_ROW = re.compile(
    r"^\s*\*?\s*(?P<peer>\d+\.\d+\.\d+\.\d+:\d+)\s+(?P<state>\S+)\s+\S+\s+\S+\s+(?P<age>\d+:\d+:\d+)", re.M)


def huawei_age(raw: str) -> int | None:
    """Idades LDP do Huawei são DDDD:HH:MM (dias:horas:minutos)."""
    m = re.match(r"^(\d+):(\d+):(\d+)$", raw)
    if not m:
        return parse_duration(raw)
    d, h, mi = (int(x) for x in m.groups())
    return d * 86_400 + h * 3_600 + mi * 60


def parse_huawei_ldp(output: str) -> list[LdpSession]:
    return [LdpSession(peer=_strip_label_space(m.group("peer")), state=norm_ldp_state(m.group("state")),
                       state_raw=m.group("state"), uptime_raw=m.group("age"),
                       uptime_seconds=huawei_age(m.group("age")))
            for m in _HW_LDP_ROW.finditer(output)]


def parse_juniper_ldp_xml(output: str) -> list[LdpSession]:
    root = xml_root(output)
    out = []
    for s in root.iter("ldp-session"):
        raw, sec = xml_seconds(s, "ldp-session-up-time", "ldp-up-time")
        state = xt(s, "ldp-session-state")
        out.append(LdpSession(peer=_strip_label_space(xt(s, "ldp-neighbor-address")), state=norm_ldp_state(state),
                              state_raw=state, uptime_raw=raw, uptime_seconds=sec))
    return out


_CSC_PEER = re.compile(r"Peer LDP Ident(?:ifier)?:\s*(\d+\.\d+\.\d+\.\d+)(?::\d+)?", re.I)
_CSC_STATE = re.compile(r"\bState:\s*([A-Za-z ]+?)\s*(?:;|$)", re.I)
_CSC_UP = re.compile(r"Up\s*time:\s*(\S+)", re.I)
_CSC_SRC = re.compile(r"^\s*(\S+?),\s*Src IP addr", re.I)


def parse_block_ldp(output: str) -> list[LdpSession]:
    """Cisco IOS/XE/XR e Datacom DmOS (`show mpls ldp neighbor`), incluindo interfaces de descoberta."""
    out: list[LdpSession] = []
    cur: LdpSession | None = None
    in_disc = False
    for line in output.splitlines():
        if m := _CSC_PEER.search(line):
            cur = LdpSession(peer=m.group(1), state="")
            out.append(cur)
            in_disc = False
            continue
        if not cur:
            continue
        low = line.lower()
        if "discovery sources" in low:
            in_disc = True
            continue
        if in_disc:
            if "addresses bound" in low or not line.strip():
                in_disc = False
                continue
            if m := _CSC_SRC.match(line):
                cur.interfaces.append(m.group(1))
                continue
            tok = line.strip()
            if " " not in tok and looks_like_iface(tok):      # IOS-XR: interface sozinha na linha
                cur.interfaces.append(tok)
            continue
        if (m := _CSC_STATE.search(line)) and not cur.state:
            cur.state_raw = m.group(1).strip()
            cur.state = norm_ldp_state(cur.state_raw)
        elif m := _CSC_UP.search(line):
            cur.uptime_raw = m.group(1)
            cur.uptime_seconds = parse_duration(m.group(1))
    return out


_LDP_IDENT = re.compile(r"^\d+\.\d+\.\d+\.\d+:\d+$")


def parse_table_ldp(output: str) -> list[LdpSession]:
    """Tabela genérica: identificador LDP (a.b.c.d:n) + estado conhecido (ex.: EXOS `show mpls ldp peer`)."""
    out = []
    for line in output.splitlines():
        tokens = line.split()
        ident = next((t for t in tokens if _LDP_IDENT.match(t)), None)
        state_tok = next((t for t in tokens if norm_ldp_state(t) in LDP_STATES), None) if ident else None
        if not ident or not state_tok:
            continue
        after = tokens[tokens.index(state_tok) + 1:]
        up = next((t for t in after if DURATION_TOKEN.match(t) or re.match(r"^\d+d:\d+h", t)), "")
        out.append(LdpSession(peer=_strip_label_space(ident), state=norm_ldp_state(state_tok), state_raw=state_tok,
                              uptime_raw=up, uptime_seconds=parse_duration(up) if up else None))
    return out


def parse_ldp(platform: str, output: str) -> list[LdpSession]:
    if "<rpc-reply" in output:
        return parse_juniper_ldp_xml(output)
    if _CSC_PEER.search(output):
        return parse_block_ldp(output)
    if _HW_LDP_ROW.search(output):
        return parse_huawei_ldp(output)
    return parse_table_ldp(output)


# =========================================================================== LDP adjacências
def parse_juniper_ldp_adj_xml(output: str) -> list[LdpAdjacency]:
    root = xml_root(output)
    out = []
    for n in root.iter("ldp-neighbor"):
        iface = xt(n, "interface-name", "ldp-interface-name", "ldp-neighbor-interface")
        if not iface:
            iface = next((c.text.strip() for c in n if isinstance(c.tag, str) and "interface" in c.tag and c.text), "")
        out.append(LdpAdjacency(peer=_strip_label_space(xt(n, "ldp-label-space-id")), interface=iface,
                                address=xt(n, "ldp-neighbor-address")))
    return out


def parse_huawei_ldp_adj_source(output: str) -> list[LdpAdjacency] | None:
    """Huawei (VRP mais novo / linha S): colunas SN SourceAddr PeerID VrfID AdjAge RcvdHello Type, sem interface.

    Linha com "*" (adjacência sendo removida) não conta. A adjacência local (Type L) traz o endereço do vizinho no enlace (SourceAddr) — é por ele que se cruza com a
    adjacência do IGP. Remotas (R, LDP estendido/targeted) não contam para o enlace. None = não é esse formato.
    """
    if not re.search(r"\bSourceAddr\b.*\bPeerID\b", output, re.I):
        return None
    out = []
    for line in output.splitlines():
        m = re.match(r"^\s*\d+\s+(\d+(?:\.\d+){3})\s+(\d+(?:\.\d+){3})(?::\d+)?\s+\S+\s+\S+\s+\d+\s+([LR])\b",
                     line)
        if m and m[3] == "L":
            out.append(LdpAdjacency(peer=m[2], interface="", address=m[1]))
    return out


def parse_table_ldp_adj(output: str) -> list[LdpAdjacency]:
    """Huawei `display mpls ldp adjacency` e similares: identificador LDP + interface (remotas ignoradas)."""
    by_src = parse_huawei_ldp_adj_source(output)
    if by_src is not None:
        return by_src
    out = []
    for line in output.splitlines():
        tokens = line.split()
        ident = next((t for t in tokens if _LDP_IDENT.match(t)), None)
        if not ident or any(t.lower() in {"r", "remote", "targeted"} for t in tokens):
            continue
        iface = next((t for t in tokens if looks_like_iface(t) and not _LDP_IDENT.match(t)), "")
        if iface:
            ip = next((t for t in tokens if looks_like_ip(t)), "")
            out.append(LdpAdjacency(peer=_strip_label_space(ident), interface=iface, address=ip))
    return out


def parse_ldp_adjacency(platform: str, output: str) -> list[LdpAdjacency]:
    if "<rpc-reply" in output:
        return parse_juniper_ldp_adj_xml(output)
    return parse_table_ldp_adj(output)


def adjacencies_from_sessions(sessions: list[LdpSession]) -> list[LdpAdjacency]:
    return [LdpAdjacency(peer=s.peer, interface=i) for s in sessions for i in s.interfaces]
