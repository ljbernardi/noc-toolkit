"""Leitores do módulo cgnat: A10 Thunder CGN (ACOS), Juniper SRX, Hillstone (StoneOS) e F5 BIG-IP (tmsh).

NAT dinâmico (PAT/NAPT e PBA — bloco de portas alocado sob demanda) e NAT fixo (determinístico / Fixed-NAT /
estático — cada assinante tem um bloco de portas pré-calculado). Os formatos de saída seguem a documentação dos
fabricantes e ainda precisam de validação em equipamento real (⚠ em docs/COMANDOS.md); quando um formato não é
reconhecido, o relatório anexa a saída bruta.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any

from ...core.models import Severity
from ...core.i18n import N_, msg as _

DYNAMIC, FIXED = "dinâmico", "fixo"          # dado interno; o relatório traduz na exibição
_LABELS = (N_("dinâmico"), N_("fixo"), N_("determinístico"), N_("estático"))
PORTS_PER_IP = 64512          # portas 1024-65535 por IP público, por protocolo


class _Flag:
    severity: Severity
    issues: list

    def flag(self, sev: Severity, msg: str) -> None:
        self.issues.append((sev, msg))
        if sev > self.severity:
            self.severity = sev


@dataclass
class CgnPool(_Flag):
    name: str
    nat: str = DYNAMIC                # dinâmico | fixo
    mode: str = ""                    # PAT | PBA | determinístico | estático
    ips_total: int | None = None
    ips_used: int | None = None
    ports_total: int | None = None    # capacidade de portas (ou blocos) do pool
    ports_used: int | None = None
    usage_pct: float | None = None    # uso informado pelo equipamento (quando não dá para calcular)
    users: int | None = None          # assinantes usando o pool
    translations: int | None = None   # traduções ativas
    blocks: int | None = None         # blocos de portas ativos (PBA)
    detail: str = ""
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def ip_pct(self) -> float | None:
        if self.ips_total and self.ips_used is not None:
            return round(100.0 * self.ips_used / self.ips_total, 1)
        return None

    @property
    def port_pct(self) -> float | None:
        if self.ports_total and self.ports_used is not None:
            return round(100.0 * self.ports_used / self.ports_total, 1)
        return self.usage_pct


@dataclass
class Counter(_Flag):
    """Contador acumulado (falhas, assinantes no limite, uso do pool reserva). O módulo calcula o aumento
    desde a execução anterior. gauge=True: valor instantâneo (ex.: clientes no limite agora), sem delta."""
    key: str
    label: str
    value: int
    kind: str                         # falha | limite | reserva
    nat: str = DYNAMIC
    pool: str = ""
    gauge: bool = False
    delta: int | None = None
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)


@dataclass
class Sessions:
    active: int | None = None
    maximum: int | None = None
    failed: int | None = None         # contador acumulado (SRX, Hillstone)
    previous: int | None = None

    @property
    def pct(self) -> float | None:
        if self.maximum and self.active is not None:
            return round(100.0 * self.active / self.maximum, 1)
        return None


@dataclass
class HaGroup(_Flag):
    name: str
    local: str = ""                   # estado deste equipamento
    peer: str = ""                    # estado do par ('' = par não visto)
    failovers: int | None = None      # SRX: failover count do redundancy group
    monitor: str = ""                 # SRX: monitor-failures
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.name


# --------------------------------------------------------------------------- utilitários
def _int(s: str | None) -> int | None:
    if s is None:
        return None
    s = s.strip().replace(",", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGT]?)", s, re.I)
    if not m:
        return None
    mult = {"": 1, "K": 10 ** 3, "M": 10 ** 6, "G": 10 ** 9, "T": 10 ** 12}[m[2].upper()]
    return int(round(float(m[1]) * mult))


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9%]+", " ", h.lower()).strip()


def _columns(header: str) -> list[tuple[int, str]]:
    """Colunas de um cabeçalho separado por 2+ espaços: [(início, nome normalizado)]."""
    return [(m.start(), _norm(m.group())) for m in re.finditer(r"\S+(?: \S+)*", header)]


def _cells(line: str, cols: list[tuple[int, str]]) -> dict[str, str]:
    """Valores de uma linha de tabela por posição aproximada das colunas (tolerante a desalinhamento)."""
    toks = [(m.start(), m.group()) for m in re.finditer(r"\S+", line)]
    if len(toks) == len(cols):
        return {c[1]: t[1] for c, t in zip(cols, toks)}
    out: dict[str, str] = {}
    for start, tok in toks:
        best = min(cols, key=lambda c: abs(c[0] - start))
        out[best[1]] = (out[best[1]] + " " + tok) if best[1] in out else tok
    return out


def classify(label: str) -> tuple[str, bool] | None:
    """Contador relevante para CGNAT → (tipo, gauge). None = ignorar (ex.: portas alocadas/liberadas)."""
    lb = label.lower()  # o tipo é dado interno (N_): o relatório traduz na exibição
    gauge = lb.startswith("active ") or " active " in f" {lb} "
    if re.search(r"backup|burst|fallback", lb):
        return N_("reserva"), gauge
    if re.search(r"quota exceeded|reached limit|using max|max port blocks|limit exceeded", lb):
        return N_("limite"), gauge
    if re.search(r"fail|unavailable|out of port|no (free )?port|exhaust|no resource|drop", lb):
        return N_("falha"), gauge
    return None


def _kv(text: str) -> list[tuple[str, int]]:
    """Linhas 'Rótulo   valor' ou 'Rótulo: valor' com valor numérico no fim."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][\w\- ./()]*?[A-Za-z)])\s*(?::\s*|\s{2,})([\d,]+(?:\.\d+)?\s*[KMGT]?)\s*$", line)
        if m and not set(m[1]) <= set("-="):
            v = _int(m[2])
            if v is not None:
                out.append((m[1].strip(), v))
    return out


def counters_from_kv(text: str, prefix: str, nat: str, pool: str = "") -> list[Counter]:
    out = []
    for label, value in _kv(text):
        c = classify(label)
        if c is None:
            continue
        kind, gauge = c
        key = f"{prefix}|{pool}|{_norm(label)}" if pool else f"{prefix}|{_norm(label)}"
        out.append(Counter(key, label, value, kind, nat, pool, gauge))
    return out


def _ha_state(word: str) -> str:
    w = word.strip().lower()
    for k, v in (("forced", "forced offline"), ("primary", "primary"), ("secondary", "secondary"), ("active", "active"),
                 ("standby", "standby"), ("master", "master"), ("backup", "backup"), ("offline", "offline"),
                 ("lost", "lost"), ("disabled", "disabled"),
                 ("ineligible", "ineligible"), ("hold", "hold"), ("init", "init"), ("fail", "failed"),
                 ("unknown", "unknown")):
        if w.startswith(k) or k in w:
            return v
    return w


HA_OK = {"primary", "secondary", "active", "standby", "master", "backup"}


# --------------------------------------------------------------------------- A10 Thunder CGN (ACOS)
def a10_pools(text: str, nat: str = DYNAMIC, ports_per_ip: int = PORTS_PER_IP) -> list[CgnPool]:
    """`show cgnv6 nat pool statistics`: uma linha por IP do pool (Pool, Address, Users, TCP, UDP...)."""
    lines = text.splitlines()
    hdr_i = next((i for i, l in enumerate(lines) if re.search(r"\bpool\b", l, re.I)
                  and re.search(r"address|nat ip", l, re.I)), None)
    if hdr_i is None:
        return []
    cols = _columns(lines[hdr_i])
    pools: dict[str, CgnPool] = {}
    for line in lines[hdr_i + 1:]:
        if not line.strip() or set(line.strip()) <= set("-="):
            continue
        c = _cells(line, cols)
        name = next((v for k, v in c.items() if k.startswith("pool")), None)
        addr = next((v for k, v in c.items() if "address" in k or k == "nat ip"), "")
        if not name or not re.match(r"\d+\.\d+\.\d+\.\d+|[0-9a-f:]+:", addr):
            continue
        p = pools.setdefault(name, CgnPool(name, nat, "estático" if nat == FIXED else "PAT", 0, 0, 0, 0, users=0))
        users = _int(next((v for k, v in c.items() if k.startswith("user")), "0")) or 0
        tcp = _int(next((v for k, v in c.items() if k.startswith("tcp")), "0")) or 0
        udp = _int(next((v for k, v in c.items() if k.startswith("udp")), "0")) or 0
        p.ips_total += 1
        p.ips_used += 1 if (users or tcp or udp) else 0
        p.users += users
        p.ports_total += ports_per_ip
        p.ports_used += max(tcp, udp)          # TCP e UDP têm faixas de portas independentes
    return list(pools.values())


def a10_counters(text: str, nat: str) -> list[Counter]:
    """`show cgnv6 lsn statistics` (dinâmico) e `show cgnv6 fixed-nat statistics` (fixo)."""
    return counters_from_kv(text, "a10-fixed" if nat == FIXED else "a10-lsn", nat)


def a10_fixed_in_use(text: str) -> int | None:
    m = re.search(r"Total NAT Addresses in[- ]use\s*:?\s*([\d,]+)", text, re.I)
    return _int(m[1]) if m else None


def a10_sessions(text: str) -> Sessions | None:
    act = re.search(r"(?:total|current|active)\s+sessions?\s*:?\s*([\d,]+)", text, re.I)
    mx = re.search(r"max(?:imum)?\s+sessions?\s*:?\s*([\d,]+)", text, re.I)
    if not act:
        return None
    maximum = _int(mx[1]) if mx else None
    free = re.search(r"^\s*Curr(?:ent)?\s+Free\s+Conn\s*:?\s*([\d,]+)", text, re.I | re.M)
    if maximum is None and free:
        # ACOS (validado no TH3350): sem "Max Sessions"; capacidade = em uso + conexões livres
        maximum = _int(act[1]) + _int(free[1])
    return Sessions(_int(act[1]), maximum)


def a10_ha(text: str) -> list[HaGroup]:
    """`show vrrp-a`: por vrid, estado da unidade local e do par."""
    out: list[HaGroup] = []
    cur: HaGroup | None = None
    for line in text.splitlines():
        m = re.match(r"^\s*vrid\s+(\S+)\s*$", line, re.I)
        if m:
            cur = HaGroup(f"vrid {m[1]}")
            out.append(cur)
            continue
        m = re.match(r"^\s*\d+\s*\((local|peer)\)\s+(\S+)", line, re.I)
        if m and cur:
            if m[1].lower() == "local":
                cur.local = _ha_state(m[2])
            else:
                cur.peer = _ha_state(m[2])
    return out


# --------------------------------------------------------------------------- Juniper SRX
def srx_pools(text: str) -> list[CgnPool]:
    """`show security nat source pool all`: blocos 'Pool name :'. PBA (port block size) = dinâmico;
    deterministic = fixo; sem bloco = PAT."""
    out: list[CgnPool] = []
    blocks = re.split(r"(?m)^\s*Pool name\s*:", text)[1:]
    for b in blocks:
        name = b.split("\n", 1)[0].strip()
        low = b.lower()
        if "determ" in low:
            nat, mode = FIXED, "determinístico"
        elif re.search(r"port block size|block[- ]allocation|max port blocks", low):
            nat, mode = DYNAMIC, "PBA"
        else:
            nat, mode = DYNAMIC, "PAT"
        p = CgnPool(name, nat, mode)
        m = re.search(r"Total addresses\s*:\s*(\d+)", b, re.I)
        p.ips_total = int(m[1]) if m else None
        rng = re.search(r"Port\s*:\s*\[\s*(\d+)\s*,\s*(\d+)\s*\]", b)
        ovl = re.search(r"Port overloading\s*:\s*(\d+)", b, re.I)
        if p.ips_total and rng:
            p.ports_total = p.ips_total * (int(rng[2]) - int(rng[1]) + 1) * (int(ovl[1]) if ovl else 1)
        m = re.search(r"Total used ports\s*:\s*(\d+)\s+(\d+)", b, re.I)
        if m:
            p.ports_used = int(m[1]) + int(m[2])
        else:
            rows = re.findall(r"^\s*\d+\.\d+\.\d+\.\d+\s*-\s*\d+\.\d+\.\d+\.\d+\s+(\d+)\s+(\d+)", b, re.M)
            if rows:
                p.ports_used = sum(int(a) + int(c) for a, c in rows)
        m = re.search(r"Translation hits\s*:\s*(\d+)", b, re.I)
        if m:
            p.detail = _("{n} traduções", n=f"{int(m[1]):,}".replace(",", "."))
        bs = re.search(r"(?:Deterministic )?port block size\s*:\s*(\d+)", b, re.I)
        if bs:
            p.detail = (p.detail + _(" · bloco de {n} portas", n=bs[1])).strip(" ·")
        out.append(p)
    return out


def srx_rule_failures(text: str) -> list[Counter]:
    """`show security nat source rule all`: 'Failed sessions' por regra, atribuído ao pool da ação."""
    out = []
    for b in re.split(r"(?mi)^\s*source NAT rule\s*:", text)[1:]:
        rule = b.split()[0]
        pool = re.search(r"Action\s*:\s*(?:source-nat pool\s+)?(\S+)", b)
        fail = re.search(r"(?:Failed sessions|Fail times)\s*:\s*(\d+)", b, re.I)
        if fail:
            pname = pool[1] if pool else ""
            out.append(Counter(f"srx-rule|{rule}", _("Falhas de tradução (regra {rule})", rule=rule), int(fail[1]), "falha",
                               DYNAMIC, pname))
    if not out:
        m = re.search(r"Total fail times\s*:\s*(\d+)", text, re.I)
        if m:
            out.append(Counter("srx-rule|total", _("Falhas de tradução (todas as regras)"), int(m[1]), "falha"))
    return out


def srx_sessions(text: str) -> Sessions | None:
    """`show security flow session summary`: soma por node; num cluster, o node com mais sessões."""
    nodes = re.split(r"(?m)^\s*node\d+:\s*$", text)
    best: Sessions | None = None
    for part in nodes:
        use = [int(x) for x in re.findall(r"Sessions-in-use\s*:\s*(\d+)", part)]
        mx = [int(x) for x in re.findall(r"Maximum-sessions\s*:\s*(\d+)", part)]
        fail = [int(x) for x in re.findall(r"Failed-sessions\s*:\s*(\d+)", part)]
        if not use:
            continue
        s = Sessions(sum(use), sum(mx) or None, sum(fail) if fail else None)
        if best is None or (s.active or 0) > (best.active or 0):
            best = s
    return best


def srx_ha(text: str) -> list[HaGroup]:
    """`show chassis cluster status`: por redundancy group, estado de node0/node1 (o primário é 'local')."""
    if re.search(r"cluster is not enabled", text, re.I):
        return []
    out: list[HaGroup] = []
    for b in re.split(r"(?m)^\s*Redundancy group\s*:", text)[1:]:
        head = b.split("\n", 1)[0]
        rg = re.match(r"\s*(\d+)", head)
        fc = re.search(r"Failover count\s*:\s*(\d+)", head, re.I)
        g = HaGroup(f"RG {rg[1] if rg else '?'}", failovers=int(fc[1]) if fc else None)
        nodes = re.findall(r"^\s*(node\d+)\s+(\d+)\s+(\S+)\s+\S+\s+\S+\s+(.+?)\s*$", b, re.M)
        states = [(_ha_state(st), mon) for _unused, _unused, st, mon in nodes]
        prim = [s for s, _unused in states if s == "primary"]
        g.local = "primary" if prim else (states[0][0] if states else "")
        others = [s for s, _unused in states if s != "primary"] if prim else [s for s, _unused in states[1:]]
        g.peer = others[0] if others else ""
        g.monitor = ", ".join(sorted({m for _unused, m in states if m.lower() != "none"}))
        out.append(g)
    return out


# --------------------------------------------------------------------------- Hillstone (StoneOS)
def hillstone_pools(text: str) -> list[CgnPool]:
    """`show snat resource`: uma linha por regra/pool SNAT (modo, IPs, portas, utilização)."""
    lines = text.splitlines()
    hdr_i = next((i for i, l in enumerate(lines) if re.search(r"\b(id|rule|pool|name)\b", l, re.I)
                  and re.search(r"util|used|usage", l, re.I)), None)
    if hdr_i is None:
        return []
    cols = _columns(lines[hdr_i])
    out = []
    for line in lines[hdr_i + 1:]:
        if not line.strip() or set(line.strip()) <= set("-="):
            continue
        c = _cells(line, cols)
        ident = next((v for k, v in c.items() if k in ("id", "rule id", "rule", "pool", "name", "pool name")), None)
        if not ident:
            continue
        mode_raw = next((v for k, v in c.items() if k.startswith("mode") or k == "type"), "")
        fixed = bool(re.search(r"static|fix|determin|port[- ]?block", mode_raw, re.I))
        p = CgnPool(f"regra {ident}" if ident.isdigit() else ident, FIXED if fixed else DYNAMIC,
                    "estático" if fixed else ("PAT" if "dynamicport" in mode_raw.lower() else mode_raw or "PAT"))
        vr = next((v for k, v in c.items() if "vrouter" in k or k == "vr"), "")
        p.detail = f"{vr} · {mode_raw}".strip(" ·")
        for k, v in c.items():
            n = _int(v)
            if "total" in k and "ip" in k:
                p.ips_total = n
            elif "used" in k and "ip" in k:
                p.ips_used = n
            elif "total" in k and "port" in k:
                p.ports_total = n
            elif "used" in k and "port" in k:
                p.ports_used = n
            elif "util" in k or "usage" in k:
                m = re.match(r"([\d.]+)%?", v)
                p.usage_pct = float(m[1]) if m else None
        out.append(p)
    return out


def hillstone_sessions(text: str) -> Sessions | None:
    act = re.search(r"(?:allocated|current|total)\s+sessions?\s*:?\s*([\d,]+)", text, re.I)
    mx = re.search(r"max(?:imum)?\s+sessions?\s*:?\s*([\d,]+)", text, re.I)
    fail = re.search(r"failed\s+sessions?\s*:?\s*([\d,]+)", text, re.I)
    if not act:
        return None
    return Sessions(_int(act[1]), _int(mx[1]) if mx else None, _int(fail[1]) if fail else None)


def hillstone_ha(text: str) -> list[HaGroup]:
    g = re.search(r"Group\s*id\s*:\s*(\d+)", text, re.I)
    loc = re.search(r"^\s*State\s*:\s*(\S+)", text, re.I | re.M)
    if not loc:
        return []
    peer = re.search(r"Peer\s+state\s*:\s*(\S+)", text, re.I)
    return [HaGroup(f"grupo {g[1] if g else 0}", _ha_state(loc[1]), _ha_state(peer[1]) if peer else "")]


# --------------------------------------------------------------------------- F5 BIG-IP (tmsh)
def f5_pools(text: str) -> tuple[list[CgnPool], list[Counter]]:
    """`show ltm lsn-pool raw`: blocos 'Ltm::LSN Pool: NOME' com rótulo/valor."""
    pools, counters = [], []
    for b in re.split(r"(?m)^\s*Ltm::LSN Pool:\s*", text)[1:]:
        name = b.split("\n", 1)[0].strip().split("/")[-1]
        p = CgnPool(name, DYNAMIC, "")
        for label, value in _kv(b):
            lb = label.lower()
            if lb == "active translations":
                p.translations = value
            elif lb == "active port blocks":
                p.blocks = value
            c = classify(label)
            if c:
                kind, gauge = c
                counters.append(Counter(f"f5|{name}|{_norm(label)}", label, value, kind, DYNAMIC, name, gauge))
            elif "zombie" in lb and value:
                p.detail = _("{value} blocos zumbis (presos por conexão ativa)", value=value)
        pools.append(p)
    return pools, counters


def f5_failure_causes(text: str) -> dict[str, list[tuple[str, int]]]:
    """`show ltm lsn-pool failure-cause`: {pool: [(causa, contagem)]}, sem a linha de total."""
    out: dict[str, list[tuple[str, int]]] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\S+)\s+(.+?)\s+(\d+)\s*$", line)
        if not m or m[1].lower() == "pool" or "total failure" in m[2].lower():
            continue
        out.setdefault(m[1].split("/")[-1], []).append((m[2].strip(), int(m[3])))
    return out


def f5_pool_config(text: str) -> dict[str, dict[str, Any]]:
    """`show running-config ltm lsn-pool one-line`: modo (napt | pba | deterministic) e IPs dos membros."""
    out: dict[str, dict[str, Any]] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*ltm lsn-pool\s+(\S+)\s*\{(.*)\}\s*$", line)
        if not m:
            continue
        body = m[2]
        mode = re.search(r"\bmode\s+(\S+)", body)
        mem = re.search(r"(?<!backup-)members\s*\{([^}]*)\}", body)
        ips = 0
        for pfx in (mem[1].split() if mem else []):
            try:
                ips += ipaddress.ip_network(pfx.split("%")[0], strict=False).num_addresses
            except ValueError:
                pass
        bs = re.search(r"block-size\s+(\d+)", body)
        out[m[1].split("/")[-1]] = {"mode": mode[1] if mode else "napt", "ips": ips or None,
                                    "block": int(bs[1]) if bs else None,
                                    "backup": bool(re.search(r"backup-members\s*\{\s*\S", body))}
    return out


def f5_ha(text: str) -> list[HaGroup]:
    m = re.search(r"Failover\s+(forced offline|\S+)", text, re.I)
    return [HaGroup("failover", _ha_state(m[1]))] if m else []


# --------------------------------------------------------------------------- A10: partições L3V
def a10_partitions(text: str) -> list[str]:
    """`show partition` (ACOS 4/5): tabela "Partition Name  Id  App Type ..." → nomes das partições L3V.
    O "shared" não entra (é o contexto padrão, já verificado). ⚠ formato ainda não validado."""
    names: list[str] = []
    table = False
    for line in text.splitlines():
        if re.match(r"^\s*Partition\s+Name\b", line, re.I):
            table = True
            continue
        if not table or re.match(r"^\s*-{3,}", line) or not line.strip():
            continue
        m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9_.\-]{0,62})\s+(\d+)\b", line)
        if m and m[1].lower() != "shared":
            names.append(m[1])
    return list(dict.fromkeys(names))


# --------------------------------------------------------------------------- A10: alocação de portas
PROTOS = ("TCP", "UDP", "ICMP")
SESSIONS = "Sessões"            # cota de sessões por assinante (Sessions User Quota Exceeded)


def a10_port_stats(text: str) -> dict[str, dict[str, int]]:
    """Totais acumulados por protocolo em `show cgnv6 fixed-nat|lsn statistics` (validado no TH3350):
    {"TCP": {"allocated": N, "unavailable": M}} — "Total TCP Ports Allocated" e "TCP NAT Port Unavailable"."""
    out: dict[str, dict[str, int]] = {}
    for proto in PROTOS:
        a = re.search(rf"^\s*Total\s+{proto}\s+Ports\s+Allocated\s*:?\s*([\d,]+)", text, re.I | re.M)
        u = re.search(rf"^\s*{proto}\s+NAT\s+Port\s+Unavailable\s*:?\s*([\d,]+)", text, re.I | re.M)
        if a and u:
            out[proto] = {"allocated": _int(a[1]), "unavailable": _int(u[1])}
    # sessões recusadas pela cota de sessões do assinante: fixo "NAT44 Data Sessions Created" ×
    # "Sessions User Quota Exceeded"; dinâmico "Data Session Created" × "Data Session User-Quota Exceeded"
    a = re.search(r"^\s*(?:NAT44\s+)?Data\s+Sessions?\s+Created\s*:?\s*([\d,]+)", text, re.I | re.M)
    u = re.search(r"^\s*(?:Data\s+)?Sessions?\s+User[- ]Quota\s+Exceeded\s*:?\s*([\d,]+)", text, re.I | re.M)
    if a and u:
        out[SESSIONS] = {"allocated": _int(a[1]), "unavailable": _int(u[1])}
    return out


def a10_active_users(text: str) -> int | None:
    """Assinantes ativos no NAT fixo: "Active Subscribers Added" − "Active Subscribers Removed"."""
    a = re.search(r"Active\s+Subscribers?\s+Added\s*:?\s*([\d,]+)", text, re.I)
    r = re.search(r"Active\s+Subscribers?\s+Removed\s*:?\s*([\d,]+)", text, re.I)
    return max(_int(a[1]) - _int(r[1]), 0) if a and r else None


def fail_pct(allocated: int, unavailable: int) -> float | None:
    """% dos pedidos de porta que falharam: indisponível ÷ (alocadas + indisponível)."""
    tot = allocated + unavailable
    return round(100.0 * unavailable / tot, 2) if tot > 0 else None


# --------------------------------------------------------------------------- A10: configuração do NAT fixo
@dataclass
class FixedNatRule:
    """Uma linha `cgnv6 fixed-nat inside ... nat ...` da configuração."""
    inside: str
    nat: str
    inside_ips: int | None = None
    nat_ips: int | None = None
    ports_per_user: int | None = None     # configurado (`ports-per-user`) ou calculado pelo ACOS
    configured_ppu: bool = False
    extra: str = ""

    @property
    def users_per_nat_ip(self) -> float | None:
        if self.inside_ips and self.nat_ips:
            return round(self.inside_ips / self.nat_ips, 1)
        return None


def _ip_count(a: str, b: str) -> int | None:
    import ipaddress
    try:
        n = int(ipaddress.ip_address(b)) - int(ipaddress.ip_address(a)) + 1
    except ValueError:
        return None
    return n if n > 0 else None


def a10_fixed_nat_config(text: str, ports_per_ip: int = 64512) -> list[FixedNatRule]:
    """`show running-config | include fixed-nat`: regras
    `cgnv6 fixed-nat inside A B netmask /M nat C D netmask /N [ports-per-user P] ...` (também listas
    `inside-ip-list X nat-ip-list Y`). Sem `ports-per-user`, o ACOS divide as portas dos IPs NAT entre os
    assinantes: ⌊portas por IP × IPs NAT ÷ IPs inside⌋. ⚠ formato a validar."""
    out: list[FixedNatRule] = []
    ip = r"(\d{1,3}(?:\.\d{1,3}){3})"
    for line in text.splitlines():
        if not re.match(r"^\s*cgnv6\s+fixed-nat\s+inside", line, re.I):
            continue
        m = re.search(rf"inside\s+{ip}\s+{ip}\b.*?\bnat\s+{ip}\s+{ip}\b", line, re.I)
        ml = re.search(r"inside-ip-list\s+(\S+).*?\bnat-ip-list\s+(\S+)", line, re.I)
        if m:
            r = FixedNatRule(f"{m[1]}–{m[2]}", f"{m[3]}–{m[4]}", _ip_count(m[1], m[2]), _ip_count(m[3], m[4]))
        elif ml:
            r = FixedNatRule(f"lista {ml[1]}", f"lista {ml[2]}")
        else:
            continue
        p = re.search(r"ports-per-user\s+(\d+)", line, re.I)
        if p:
            r.ports_per_user, r.configured_ppu = int(p[1]), True
        elif r.inside_ips and r.nat_ips:
            r.ports_per_user = (ports_per_ip * r.nat_ips) // r.inside_ips
        r.extra = " ".join(x for x in re.findall(r"\b(vrid\s+\d+|dest-rule-list\s+\S+|respond-to-user-mac|"
                                                   r"session-quota\s+\d+|usable-nat-ports\s+\d+(?:\s+\d+)?)", line, re.I))
        out.append(r)
    return out
