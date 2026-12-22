"""Parsers do módulo environment.

- Fontes, ventiladores e sensores de temperatura (Huawei, Junos, Cisco IOS/XE/XR/NX-OS, Datacom, EXOS)
- Módulos ópticos (DDM): Rx/Tx, temperatura, tensão e corrente, com limiares do próprio módulo
- Contadores de interface: pacotes, erros e CRC (o delta é calculado entre execuções)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from ...core.models import Severity
from ..ospf_mpls.common import xml_root as _xml_root
from ...core.i18n import msg as _

NO_LIGHT_DBM = -40.0


def xml_root(output: str):
    try:
        return _xml_root(output)
    except Exception:  # noqa: BLE001 - saída sem XML válido = não reconhecida
        return None


def _tag(el) -> str:
    return el.tag.split("}")[-1]


def _child(el, *names: str) -> str | None:
    for c in el:
        if _tag(c) in names:
            return (c.text or "").strip()
    return None


def _attr_c(el, *names: str) -> float | None:
    """Valor em Celsius de um elemento Junos (atributo junos:celsius ou número inicial)."""
    for c in el:
        if _tag(c) in names:
            for k, v in c.attrib.items():
                if k.endswith("celsius"):
                    return _f(v)
            return _f(c.text)
    return None


def _f(v: Any) -> float | None:
    """Número de um texto: '-3.12', '-3.12dBm', '- Inf', 'N/A' -> float | -40 | None."""
    if v is None:
        return None
    s = str(v).strip()
    if re.fullmatch(r"-\s*inf(inity)?|-?\s*Inf", s, re.I) or s.lower() in ("-inf", "- inf"):
        return NO_LIGHT_DBM
    m = re.match(r"^\s*(-?\s?\d+(?:\.\d+)?)", s)
    if not m:
        return None
    x = float(m[1].replace(" ", ""))
    return NO_LIGHT_DBM if math.isinf(x) or x < NO_LIGHT_DBM else x


def command_error(output: str) -> str | None:
    head = "\n".join((output or "").splitlines()[:4])
    m = re.search(r"^\s*(Error:|% ?Invalid|% ?Incomplete|% ?Ambiguous|% ?Unknown|syntax error|unknown command"
                  r"|Unrecognized command|\^\s*$)", head, re.I | re.M)
    if not m:
        return None
    return head[m.start():].splitlines()[0].strip() or _("erro na execução do comando")


def kinds_of(command: str) -> set[str]:
    c = command.lower()
    if "transceiver" in c or "optic" in c:
        return {"optics"}
    if re.search(r"rxerrors|txerrors|ports statistics|\binterfaces?\b", c):
        return {"errors"}
    if re.search(r"environment (power|fan|temp)", c):
        return {"power"} if "power" in c else {"fans"} if "fan" in c else {"temperature"}
    if "environment" in c or re.search(r"display device\b", c):
        return {"power", "fans", "temperature"}
    if "power" in c:
        return {"power"}
    if "fan" in c:
        return {"fans"}
    if "temperature" in c:
        return {"temperature"}
    return set()


# =========================================================================== componentes
@dataclass
class Component:
    kind: str                      # power | fans | temperature
    name: str
    status: str = "unknown"        # ok | warning | fail | absent | unknown
    status_text: str = ""
    celsius: float | None = None
    warn_c: float | None = None    # limiar do equipamento (alerta / major)
    crit_c: float | None = None    # limiar do equipamento (crítico / fatal / shutdown)
    detail: str = ""
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def is_up(self) -> bool:
        return self.status in ("ok", "warning", "unknown")

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)


_ABSENT = re.compile(r"\b(absent|not[ -]?present|notpresent|empty|not installed|missing|removed)\b", re.I)
_FAIL = re.compile(r"\b(fail\w*|faulty|fault|abnormal|critical|bad|error|not ok|notok|down|offline|"
                   r"powered off|no power|notsupply|not supply|shutdown|alarm|fatal|major|stopped|stalled)\b", re.I)
_WARN = re.compile(r"\b(warn\w*|minor|high|degraded|unstable|testing|check)\b", re.I)
_OK = re.compile(r"\b(ok|normal|good|present|powered on|operational|on|up|online|active|supply|"
                 r"running|green|yes|nominal|registered|auto)\b", re.I)


def norm_status(text: str) -> str:
    t = (text or "").strip()
    if not t or t in ("-", "--", "N/A", "NA"):
        return "unknown"
    if _ABSENT.search(t):
        return "absent"
    if _FAIL.search(t):
        return "fail"
    if _WARN.search(t):
        return "warning"
    if _OK.search(t):
        return "ok"
    return "unknown"


_STATUS_WORDS = re.compile(r"\b(normal|abnormal|ok|good|fail\w*|faulty|absent|present|notpresent|not present|"
                           r"supply|notsupply|critical|major|minor|warning|fatal|high|low|powered on|"
                           r"powered off|operational|on|off|yes|no|up|down|empty)\b", re.I)


_UNIT = re.compile(r"^(C|°C|W|%|RPM|V|A|mV|mA|Celsius|deg|\(C\)|\(W\))$", re.I)
_NUMCOL = re.compile(r"current|curtemp|temp|reading|value|thresh|major|minor|fatal|critical|crit|shutdown|"
                     r"upper|lower|high|low|alarm|adapt|max|min|normal|resume|speed|rpm|output|input|capacity|"
                     r"power|actual|total", re.I)


def _status_match(s: str):
    sw = None
    for m in _STATUS_WORDS.finditer(s):
        sw = m
        if m.group(0).lower() not in ("present", "yes", "on"):
            break
    return sw


def _name_from(tokens: list[str], cap: int = 3) -> str:
    keep = [tokens[0]] if tokens else []
    for t in tokens[1:]:
        if t in ("-", "--", ":") or not re.search(r"[A-Za-z]", t) or _STATUS_WORDS.fullmatch(t):
            continue
        keep.append(t)
    return " ".join(keep[:cap]).rstrip(":")


def _header_numeric_cols(header: str) -> tuple[int, list[str]]:
    """(nº de colunas descritivas antes da 1ª coluna numérica/status, nomes das colunas numéricas)."""
    toks = [t for t in header.split() if not re.fullmatch(r"\(.*\)", t)]
    lead, cols, seen_num = 0, [], False
    prev = ""
    for t in toks:
        tl = t.lower()
        if tl in ("status", "state") or tl.startswith("status"):
            seen_num = True
            prev = tl
            continue
        if _NUMCOL.search(tl) and not (tl == "temp" and prev in ("current", "temperature")):
            seen_num = True
            cols.append(tl)
        elif not seen_num:
            lead += 1
        prev = tl
    return lead, cols


def _temp_name(header: str, values: list[str]) -> str:
    words = [t for t in header.split() if not re.fullmatch(r"\(.*\)", t)][:len(values)]
    parts = []
    for w, v in zip(words, values):
        if v in ("-", "--", ":"):
            continue
        if re.search(r"[A-Za-z]", v):
            parts.append(v)
        elif w.lower() in ("slot", "sensor", "module", "card", "unit", "chassis/slot", "chassis", "location"):
            parts.append(f"{w.capitalize()} {v}")
    return " · ".join(parts) or " ".join(values)


def _assign_temp(c: "Component", cols: list[str], values: list[float | None]) -> None:
    named = dict(zip(cols, values))

    def pick(*keys: str) -> float | None:
        for k in keys:
            for col, v in named.items():
                if k in col and v is not None:
                    return v
        return None

    c.celsius = pick("current", "curtemp", "temp", "reading", "value")
    minor = pick("minor", "upper", "high", "alarm")
    major = pick("major")
    crit = pick("fatal", "critical", "crit", "shutdown", "max")
    c.warn_c = minor if minor is not None else major
    c.crit_c = crit if crit is not None else (major if minor is not None else None)
    if c.warn_c is not None and c.crit_c is not None and c.warn_c > c.crit_c:
        c.warn_c, c.crit_c = c.crit_c, c.warn_c


def parse_kv_components(out: str) -> list[Component]:
    """Blocos "PowerSupply 1 information: / State: ..." e linhas "Fan-1: Operational" (EXOS, Datacom)."""
    comps: list[Component] = []
    block = None
    for line in out.splitlines():
        m = re.match(r"^\s*((?:Power ?Supply|PSU|PS|Fan ?Tray|FanTray|Fan|PEM)[ -]?\w*)\s+information\s*:?\s*$",
                     line, re.I)
        if m:
            block = m[1].strip()
            continue
        kv = re.match(r"^\s*([A-Za-z][\w -]*?)\s*:\s*(.+?)\s*$", line)
        if not kv:
            continue
        key, val = kv[1].strip(), kv[2].strip()
        if block and key.lower() == "state":
            kind = _kind_of_name(block, "power")
            comps.append(Component(kind, block, norm_status(val), val))
        elif re.match(r"^(fan|psu|power supply|ps)[ -]?\d+$", key, re.I):
            comps.append(Component(_kind_of_name(key, "fans"), key, norm_status(val), val,
                                   detail=(re.search(r"\d+\s*RPM", val, re.I) or [""])[0]))
    for m in re.finditer(r"^\s*(.*?(?:FAN|PS-?\d|POWER SUPPLY|PEM|TEMPERATURE)[\w -]*?)\s+is\s+(.+?)\s*$", out,
                         re.I | re.M):
        name = re.sub(r"^Switch\s+\d+:\s*", "", m[1].strip())
        comps.append(Component(_kind_of_name(name, "temperature"), name, norm_status(m[2]), m[2]))
    return comps


def _xr_temperatures(out: str) -> list[Component]:
    comps, loc = [], ""
    for line in out.splitlines():
        m = re.match(r"^(\d+/\S+)\s*$", line)
        if m:
            loc = m[1]
            continue
        m = re.match(r"^\s+(\S+)\s+(-?\d+(?:\.\d+)?)\s+((?:-?\d+\s+){5}-?\d+)\s*$", line)
        if m:
            th = [float(x) for x in m[3].split()]
            c = Component("temperature", f"{loc} {m[1]}".strip(), "ok", "", celsius=float(m[2]),
                          warn_c=th[3], crit_c=th[5])
            comps.append(c)
    return comps


def parse_table_components(out: str, default_kind: str) -> list[Component]:
    """Tabelas com cabeçalho (Huawei display power/fan/temperature, EXOS, NX-OS, Cisco XE/XR, Datacom)."""
    if re.search(r"\(deg C\)|Crit\s+Major\s+Minor", out):
        return _xr_temperatures(out)
    comps: list[Component] = []
    header = ""
    section_kind = default_kind
    for line in out.splitlines():
        s = line.strip()
        if not s or re.match(r"^[-=*_ ]{4,}$", s):
            continue
        low = s.lower()
        if re.search(r"alarms?\s*:|threshold\s*:|zone speed|air filter|^voltage\s*:", low):
            continue
        if re.match(r"^(fans?|power suppl(y|ies)|power|temperatures?|temp)\s*:?\s*$", low):
            section_kind = _kind_of_name(s, section_kind)
            header = ""
            continue
        if "fan_" in low or (re.search(r"\b(status|state)\b", low)
                             and not re.search(r"(?<![A-Za-z])\d+(?![A-Za-z])", s)
                             and not re.search(r"\b(ok|abnormal|fail\w*|faulty|absent|good|bad|powered)\b", low)):
            header = line
            continue
        if re.match(r"^\s*(state|numfan|partinfo|input|fan-?\d+|ps-?\d+)\s*:", s, re.I):
            continue                                   # pares chave: valor (EXOS) — parse_kv_components
        if re.match(r"^.*\bis\s+\S", s) and re.search(r"FAN|PS-?\d|POWER SUPPLY|PEM|TEMPERATURE", s, re.I):
            continue  # tratado em parse_kv_components
        toks = s.split()
        if len(toks) < 2:
            continue
        sw = _status_match(s)
        if not sw:
            # XR "show environment fan": sem coluna de status; rotação 0 = ventilador parado
            if header and "fan_" in header.lower() and re.match(r"^\d+/\S+", toks[0]):
                rpms = [int(t) for t in toks[1:] if t.isdigit()]
                if rpms:
                    bad = [i for i, r in enumerate(rpms) if r == 0]
                    comps.append(Component("fans", _name_from(toks, 2), "fail" if bad else "ok",
                                           _("FAN_{bad} 0 rpm", bad=bad[0]) if bad else _("rotação normal"),
                                           detail=" / ".join(f"{r} rpm" for r in rpms)))
            continue
        before = s[:sw.start()].split()
        kind = "temperature" if re.search(r"\d\s*Celsius", s) else _kind_of_name(" ".join(before), section_kind)
        if kind == "temperature" and re.search(r"\d\s*(V|A|W|mV|mA)\b(?!\w)", s[sw.end():]) \
                and not re.search(r"temp", " ".join(before), re.I):
            continue                                   # Vin/Iin etc. (Cisco XE)
        status_text = " ".join(m.group(0) for m in _STATUS_WORDS.finditer(s)
                               if m.group(0).lower() not in ("present", "yes"))
        if re.fullmatch(r"\s*no\s*", status_text, re.I):
            status_text = "absent"
        st = norm_status(status_text or sw.group(0))
        if kind == "temperature":
            lead, cols = _header_numeric_cols(header) if header else (0, [])
            name = _temp_name(header, toks[:lead]) if lead and not re.search(r"Celsius", s) else _name_from(before, 4)
            if any(x.kind == "temperature" and x.name == name for x in comps):
                name = f"{name} #{sum(1 for x in comps if x.kind == 'temperature' and x.name.split(' #')[0] == name) + 1}"
            c = Component("temperature", name, st, status_text)
            cel = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:Celsius|Degree|°C|C\b)", s)
            par = re.search(r"\(\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*\)", s)
            if cel and (par or not cols):
                c.celsius = float(cel[1])
                if par:
                    vals = [_f(x) for x in par.groups()]
                    c.warn_c, c.crit_c = vals[0] if vals[0] is not None else vals[1], vals[2]
            elif cols:
                rest = toks[lead:] if lead else s[sw.end():].split()
                values = [_f(t) if re.fullmatch(r"-?\d+(?:\.\d+)?|NA|N/A|--?", t) else None
                          for t in rest if not _STATUS_WORDS.fullmatch(t) and not _UNIT.match(t)]
                _assign_temp(c, cols, values)
            if c.celsius is None:
                continue
            comps.append(c)
        else:
            name = _name_from(before, 2)
            comps.append(Component(kind, name, st, status_text))
    return comps


def _kind_of_name(name: str, default: str) -> str:
    n = name.upper()
    if re.search(r"PWR|PSU|POWER|PEM|PM\d|\bPS-?\d|\bPS\b|SUPPLY", n) and "FAN" not in n:
        return "power"
    if re.search(r"FAN|BLOWER|FT\d", n):
        return "fans"
    if re.search(r"TEMP|SENSOR|INLET|OUTLET|CPU|ASIC|BOARD|HOTSPOT", n):
        return "temperature"
    return default


def parse_huawei_s_fan(out: str) -> list[Component]:
    """display fan em blocos: "Slot 17 :" seguido de "[1]  Normal  50%" (NE)."""
    comps: list[Component] = []
    slot = ""
    for line in out.splitlines():
        m = re.match(r"^\s*Slot\s+(\S+?)\s*:", line)
        if m:
            slot = m[1]
            continue
        m = re.match(r"^\s*\[?(\d+(?:-\d+)?)\]?\s+(\w+)\s+(\d+%)", line)
        if m and slot:
            comps.append(Component("fans", f"FAN slot {slot} [{m[1]}]", norm_status(m[2]), m[2], detail=m[3]))
    return comps


def parse_junos_environment(out: str) -> list[Component]:
    root = xml_root(out)
    if root is None:
        return []
    comps: list[Component] = []
    for item in (e for e in root.iter() if _tag(e) == "environment-item"):
        name = _child(item, "name") or "?"
        cls = (_child(item, "class") or "").lower()
        status = _child(item, "status") or ""
        kind = ("temperature" if cls.startswith("temp") else "fans" if cls.startswith("fan")
                else "power" if cls.startswith("power") or "pem" in name.lower() or "psm" in name.lower()
                else _kind_of_name(name, "temperature"))
        c = Component(kind, name, norm_status(status), status)
        if kind == "temperature":
            c.celsius = _attr_c(item, "temperature")
        if kind == "fans":
            c.detail = _child(item, "comment") or ""
        comps.append(c)
    return comps


def parse_components(platform: str, out: str, kinds: set[str]) -> list[Component]:
    if "<rpc-reply" in out or platform == "juniper":
        comps = parse_junos_environment(out)
    else:
        default = next(iter(kinds)) if len(kinds) == 1 else "temperature"
        if re.search(r"^\s*Slot\s+\S+\s*:\s*$", out, re.M):
            comps = parse_huawei_s_fan(out)
        else:
            kv = parse_kv_components(out)
            block_style = any(not re.search(r"\bis\b", c.status_text) and c.name for c in kv) and \
                re.search(r"information\s*:|^\s*Fan-?\d+\s*:", out, re.I | re.M)
            comps = kv if block_style else kv + parse_table_components(out, default)
    return [c for c in comps if c.kind in kinds]


# =========================================================================== ópticos
@dataclass
class Optic:
    interface: str
    temp_c: float | None = None
    voltage: float | None = None
    bias_ma: float | None = None
    tx_dbm: float | None = None
    rx_dbm: float | None = None
    th: dict[str, float] = field(default_factory=dict)     # rx_low_alarm, rx_low_warn, ..., temp_high_alarm
    flags: dict[str, str] = field(default_factory=dict)    # rx/tx/temp -> "++" "+" "-" "--" (Cisco)
    media: str = ""
    lanes: int = 1
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    @property
    def no_light(self) -> bool:
        return self.rx_dbm is not None and self.rx_dbm <= -30

    @property
    def is_up(self) -> bool:
        return not self.no_light

    @property
    def rx_margin(self) -> float | None:
        low = self.th.get("rx_low_alarm")
        return None if self.rx_dbm is None or low is None or self.no_light else round(self.rx_dbm - low, 2)

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)


def _metric_of(key: str) -> str | None:
    k = key.lower()
    if "temp" in k:
        return "temp"
    if re.search(r"\brx\b|receive|input power|rx ?power|rxpower", k):
        return "rx"
    if re.search(r"\btx\b|transmit|output power|tx ?power|txpower", k):
        return "tx"
    if "volt" in k or "vcc" in k:
        return "voltage"
    if "bias" in k or "current" in k:
        return "bias"
    return None


def _threshold_of(key: str) -> str | None:
    k = key.lower()
    if "threshold" not in k and "alarm" not in k and "warn" not in k:
        return None
    side = "high" if "high" in k else "low" if "low" in k else None
    if not side:
        return None
    level = "warn" if "warn" in k else "alarm"
    return f"{side}_{level}"


_KV = re.compile(r"([A-Za-z][\w ()/°.+-]*?)\s*:\s*(-\s?inf|-?\d+(?:\.\d+)?|N/?A|-{1,2}(?=\s|$)|[A-Za-z][\w -]*)",
                 re.I)
_BLOCK = re.compile(r"^\s*(?:(\S+)\s+transceiver (?:information|diagnostic)|Port\s*:\s*(\S+)|"
                    r"Interface\s*:?\s*(\S+)\s*$|Transceiver information of\s+(\S+))", re.I)


def parse_kv_optics(out: str) -> list[Optic]:
    """Blocos "chave : valor" — Huawei transceiver verbose, EXOS transceiver detail, Datacom."""
    optics: list[Optic] = []
    cur: Optic | None = None
    metric = None
    for line in out.splitlines():
        b = _BLOCK.match(line)
        if b:
            name = next(g for g in b.groups() if g).rstrip(":")
            cur = Optic(name)
            optics.append(cur)
            metric = None
            continue
        if cur is None:
            continue
        for m in _KV.finditer(line):
            key, val = m[1].strip(), m[2].strip()
            if re.search(r"type|vendor|media|wave", key, re.I) and not cur.media and re.search(r"type", key, re.I):
                cur.media = val
                continue
            th = _threshold_of(key)
            met = _metric_of(key) or (metric if th else None)
            if key.lower().startswith("status") and met is None and metric and val not in ("-", "--"):
                cur.flags[metric] = val
                continue
            if met is None:
                continue
            num = _f(val)
            if th:
                if num is not None and met in ("rx", "tx", "temp"):
                    cur.th[f"{met}_{th}"] = num
                continue
            metric = met
            if num is None:
                continue
            if met == "temp":
                cur.temp_c = num
            elif met == "rx":
                cur.rx_dbm = num if cur.rx_dbm is None else min(cur.rx_dbm, num)
            elif met == "tx":
                cur.tx_dbm = num if cur.tx_dbm is None else min(cur.tx_dbm, num)
            elif met == "voltage":
                cur.voltage = num
            elif met == "bias":
                cur.bias_ma = num
    # Huawei "RX Power High Threshold" sem "alarm/warn" vira alarme (já tratado em _threshold_of)
    return [o for o in optics if o.rx_dbm is not None or o.tx_dbm is not None or o.temp_c is not None]


def parse_cisco_transceiver_table(out: str) -> list[Optic]:
    """show interfaces transceiver (IOS/XE): tabela com flags ++ + - -- após cada valor."""
    optics = []
    for line in out.splitlines():
        toks = line.split()
        if len(toks) < 4 or not re.match(r"^[A-Za-z]{2,}[\d/.:]+$", toks[0]):
            continue
        vals: list[tuple[float | None, str]] = []
        for t in toks[1:]:
            if t in ("++", "+", "-", "--") and vals:
                vals[-1] = (vals[-1][0], t)
            elif re.fullmatch(r"-?\d+(?:\.\d+)?|N/?A|-inf", t, re.I):
                vals.append((_f(t), ""))
        if len(vals) < 5:
            continue
        o = Optic(toks[0], temp_c=vals[0][0], voltage=vals[1][0], bias_ma=vals[2][0], tx_dbm=vals[3][0],
                  rx_dbm=vals[4][0])
        for key, (_unused, fl) in zip(("temp", "voltage", "bias", "tx", "rx"), vals[:5]):
            if fl:
                o.flags[key] = fl
        optics.append(o)
    return optics


def parse_cisco_transceiver_detail(out: str) -> list[Optic]:
    """NX-OS `show interface transceiver details` (e IOS-XE detail em blocos por interface)."""
    optics: list[Optic] = []
    cur: Optic | None = None
    for line in out.splitlines():
        m = re.match(r"^((?:Ethernet|Eth|Gi|Te|Fo|Hu|TwentyFive|GigabitEthernet|TenGigabitEthernet)\S*)\s*$", line)
        if m:
            cur = Optic(m[1])
            optics.append(cur)
            continue
        if cur is None:
            continue
        if re.search(r"transceiver is not present", line, re.I):
            optics.pop()
            cur = None
            continue
        t = re.match(r"^\s*type is\s+(.+)$", line)
        if t:
            cur.media = t[1].strip()
            continue
        r = re.match(r"^\s*(Temperature|Voltage|Current|Tx Power|Rx Power)\s+(.*)$", line)
        if not r:
            continue
        nums = [_f(x) for x in re.findall(r"-?\s?\d+(?:\.\d+)?|-inf|N/A", r[2])]
        if not nums:
            continue
        key = {"Temperature": "temp", "Voltage": "voltage", "Current": "bias", "Tx Power": "tx",
               "Rx Power": "rx"}[r[1]]
        flag = re.search(r"(\+\+|--|\+|-)\s*$", r[2].strip())
        if flag and not re.search(r"\d\s*(?:C|V|mA|dBm)\s*$", r[2].strip()):
            cur.flags[key] = flag[1]
        if key == "temp":
            cur.temp_c = nums[0]
        elif key == "voltage":
            cur.voltage = nums[0]
        elif key == "bias":
            cur.bias_ma = nums[0]
        elif key == "tx":
            cur.tx_dbm = nums[0] if cur.tx_dbm is None else min(cur.tx_dbm, nums[0])
        else:
            cur.rx_dbm = nums[0] if cur.rx_dbm is None else min(cur.rx_dbm, nums[0])
        if len(nums) >= 5 and key in ("temp", "tx", "rx"):
            for name, v in zip(("high_alarm", "low_alarm", "high_warn", "low_warn"), nums[1:5]):
                if v is not None:
                    cur.th.setdefault(f"{key}_{name}", v)
    return [o for o in optics if o.rx_dbm is not None or o.tx_dbm is not None or o.temp_c is not None]


def parse_junos_optics(out: str) -> list[Optic]:
    root = xml_root(out)
    if root is None:
        return []
    optics = []
    for pi in (e for e in root.iter() if _tag(e) == "physical-interface"):
        name = _child(pi, "name") or "?"
        diag = next((c for c in pi if _tag(c) == "optics-diagnostics"), None)
        if diag is None:
            continue
        o = Optic(name)
        o.temp_c = _attr_c(diag, "module-temperature")
        o.voltage = _f(_child(diag, "module-voltage"))
        o.bias_ma = _f(_child(diag, "laser-bias-current"))
        tx = _f(_child(diag, "laser-output-power-dbm"))
        rx = _f(_child(diag, "rx-signal-avg-optical-power-dbm", "laser-rx-optical-power-dbm"))
        lanes = [c for c in diag if _tag(c) == "optics-diagnostics-lane-values"]
        if lanes:
            o.lanes = len(lanes)
            txs = [_f(_child(ln, "laser-output-power-dbm")) for ln in lanes]
            rxs = [_f(_child(ln, "laser-receiver-power-dbm", "laser-rx-optical-power-dbm")) for ln in lanes]
            txs, rxs = [x for x in txs if x is not None], [x for x in rxs if x is not None]
            tx = min(txs) if txs else tx
            rx = min(rxs) if rxs else rx
        o.tx_dbm, o.rx_dbm = tx, rx
        for met, prefix in (("rx", "laser-rx-power"), ("tx", "laser-tx-power")):
            for side in ("high", "low"):
                for lvl, jl in (("alarm", "alarm"), ("warn", "warn")):
                    v = _f(_child(diag, f"{prefix}-{side}-{jl}-threshold-dbm"))
                    if v is not None:
                        o.th[f"{met}_{side}_{lvl}"] = v
        for side in ("high", "low"):
            for lvl in ("alarm", "warn"):
                v = _attr_c(diag, f"module-temperature-{side}-{lvl}-threshold")
                if v is not None:
                    o.th[f"temp_{side}_{lvl}"] = v
        if o.rx_dbm is not None or o.tx_dbm is not None or o.temp_c is not None:
            optics.append(o)
    return optics


def parse_optics(platform: str, out: str) -> list[Optic]:
    if "<rpc-reply" in out or platform == "juniper":
        return parse_junos_optics(out)
    if re.search(r"Rx Power \(dBm\)|^\s*Port\s+\(Celsius\)", out, re.M) and platform.startswith("cisco"):
        return parse_cisco_transceiver_table(out)
    if platform.startswith("cisco"):
        o = parse_cisco_transceiver_detail(out)
        return o or parse_cisco_transceiver_table(out)
    return parse_kv_optics(out)


# =========================================================================== contadores
@dataclass
class IfCounters:
    interface: str
    oper: str = ""                 # up | down | admin-down | ""
    description: str | None = None  # "" = sem descrição; None = a saída não informa (não avalia)
    in_pkts: int | None = None
    out_pkts: int | None = None
    in_errors: int | None = None
    out_errors: int | None = None
    crc: int | None = None
    # preenchidos na comparação com a execução anterior
    d_crc: int | None = None
    d_errors: int | None = None
    d_pkts: int | None = None
    rate: float | None = None          # erros / pacotes no intervalo (ou acumulado)
    interval_s: float | None = None
    cumulative: bool = True
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)

    def as_state(self) -> dict[str, Any]:
        return {"in_pkts": self.in_pkts, "out_pkts": self.out_pkts, "in_errors": self.in_errors,
                "out_errors": self.out_errors, "crc": self.crc}

    @property
    def errors(self) -> int:
        return (self.in_errors or 0) + (self.out_errors or 0)

    @property
    def pkts(self) -> int:
        return (self.in_pkts or 0) + (self.out_pkts or 0)


def _i(m) -> int | None:
    return int(m[1].replace(",", "")) if m else None


def _first(*matches) -> int | None:
    for m in matches:
        if m:
            return _i(m)
    return None


# descrição padrão do VRP antigo ("HUAWEI, Quidway Series, GigabitEthernet0/0/1 Interface") não é descrição
_HW_DEFAULT_DESC = re.compile(r"^HUAWEI,\s.*\bInterface$", re.I)


def _if_description(text: str) -> str:
    """Descrição no bloco de `display interface`/`show interfaces`. Sem a linha (Cisco omite quando não há) = ""."""
    m = re.search(r"^[ \t]*Description[ \t]*:[ \t]*(.*?)[ \t]*$", text, re.M)
    d = m[1] if m else ""
    return "" if _HW_DEFAULT_DESC.match(d) else d


def parse_cisco_huawei_interfaces(out: str) -> list[IfCounters]:
    """Blocos de `show interfaces` (IOS/XE/XR/NX-OS) e `display interface` (Huawei)."""
    blocks: list[tuple[str, str, list[str]]] = []
    for line in out.splitlines():
        m = (re.match(r"^(\S+) is (administratively down|up|down|deleted)", line)
             or re.match(r"^(\S+) current state\s*:\s*(.+?)(?:\s*\(|$)", line))
        if m and not line.startswith(" "):
            state = m[2].strip().lower()
            state = ("admin-down" if "administratively" in state or "administratively" in line.lower()
                     else "up" if state.startswith("up") else "down")
            blocks.append((m[1], state, []))
        elif blocks:
            blocks[-1][2].append(line)
    res = []
    for name, state, lines in blocks:
        text = "\n".join(lines)
        out_idx = re.search(r"^\s*(Output\s*:|TX\s*$|\d+ packets output|\d+ output packets)", text, re.M | re.I)
        tin, tout = (text[:out_idx.start()], text[out_idx.start():]) if out_idx else (text, "")
        c = IfCounters(name, state)
        c.description = _if_description(text)
        c.in_pkts = _first(re.search(r"(\d[\d,]*) (?:packets input|input packets)", text),
                           re.search(r"Input\s*:\s*(\d[\d,]*) packets", text))
        c.out_pkts = _first(re.search(r"(\d[\d,]*) (?:packets output|output packets)", text),
                            re.search(r"Output\s*:\s*(\d[\d,]*) packets", text))
        c.crc = _first(re.search(r"(\d[\d,]*) CRC\b", text), re.search(r"CRC\s*:\s*(\d[\d,]*)", text))
        c.in_errors = _first(re.search(r"(\d[\d,]*) input errors?", text),
                             re.search(r"(?:Total Error|Input Error|Errors?)\s*:\s*(\d[\d,]*)", tin))
        c.out_errors = _first(re.search(r"(\d[\d,]*) output errors?", text),
                              re.search(r"(?:Total Error|Output Error|Errors?)\s*:\s*(\d[\d,]*)", tout))
        if c.in_errors is None and c.crc is not None:
            c.in_errors = c.crc
        if c.in_pkts is None and c.out_pkts is None and c.crc is None:
            continue
        res.append(c)
    return res


def parse_junos_counters(out: str) -> list[IfCounters]:
    root = xml_root(out)
    if root is None:
        return []
    res = []
    for pi in (e for e in root.iter() if _tag(e) == "physical-interface"):
        name = _child(pi, "name") or "?"
        admin, oper = (_child(pi, "admin-status") or "").lower(), (_child(pi, "oper-status") or "").lower()
        c = IfCounters(name, "admin-down" if admin == "down" else oper)
        c.description = (_child(pi, "description") or "").strip()
        ts = next((x for x in pi if _tag(x) == "traffic-statistics"), None)
        if ts is not None:
            c.in_pkts = _int(_child(ts, "input-packets"))
            c.out_pkts = _int(_child(ts, "output-packets"))
        ie = next((x for x in pi if _tag(x) == "input-error-list"), None)
        if ie is not None:
            c.in_errors = _int(_child(ie, "input-errors"))
            c.crc = _int(_child(ie, "framing-errors"))
        oe = next((x for x in pi if _tag(x) == "output-error-list"), None)
        if oe is not None:
            c.out_errors = _int(_child(oe, "output-errors"))
        mac = next((x for x in pi.iter() if _tag(x) == "ethernet-mac-statistics"), None)
        if mac is not None and _child(mac, "input-crc-errors") is not None:
            c.crc = _int(_child(mac, "input-crc-errors"))
        if c.in_pkts is None and c.in_errors is None:
            continue
        res.append(c)
    return res


def _int(v: str | None) -> int | None:
    try:
        return int(str(v).strip()) if v not in (None, "") else None
    except ValueError:
        return None


def parse_exos_counters(rx_errors: str | None, stats: str | None) -> list[IfCounters]:
    rows: dict[str, IfCounters] = {}
    state_map = {"A": "up", "R": "down", "D": "admin-down", "NP": "down", "L": "down"}
    for line in (rx_errors or "").splitlines():
        t = line.split()
        if len(t) >= 9 and re.match(r"^\d+(:\d+)?$", t[0]) and all(x.isdigit() for x in t[2:9]):
            c = rows.setdefault(t[0], IfCounters(t[0], state_map.get(t[1], t[1])))
            c.crc = int(t[2])
            c.in_errors = sum(int(x) for x in t[2:9])
    for line in (stats or "").splitlines():
        t = line.split()
        if len(t) >= 6 and re.match(r"^\d+(:\d+)?$", t[0]) and all(x.isdigit() for x in t[2:6]):
            c = rows.setdefault(t[0], IfCounters(t[0], state_map.get(t[1], t[1])))
            c.out_pkts, c.in_pkts = int(t[2]), int(t[4])
    return list(rows.values())


def parse_kv_counters(out: str) -> list[IfCounters]:
    """Genérico (Datacom): blocos por interface com "chave : valor"."""
    res: list[IfCounters] = []
    cur: IfCounters | None = None
    for line in out.splitlines():
        m = re.match(r"^\s*(?:Interface\s*:?\s*)?((?:gigabit|ten-gigabit|forty|hundred|twenty-five|xe|ge|eth)"
                     r"[\w-]*[- ]?\d+(?:/\d+)+)\s*:?\s*$", line, re.I)
        if m:
            cur = IfCounters(m[1].replace(" ", "-"))
            res.append(cur)
            continue
        if cur is None:
            continue
        for k, v in re.findall(r"([A-Za-z][\w ./-]*?)\s*:\s*(\d[\d,]*)", line):
            k = k.lower()
            n = int(v.replace(",", ""))
            if "crc" in k or "fcs" in k:
                cur.crc = n
            elif "error" in k and re.search(r"\b(rx|in|input|receive)", k):
                cur.in_errors = (cur.in_errors or 0) + n
            elif "error" in k and re.search(r"\b(tx|out|output|transmit)", k):
                cur.out_errors = (cur.out_errors or 0) + n
            elif re.search(r"\b(rx|in|input|receive)\w*\s+(packets|frames|pkts)\s*$", k) or k in ("rx packets", "input packets"):
                cur.in_pkts = n
            elif re.search(r"\b(tx|out|output|transmit)\w*\s+(packets|frames|pkts)\s*$", k):
                cur.out_pkts = n
        dm = re.match(r"^[ \t]*Description[ \t]*:[ \t]*(.*?)[ \t]*$", line, re.I)
        if dm:
            cur.description = dm[1]
        st = re.search(r"(?:oper(?:ational)?|link)\s*(?:status|state)\s*:\s*(\w+)", line, re.I)
        if st:
            cur.oper = "up" if st[1].lower() in ("up", "active") else "down"
    return [c for c in res if c.in_pkts is not None or c.crc is not None or c.in_errors is not None]


def parse_counters(platform: str, outputs: dict[str, str]) -> list[IfCounters]:
    if platform == "extreme_exos":
        rx = next((o for c, o in outputs.items() if "rxerrors" in c), None)
        st = next((o for c, o in outputs.items() if "statistics" in c), None)
        return parse_exos_counters(rx, st)
    res: list[IfCounters] = []
    for out in outputs.values():
        if "<rpc-reply" in out or platform == "juniper":
            res += parse_junos_counters(out)
        elif platform == "datacom":
            res += parse_kv_counters(out) or parse_cisco_huawei_interfaces(out)
        else:
            res += parse_cisco_huawei_interfaces(out)
    return res
