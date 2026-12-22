"""Parsers de sessões BGP para Huawei VRP, Juniper Junos e Cisco IOS/IOS-XE/IOS-XR/NX-OS."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from defusedxml import ElementTree as SafeET  # protege contra XML malicioso (XXE/billion laughs)

from ...core.models import Severity
from ...core.utils import looks_like_ip, parse_duration
from ...core.i18n import msg as _


class ParseError(Exception):
    pass


@dataclass
class BgpPeer:
    address: str
    remote_as: str
    state: str
    afi: str = "ipv4"
    vrf: str = "default"
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    prefixes_received: int | None = None
    prefixes_accepted: int | None = None
    msg_rcvd: int | None = None
    msg_sent: int | None = None
    out_queue: int | None = None
    flaps: int | None = None
    description: str = ""
    admin_down: bool = False
    ignored: bool = False
    disabled: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def established(self) -> bool:
        return self.state.lower().startswith("establ")

    @property
    def is_up(self) -> bool:
        return self.established

    def flag(self, severity: Severity, message: str) -> None:
        self.issues.append((severity, message))
        self.severity = max(self.severity, severity)


# Mensagens que indicam comando não suportado / AF não configurada
ERROR_PATTERNS = re.compile(
    r"^\s*(Error:|% ?Invalid|% ?BGP not active|% ?Incomplete|syntax error|error:|\^|Unrecognized command"
    r"|% ?Ambiguous|Info: .*not (exist|config))",
    re.IGNORECASE | re.MULTILINE,
)


def command_error(output: str) -> str | None:
    m = ERROR_PATTERNS.search(output or "")
    if not m:
        return None
    line = output[m.start():].splitlines()[0].strip()
    return line or _("erro na execução do comando")


def _int(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _is_admin(state: str) -> bool:
    s = state.lower()
    return "admin" in s or s.startswith("shut")


# --------------------------------------------------------------------------- Huawei
_HW_TAIL = (r"(?P<ver>4)\s+(?P<asn>\d+(?:\.\d+)?)\s+(?P<rcvd>\d+)\s+(?P<sent>\d+)\s+(?P<outq>\d+)\s+"
            r"(?P<updown>\S+)\s+(?P<state>[A-Za-z]+(?:\s?\([A-Za-z]+\))?)\s+(?P<pref>\d+)\s*$")
_HW_FULL = re.compile(r"^\s*(?P<peer>\S+)\s+" + _HW_TAIL)
_HW_CONT = re.compile(r"^\s+" + _HW_TAIL)
_HW_ALONE = re.compile(r"^\s*([0-9A-Fa-f:.]+)\s*$")
_HW_VRF = re.compile(r"VPN-Instance\s+(?P<vrf>[^,]+),\s*Router ID", re.IGNORECASE)


def huawei_afi_from_command(command: str) -> str:
    c = command.lower()
    for key in ("vpnv6", "vpnv4", "ipv6", "evpn", "l2vpn"):
        if key in c:
            return key
    return "ipv4"


def parse_huawei_peers(output: str, afi: str = "ipv4") -> tuple[list[BgpPeer], dict[str, str]]:
    peers: list[BgpPeer] = []
    meta: dict[str, str] = {}
    vrf = "default"
    current_afi = afi
    pending: str | None = None

    for line in output.splitlines():
        if m := re.search(r"BGP local router ID\s*:\s*(\S+)", line, re.I):
            meta.setdefault("router_id", m.group(1))
            continue
        if m := re.search(r"Local AS number\s*:\s*(\S+)", line, re.I):
            meta.setdefault("local_as", m.group(1))
            continue
        if m := _HW_VRF.search(line):
            vrf = m.group("vrf").strip()
            current_afi = "ipv6" if afi in ("vpnv6", "ipv6") else "ipv4"
            pending = None
            continue

        m = _HW_FULL.match(line)
        peer_addr = m.group("peer") if m else None
        if m and not looks_like_ip(peer_addr):
            m = None
        if not m and pending:
            m = _HW_CONT.match(line)
            peer_addr = pending if m else None
        if not m:
            alone = _HW_ALONE.match(line)
            pending = alone.group(1) if alone and looks_like_ip(alone.group(1)) else None
            continue
        pending = None

        state = m.group("state").replace(" ", "")
        established = state.lower().startswith("establ")
        peers.append(BgpPeer(
            address=peer_addr,
            remote_as=m.group("asn"),
            state=state,
            afi=current_afi,
            vrf=vrf,
            uptime_raw=m.group("updown"),
            uptime_seconds=parse_duration(m.group("updown")),
            prefixes_received=_int(m.group("pref")) if established else None,
            msg_rcvd=_int(m.group("rcvd")),
            msg_sent=_int(m.group("sent")),
            out_queue=_int(m.group("outq")),
            admin_down=_is_admin(state),
        ))
    return peers, meta


# --------------------------------------------------------------------------- Juniper
def _juniper_afi_vrf(rib: str) -> tuple[str, str]:
    table = {"inet.0": "ipv4", "inet6.0": "ipv6", "bgp.l3vpn.0": "vpnv4", "bgp.l3vpn-inet6.0": "vpnv6",
             "bgp.evpn.0": "evpn", "inet.3": "ipv4-lu", "bgp.l2vpn.0": "l2vpn"}
    if rib in table:
        return table[rib], "default"
    m = re.match(r"^(?P<vrf>.+)\.(?P<t>inet6?\.0|evpn\.0)$", rib)
    if m:
        t = m.group("t")
        return {"inet.0": "ipv4", "inet6.0": "ipv6", "evpn.0": "evpn"}[t], m.group("vrf")
    return rib, "default"


def _text(el, tag: str) -> str:
    child = el.find(tag)
    return (child.text or "").strip() if child is not None and child.text else ""


def parse_juniper_summary_xml(output: str) -> tuple[list[BgpPeer], dict[str, str]]:
    start = output.find("<rpc-reply")
    end = output.rfind("</rpc-reply>")
    if start == -1 or end == -1:
        raise ParseError(_("saída Junos sem <rpc-reply> (o comando precisa de '| display xml')"))
    root = SafeET.fromstring(output[start:end + len("</rpc-reply>")])
    for el in root.iter():  # remove namespaces
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
        for k in list(el.attrib):
            if "}" in k:
                el.attrib[k.split("}", 1)[1]] = el.attrib.pop(k)

    meta: dict[str, str] = {}
    info = root.find(".//bgp-information")
    if info is not None:
        for tag, key in (("peer-count", "peer_count"), ("down-peer-count", "down_peer_count")):
            if v := _text(info, tag):
                meta[key] = v

    peers: list[BgpPeer] = []
    for p in root.iter("bgp-peer"):
        address = _text(p, "peer-address").split("+")[0]
        state = _text(p, "peer-state") or "Unknown"
        elapsed_el = p.find("elapsed-time")
        uptime_raw = (elapsed_el.text or "").strip() if elapsed_el is not None else ""
        seconds = _int(elapsed_el.attrib.get("seconds")) if elapsed_el is not None else None
        if seconds is None:
            seconds = parse_duration(uptime_raw)
        common = dict(
            address=address, remote_as=_text(p, "peer-as"), state=state,
            uptime_raw=uptime_raw, uptime_seconds=seconds,
            msg_rcvd=_int(_text(p, "input-messages")), msg_sent=_int(_text(p, "output-messages")),
            out_queue=_int(_text(p, "route-queue-count")), flaps=_int(_text(p, "flap-count")),
            description=_text(p, "description"), admin_down=_is_admin(state),
        )
        ribs = p.findall("bgp-rib")
        if not ribs:
            peers.append(BgpPeer(afi="—", **common))
            continue
        for rib in ribs:
            afi, vrf = _juniper_afi_vrf(_text(rib, "name"))
            peers.append(BgpPeer(
                afi=afi, vrf=vrf,
                prefixes_received=_int(_text(rib, "received-prefix-count")),
                prefixes_accepted=_int(_text(rib, "accepted-prefix-count")),
                **common,
            ))
    return peers, meta


# --------------------------------------------------------------------------- Cisco
_CISCO_AF = [
    re.compile(r"^For address family:\s*(?P<af>.+?)\s*$", re.I),                                 # IOS / XE
    re.compile(r"BGP summary information for VRF (?P<vrf>\S+), address family (?P<af>.+?)\s*$", re.I),  # NX-OS
    re.compile(r"^Address Family:\s*(?P<af>.+?)\s*$", re.I),                                     # IOS-XR
]
_CISCO_VRF = re.compile(r"^VRF:\s*(?P<vrf>\S+)\s*$", re.I)  # IOS-XR "show bgp vrf all summary"
_ASN = re.compile(r"^\d+(\.\d+)?$")


def cisco_afi(name: str) -> str:
    n = name.lower()
    table = [("vpnv4", "vpnv4"), ("vpnv6", "vpnv6"), ("l2vpn evpn", "evpn"), ("evpn", "evpn"),
             ("ipv6", "ipv6"), ("ipv4", "ipv4")]
    for key, afi in table:
        if key in n:
            return afi if "multicast" not in n else afi + "-mcast"
    return n.replace(" ", "-")


def parse_cisco_summary(output: str) -> tuple[list[BgpPeer], dict[str, str]]:
    peers: list[BgpPeer] = []
    meta: dict[str, str] = {}
    afi, vrf = "ipv4", "default"
    pending: str | None = None

    for line in output.splitlines():
        if m := re.search(r"router identifier\s+(\S+?),\s*local AS number\s+(\S+)", line, re.I):
            meta.setdefault("router_id", m.group(1))
            meta.setdefault("local_as", m.group(2))
            continue
        hit = False
        for rx in _CISCO_AF:
            if m := rx.search(line):
                afi = cisco_afi(m.group("af"))
                if "vrf" in m.groupdict() and m.group("vrf"):
                    vrf = m.group("vrf")
                hit = True
                break
        if hit:
            pending = None
            continue
        if m := _CISCO_VRF.match(line.strip()):
            vrf = m.group("vrf")
            continue

        tokens = line.split()
        if len(tokens) == 1 and looks_like_ip(tokens[0]):
            pending = tokens[0]  # IPv6 longo: o restante vem na linha seguinte
            continue
        if pending and tokens and not looks_like_ip(tokens[0]):
            tokens = [pending] + tokens
        pending = None
        if len(tokens) < 10 or not looks_like_ip(tokens[0]) or not _ASN.match(tokens[2]):
            continue

        address, asn = tokens[0], tokens[2]
        updown = tokens[8]
        state_field = " ".join(tokens[9:])
        if state_field.isdigit():
            state, prefixes = "Established", int(state_field)
        else:
            state, prefixes = state_field, None
        peers.append(BgpPeer(
            address=address, remote_as=asn, state=state, afi=afi, vrf=vrf,
            uptime_raw=updown, uptime_seconds=parse_duration(updown),
            prefixes_received=prefixes, msg_rcvd=_int(tokens[3]), msg_sent=_int(tokens[4]),
            out_queue=_int(tokens[7]), admin_down=_is_admin(state_field),
        ))
    return peers, meta


_DESC_LINE = re.compile(r"^[ \t]*(?:peer|neighbor)[ \t]+([0-9A-Fa-f:.]+)[ \t]+description[ \t]+(.+?)[ \t]*$", re.M)


def parse_peer_descriptions(out: str) -> dict[str, str]:
    """Descrição de cada peer na configuração: ``peer X description Y`` (Huawei, filtrado por
    ``| include description``) e ``neighbor X description Y`` (Cisco IOS/XE). Chave: endereço normalizado."""
    from ...core.utils import normalize_ip
    return {normalize_ip(m[1]): m[2].strip().strip('"') for m in _DESC_LINE.finditer(out or "")}
