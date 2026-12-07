"""Parsers de vizinhos OSPF e sessões LDP.

Formatos cobertos:
  OSPF
    - Huawei  `display ospf peer`                       (blocos "Router ID: ... State: ...")
    - Juniper `show ospf neighbor extensive | display xml`
    - Cisco IOS/XE/XR/NX-OS e Extreme EXOS `... ospf neighbor(s) detail`
      (blocos "Neighbor X, interface address Y")
    - Tabelas (Datacom DmOS e fallback geral): cabeçalho com "Neighbor"/"ID" + "State"
  LDP
    - Huawei  `display mpls ldp session`                (tabela PeerID / Status / SsnAge)
    - Juniper `show ldp session extensive | display xml`
    - Cisco / Datacom `show mpls ldp neighbor`          (blocos "Peer LDP Ident: ... State: Oper")
    - Tabelas (Extreme EXOS `show mpls ldp peer` e fallback geral)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from defusedxml import ElementTree as SafeET

from ...core.models import Severity
from ...core.utils import looks_like_ip, parse_duration


class ParseError(Exception):
    pass


OSPF_STATES = {"FULL", "2WAY", "INIT", "EXSTART", "EXCHANGE", "LOADING", "DOWN", "ATTEMPT"}
LDP_OPERATIONAL = {"OPERATIONAL", "OPER", "OPR"}
LDP_STATES = LDP_OPERATIONAL | {"INITIALIZED", "NONEXISTENT", "OPENSENT", "OPENREC", "OPENRECV",
                                "NONEXIST", "CLOSED", "DOWN"}


def norm_ospf_state(raw: str) -> str:
    """'FULL/DR' -> FULL · '2-Way' -> 2WAY · 'ExStart' -> EXSTART · 'INIT,38' -> INIT."""
    head = re.split(r"[/,\s]", raw.strip(), maxsplit=1)[0]
    return re.sub(r"[^A-Za-z0-9]", "", head).upper()


def norm_ldp_state(raw: str) -> str:
    s = re.sub(r"[^A-Za-z]", "", raw).upper()
    return "OPERATIONAL" if s in LDP_OPERATIONAL else s


@dataclass
class OspfNeighbor:
    router_id: str
    state: str                      # normalizado: FULL, 2WAY, INIT...
    state_raw: str = ""
    address: str = ""
    interface: str = ""
    area: str = ""
    role: str = ""                  # DR / BDR / DROTHER (quando informado)
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    description: str = ""
    ldp_peer: bool | None = None    # preenchido pelo avaliador (sincronismo OSPF x LDP)
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def full(self) -> bool:
        return self.state == "FULL"

    def flag(self, severity: Severity, message: str) -> None:
        self.issues.append((severity, message))
        self.severity = max(self.severity, severity)


@dataclass
class LdpSession:
    peer: str                       # LSR-ID do vizinho (sem ':0')
    state: str                      # normalizado: OPERATIONAL, INITIALIZED...
    state_raw: str = ""
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    interfaces: list[str] = field(default_factory=list)
    description: str = ""
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def operational(self) -> bool:
        return self.state == "OPERATIONAL"

    def flag(self, severity: Severity, message: str) -> None:
        self.issues.append((severity, message))
        self.severity = max(self.severity, severity)


def _strip_label_space(ident: str) -> str:
    return ident.split(":")[0] if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", ident) else ident


# =========================================================================== OSPF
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


_DET_START = re.compile(r"^\s*Neighbor\s+(\S+?),\s+interface address\s+(\S+)", re.I | re.M)
_DET_AREA = re.compile(r"\barea\s+(\S+?)\s+via interface\s+(\S+)", re.I)
_DET_STATE = re.compile(r"State is\s+([A-Za-z0-9-]+)", re.I)
_DET_ROLE = re.compile(r"State is\s+[A-Za-z0-9-]+/(\w+)", re.I)
_DET_LAST = re.compile(r"last (?:state )?change\s+(\S+?),?\s*$", re.I)


def parse_detail_ospf(output: str) -> tuple[list[OspfNeighbor], dict[str, str]]:
    """Cisco IOS/XE/XR/NX-OS e Extreme EXOS (`show ... ospf neighbor detail`)."""
    nbrs: list[OspfNeighbor] = []
    meta: dict[str, str] = {}
    cur: OspfNeighbor | None = None
    for line in output.splitlines():
        if m := re.search(r"Router ID\s+(\d+\.\d+\.\d+\.\d+)", line):
            meta.setdefault("router_id", m.group(1))
        if m := _DET_START.match(line):
            cur = OspfNeighbor(router_id=m.group(1), address=m.group(2).rstrip(","), state="")
            nbrs.append(cur)
            continue
        if not cur:
            continue
        if m := _DET_AREA.search(line):
            cur.area, cur.interface = m.group(1).rstrip(","), m.group(2).rstrip(",")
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


def _strip_ns(root) -> None:
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
        for k in list(el.attrib):
            if "}" in k:
                el.attrib[k.split("}", 1)[1]] = el.attrib.pop(k)


def _xml_root(output: str):
    start, end = output.find("<rpc-reply"), output.rfind("</rpc-reply>")
    if start == -1 or end == -1:
        raise ParseError("saída Junos sem <rpc-reply> (o comando precisa de '| display xml')")
    root = SafeET.fromstring(output[start:end + len("</rpc-reply>")])
    _strip_ns(root)
    return root


def _t(el, tag: str) -> str:
    c = el.find(tag)
    return (c.text or "").strip() if c is not None and c.text else ""


def _xml_seconds(el, *tags: str) -> tuple[str, int | None]:
    for tag in tags:
        c = el.find(tag)
        if c is not None:
            raw = (c.text or "").strip()
            sec = c.attrib.get("seconds")
            return raw, int(sec) if sec and sec.isdigit() else parse_duration(raw)
    for c in el:  # fallback: qualquer filho "*up-time*"
        if isinstance(c.tag, str) and "up-time" in c.tag:
            raw = (c.text or "").strip()
            sec = c.attrib.get("seconds")
            return raw, int(sec) if sec and sec.isdigit() else parse_duration(raw)
    return "", None


def parse_juniper_ospf_xml(output: str) -> tuple[list[OspfNeighbor], dict[str, str]]:
    root = _xml_root(output)
    nbrs = []
    for n in root.iter("ospf-neighbor"):
        raw, sec = _xml_seconds(n, "neighbor-adjacency-time", "neighbor-up-time")
        state = _t(n, "ospf-neighbor-state")
        nbrs.append(OspfNeighbor(
            router_id=_t(n, "neighbor-id"), address=_t(n, "neighbor-address"),
            interface=_t(n, "interface-name"), area=_t(n, "ospf-area"),
            state=norm_ospf_state(state), state_raw=state, uptime_raw=raw, uptime_seconds=sec,
        ))
    return nbrs, {}


_DURATION_TOKEN = re.compile(r"^(\d+[ywdhms][\dywdhms:]*|\d+:\d+(:\d+){0,2})$", re.I)


def parse_table_ospf(output: str) -> tuple[list[OspfNeighbor], dict[str, str]]:
    """Tabela genérica (Datacom DmOS, Cisco/EXOS sem 'detail' e outros).

    Linha válida: começa com o Router ID do vizinho e contém um estado OSPF conhecido.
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
        durations = []
        for t in rest:
            first = t.split("/")[0]
            if _DURATION_TOKEN.match(first):
                durations.append(first)
        uptime_raw = ""
        if header and re.search(r"\bup", header):
            up_pos = header.find("up")
            dead_pos = header.find("dead")
            if durations:
                uptime_raw = durations[0] if dead_pos == -1 or up_pos < dead_pos else (durations[1:2] or [""])[0]
        tail = [t for t in rest if not looks_like_ip(t) and not _DURATION_TOKEN.match(t.split("/")[0])
                and not t.startswith("/") and not t.isdigit() and t.lower() not in {"none", "active", "-"}]
        nbrs.append(OspfNeighbor(
            router_id=tokens[0], state=norm_ospf_state(state_tok), state_raw=state_tok, role=role,
            address=ips[0] if ips else "", interface=tail[-1] if tail else "",
            uptime_raw=uptime_raw, uptime_seconds=parse_duration(uptime_raw) if uptime_raw else None,
        ))
    return nbrs, {}


def parse_ospf(platform: str, output: str) -> tuple[list[OspfNeighbor], dict[str, str]]:
    if platform == "juniper" or "<rpc-reply" in output:
        return parse_juniper_ospf_xml(output)
    if _HW_NBR.search(output):
        return parse_huawei_ospf(output)
    if _DET_START.search(output):
        return parse_detail_ospf(output)
    return parse_table_ospf(output)


# =========================================================================== LDP
_HW_LDP_ROW = re.compile(
    r"^\s*\*?\s*(?P<peer>\d+\.\d+\.\d+\.\d+:\d+)\s+(?P<state>\S+)\s+\S+\s+\S+\s+(?P<age>\d+:\d+:\d+)", re.M)


def _huawei_ssn_age(raw: str) -> int | None:
    """SsnAge do Huawei é DDDD:HH:MM (dias:horas:minutos)."""
    m = re.match(r"^(\d+):(\d+):(\d+)$", raw)
    if not m:
        return parse_duration(raw)
    d, h, mi = (int(x) for x in m.groups())
    return d * 86_400 + h * 3_600 + mi * 60


def parse_huawei_ldp(output: str) -> list[LdpSession]:
    out = []
    for m in _HW_LDP_ROW.finditer(output):
        out.append(LdpSession(
            peer=_strip_label_space(m.group("peer")), state=norm_ldp_state(m.group("state")),
            state_raw=m.group("state"), uptime_raw=m.group("age"),
            uptime_seconds=_huawei_ssn_age(m.group("age")),
        ))
    return out


def parse_juniper_ldp_xml(output: str) -> list[LdpSession]:
    root = _xml_root(output)
    out = []
    for s in root.iter("ldp-session"):
        raw, sec = _xml_seconds(s, "ldp-session-up-time", "ldp-up-time")
        state = _t(s, "ldp-session-state")
        out.append(LdpSession(
            peer=_strip_label_space(_t(s, "ldp-neighbor-address")), state=norm_ldp_state(state),
            state_raw=state, uptime_raw=raw, uptime_seconds=sec,
        ))
    return out


_CSC_PEER = re.compile(r"Peer LDP Ident(?:ifier)?:\s*(\d+\.\d+\.\d+\.\d+)(?::\d+)?", re.I)
_CSC_STATE = re.compile(r"\bState:\s*([A-Za-z ]+?)\s*(?:;|$)", re.I)
_CSC_UP = re.compile(r"Up\s*time:\s*(\S+)", re.I)
_CSC_SRC = re.compile(r"^\s*(\S+?),\s*Src IP addr", re.I)


def parse_block_ldp(output: str) -> list[LdpSession]:
    """Cisco IOS/XE/XR e Datacom DmOS (`show mpls ldp neighbor`)."""
    out: list[LdpSession] = []
    cur: LdpSession | None = None
    for line in output.splitlines():
        if m := _CSC_PEER.search(line):
            cur = LdpSession(peer=m.group(1), state="")
            out.append(cur)
            continue
        if not cur:
            continue
        if (m := _CSC_STATE.search(line)) and not cur.state:
            cur.state_raw = m.group(1).strip()
            cur.state = norm_ldp_state(cur.state_raw)
        elif m := _CSC_UP.search(line):
            cur.uptime_raw = m.group(1)
            cur.uptime_seconds = parse_duration(m.group(1))
        elif m := _CSC_SRC.match(line):
            cur.interfaces.append(m.group(1))
    return out


_LDP_IDENT = re.compile(r"^\d+\.\d+\.\d+\.\d+:\d+$")


def parse_table_ldp(output: str) -> list[LdpSession]:
    """Tabela genérica: linha com identificador LDP (a.b.c.d:n) + estado conhecido.

    Ex.: Extreme EXOS `show mpls ldp peer`:
         11.100.100.30   11.100.100.55:0   Operational   0d:14h:51m:53s   1
    """
    out = []
    for line in output.splitlines():
        tokens = line.split()
        ident = next((t for t in tokens if _LDP_IDENT.match(t)), None)
        if not ident:
            continue
        state_tok = next((t for t in tokens if norm_ldp_state(t) in LDP_STATES), None)
        if not state_tok:
            continue
        after = tokens[tokens.index(state_tok) + 1:]
        up = next((t for t in after if _DURATION_TOKEN.match(t) or re.match(r"^\d+d:\d+h", t)), "")
        out.append(LdpSession(
            peer=_strip_label_space(ident), state=norm_ldp_state(state_tok), state_raw=state_tok,
            uptime_raw=up, uptime_seconds=parse_duration(up) if up else None,
        ))
    return out


def parse_ldp(platform: str, output: str) -> list[LdpSession]:
    if platform == "juniper" or "<rpc-reply" in output:
        return parse_juniper_ldp_xml(output)
    if _CSC_PEER.search(output):
        return parse_block_ldp(output)
    if platform == "huawei" and _HW_LDP_ROW.search(output):
        return parse_huawei_ldp(output)
    return parse_table_ldp(output)
