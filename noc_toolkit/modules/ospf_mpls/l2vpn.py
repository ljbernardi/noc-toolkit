"""Parsers de L2VPN: VPLS (serviço + PWs) e VPWS (PWs ponto a ponto)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from ...core.models import Severity
from ...core.utils import looks_like_ip, parse_duration
from .common import seconds_since, xml_root, xt
from .parsers import _Flaggable

PW_UP = {"UP"}
_STANDBY = {"ST", "STANDBY", "SB", "SR", "RS", "HS", "HOT-STANDBY"}
_ADMIN = {"AD", "ADMIN", "ADMINDOWN", "ADMIN-DOWN", "ADMINISTRATIVELY", "DISABLED"}


def norm_pw_state(raw: str) -> str:
    s = re.sub(r"[^A-Za-z-]", "", raw).upper()
    if s in {"UP", "OPERATIONAL", "ACTIVE", "ENABLED"}:
        return "UP"
    if s in _STANDBY:
        return "STANDBY"
    if s in _ADMIN or s.startswith("ADMIN"):
        return "ADMINDOWN"
    return "DOWN"


@dataclass
class L2Service(_Flaggable):
    name: str
    service_type: str               # vpls | vpws
    state: str = ""                 # UP / DOWN / "" (desconhecido)
    state_raw: str = ""
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state != "DOWN"


@dataclass
class L2Pw(_Flaggable):
    service_type: str               # vpls | vpws
    service: str                    # VSI / VFI / bridge-domain / instância / xconnect
    peer: str
    pw_id: str = ""
    state: str = "DOWN"             # UP / DOWN / STANDBY / ADMINDOWN
    state_raw: str = ""
    interface: str = ""             # AC (VPWS)
    uptime_raw: str = ""
    uptime_seconds: int | None = None
    flaps: int | None = None        # transições para Up (Junos)
    ignored: bool = False
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state == "UP"


_KV = re.compile(r"^\s*\**\s*([A-Za-z][A-Za-z0-9 /()_.-]*?)\s*:\s*(.*?)\s*$")


# --------------------------------------------------------------------------- Huawei
def parse_huawei_l2vc(output: str, now: datetime | None = None) -> list[L2Pw]:
    """`display mpls l2vc` (VPWS / LDP VC). Blocos iniciados em 'Client Interface'."""
    out: list[L2Pw] = []
    cur: L2Pw | None = None
    for line in output.splitlines():
        m = _KV.match(line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2)
        if key == "client interface":
            cur = L2Pw("vpws", service=val.split()[0], peer="", interface=val.split()[0])
            out.append(cur)
        elif cur is None:
            continue
        elif key == "vc state":
            cur.state_raw, cur.state = val, norm_pw_state(val)
        elif key == "vc id":
            cur.pw_id = val
        elif key == "destination":
            cur.peer = val
        elif key == "vc last up time" and cur.state == "UP":
            cur.uptime_raw, cur.uptime_seconds = val, seconds_since(val, now)
    return out


def parse_huawei_vsi(output: str, now: datetime | None = None) -> tuple[list[L2Service], list[L2Pw]]:
    """`display vsi verbose` (VPLS): VSI Name / VSI State + blocos de PW (Peer Ip Address / PW State)."""
    services: list[L2Service] = []
    pws: list[L2Pw] = []
    svc: L2Service | None = None
    vsi_id = ""
    cur: L2Pw | None = None
    for line in output.splitlines():
        m = _KV.match(line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2)
        if key == "vsi name":
            svc = L2Service(name=val, service_type="vpls")
            services.append(svc)
            vsi_id, cur = "", None
        elif svc is None:
            continue
        elif key == "vsi state":
            svc.state_raw, svc.state = val, ("UP" if val.lower() == "up" else "DOWN")
        elif key == "vsi id":
            vsi_id = val
        elif key == "peer ip address":
            cur = L2Pw("vpls", service=svc.name, peer=val, pw_id=vsi_id)
            pws.append(cur)
        elif cur and key == "pw state":
            cur.state_raw, cur.state = val, norm_pw_state(val)
        elif cur and key == "pw last up time" and cur.state == "UP":
            cur.uptime_raw, cur.uptime_seconds = val, seconds_since(val, now)
    return services, pws


# --------------------------------------------------------------------------- Juniper
def _junos_conn(conn, service_type: str, service: str, peer: str, now) -> L2Pw:
    cid = xt(conn, "connection-id")
    m = re.match(r"^(\S+?)\((?:vc|vpls-id|site)\s+(\S+?)\)$", cid)
    left, pwid = (m.group(1), m.group(2)) if m else (cid, "")
    status = xt(conn, "connection-status")
    pw = L2Pw(service_type, service=service, peer=peer or (left if looks_like_ip(left) else ""),
              pw_id=pwid, state=norm_pw_state(status) if status.lower() != "up" else "UP", state_raw=status,
              interface="" if looks_like_ip(left) else left)
    if pw.state == "DOWN" and status.upper() in _STANDBY:
        pw.state = "STANDBY"
    trans = xt(conn, "up-transitions")
    pw.flaps = int(trans) if trans.isdigit() else None
    last = xt(conn, "last-change")
    if pw.state == "UP" and last:
        pw.uptime_raw, pw.uptime_seconds = last, seconds_since(last, now)
    return pw


def parse_juniper_l2circuit_xml(output: str, now: datetime | None = None) -> list[L2Pw]:
    """`show l2circuit connections | display xml` (VPWS)."""
    root = xml_root(output)
    out = []
    for nb in root.iter("l2circuit-neighbor"):
        peer = xt(nb, "neighbor-address")
        for conn in nb.iter("connection"):
            pw = _junos_conn(conn, "vpws", "", peer, now)
            pw.service = pw.interface or f"vc {pw.pw_id}"
            out.append(pw)
    return out


def parse_juniper_vpls_xml(output: str, now: datetime | None = None) -> tuple[list[L2Service], list[L2Pw]]:
    """`show vpls connections | display xml` (VPLS LDP e BGP)."""
    root = xml_root(output)
    services, pws = [], []
    for inst in root.iter("instance"):
        name = xt(inst, "instance-name")
        services.append(L2Service(name=name, service_type="vpls"))
        for conn in inst.iter("connection"):
            pws.append(_junos_conn(conn, "vpls", name, "", now))
    return services, pws


# --------------------------------------------------------------------------- Cisco IOS/XE
def parse_cisco_l2transport_detail(output: str) -> list[L2Pw]:
    """`show mpls l2transport vc detail`: VPWS e PWs de VFI (VPLS)."""
    out: list[L2Pw] = []
    cur: L2Pw | None = None
    for line in output.splitlines():
        if m := re.match(r"^\s*Local interface:\s*(.+?)\s+(up|down|admin down)\b", line, re.I):
            intf = m.group(1)
            vfi = re.match(r"^VFI\s+(\S+)", intf, re.I)
            cur = L2Pw("vpls" if vfi else "vpws", service=vfi.group(1) if vfi else intf.split()[0], peer="",
                       interface="" if vfi else intf.split()[0])
            out.append(cur)
            continue
        if not cur:
            continue
        if m := re.search(r"Destination address:\s*(\S+?),\s*VC ID:\s*(\S+?),\s*VC status:\s*(.+?)\s*$", line, re.I):
            cur.peer, cur.pw_id = m.group(1), m.group(2)
            cur.state_raw, cur.state = m.group(3), norm_pw_state(m.group(3))
        elif m := re.search(r"last status change time:\s*(\S+)", line, re.I):
            if cur.state == "UP":
                cur.uptime_raw, cur.uptime_seconds = m.group(1), parse_duration(m.group(1))
    return out


def parse_cisco_vfi(output: str) -> list[L2Service]:
    """`show l2vpn vfi` / `show vfi`: 'VFI name: X, State: UP'."""
    out = []
    for m in re.finditer(r"VFI name:\s*(\S+?),\s*state:\s*(\w+)", output, re.I):
        st = m.group(2)
        out.append(L2Service(name=m.group(1), service_type="vpls", state_raw=st,
                             state="UP" if st.lower() == "up" else "DOWN"))
    return out


# --------------------------------------------------------------------------- Cisco IOS-XR
def parse_xr_xconnect(output: str) -> list[L2Pw]:
    """`show l2vpn xconnect` (VPWS): Group Name ST AC ST Peer PW-ID ST."""
    out = []
    for line in output.splitlines():
        if "=" in line or line.startswith("-"):
            continue
        tokens = line.split()
        ip_idx = next((i for i, t in enumerate(tokens) if looks_like_ip(t)), None)
        if ip_idx is None or ip_idx < 4:
            continue
        group, name, xc_st, ac = tokens[0], tokens[1], tokens[2], tokens[3]
        pw_id = tokens[ip_idx + 1] if ip_idx + 1 < len(tokens) and tokens[ip_idx + 1].isdigit() else ""
        pw_st = tokens[-1]
        pw = L2Pw("vpws", service=f"{group}/{name}", peer=tokens[ip_idx], pw_id=pw_id, interface=ac,
                  state_raw=pw_st, state=norm_pw_state(pw_st))
        if pw.state == "UP" and norm_pw_state(xc_st) != "UP":
            pw.state, pw.state_raw = norm_pw_state(xc_st), f"xc {xc_st}"
        out.append(pw)
    return out


def parse_xr_bridge_domain(output: str) -> tuple[list[L2Service], list[L2Pw]]:
    """`show l2vpn bridge-domain` (VPLS): bridge-domain + 'Neighbor X pw-id N, state: up'."""
    services, pws = [], []
    svc: L2Service | None = None
    for line in output.splitlines():
        if m := re.search(r"Bridge group:\s*(\S+?),\s*bridge-domain:\s*(\S+?),.*?state:\s*(\w+)", line, re.I):
            svc = L2Service(name=f"{m.group(1)}/{m.group(2)}", service_type="vpls", state_raw=m.group(3),
                            state="UP" if m.group(3).lower() == "up" else "DOWN")
            services.append(svc)
        elif svc and (m := re.search(r"Neighbor\s+(\S+)\s+pw-id\s+(\S+?),\s*state:\s*([\w-]+)", line, re.I)):
            pws.append(L2Pw("vpls", service=svc.name, peer=m.group(1), pw_id=m.group(2),
                            state_raw=m.group(3), state=norm_pw_state(m.group(3))))
    return services, pws


# --------------------------------------------------------------------------- Tabelas (EXOS, Datacom)
_PW_STATE_TOKENS = {"up", "down", "sgnl", "ready", "idle", "standby", "admin-down", "dn", "fail", "failed",
                    "inactive", "active", "disabled", "enabled"}


def parse_table_l2(output: str, service_type: str) -> list[L2Pw]:
    """Genérico: linha com IP do peer + estado. Nome do serviço = 1º token (ou da linha anterior).

    Ex.: Extreme EXOS `show l2vpn vpls|vpws`:
         L2VPN Name  VPN ID Flags  Services Name  Peer IP      State Flags
         VPLS-A      200    EAX-C  vlan-a         10.255.0.31  UP    SNLX---
    """
    out = []
    service = svc_id = ""
    for line in output.splitlines():
        tokens = line.split()
        if not tokens or set(line.strip()) <= {"-", " ", "="}:
            continue
        ip_idx = next((i for i, t in enumerate(tokens) if looks_like_ip(t)), None)
        if ip_idx is None:
            continue
        if ip_idx > 0 and line[:1].strip():
            service = tokens[0]
            svc_id = next((t for t in tokens[1:ip_idx] if t.isdigit()), "")
        st_idx = next((i for i in range(ip_idx + 1, len(tokens)) if tokens[i].lower() in _PW_STATE_TOKENS), None)
        if st_idx is None or not service:
            continue
        st = tokens[st_idx]
        after_ip = next((t for t in tokens[ip_idx + 1:st_idx] if t.isdigit()), "")
        pw_id = after_ip or svc_id
        state = norm_pw_state(st) if st.lower() not in {"sgnl", "ready", "idle", "fail", "failed", "inactive"} \
            else "DOWN"
        out.append(L2Pw(service_type, service=service, peer=tokens[ip_idx], pw_id=pw_id,
                        state_raw=st, state=state))
    return out


# --------------------------------------------------------------------------- despacho
def parse_vpws(platform: str, output: str, now: datetime | None = None) -> list[L2Pw]:
    if "<rpc-reply" in output:
        return parse_juniper_l2circuit_xml(output, now)
    if re.search(r"Client Interface\s*:", output, re.I):
        return parse_huawei_l2vc(output, now)
    if re.search(r"Local interface:", output, re.I):
        return parse_cisco_l2transport_detail(output)
    if re.search(r"XConnect", output, re.I):
        return parse_xr_xconnect(output)
    return parse_table_l2(output, "vpws")


def parse_vpls(platform: str, output: str, now: datetime | None = None) -> tuple[list[L2Service], list[L2Pw]]:
    if "<rpc-reply" in output:
        return parse_juniper_vpls_xml(output, now)
    if re.search(r"VSI Name\s*:", output, re.I):
        return parse_huawei_vsi(output, now)
    if re.search(r"Bridge group:", output, re.I):
        return parse_xr_bridge_domain(output)
    if re.search(r"VFI name:", output, re.I):
        return parse_cisco_vfi(output), []
    if re.search(r"Local interface:", output, re.I):
        return [], [p for p in parse_cisco_l2transport_detail(output) if p.service_type == "vpls"]
    return [], parse_table_l2(output, "vpls")
