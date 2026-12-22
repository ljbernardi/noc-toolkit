"""Parsers de CPU, memória, disco, logs e alarmes (Huawei, Juniper, Cisco, Datacom)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from ...core.models import Severity
from ..ospf_mpls.common import xml_root as _xml_root
from ...core.i18n import msg as _


def xml_root(output: str):
    try:
        return _xml_root(output)
    except Exception:  # noqa: BLE001 - saída sem XML válido = não reconhecida
        return None

SEV_NAMES = {0: "emerg", 1: "alert", 2: "crit", 3: "err", 4: "warn", 5: "notice", 6: "info", 7: "debug"}

_ERR = re.compile(r"^\s*(Error:|% ?Invalid|% ?Incomplete|% ?Ambiguous|% ?Unknown|syntax error|unknown command"
                  r"|Unrecognized command|\^\s*$)", re.I | re.M)


def command_error(output: str) -> str | None:
    """Erro de CLI nas primeiras linhas (comando não suportado nessa versão)."""
    head = "\n".join((output or "").splitlines()[:4])
    m = _ERR.search(head)
    if not m:
        return None
    return head[m.start():].splitlines()[0].strip() or _("erro na execução do comando")


def kinds_of(command: str) -> set[str]:
    """Classifica o comando pelo texto — funciona também com comandos personalizados."""
    c = command.lower()
    if "alarm" in c:
        return {"alarms"}
    if re.search(r"\blog", c):
        return {"logs"}
    if c.startswith("dir") or re.search(r"file ?systems?|storage|disk", c):
        return {"disk"}
    if "routing-engine" in c or "system resources" in c:
        return {"cpu", "memory"}
    if "cpu" in c:
        return {"cpu"}
    if "memory" in c:
        return {"memory"}
    return set()


# --------------------------------------------------------------------------- recursos
@dataclass
class Resource:
    kind: str                 # cpu | memory | disk
    component: str            # "RE0", "cfcard:", "/var", "0/RP0/CPU0"...
    used_pct: float
    detail: str = ""
    severity: Severity = Severity.OK
    issues: list[tuple[Severity, str]] = field(default_factory=list)
    # CPU Huawei: pico registrado pelo equipamento ("Max") e quando, pelo relógio do próprio equipamento
    peak_pct: float | None = None
    peak_time: datetime | None = None
    ref_time: datetime | None = None
    peak_age: str = ""                    # "2h10", preenchido na avaliação
    top: list[tuple[str, float]] = field(default_factory=list)   # maiores consumidores (serviço/tarefa, %)
    high: bool = False                    # uso atual ≥ limite de alerta (mostra os consumidores no relatório)

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        self.severity = max(self.severity, sev)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _human(kb: float) -> str:
    for unit in ("KB", "MB", "GB", "TB"):
        if kb < 1024 or unit == "TB":
            return f"{kb:.0f} {unit}" if unit == "KB" else f"{kb:.1f} {unit}"
        kb /= 1024
    return ""


_HW_TS = r"(\d{4}-\d{2}-\d{2})\s+(\d{1,2}:\d{2}:\d{2})"


def _hw_time(m: re.Match | None) -> datetime | None:
    if not m:
        return None
    try:
        return datetime.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def parse_huawei_cpu(out: str) -> list[Resource]:
    """``display cpu-usage`` do VRP, nos dois formatos:

    VRP5 / linha S:  ``CPU Usage : 34% Max: 71%`` · ``CPU Usage Stat. Time : ...`` · ``Max CPU Usage Stat. Time : ...``
    VRP8 (NE40E/NE8000): ``System CPU Using Percentage : 23%`` · ``Max CPU Usage : 96%`` · ``Max CPU Usage Stat.
    Time : ...`` · ``CPU utilization statistics at ...``

    O uso é o atual; o "Max" é o pico desde o último reset do contador e vai à parte (peak_pct/peak_time), para a
    avaliação pesar pela idade — antes o "Max CPU Usage" do VRP8 era lido como uso atual."""
    cur = (re.search(r"(?mi)^\s*CPU Usage\s*:\s*([\d.]+)%", out)
           or re.search(r"(?i)System CPU Usi\w*(?: Percentage)?\s*:\s*([\d.]+)%", out))
    if not cur:
        return []
    peak = (re.search(r"(?mi)^\s*CPU Usage\s*:\s*[\d.]+%\s+Max\s*:\s*([\d.]+)%", out)
            or re.search(r"(?i)Max CPU Usage\s*:\s*([\d.]+)%", out))
    peak_time = _hw_time(re.search(r"(?i)Max CPU Usage Stat\.?\s*Time\s*:\s*" + _HW_TS, out))
    ref = _hw_time(re.search(r"(?mi)^\s*CPU Usage Stat\.?\s*Time\s*:\s*" + _HW_TS, out)
                   or re.search(r"(?i)CPU utilization statistics at\s+" + _HW_TS, out))
    five = re.search(r"(?i)five minutes:\s*([\d.]+)%", out)
    r = Resource("cpu", "CPU", _num(cur[1]), f"5 min {five[1]}%" if five else "")
    if peak:
        r.peak_pct, r.peak_time, r.ref_time = _num(peak[1]), peak_time, ref
    r.top = parse_huawei_cpu_top(out)
    return [r]


_IDLE = re.compile(r"^(?:_?T?IDLE\w*|VIDL|IDLE)$", re.I)


def parse_huawei_cpu_top(out: str, n: int = 5) -> list[tuple[str, float]]:
    """Maiores consumidores de CPU: tabela "ServiceName  UseRate" (VRP8) ou "TaskName  CPU ..." (VRP5),
    sem as tarefas ociosas (VIDL, IDLE). Linhas antes do cabeçalho da tabela são ignoradas."""
    rows: dict[str, float] = {}
    in_table = False
    for line in out.splitlines():
        if re.search(r"(?i)\b(?:ServiceName|Service\s+Name|TaskName|Task\s+Name)\b", line):
            in_table = True
            continue
        if not in_table:
            continue
        m = re.match(r"^\s*([A-Za-z_][\w.\-/]*)\s+(?:\S+\s+)?([\d.]+)%", line)
        if m and not _IDLE.match(m[1]):
            rows[m[1]] = max(rows.get(m[1], 0.0), _num(m[2]))
    return sorted(rows.items(), key=lambda kv: -kv[1])[:n]


def parse_cpu(platform: str, out: str) -> list[Resource]:
    if platform == "juniper" or "<rpc-reply" in out:
        return [r for r in parse_junos_re(out) if r.kind == "cpu"]
    res: list[Resource] = parse_huawei_cpu(out)
    if res:
        return res
    # Cisco IOS/XE/XR (XR pode ter várias linhas, uma por nó)
    for line in out.splitlines():
        m = re.search(r"five minutes:\s*([\d.]+)%", line, re.I)
        if m:
            node = re.match(r"^\s*(\S+/CPU\d+)", line)
            one = re.search(r"one minute:\s*([\d.]+)%", line, re.I)
            res.append(Resource("cpu", node[1] if node else "CPU", _num(m[1]),
                                _("1 min {one}% · 5 min {m}%", one=one[1], m=m[1]) if one else _("média 5 min")))
    if res:
        return res
    # NX-OS: "CPU states  :   3.50% user,   2.00% kernel,   94.50% idle"
    m = re.search(r"CPU states\s*:.*?([\d.]+)%\s*idle", out, re.I)
    if m:
        return [Resource("cpu", "CPU", round(100 - _num(m[1]), 1), "100% − idle")]
    # Datacom / genérico: "5 minutes: 7.2%", "Last 5 min ... 7%", "CPU usage: 12%"
    m = (re.search(r"5\s*min\w*\s*:?\s*([\d.]+)\s*%", out, re.I)
         or re.search(r"(?:cpu|usage|load)[^\n%]*?([\d.]+)\s*%", out, re.I))
    if m:
        return [Resource("cpu", "CPU", _num(m[1]), "")]
    return res


def parse_memory(platform: str, out: str) -> list[Resource]:
    if platform == "juniper" or "<rpc-reply" in out:
        return [r for r in parse_junos_re(out) if r.kind == "memory"]
    # Huawei display memory-usage
    m = re.search(r"Memory Using Percentage(?: Is)?\s*:?\s*([\d.]+)%", out, re.I)
    if m:
        tot = re.search(r"System Total Memory Is\s*:?\s*([\d,]+)\s*Kbytes", out, re.I)
        return [Resource("memory", "Sistema", _num(m[1]), f"total {_human(_num(tot[1]))}" if tot else "")]
    # Cisco IOS/XE: "Processor Pool Total:  2069862144 Used:  432421408 Free: ..."
    m = re.search(r"Processor Pool Total:\s*(\d+)\s+Used:\s*(\d+)", out, re.I)
    if m:
        tot, used = _num(m[1]), _num(m[2])
        return [Resource("memory", "Processor", round(used / tot * 100, 1), f"total {_human(tot / 1024)}")]
    # Cisco XR: "Physical Memory: 8192M total (5123M available)" (uma ocorrência por nó)
    res = []
    node = "Sistema"
    for line in out.splitlines():
        n = re.match(r"^\s*node:\s*node(\S+)", line, re.I)
        if n:
            node = n[1].replace("_", "/")
        m = re.search(r"Physical Memory:\s*([\d.]+)([MG])\s*total\s*\(\s*([\d.]+)([MG])\s*available", line, re.I)
        if m:
            f = lambda v, u: _num(v) * (1024 if u.upper() == "G" else 1)  # noqa: E731
            tot, avail = f(m[1], m[2]), f(m[3], m[4])
            res.append(Resource("memory", node, round((tot - avail) / tot * 100, 1), f"total {_human(tot * 1024)}"))
    if res:
        return res
    # NX-OS: "Memory usage:   16400084K total,   9203332K used"
    m = re.search(r"Memory usage:\s*(\d+)K total,\s*(\d+)K used", out, re.I)
    if m:
        tot, used = _num(m[1]), _num(m[2])
        return [Resource("memory", "Sistema", round(used / tot * 100, 1), f"total {_human(tot)}")]
    # Datacom / genérico: total + used (mesma unidade) ou percentual explícito
    t = re.search(r"total\s*:?\s*([\d.,]+)\s*([KMG]?B)?", out, re.I)
    u = re.search(r"used\s*:?\s*([\d.,]+)\s*([KMG]?B)?", out, re.I)
    if t and u and _num(t[1]) > 0:
        return [Resource("memory", "Sistema", round(_num(u[1]) / _num(t[1]) * 100, 1),
                         f"total {t[1]} {t[2] or ''}".strip())]
    m = re.search(r"(?:memory|usage|utiliz\w*)[^\n%]*?([\d.]+)\s*%", out, re.I)
    return [Resource("memory", "Sistema", _num(m[1]))] if m else []


def parse_junos_re(out: str) -> list[Resource]:
    root = xml_root(out)
    if root is None:
        return []
    res = []
    for re_el in root.iter():
        if not re_el.tag.endswith("route-engine") or re_el.tag.endswith("-route-engine"):
            continue
        vals = {c.tag.split("}")[-1]: (c.text or "").strip() for c in re_el}
        slot = vals.get("slot", "0")
        role = vals.get("mastership-state", "")
        comp = f"RE{slot}" + (f" ({role})" if role else "")
        if role.lower() == "backup":
            comp = f"RE{slot} (backup)"
        idle = vals.get("cpu-idle2") or vals.get("cpu-idle1") or vals.get("cpu-idle")
        if idle not in (None, ""):
            res.append(Resource("cpu", comp, 100 - _num(idle), _("média 5 min") if vals.get("cpu-idle2") else ""))
        mem = vals.get("memory-buffer-utilization") or vals.get("memory-system-total-util")
        if mem not in (None, ""):
            total = vals.get("memory-dram-size") or vals.get("memory-installed-size") or ""
            res.append(Resource("memory", comp, _num(mem), f"DRAM {total}".strip() if total else ""))
    return res


_JUNOS_MOUNTS = re.compile(r"^(?:/\.mount)?(?:/|/var|/config|/tmp|/var/log)?$")


def parse_disk(platform: str, out: str, mounts: list[str] | None = None) -> list[Resource]:
    res: list[Resource] = []
    if platform == "juniper" or "<rpc-reply" in out:
        root = xml_root(out)
        if root is None:
            return []
        allowed = [re.compile(p) for p in mounts] if mounts else [_JUNOS_MOUNTS]
        multi = any(e.tag.endswith("multi-routing-engine-item") for e in root.iter())
        for item in (e for e in root.iter() if e.tag.endswith("multi-routing-engine-item")) if multi else [root]:
            rename = ""
            for e in item.iter():
                if e.tag.endswith("re-name"):
                    rename = (e.text or "").strip()
                    break
            for fs in (e for e in item.iter() if e.tag.endswith("filesystem")):
                v = {c.tag.split("}")[-1]: (c.text or "").strip() for c in fs}
                mount = v.get("mounted-on", "")
                if not any(p.match(mount) for p in allowed) or v.get("used-percent", "") == "":
                    continue
                size = v.get("total-blocks", "")
                kb = _num(size) / 2 if size.isdigit() else None   # blocos de 512 bytes
                comp = f"{rename}:{mount}" if multi and rename else mount
                res.append(Resource("disk", comp, _num(v["used-percent"]),
                                    f"{v.get('filesystem-name', '')} · {_human(kb)}" if kb else v.get("filesystem-name", "")))
        return res
    # Huawei dir: "1,712,512 KB total available (1,302,112 KB free)" / "509,856 KB total (412,120 KB free)"
    current = "flash:"
    for line in out.splitlines():
        d = re.match(r"^\s*Directory of\s+(\S+)", line, re.I)
        if d:
            current = d[1].rstrip("/").rstrip(":") + ":" if not d[1].endswith(":/") else d[1][:-1]
        m = re.search(r"([\d,]+)\s*KB total(?: available)?\s*\(\s*([\d,]+)\s*KB free", line, re.I)
        if m:
            tot, free = _num(m[1]), _num(m[2])
            if tot:
                res.append(Resource("disk", current, round((tot - free) / tot * 100, 1), f"total {_human(tot)}"))
    if res:
        return res
    # NX-OS dir: "... bytes used / ... bytes free / ... bytes total" + "Usage for bootflash://sup-local"
    used = re.search(r"(\d+)\s+bytes used", out)
    total = re.search(r"(\d+)\s+bytes total", out)
    if used and total and int(total[1]):
        name = re.search(r"Usage for\s+(\S+)", out)
        return [Resource("disk", name[1] if name else "bootflash:", round(int(used[1]) / int(total[1]) * 100, 1),
                         f"total {_human(int(total[1]) / 1024)}")]
    # Cisco IOS/XE/XR: show file systems / show filesystem (tabela Size(b) Free(b) Type Flags Prefixes)
    for line in out.splitlines():
        m = re.match(r"^\s*\*?\s*(\d+)\s+(\d+)\s+(disk|flash|flash-disk|harddisk)\s+\S+\s+(.+)$", line, re.I)
        if m and int(m[1]) > 0:
            tot, free = int(m[1]), int(m[2])
            res.append(Resource("disk", m[4].split()[0], round((tot - free) / tot * 100, 1),
                                f"{m[3]} · total {_human(tot / 1024)}"))
    return res


# --------------------------------------------------------------------------- logs
@dataclass
class LogEntry:
    timestamp: datetime | None
    severity: int | None
    tag: str                  # FAC-MNEM / MOD/MNEM / processo
    text: str
    raw: str
    heuristic: bool = False   # severidade deduzida por palavras-chave

    @property
    def sev_name(self) -> str:
        return SEV_NAMES.get(self.severity, "—") if self.severity is not None else "—"


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                       "nov", "dec"], 1)}
_TS_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})")
_TS_MON = re.compile(r"\b([A-Z][a-z]{2})\s+(\d{1,2})\s+(?:(\d{4})\s+)?(\d{2}):(\d{2}):(\d{2})")
_HUAWEI = re.compile(r"%%\d+([\w-]+)/(\d)/([\w-]+)(?:\([a-z]+\))?(?:\[\d+\])?:?\s*(.*)")
_CISCO = re.compile(r"%([A-Z0-9_]+(?:-[A-Z0-9_]+)*?)-(\d)-([A-Z0-9_]+)\s*:?\s*(.*)")
_JUNOS = re.compile(r"\s(\S+?)(?:\[\d+\])?:\s+(?:([A-Z][A-Z0-9_]{3,}):\s*)?(.*)$")
_WORD_SEV = re.compile(r"\b(emerg(?:ency)?|alert|crit(?:ical)?|err(?:or)?|warn(?:ing)?|notice|info|debug)\b", re.I)
_WORD_SEV_MAP = {"emerg": 0, "alert": 1, "crit": 2, "err": 3, "warn": 4, "notice": 5, "info": 6, "debug": 7}

_H_CRIT = re.compile(r"panic|core[ -]?dump|crash|fatal|overheat|temperature (?:critical|shutdown)|out of memory"
                     r"|memory exhausted|(?:power supply|psu|pem|fan)\S*\s.*?(?:fail|removed|absent|not ok)", re.I)
_H_ERR = re.compile("down|error|fail|lost|timeout|timed out|reset|exceed|unreachable|denied|invalid", re.I)
_H_WARN = re.compile(r"warn|flap|threshold|retry|mismatch", re.I)


def _timestamp(line: str, ref: datetime) -> datetime | None:
    m = _TS_ISO.search(line)
    if m:
        return datetime(*map(int, m.groups()))
    m = _TS_MON.search(line)
    if m and m[1].lower() in _MONTHS:
        year = int(m[3]) if m[3] else ref.year
        try:
            ts = datetime(year, _MONTHS[m[1].lower()], int(m[2]), int(m[4]), int(m[5]), int(m[6]))
        except ValueError:
            return None
        if not m[3] and ts > ref + timedelta(days=2):       # virada de ano em log sem ano
            ts = ts.replace(year=year - 1)
        return ts
    return None


def _heuristic(text: str) -> int:
    if _H_CRIT.search(text):
        return 2
    if _H_ERR.search(text):
        return 3
    if _H_WARN.search(text):
        return 4
    return 6


def parse_logs(platform: str, out: str, ref: datetime, max_lines: int = 300) -> list[LogEntry]:
    lines = [ln for ln in out.splitlines() if ln.strip()]
    # Huawei: continuação de mensagem longa vem em linhas sem timestamp — junta à anterior
    entries: list[LogEntry] = []
    for line in lines[-max_lines * 2:]:
        ts = _timestamp(line, ref)
        if ts is None:
            if entries and line.startswith((" ", "\t")):
                entries[-1].text += " " + line.strip()
                entries[-1].raw += "\n" + line
            continue
        if m := _HUAWEI.search(line):
            entries.append(LogEntry(ts, int(m[2]), f"{m[1]}/{m[3]}", m[4].strip(), line))
        elif m := _CISCO.search(line):
            entries.append(LogEntry(ts, int(m[2]), f"{m[1]}-{m[3]}", m[4].strip(), line))
        else:
            text, tag = line, ""
            if platform == "juniper" and (m := _JUNOS.search(line)):
                tag, text = (m[2] or m[1]), m[3]
            elif m := re.search(r"[\]>]\s*([\w.\-/]+):\s+(.*)$", line):     # "[warning] gpon: ..."
                tag, text = m[1], m[2]
            w = _WORD_SEV.search(line[:120]) if platform != "juniper" else None
            if w and re.search(r"[\[<(]\s*" + re.escape(w[1]) + r"|\b" + re.escape(w[1]) + r"\s*[\]>):]", line, re.I):
                sev, heur = _word_sev(w[1]), False
            else:
                sev, heur = _heuristic(text), True
            entries.append(LogEntry(ts, sev, tag, text.strip(), line, heuristic=heur))
    return entries[-max_lines:]


def _word_sev(word: str) -> int:
    w = word.lower()
    for key, val in _WORD_SEV_MAP.items():
        if w.startswith(key):
            return val
    return 6


# --------------------------------------------------------------------------- alarmes
@dataclass
class Alarm:
    severity_text: str        # Critical | Major | Minor | Warning
    description: str
    raw: str
    ignored: bool = False
    since: datetime | None = None     # quando o alarme começou (data/hora da própria saída), se houver
    expected: bool = False            # alarme esperado neste equipamento (inventário: system.expected_alarms)
    age_days: float | None = None     # idade na hora da coleta

    @property
    def level(self) -> Severity:
        s = self.severity_text.lower()
        return Severity.CRITICAL if s in ("critical", "major") else Severity.WARNING


_ALARM_SEV = re.compile(r"(?<![\w:])(critical|major|minor|warning)(?![\w:])", re.I)
_TIME_PREFIX = re.compile(r"^.*?\d{1,2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2})?(?:\s+[A-Z]{2,5}\b)?\s*")


_ALARM_WHEN = re.compile(r"(\d{4})[-/](\d{2})[-/](\d{2})[ T]+(\d{1,2}):(\d{2}):(\d{2})")


def alarm_since(text: str) -> datetime | None:
    """Primeira data/hora "AAAA-MM-DD HH:MM:SS" do alarme (o fuso "-03:00" que vier depois é ignorado)."""
    m = _ALARM_WHEN.search(text)
    if not m:
        return None
    try:
        return datetime(*(int(x) for x in m.groups()))
    except ValueError:
        return None


_LEVEL_LEGEND = re.compile(r"(\d)\s*:\s*(critical|major|minor|warning)", re.I)


def parse_huawei_alarm_columns(out: str) -> list[Alarm] | None:
    """Huawei `display alarm active` em colunas de largura fixa com quebra de linha (NE/linha S mais novos):

        1:Critical  2:Major  3:Minor  4:Warning
        Sequence   AlarmId    Level Date Time  Description
        37357      0x81300BB  1     2024-04-01 The optical module was not authorized by
                                     15:48:49- Huawei.(InterfaceIndex=7,InterfaceName=10
                                    03:00      0GE0/6/1)

    Level numérico (legenda na 1ª linha); data/hora e descrição continuam nas linhas de baixo, cortadas no meio
    da palavra — a descrição é remontada pela coluna. None = não é esse formato.
    """
    lines = out.splitlines()
    hdr = next((i for i, ln in enumerate(lines)
                if re.search(r"\bSequence\b", ln) and re.search(r"\bDescription\b", ln)), None)
    if hdr is None or not re.search(r"\bLevel\b", lines[hdr]) and not _LEVEL_LEGEND.search(out):
        return None
    head = lines[hdr]
    dcol = head.index("Description")
    width = max(len(head.rstrip("\n")) - dcol, 30) if len(head) > dcol + len("Description") + 2 else 80 - dcol
    legend = {m[1]: m[2].capitalize() for m in _LEVEL_LEGEND.finditer(out)} or \
        {"1": "Critical", "2": "Major", "3": "Minor", "4": "Warning"}
    recs: list[dict[str, Any]] = []
    for ln in lines[hdr + 1:]:
        if re.match(r"^\s*-{5,}\s*$", ln) or not ln.strip():
            continue
        m = re.match(r"^(\d+)\s+(0x[0-9A-Fa-f]+)\s+(\S+)\s+(.*)$", ln[:dcol])
        if m:
            recs.append({"lvl": m[3], "date": [m[4].strip()], "desc": [ln[dcol:]], "raw": [ln.rstrip()]})
        elif recs and ln.startswith(" "):
            left = ln[:dcol].strip()
            if left:
                recs[-1]["date"].append(left)
            recs[-1]["desc"].append(ln[dcol:])
            recs[-1]["raw"].append(ln.rstrip())
    alarms = []
    for r in recs:
        text = ""
        for seg in r["desc"]:
            seg = seg[:width]
            full = len(seg) >= width and not seg.endswith(" ")
            text += seg.rstrip() + ("" if full else " ")
        word = legend.get(r["lvl"], r["lvl"] if _ALARM_SEV.fullmatch(r["lvl"]) else "Warning").capitalize()
        when = "".join(x if x.endswith("-") else x + " " for x in r["date"]).strip()
        alarms.append(Alarm(word, re.sub(r"\s{2,}", " ", text).strip(), "\n".join(r["raw"]),
                            since=alarm_since(when)))
    return alarms


def parse_alarms(out: str) -> tuple[list[Alarm], bool]:
    """(alarmes, saída_reconhecida). "No alarms currently active" é reconhecida e vazia."""
    cols = parse_huawei_alarm_columns(out)
    if cols is not None:
        return cols, True
    alarms: list[Alarm] = []
    recognized = bool(re.search(r"no (active )?alarms?\b|0 alarms|alarms currently active|severity|class|totals",
                                out, re.I))
    for line in out.splitlines():
        if re.search(r"\bseverity\b|\btotals\b|^\s*[-=]{5,}|^\s*[A-J](/[A-J]){3,}|=Sequence", line, re.I):
            continue
        m = _ALARM_SEV.search(line)
        if not m:
            continue
        right = line[m.end():].strip()
        desc = _TIME_PREFIX.sub("", right, count=1) if re.search(r"\d{1,2}:\d{2}:\d{2}", right) else right
        if not desc:
            desc = line.strip()
        alarms.append(Alarm(m[1].capitalize(), re.sub(r"\s{2,}", " ", desc).strip(), line.rstrip(),
                            since=alarm_since(line)))
    return alarms, recognized or bool(alarms)


def summarize_tags(entries: list[LogEntry], top: int = 10) -> list[dict[str, Any]]:
    agg: dict[tuple[str, int | None], dict[str, Any]] = {}
    for e in entries:
        key = (e.tag or e.text[:40], e.severity)
        a = agg.setdefault(key, {"tag": key[0], "severity": e.severity, "count": 0, "last": e})
        a["count"] += 1
        if e.timestamp and (a["last"].timestamp is None or e.timestamp >= a["last"].timestamp):
            a["last"] = e
    rows = sorted(agg.values(), key=lambda a: (a["severity"] if a["severity"] is not None else 9, -a["count"]))
    return rows[:top]
