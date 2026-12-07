"""Parsers do módulo bng (Huawei ME60/NE40E/NE8000 e Juniper MX), com e sem CGNAT.

Os formatos variam bastante entre versões; os parsers procuram padrões estáveis (rótulos
"Total", "Used", "PPPoE", endereços IP + estado, "x/y", percentuais) em vez de posições fixas.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ...core.models import Severity

_IP = r"\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+"


def _int(s: str) -> int:
    return int(re.sub(r"[^\d]", "", s) or 0)


class _Flag:
    severity: Severity
    issues: list

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)


# --------------------------------------------------------------------------- assinantes
@dataclass
class Subscribers(_Flag):
    total: int | None = None
    by_type: dict[str, int] = field(default_factory=dict)
    by_state: dict[str, int] = field(default_factory=dict)
    previous: int | None = None
    previous_ts: str = ""
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def stuck(self) -> int:
        return sum(v for k, v in self.by_state.items() if k.lower() not in ("active", "total"))


_TYPES = {"pppoe": "PPPoE", "ppp": "PPPoE", "ipoe": "IPoE", "dhcp": "DHCP", "l2tp": "L2TP", "lns": "L2TP",
          "lac": "L2TP", "vlan": "VLAN", "static": "Estático", "web": "Web", "802.1x": "802.1X", "dot1x": "802.1X",
          "ipv6": "IPv6", "dual": "Dual-stack"}


def parse_subscribers(text: str) -> Subscribers | None:
    s = Subscribers()
    section = ""
    for line in text.splitlines():
        low = line.strip().lower()
        if not low:
            continue
        if low.startswith("subscribers by"):
            section = "state" if "state" in low else "type" if "type" in low else "other"
            continue
        m = re.match(r"^\s*([A-Za-z][\w .\-/()]*?)\s*[:=]\s*(\d[\d,]*)\s*$", line)
        if not m:
            m2 = re.search(r"(?:total number of online users|online user number|number of (?:online|access) users?|"
                           r"used number of access user|total users?)\D*(\d[\d,]*)", line, re.I)
            if m2 and s.total is None:
                s.total = _int(m2[1])
            continue
        label, val = m[1].strip(), _int(m[2])
        ll = label.lower()
        if section == "state":
            if ll == "total":
                s.total = val if s.total is None else max(s.total, val)
            else:
                s.by_state[label.upper()] = val
            continue
        if ll == "total" and section == "type":
            continue
        if re.search(r"total|online.*(user|number)|used number|number of", ll) and s.total is None:
            s.total = val
            continue
        t = next((v for k, v in _TYPES.items() if re.search(r"(^|\W)" + re.escape(k) + r"(\W|$)", ll)), None)
        if t and (section == "type" or "user" in ll or section == ""):
            s.by_type[t] = s.by_type.get(t, 0) + val
    if s.total is None and s.by_type:
        s.total = sum(s.by_type.values())
    return s if s.total is not None else None


# --------------------------------------------------------------------------- pools (IP e NAT)
@dataclass
class Pool(_Flag):
    name: str
    kind: str = "ip"                  # ip | nat
    total: int | None = None
    used: int | None = None
    pct: float | None = None          # uso de endereços
    ports_pct: float | None = None    # uso de portas (NAT)
    detail: str = ""
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def usage(self) -> float | None:
        if self.pct is not None:
            return self.pct
        if self.total and self.used is not None:
            return round(100.0 * self.used / self.total, 1)
        return None

    @property
    def free(self) -> int | None:
        return None if self.total is None or self.used is None else self.total - self.used


_NAME_COL = re.compile(r"^(pool[-_ ]?name|name|address[-_ ]?group|address[-_ ]?pool|group[-_ ]?name|pool)$", re.I)
_TOTAL_COL = re.compile(r"^(total|ip[-_ ]?num|size|addresses|total[-_ ]?(addresses|ip|num)|capacity)$", re.I)
_USED_COL = re.compile(r"^(used|in[-_ ]?use|used[-_ ]?num|allocated|used[-_ ]?addresses)$", re.I)
_FREE_COL = re.compile(r"^(free|idle|available|unused|free[-_ ]?num)$", re.I)
_PCT_COL = re.compile(r"^(usage|used\s*\(?%\)?|utili[sz]ation|use\s*rate|usage\s*\(?%\)?|used\(%\))$", re.I)
_PORT_COL = re.compile(r"^(port[-_ ]?usage|ports?\s*used\s*\(?%\)?|port\s*utili[sz]ation)$", re.I)


def _cols(header: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", header)]


def _parse_pool_table(text: str, kind: str) -> list[Pool]:
    pools: list[Pool] = []
    roles: list[tuple[int, str]] | None = None
    for line in text.splitlines():
        if not line.strip() or re.match(r"^\s*[-=]{4,}", line):
            continue
        hline = re.sub(r"(?i)\b(pool|group|address) name\b", r"\1-name", line)
        hline = re.sub(r"(?i)\baddress (range|group|pool)\b", r"address-\1", hline)
        hline = re.sub(r"(?i)\b(in) use\b", r"in-use", hline)
        hline = re.sub(r"(?i)\bport usage\b", "port-usage", hline)
        htoks = hline.split()
        tl = [t.lower() for t in htoks]
        toks = line.split()
        if any(_NAME_COL.match(t) for t in tl) and any(_TOTAL_COL.match(t) or _USED_COL.match(t) or
                                                       _PCT_COL.match(t) for t in tl):
            roles = []
            for t in htoks:
                r = ("name" if _NAME_COL.match(t) else "total" if _TOTAL_COL.match(t) else
                     "used" if _USED_COL.match(t) else "free" if _FREE_COL.match(t) else
                     "ports" if _PORT_COL.match(t) else "pct" if _PCT_COL.match(t) else "")
                roles.append((0, r))
            continue
        if roles is None or len(toks) < 2 or not re.search(r"\d", line):
            continue
        if len(toks) != len(roles):
            continue                                  # linha que não segue a tabela
        p = Pool(toks[[r for _, r in roles].index("name")] if "name" in [r for _, r in roles] else toks[0], kind)
        for (_, r), v in zip(roles, toks):
            num = re.sub(r"[,%]", "", v)
            if not re.fullmatch(r"\d+(\.\d+)?", num):
                continue
            if r == "total":
                p.total = int(float(num))
            elif r == "used":
                p.used = int(float(num))
            elif r == "free" and p.total is not None:
                p.used = p.total - int(float(num))
            elif r == "pct":
                p.pct = float(num)
            elif r == "ports":
                p.ports_pct = float(num)
        if p.used is None and "free" in [r for _, r in roles] and p.total is not None:
            fv = toks[[r for _, r in roles].index("free")]
            if fv.replace(",", "").isdigit():
                p.used = p.total - _int(fv)
        if p.usage is not None:
            pools.append(p)
    return pools


def _parse_pool_blocks(text: str, kind: str) -> list[Pool]:
    """Blocos "chave : valor" (Junos `show services nat source pool all`/`pool detail`, Huawei detalhado)."""
    pools: list[Pool] = []
    cur: Pool | None = None
    ports_used = ports_total = None
    for line in text.splitlines():
        if re.match(r"^\s*IP address pool Statistic", line, re.I):
            # Huawei: resumo global ao final do `display ip pool` — não pertence ao último pool
            if cur and ports_used is not None and ports_total:
                cur.ports_pct = round(100.0 * ports_used / ports_total, 1)
            cur = None
            ports_used = ports_total = None
            continue
        m = re.match(r"^\s*(?:NAT\s+)?pool(?:[-_ ]?name)?\s*:\s*(\S+)", line, re.I) or \
            re.match(r"^\s*address[-_ ]?group(?:[-_ ]?name)?\s*:\s*(\S+)", line, re.I)
        if m:
            if cur and ports_used is not None and ports_total:
                cur.ports_pct = round(100.0 * ports_used / ports_total, 1)
            cur = Pool(m[1].rstrip(",;"), kind)
            pools.append(cur)
            ports_used = ports_total = None
            continue
        if cur is None:
            continue
        kv = re.match(r"^\s*([A-Za-z][\w ()%/-]*?)\s*:\s*([\d,.]+)\s*%?", line)
        if not kv:
            continue
        k, v = kv[1].strip().lower(), kv[2].replace(",", "")
        try:
            num = float(v)
        except ValueError:
            continue
        if re.search(r"^total$|total (addresses|ip)|^addresses$|address(es)? total|total number of address", k):
            cur.total = int(num)
        elif re.search(r"addresses in use|used addresses|address(es)? used|^used$|in use", k) and "port" not in k:
            cur.used = int(num)
        elif re.search(r"(address )?(usage|utili[sz]ation)|^ratio$", k) and "port" not in k:
            cur.pct = num
        elif re.search(r"ports? (in use|used)|used ports|total used ports|allocated ports", k):
            ports_used = num
        elif re.search(r"total ports|ports? total|max(imum)? ports", k):
            ports_total = num
        elif re.search(r"port (usage|utili[sz]ation)", k):
            cur.ports_pct = num
    if cur and ports_used is not None and ports_total:
        cur.ports_pct = round(100.0 * ports_used / ports_total, 1)
    return [p for p in pools if p.usage is not None or p.ports_pct is not None]


def parse_pools(text: str, kind: str = "ip") -> list[Pool]:
    return _parse_pool_table(text, kind) or _parse_pool_blocks(text, kind)


# --------------------------------------------------------------------------- RADIUS
@dataclass
class RadiusServer(_Flag):
    group: str
    address: str
    port: str = ""
    role: str = ""            # autenticação | contabilização | ""
    state: str = "unknown"    # up | down | unknown
    state_raw: str = ""
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state != "down"

    @property
    def key(self) -> str:
        return f"{self.group}|{self.address}|{self.port}|{self.role}"


def parse_radius(text: str) -> list[RadiusServer]:
    servers: list[RadiusServer] = []
    group = ""
    for line in text.splitlines():
        g = re.search(r"(?:server[-_ ]?template[-_ ]?name|profile|radius[-_ ]?server[-_ ]?group|group[-_ ]?name)"
                      r"\s*[:=]?\s*(\S+)", line, re.I)
        if g and not re.search(_IP, line):
            group = g[1]
            continue
        ip = re.search(r"(?<![\d.])(" + _IP + r")(?:\s*:\s*|\s+)?(\d{2,5})?", line)
        if not ip or not re.match(r"\d", ip[1]) and ":" not in ip[1]:
            continue
        low = line.lower()
        st = re.search(r"\b(up|down|block(?:ed)?|dead|active|alive|unreachable|inactive|reachable|ok)\b", low)
        if not st:
            continue
        word = st[1]
        state = "down" if word in ("down", "block", "blocked", "dead", "unreachable", "inactive") else "up"
        role = ("autenticação" if re.search(r"auth", low) else "contabilização" if re.search(r"acc(ou)?nt|acct", low)
                else "")
        port = ip[2] or (re.search(r":(\d{2,5})\b", line) or [None, ""])[1]
        servers.append(RadiusServer(group or "padrão", ip[1], port or "", role, state, word.upper()))
    return servers


# --------------------------------------------------------------------------- licença
@dataclass
class License(_Flag):
    feature: str
    used: int
    installed: int
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def pct(self) -> float | None:
        return round(100.0 * self.used / self.installed, 1) if self.installed else None


def parse_license(text: str) -> list[License]:
    out: list[License] = []
    for line in text.splitlines():
        m = re.search(r"^\s*(\S.*?)\s+(\d[\d,]*)\s*/\s*(\d[\d,]*)\s*$", line)          # Huawei "x/y"
        if m and re.search(r"user|subscriber|session|bas|nat|cgn|pppoe|ipoe", m[1], re.I):
            out.append(License(re.sub(r"\s{2,}", " · ", m[1].strip()), _int(m[2]), _int(m[3])))
            continue
        m = re.match(r"^\s*([a-z][\w.-]*)\s+(\d+)\s+(\d+)\s+\d+\s+\S+", line)           # Junos tabela
        if m and re.search(r"subscriber|session|nat|cgn|pppoe|dhcp|l2tp|scale", m[1], re.I):
            out.append(License(m[1], int(m[2]), int(m[3])))
    return [x for x in out if x.installed > 0]


# --------------------------------------------------------------------------- CGNAT: sessões e placas de serviço
def parse_sessions(text: str) -> tuple[int | None, dict[str, int]]:
    per: dict[str, int] = {}
    total = None
    for line in text.splitlines():
        m = re.match(r"^\s*((?:ms|vms|sp|mams|ams|rms|si)-\d+/\d+/\d+|slot\s*\d+(?:\s*engine\s*\d+)?|"
                     r"cpu\s*\d+|\d+/\d+(?:/\d+)?)\s+(\d[\d,]*)\s*$", line, re.I)
        if m:
            per[m[1]] = _int(m[2])
            continue
        m = re.search(r"(?:total|current|valid|active)?\s*(?:nat\s*)?sessions?(?:\s*(?:count|number|table size|in use))?"
                      r"\s*[:=]\s*(\d[\d,]*)", line, re.I)
        if m:
            total = (total or 0) + _int(m[1]) if not per else total
    if per:
        total = sum(per.values())
    return total, per


@dataclass
class ServiceCard(_Flag):
    name: str
    cpu_pct: float | None = None
    mem_pct: float | None = None
    state: str = "up"
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.state != "down"


def parse_cards(text: str) -> list[ServiceCard]:
    cards: dict[str, ServiceCard] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*((?:ms|vms|sp|mams|ams|rms|si)-\d+/\d+/\d+|(?:cgn|vsu|cpu|slot|board|service[-_ ]?board)"
                     r"[\w/ -]*?\d+(?:/\d+)*)\b(.*)$", line, re.I)
        if not m:
            continue
        name, rest = m[1].strip(), m[2]
        c = cards.setdefault(name, ServiceCard(name))
        pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", rest)]
        if re.search(r"\b(down|offline|abnormal|fault|failed|absent|not present)\b", rest, re.I):
            c.state = "down"
        if pcts:
            c.cpu_pct = pcts[-1]
            if len(pcts) >= 2:
                c.mem_pct = pcts[0]
    return list(cards.values())


def command_error(output: str) -> bool:
    head = "\n".join((output or "").splitlines()[:4])
    return bool(re.search(r"^\s*(Error:|% ?Invalid|% ?Unrecognized|syntax error|unknown command|\^\s*$|"
                          r"Unrecognized command)", head, re.I | re.M))


__all__: list[Any] = ["Subscribers", "Pool", "RadiusServer", "License", "ServiceCard", "parse_subscribers",
                      "parse_pools", "parse_radius", "parse_license", "parse_sessions", "parse_cards", "command_error"]
