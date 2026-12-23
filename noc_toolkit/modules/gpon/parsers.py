"""Parsers do módulo gpon: estado e sinal das ONUs por PON.

Formatos cobertos:
- Huawei SmartAX (MA5600T/MA5800/EA5800): `display ont info 0 all` e `display ont info summary F/S/P`
- ZTE ZXA10 C300/C320 (gpon-onu_1/2/1:1) e C600/C650 (gpon_onu-1/1/1:1):
  `show gpon onu state` e `show pon power onu-rx|olt-rx <porta>`
- Nokia ISAM 7360/7342: `show equipment ont status pon` e `show equipment ont optics`
- FiberHome AN5516 (RP1000+) / AN6000 e Datacom DmOS: tabelas genéricas com cabeçalho (a validar)
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Any

from ...core.i18n import N_
from ...core.models import Severity

ONU_STATES = ("online", "offline", "los", "dying_gasp", "disabled", "unknown")
STATE_LABEL = {"online": "online", "offline": "offline", "los": "LOS", "dying_gasp": "dying-gasp",
               "disabled": N_("desativada"), "unknown": "?"}


@dataclass
class Onu:
    port: str
    onu_id: str
    sn: str = ""
    name: str = ""
    model: str = ""
    state: str = "unknown"
    state_raw: str = ""
    cause: str = ""                 # última causa de queda (LOS, dying-gasp...)
    last_down: str = ""
    rx_dbm: float | None = None     # recebido na ONU (downstream)
    tx_dbm: float | None = None     # transmitido pela ONU
    olt_rx_dbm: float | None = None # recebido na OLT (upstream)
    distance_m: float | None = None
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.port}:{self.onu_id}"

    @property
    def is_up(self) -> bool:
        return self.state == "online"

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)


@dataclass
class Pon:
    port: str
    total: int = 0
    online: int = 0
    offline: int = 0
    los: int = 0
    dying_gasp: int = 0
    disabled: int = 0
    rx_median: float | None = None
    rx_min: float | None = None
    bad_signal: int = 0
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def down_total(self) -> int:
        return self.offline + self.los + self.dying_gasp

    @property
    def is_up(self) -> bool:
        return self.online > 0 or self.total == 0

    @property
    def offline_pct(self) -> float:
        active = self.total - self.disabled
        return 100.0 * self.down_total / active if active else 0.0

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)


# --------------------------------------------------------------------------- utilidades
def norm_state(text: str) -> str:
    t = (text or "").strip().lower().replace("_", "-")
    if not t or t in ("-", "--", "n/a"):
        return "unknown"
    if re.search(r"dying|dgi\b|\bdg\b|power[- ]?off", t):
        return "dying_gasp"
    if re.search(r"\blos[i]?\b|lofi|\blof\b|loss of signal|\blosi\b|\blos-", t) or t == "los":
        return "los"
    if re.search(r"deactiv|disable|admin[- ]?down|\bshutdown", t):
        return "disabled"
    if re.search(r"^(online|working|up|operation|active-up|\bok\b)$|\bonline\b|\bworking\b|^up$", t):
        return "online"
    if re.search(r"offline|down|\bdn\b|inactive|syncmib|logging|authpass|lost|fail|unknown|initial", t):
        return "offline"
    return "unknown"


def dbm(v: Any) -> float | None:
    if v is None:
        return None
    s = str(v).strip().lower().replace("(dbm)", "").replace("dbm", "")
    if s in ("", "-", "--", "n/a", "na", "invalid", "unknown", "undefined", "none"):
        return None
    m = re.match(r"^-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    x = float(m[0])
    return None if x <= -50 or x >= 20 else x      # leituras inválidas comuns (ex.: -99, 655.35)


def split_port(port: str) -> dict[str, str]:
    """'0/1/0' -> frame 0, slot 1, pon 0 · '1/2/1' (ZTE) -> slot 2, pon 1 · '1/3' -> slot 1, pon 3."""
    parts = port.split("/")
    out = {"port": port, "slot": parts[-2] if len(parts) >= 2 else parts[0], "pon": parts[-1],
           "frame": parts[0] if len(parts) >= 3 else "0"}
    return out


def ports_in(text: str, platform: str) -> list[str]:
    """Portas PON citadas numa saída (para a 2ª rodada de comandos)."""
    found: list[str] = []
    pats = {
        "huawei": [r"^\s*(\d+)/\s*(\d+)/\s*(\d+)\s+\d+\s"],
        "zte": [r"gpon[-_]onu[-_](\d+/\d+/\d+):\d+", r"^\s*(\d+/\d+/\d+):\d+\s"],
        "nokia": [r"^\s*(\d+/\d+/\d+/\d+)\s"],
        "fiberhome": [r"^\s*(\d+)\s+(\d+)\s+\d+\s"],
        "datacom": [r"\b(?:gpon\s*)?(\d+/\d+/\d+)\b"],
    }.get(platform, [r"\b(\d+/\d+/\d+)\b"])
    for pat in pats:
        for m in re.finditer(pat, text, re.M | re.I):
            p = "/".join(g for g in m.groups() if g is not None) if len(m.groups()) > 1 else m[1]
            if p not in found:
                found.append(p)
    return found


# --------------------------------------------------------------------------- Huawei SmartAX
def parse_huawei_info_all(out: str) -> list[Onu]:
    onus: dict[str, Onu] = {}
    in_desc = False
    for line in out.splitlines():
        if re.search(r"F/S/P\s+ONT(-ID)?\s+Description", line) or re.search(r"^\s*F/S/P\s+ONT-ID\s+Description", line):
            in_desc = True
            continue
        if re.search(r"F/S/P\s+ONT\s", line):
            in_desc = False
            continue
        m = re.match(r"^\s*(\d+)/\s*(\d+)/\s*(\d+)\s+(\d+)\s+(.*)$", line)
        if not m:
            continue
        port, oid, rest = f"{m[1]}/{m[2]}/{m[3]}", m[4], m[5].strip()
        o = onus.setdefault(f"{port}:{oid}", Onu(port, oid))
        if in_desc:
            o.name = rest
            continue
        t = rest.split()
        if len(t) >= 3:
            o.sn = t[0]
            control, run = t[1].lower(), t[2]
            o.state_raw = run
            o.state = "disabled" if control.startswith("deactiv") else norm_state(run)
    return list(onus.values())


def parse_huawei_summary(out: str) -> list[Onu]:
    m = re.search(r"In port\s+(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", out)
    if not m:
        return []
    port = f"{m[1]}/{m[2]}/{m[3]}"
    onus: dict[str, Onu] = {}
    for line in out.splitlines():
        a = re.match(r"^\s*(\d+)\s+(online|offline)\s+(\S+\s+\S+|-)\s+(\S+\s+\S+|-)\s+(\S+)\s*$", line, re.I)
        if a:
            o = onus.setdefault(a[1], Onu(port, a[1]))
            o.state_raw, o.state = a[2], norm_state(a[2])
            o.last_down = "" if a[4] == "-" else a[4]
            o.cause = "" if a[5] == "-" else a[5]
            if o.state == "offline" and norm_state(o.cause) in ("los", "dying_gasp"):
                o.state = norm_state(o.cause)
            continue
        b = re.match(r"^\s*(\d+)\s+([0-9A-Fa-f]{16})\s+(\S+)\s+(\d+|-)\s+(\S+)/(\S+)\s*(.*)$", line)
        if b:
            o = onus.setdefault(b[1], Onu(port, b[1]))
            o.sn, o.model = b[2], b[3]
            o.distance_m = float(b[4]) if b[4].isdigit() else None
            o.rx_dbm, o.tx_dbm = dbm(b[5]), dbm(b[6])
            o.name = b[7].strip()
    return list(onus.values())


# --------------------------------------------------------------------------- ZTE
_ZTE_ID = r"(?:gpon[-_]onu[-_])?(\d+/\d+/\d+):(\d+)"
_ZTE_PHASES = ("working", "los", "dyinggasp", "offline", "syncmib", "logging", "authpass", "lof", "dying-gasp",
               "disable", "deactive")


def parse_zte_state(out: str) -> list[Onu]:
    res = []
    for line in out.splitlines():
        m = re.match(r"^\s*" + _ZTE_ID + r"\s+(.+)$", line, re.I)
        if not m:
            continue
        toks = m[3].split()
        phase = next((t for t in reversed(toks) if t.lower() in _ZTE_PHASES), toks[-1] if toks else "")
        o = Onu(m[1], m[2], state_raw=phase)
        admin = toks[0].lower() if toks else ""
        o.state = "disabled" if admin == "disable" else norm_state(phase)
        if o.state == "offline":
            o.cause = phase
        res.append(o)
    return res


def parse_zte_power(out: str, field_name: str) -> list[Onu]:
    res = []
    for line in out.splitlines():
        m = re.match(r"^\s*" + _ZTE_ID + r"\s+(\S+)", line, re.I)
        if m:
            o = Onu(m[1], m[2])
            setattr(o, field_name, dbm(m[3]))
            res.append(o)
    return res


# --------------------------------------------------------------------------- Nokia ISAM
def parse_nokia_status(out: str) -> list[Onu]:
    res = []
    for line in out.replace("|", " ").splitlines():
        m = re.match(r"^\s*(\d+/\d+/\d+/\d+)\s+(\d+/\d+/\d+/\d+)/(\d+)\s+(\S+)\s+(up|down)\s+(up|down)\s+(\S+)\s+(\S+)"
                     r"\s*(.*)$", line, re.I)
        if not m:
            continue
        o = Onu(m[2], m[3], sn=m[4].strip('"'))
        o.state_raw = f"adm {m[5]} / opr {m[6]}"
        o.state = "disabled" if m[5].lower() == "down" else ("online" if m[6].lower() == "up" else "offline")
        o.olt_rx_dbm = dbm(m[7])
        try:
            o.distance_m = float(m[8]) * 1000
        except ValueError:
            o.distance_m = None
        rest = m[9].split()
        o.name = rest[0].strip('"') if rest and rest[0] not in ("undefined", '""') else ""
        res.append(o)
    return res


def parse_nokia_optics(out: str) -> list[Onu]:
    res = []
    for line in out.replace("|", " ").splitlines():
        m = re.match(r"^\s*(\d+/\d+/\d+/\d+)/(\d+)\s+(\S+)\s+(\S+)(?:\s+(\S+)\s+(\S+))?", line)
        if m:
            o = Onu(m[1], m[2], rx_dbm=dbm(m[3]), tx_dbm=dbm(m[4]))
            if m[6] is not None:
                o.olt_rx_dbm = dbm(m[6])
            res.append(o)
    return res


# --------------------------------------------------------------------------- genérico (FiberHome, Datacom)
_COLS = {
    "slot": r"^slot$",
    "pon": r"^(pon|link|port|pon ?port|pon ?id)$",
    "port": r"^(interface|pon interface|gpon|f/s/p|s/p)$",
    "onu": r"^(onu|ont|id|onu ?id|ont ?id|onu ?no|onuid|index|onu ?index)$",
    "sn": r"(^sn$|serial|phy ?id|^mac$|^physical)",
    "state": r"^(ost|oper ?state|oper|operational ?state|onu ?state|state|status|run ?state|phase ?state|link ?state)$",
    "rx": r"^(rx|rx ?power|onu ?rx|rx ?\(dbm\)|rx ?optical ?power|receive ?power|onu ?rx ?power|rxpower)",
    "tx": r"^(tx|tx ?power|onu ?tx|tx ?\(dbm\)|tx ?optical ?power|txpower)",
    "olt_rx": r"^(olt ?rx|olt-rx|olt ?rx ?power|upstream)",
    "name": r"^(name|desc|description|onu ?name|alias)$",
    "cause": r"(cause|reason|last ?down|^why$)",
    "model": r"^(onu ?type|type|model|equipment ?id)$",
}


def _field_of(text: str) -> str:
    low = re.sub(r"\s+", " ", text.lower())
    for name in ("olt_rx", "rx", "tx", "state", "sn", "cause", "name", "model", "slot", "pon", "port", "onu"):
        if re.search(_COLS[name], low):
            return name
    return ""


def _header_cols(header: str) -> list[tuple[int, str, str]]:
    """Colunas do cabeçalho: (início, texto, campo). Junta palavras de títulos compostos ("Oper State")."""
    toks = [(m.start(), m.group(0)) for m in re.finditer(r"\S+", header)]
    cols: list[tuple[int, str, str]] = []
    i = 0
    while i < len(toks):
        for n in (3, 2, 1):
            grp = toks[i:i + n]
            if len(grp) < n:
                continue
            if n > 1 and any(grp[k + 1][0] - (grp[k][0] + len(grp[k][1])) != 1 for k in range(n - 1)):
                continue
            text = " ".join(t for _unused, t in grp)
            f = _field_of(text)
            if f or n == 1:
                cols.append((grp[0][0], text, f))
                i += n
                break
    # se "ST" e "OST" coexistem (FiberHome), o estado da ONU é o OST
    if any(t.lower() == "ost" for _unused, t, _unused in cols):
        cols = [(p, t, "" if (f == "state" and t.lower() != "ost") else f) for p, t, f in cols]
    seen: set[str] = set()
    out = []
    for p, t, f in cols:                      # vale a 1ª coluna de cada campo
        out.append((p, t, "" if f in seen else f))
        if f:
            seen.add(f)
    return out


def parse_generic_table(out: str, port_hint: str = "") -> list[Onu]:
    res: list[Onu] = []
    cols: list[tuple[int, str, str]] = []
    for line in out.splitlines():
        if not line.strip() or re.match(r"^\s*[-=+|]{4,}\s*$", line):
            continue
        hc = _header_cols(line)
        if sum(1 for _unused, _unused, f in hc if f) >= 2 and any(f == "onu" for _unused, _unused, f in hc) and not re.search(r"\d{3,}", line):
            cols = hc
            continue
        if not cols:
            continue
        vals: dict[str, str] = {}
        # cada grupo de texto (separado por 2+ espaços, ou 1 espaço entre números) vai para a
        # última coluna que começa até 3 caracteres depois dele
        for m in re.finditer(r"\S+(?: (?!\s)\S+)*", line):
            text = m.group(0)
            parts = [(m.start(), text)]
            if re.fullmatch(r"(?:\S+ )+\S+", text) and all(re.fullmatch(r"-?[\d.]+|--|-|up|dn|down|N/A", t, re.I)
                                                          for t in text.split()):
                parts, pos = [], m.start()
                for t in text.split(" "):
                    parts.append((pos, t))
                    pos += len(t) + 1
            for start, val in parts:
                col = None
                for p, _unused, f in cols:
                    if p <= start + 3:
                        col = f
                if col and col not in vals:
                    vals[col] = val
        onu = vals.get("onu", "")
        m = re.match(r"^(?:\S*?)(\d+(?:/\d+)*)[:/](\d+)$", onu)
        if m and not vals.get("port") and not vals.get("slot"):
            port, oid = m[1], m[2]
        else:
            oid = re.sub(r"\D", "", onu.split()[0]) if onu else ""
            if vals.get("slot") and vals.get("pon"):
                port = f"{vals['slot'].split()[0]}/{vals['pon'].split()[0]}"
            elif vals.get("port"):
                pm = re.search(r"\d+(?:/\d+)+", vals["port"])
                port = pm[0] if pm else vals["port"]
            else:
                port = port_hint
        if not oid or not port:
            continue
        o = Onu(port, oid, sn=vals.get("sn", "").split()[0] if vals.get("sn") else "",
                name=vals.get("name", ""), model=vals.get("model", ""),
                cause="" if vals.get("cause", "").strip("-") == "" else vals["cause"])
        if "state" in vals:
            o.state_raw = vals["state"]
            o.state = norm_state(vals["state"])
            if o.state == "offline" and norm_state(o.cause) in ("los", "dying_gasp"):
                o.state = norm_state(o.cause)
        o.rx_dbm = dbm(vals.get("rx"))
        o.tx_dbm = dbm(vals.get("tx"))
        o.olt_rx_dbm = dbm(vals.get("olt_rx"))
        res.append(o)
    return res


# --------------------------------------------------------------------------- despacho
def parse_output(platform: str, command: str, out: str, port_hint: str = "") -> list[Onu]:
    c = command.lower()
    if platform == "huawei":
        if "summary" in c:
            return parse_huawei_summary(out)
        return parse_huawei_info_all(out)
    if platform == "zte":
        if "power" in c:
            return parse_zte_power(out, "olt_rx_dbm" if "olt-rx" in c else "rx_dbm")
        return parse_zte_state(out)
    if platform == "nokia":
        return parse_nokia_optics(out) if "optics" in c else parse_nokia_status(out)
    return parse_generic_table(out, port_hint)


def merge(onus: list[Onu]) -> dict[str, Onu]:
    merged: dict[str, Onu] = {}
    for o in onus:
        cur = merged.get(o.key)
        if cur is None:
            merged[o.key] = o
            continue
        for f in ("sn", "name", "model", "state_raw", "cause", "last_down"):
            if getattr(o, f) and not getattr(cur, f):
                setattr(cur, f, getattr(o, f))
        if o.state != "unknown" and (cur.state == "unknown" or o.state in ("los", "dying_gasp")):
            cur.state = o.state
        for f in ("rx_dbm", "tx_dbm", "olt_rx_dbm", "distance_m"):
            if getattr(o, f) is not None:
                setattr(cur, f, getattr(o, f))
    return merged


def build_pons(onus: list[Onu]) -> list[Pon]:
    pons: dict[str, Pon] = {}
    for o in onus:
        p = pons.setdefault(o.port, Pon(o.port))
        p.total += 1
        if o.state == "online":
            p.online += 1
        elif o.state == "los":
            p.los += 1
        elif o.state == "dying_gasp":
            p.dying_gasp += 1
        elif o.state == "disabled":
            p.disabled += 1
        elif o.state == "offline":
            p.offline += 1
    for p in pons.values():
        rx = [o.rx_dbm for o in onus if o.port == p.port and o.rx_dbm is not None and o.state == "online"]
        if rx:
            p.rx_median = round(statistics.median(rx), 2)
            p.rx_min = min(rx)
    return sorted(pons.values(), key=lambda p: [int(x) if x.isdigit() else x for x in p.port.split("/")])
