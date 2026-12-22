"""Parsers do módulo bng (Huawei ME60/NE40E/NE8000 e Juniper MX), com e sem CGNAT.

Os formatos variam bastante entre versões; os parsers procuram padrões estáveis (rótulos
"Total", "Used", "PPPoE", endereços IP + estado, "x/y", percentuais) em vez de posições fixas.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from ...core.models import Severity
from ...core.i18n import N_, msg as _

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
    by_stack: dict[str, int] = field(default_factory=dict)   # IPv4 / IPv6 / Dual-stack (Huawei)
    v6_bound: int | None = None       # Juniper: vínculos DHCPv6 (show dhcpv6 server binding summary)
    by_domain: dict[str, int] = field(default_factory=dict)  # Huawei: online por domínio AAA
    captive: int | None = None        # assinantes em pools/domínios de suspensão/débito (captive_pools)
    previous: int | None = None
    previous_ts: str = ""
    previous_v6: int | None = None
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def v6(self) -> int | None:
        """Assinantes com IPv6 (só IPv6 + dual-stack). None = o equipamento não informou."""
        if "IPv6" in self.by_stack or "Dual-stack" in self.by_stack:
            return self.by_stack.get("IPv6", 0) + self.by_stack.get("Dual-stack", 0)
        return self.v6_bound

    @property
    def v6_only(self) -> int | None:
        """Assinantes só com IPv6 (Huawei "IPv6 users"); dual-stack não entra."""
        return self.by_stack.get("IPv6") if self.by_stack else None

    @property
    def stack_gap(self) -> int | None:
        """Total − (IPv4 + IPv6 + Dual-stack): ≠ 0 indica rótulo de pilha não reconhecido."""
        if not self.by_stack or self.total is None:
            return None
        return self.total - sum(self.by_stack.values())

    @property
    def v6_share(self) -> float | None:
        v6 = self.v6
        if v6 is None or not self.total:
            return None
        return round(100.0 * min(v6, self.total) / self.total, 1)

    @property
    def stuck(self) -> int:
        return sum(v for k, v in self.by_state.items() if k.lower() not in ("active", "total"))


# rótulos que o relatório traduz na exibição (o dado fica em português)
_LABELS = (N_("Estático"), N_("autenticação"), N_("contabilização"), N_("padrão"))
_TYPES = {"pppoe": "PPPoE", "ppp": "PPPoE", "ipoe": "IPoE", "dhcp": "DHCP", "l2tp": "L2TP", "lns": "L2TP",
          "lac": "L2TP", "vlan": "VLAN", "static": "Estático", "web": "Web", "802.1x": "802.1X", "dot1x": "802.1X"}
# pilha IP (dimensão diferente do tipo de acesso): Huawei "IPv4 users", "IPv6 users", "Dual-Stack users"
# NE40: "Dual users" (online-total-number) ou "Dual-Stack users" (display access-user)
_STACK = ((re.compile(r"^dual(?:[-_ ]?stack)?\b", re.I), "Dual-stack"), (re.compile(r"^ipv6\b", re.I), "IPv6"),
          (re.compile(r"^ipv4\b", re.I), "IPv4"))


def parse_domain_users(text: str) -> dict[str, int]:
    """Huawei `display access-user [online-total-number]`: bloco "Domain-name  Online-user" → {domínio: online}."""
    out: dict[str, int] = {}
    inside = False
    for line in text.splitlines():
        if re.match(r"^\s*Domain[-_ ]?name\s+Online[-_ ]?user", line, re.I):
            inside = True
            continue
        if not inside:
            continue
        m = re.match(r"^\s*(\S+)\s*:\s*(\d+)\s*$", line)
        if m:
            out[m[1]] = int(m[2])
    return out


@dataclass
class DomainUsage:
    """Uso de endereços/prefixos por domínio AAA, como o equipamento informa (`display ip[v6]-pool pool-usage`).
    Domínios que compartilham os mesmos pools aparecem com os mesmos números e são agrupados numa linha."""
    domains: list = field(default_factory=list)
    usage: dict = field(default_factory=dict)        # ipv4 | v6_addr | v6_ndra | v6_pd → Pool (total, used)
    users: int | None = None


def parse_ip_pool_usage(text: str) -> dict[str, tuple[int, int]]:
    """Huawei `display ip-pool pool-usage`: "domínio  PoolLen  Used  Ratio%" → {domínio: (total, usado)}."""
    out: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\S+)\s+(\d+)\s+(\d+)\s+\d+(?:\.\d+)?%\s*$", line)
        if m and not m[1].lower().startswith("total"):
            out[m[1]] = (int(m[2]), int(m[3]))
    return out


def parse_ipv6_pool_usage(text: str) -> dict[str, dict[str, tuple[int, int]]]:
    """Huawei `display ipv6-pool pool-usage`: nome do domínio numa linha e 3 linhas "PoolLen Used Ratio%"
    (endereço/ND-RA, prefixo ND-RA não compartilhado, delegação PD) → {domínio: {tipo: (total, usado)}}."""
    kinds = ("v6_addr", "v6_ndra", "v6_pd")
    out: dict[str, dict[str, tuple[int, int]]] = {}
    cur: str | None = None
    rows: list[tuple[int, int]] = []

    def close() -> None:
        if cur and not cur.lower().startswith("total") and rows:
            out[cur] = dict(zip(kinds, rows))

    for line in text.splitlines():
        m = re.match(r"^\s+(\d+)\s+(\d+)\s+\d+(?:\.\d+)?%\s*$", line)
        if m and cur:
            rows.append((int(m[1]), int(m[2])))
            continue
        m = re.match(r"^\s*([\w.\-@]+):?\s*$", line)
        if m and not re.match(r"^-+$", m[1]):
            close()
            cur, rows = m[1], []
    close()
    return out


def merge_domain_usage(v4: dict[str, tuple[int, int]], v6: dict[str, dict[str, tuple[int, int]]],
                       users: dict[str, int] | None = None) -> list[DomainUsage]:
    """Junta IPv4 e IPv6 por domínio; domínios com números idênticos (mesmos pools) viram uma linha só.
    Domínios sem nenhum pool (PoolLen 0 em tudo) ficam de fora."""
    users = users or {}
    rows: dict[tuple, DomainUsage] = {}
    for dom in list(dict.fromkeys([*v4, *v6])):
        vals = {}
        if dom in v4:
            vals["ipv4"] = v4[dom]
        vals.update(v6.get(dom, {}))
        vals = {k: v for k, v in vals.items() if v[0] > 0}
        if not vals:
            continue
        key = tuple(sorted(vals.items()))
        du = rows.get(key)
        if du is None:
            du = rows[key] = DomainUsage(usage={k: Pool(k, "ip", family="ipv4" if k == "ipv4" else "ipv6",
                                                         total=t, used=u) for k, (t, u) in vals.items()})
        du.domains.append(dom)
        if dom in users:
            du.users = (du.users or 0) + users[dom]
    return list(rows.values())


def parse_subscribers(text: str) -> Subscribers | None:
    s = Subscribers()
    section = ""
    for line in text.splitlines():
        low = line.strip().lower()
        if not low:
            continue
        if low.startswith("subscribers by"):
            section = ("state" if "state" in low else "type" if "type" in low else
                       "family" if "family" in low or "stack" in low else "other")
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
        stack = next((name for rx, name in _STACK if rx.search(label)), None)
        if stack and ("user" in ll or "subscriber" in ll or section in ("", "family")):
            s.by_stack[stack] = s.by_stack.get(stack, 0) + val
            continue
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


def parse_dhcpv6_bindings(text: str) -> int | None:
    """Junos `show dhcpv6 server binding summary`: clientes DHCPv6 vinculados (IA_NA/IA_PD).
    Ex.: '1530 clients, (1500 bound, 0 selecting, ...)'. Prefere 'bound'; senão, o total de clientes."""
    bound = re.findall(r"(\d[\d,]*)\s+bound\b", text, re.I)
    if bound:
        return sum(_int(b) or 0 for b in bound)
    clients = re.findall(r"(\d[\d,]*)\s+clients?\b", text, re.I)
    return sum(_int(c) or 0 for c in clients) if clients else None


# --------------------------------------------------------------------------- pools (IP e NAT)
@dataclass
class Pool(_Flag):
    name: str
    kind: str = "ip"                  # ip | nat
    family: str = "ipv4"              # ipv4 | ipv6 (prefixos/endereços IPv6: PD, NA, ND)
    total: int | None = None
    used: int | None = None
    pct: float | None = None          # uso de endereços
    ports_pct: float | None = None    # uso de portas (NAT)
    disabled: int = 0                 # endereços desabilitados (Huawei "Disable") — fora da capacidade real
    group: str = ""                   # grupo/domínio a que o pool pertence (preenchido na avaliação)
    captive: bool = False             # pool de suspensão/débito (captive_pools): sem alarme de capacidade
    v6_type: str = ""                 # IPv6: LOCAL (ND/RA, /64 por assinante) | DELEGATION (PD)
    prefix: str = ""                  # IPv6: endereço/tamanho do prefixo (ex.: 2001:db8::/40)
    deleg_len: int | None = None      # IPv6 PD: tamanho do prefixo entregue a cada assinante
    v6_pools: list = field(default_factory=list)   # IPv6: pools que usam este prefixo
    domains: list = field(default_factory=list)    # IPv6: domínios AAA que usam esses pools (ipv6-pool)
    link_src: str = ""                # como o pool foi ligado ao prefixo: "equipamento" | "nome"
    route: str = ""                   # PD: "ok" | "ausente" | "" (não verificado)
    detail: str = ""
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def available(self) -> int | None:
        """Capacidade real: total menos endereços desabilitados."""
        return None if self.total is None else max(self.total - self.disabled, 0)

    @property
    def usage(self) -> float | None:
        if self.disabled and self.available and self.used is not None:
            # o Ratio do equipamento considera o total bruto; aqui o uso é sobre a capacidade real
            return math.floor(1000.0 * self.used / self.available) / 10
        if self.pct is not None:
            return self.pct
        if self.total and self.used is not None:
            return math.floor(1000.0 * self.used / self.total) / 10
        return None

    @property
    def free(self) -> int | None:
        return None if self.available is None or self.used is None else max(self.available - self.used, 0)


_NAME_COL = re.compile(r"^(pool[-_ ]?name|name|address[-_ ]?group|address[-_ ]?pool|group[-_ ]?name|pool|"
                       r"prefix[-_ ]?name)$", re.I)
_TOTAL_COL = re.compile(r"^(total|ip[-_ ]?num|size|addresses|total[-_ ]?(addresses|ip|num|prefix(es)?)|capacity)$",
                        re.I)
_USED_COL = re.compile(r"^(used|in[-_ ]?use|used[-_ ]?num|allocated|used[-_ ]?(addresses|prefix(es)?))$", re.I)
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
        p = Pool(toks[[r for _unused, r in roles].index("name")] if "name" in [r for _unused, r in roles] else toks[0], kind)
        if any(t.lower() in ("inet6", "ipv6") for t in toks):
            p.family = "ipv6"                         # Junos: coluna Family = inet6
        for (_unused, r), v in zip(roles, toks):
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
        if p.used is None and "free" in [r for _unused, r in roles] and p.total is not None:
            fv = toks[[r for _unused, r in roles].index("free")]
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
    cur_by_pool = False
    for line in text.splitlines():
        if re.match(r"^\s*IP address pool Statistic", line, re.I):
            # Huawei: resumo global ao final do `display ip pool` — não pertence ao último pool
            if cur and ports_used is not None and ports_total:
                cur.ports_pct = round(100.0 * ports_used / ports_total, 1)
            cur = None
            ports_used = ports_total = None
            continue
        m = re.match(r"^\s*(?:NAT\s+)?(?:pool|prefix)(?:[-_ ]?name)?\s*:\s*(\S+)", line, re.I) or \
            re.match(r"^\s*address[-_ ]?group(?:[-_ ]?name)?\s*:\s*(\S+)", line, re.I)
        if m:
            if cur and cur_by_pool and re.match(r"^\s*prefix", line, re.I) and cur.total is None:
                # Huawei `display ipv6 pool`: "Prefix name" é atributo do pool, não um bloco novo
                continue
            cur_by_pool = bool(re.match(r"^\s*(?:NAT\s+)?pool", line, re.I))
            if cur and ports_used is not None and ports_total:
                cur.ports_pct = round(100.0 * ports_used / ports_total, 1)
            cur = Pool(m[1].rstrip(",;"), kind)
            pools.append(cur)
            ports_used = ports_total = None
            continue
        if cur is None:
            continue
        dis = re.search(r"\bDisabled?\s*:\s*(\d+)", line, re.I)
        if dis:
            cur.disabled = int(dis[1])
        kv = re.match(r"^\s*([A-Za-z][\w ()%/-]*?)\s*:\s*([\d,.]+)\s*%?", line)
        if not kv:
            continue
        k, v = kv[1].strip().lower(), kv[2].replace(",", "")
        try:
            num = float(v)
        except ValueError:
            continue
        if re.search(r"^total$|total (addresses|ip|prefix)|^addresses$|address(es)? total|total number of "
                     r"(address|prefix)", k):
            cur.total = int(num)
        elif re.search(r"addresses in use|used (addresses|prefix)|address(es)? used|^used$|in use", k) and \
                "port" not in k:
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


def parse_pools(text: str, kind: str = "ip", family: str | None = None) -> list[Pool]:
    pools = _parse_pool_table(text, kind) or _parse_pool_blocks(text, kind)
    if family:
        for p in pools:
            p.family = family
    return pools


# --------------------------------------------------------------------------- IPv6 (Huawei)
_V6_ROW = re.compile(r"^\s*\d+\s+(\S+)\s+([0-9A-Fa-f:]+::?[0-9A-Fa-f:]*/\d{1,3})\s+(\w[\w ]*?)\s*$")
_V6_POOL_ROW = re.compile(r"^\s*\d+\s+(\S+)\s+((?:BAS\s+)?[A-Z][\w-]*)\s+\d+\s*$")


def _v6_capacity(length: int | None, deleg: int | None, v6_type: str) -> int | None:
    """Quantos prefixos cabem no PD: 2^(delegação − prefixo). LOCAL (ND/RA ou endereços NA) não é estimado:
    depende de o equipamento entregar /64 por assinante ou endereços — só vale o que ele informar."""
    if length is None or not deleg or "LOCAL" in v6_type.upper():
        return None
    sub = deleg
    if sub < length or sub - length > 40:
        return None
    return 2 ** (sub - length)


def parse_ipv6_pool_prefixes(text: str) -> list[str]:
    """Huawei `display ipv6 pool NOME`: prefixo(s) do pool — "Prefix name : X" ou linha de configuração
    "prefix X" (formato ainda não validado; o vínculo cai para a comparação de nomes se nada for lido)."""
    out: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^\s*(?:prefix[-_ ]?(?:pool[-_ ]?)?name|prefix)\s*:?\s+([A-Za-z][\w.\-]*)\s*$", line, re.I)
        if m and m[1].lower() not in ("name", "length", "type"):
            out.append(m[1])
    return list(dict.fromkeys(out))


def _norm_v6_name(name: str) -> str:
    toks = [t for t in re.split(r"[-_]", name.lower()) if t not in ("pool", "prefix", "pfx", "ipv6", "v6", "")]
    return "-".join(toks)


def link_v6_pools(data: dict) -> None:
    """Liga cada prefixo IPv6 aos pools que o usam e aos domínios desses pools (ipv6-pool no AAA).
    Fonte: `display ipv6 pool NOME`; sem ela, nomes iguais sem "pool/prefix/ipv6" (pool_ipv6_pd ↔ prefix_ipv6_pd)."""
    prefixes = data.get("pools_v6") or []
    if not prefixes:
        return
    by_name = {p.name: p for p in prefixes}
    pools = [n for n, _unused in data.get("v6_pool_list") or []] or list(data.get("v6_pool_prefix") or {})
    for pool in pools:
        found = [by_name[x] for x in (data.get("v6_pool_prefix") or {}).get(pool, []) if x in by_name]
        src = "equipamento"
        if not found:
            found = [p for p in prefixes if _norm_v6_name(p.name) == _norm_v6_name(pool)]
            src = "nome"
        for p in found:
            if pool not in p.v6_pools:
                p.v6_pools.append(pool)
                p.link_src = p.link_src or src
    doms = data.get("domains_v6") or {}
    for p in prefixes:
        p.domains = sorted({d for d, ps in doms.items() if set(ps) & set(p.v6_pools)})


def parse_bgp_route_present(text: str, address: str) -> bool | None:
    """Saída de `display bgp ipv6 routing-table ADDR LEN`: True se a rota está na tabela, False se o equipamento
    diz que não existe / saída vazia, None se não deu para concluir (formato desconhecido)."""
    t = text.strip()
    if not t:
        return False
    if re.search(r"not exist|no (such )?route|does not exist|not found|total number of routes\s*:\s*0", t, re.I):
        return False
    if re.search(r"^\s*(Error|%)", t, re.I | re.M):
        return None
    a = address.lower().rstrip(":")
    if a in t.lower() and re.search(r"paths?\s*:|routing table entry|best|valid|from\s*:", t, re.I):
        return True
    return None


def parse_ipv6_pool_list(text: str) -> list[tuple[str, str]]:
    """Huawei `display ipv6 pool` (lista): [(nome, tipo)] — p.ex. ("pool_ipv6_pd", "BAS DELEGATION")."""
    return [(m[1], " ".join(m[2].split())) for m in map(_V6_POOL_ROW.match, text.splitlines()) if m]


def parse_ipv6_prefixes(text: str) -> list[Pool]:
    """Huawei `display ipv6 prefix` — lista (Index/Name/Address/Length/Type, sem uso) ou detalhe de um prefixo
    (`display ipv6 prefix NOME`: rótulos "chave : valor" com contagem de prefixos livres/em uso).

    A capacidade vem do total informado, ou livres + em uso + conflito, ou do tamanho do prefixo
    (só PD: 2^(delegação − prefixo))."""
    out: list[Pool] = []
    for line in text.splitlines():
        m = _V6_ROW.match(line)
        if m:
            addr, _unused, ln = m[2].partition("/")
            p = Pool(m[1], "ip", family="ipv6", v6_type=m[3].strip().upper(), prefix=m[2].lower())
            p.detail = ln
            out.append(p)
    if out:
        for p in out:
            p.detail = ""
        return out
    cur: Pool | None = None
    vals: dict[str, int] = {}

    def close() -> None:
        if cur is None:
            return
        used, free = vals.get("used"), vals.get("free")
        total = vals.get("total")
        if total is None and used is not None and free is not None:
            total = used + free                 # NE40: livres + em uso = alocáveis (reservados/conflito à parte)
        if total is None:
            total = _v6_capacity(vals.get("len"), cur.deleg_len, cur.v6_type)
        if used is None and total is not None and free is not None:
            used = max(total - free - vals.get("conflict", 0), 0)
        cur.total, cur.used = total, used
        cur.disabled = vals.get("conflict", 0) if total is not None and "total" in vals else 0
        if vals.get("conflict"):
            cur.detail = _("{conflict} reservado(s)/em conflito/excluído(s)", conflict=vals['conflict'])

    for line in text.splitlines():
        kv = re.match(r"^\s*([A-Za-z][\w ()/-]*?)\s*:\s*(.*?)\s*$", line)
        if not kv:
            continue
        k, v = kv[1].lower(), kv[2]
        if re.fullmatch(r"(prefix[-_ ]?)?name", k):
            close()
            cur, vals = Pool(v.split()[0] if v else "?", "ip", family="ipv6"), {}
            out.append(cur)
            continue
        if cur is None:
            continue
        num = _int(v.split()[0]) if v and re.match(r"^[\d,]+$", v.split()[0]) else None
        if re.search(r"bound|radius|flexibl|lifetime|life time|index", k):
            continue                            # NE40: contadores de vínculos/RADIUS não são o uso do prefixo
        if re.fullmatch(r"(prefix )?type", k):
            cur.v6_type = v.strip().upper()
        elif "type" in k:
            continue
        elif (re.search(r"deleg", k) and "len" in k or re.fullmatch(r"pd prefix len(gth)?", k)) and num is not None:
            cur.deleg_len = num
        elif re.search(r"address", k) and ":" in v:
            a = v.split()[0].lower()
            cur.prefix = a if "/" in a else a + (f"/{vals['len']}" if "len" in vals else "")
            if "/" in a:
                vals["len"] = int(a.rsplit("/", 1)[1])
        elif re.search(r"^(prefix )?length$|prefix[-_ ]?len", k) and num is not None:
            vals["len"] = num
            if cur.prefix and "/" not in cur.prefix:
                cur.prefix += f"/{num}"
        elif num is None:
            continue
        elif re.search(r"conflict|reserv|disable|exclud", k):
            vals["conflict"] = vals.get("conflict", 0) + num
        elif re.search(r"free|idle|available", k):
            vals["free"] = num
        elif re.search(r"used|in[- ]use|online|allocat", k):
            vals["used"] = num
        elif re.search(r"total", k):
            vals["total"] = num
    close()
    return out


@dataclass
class PoolGroup(_Flag):
    """Pools que atendem o mesmo domínio: o assinante só fica sem IP quando todos se esgotam."""
    name: str
    pools: list = field(default_factory=list)
    source: str = "auto"              # auto | config
    captive: bool = False
    ordered: bool = False             # Huawei ip-pool-group: pools usados em sequência (encher o 1º é normal)
    severity: Severity = Severity.OK
    issues: list = field(default_factory=list)

    @property
    def available(self) -> int | None:
        vals = [p.available for p in self.pools]
        return None if any(v is None for v in vals) else sum(vals)

    @property
    def used(self) -> int | None:
        vals = [p.used for p in self.pools]
        return None if any(v is None for v in vals) else sum(vals)

    @property
    def free(self) -> int | None:
        return None if self.available is None or self.used is None else max(self.available - self.used, 0)

    @property
    def usage(self) -> float | None:
        if self.available and self.used is not None:
            return math.floor(1000.0 * self.used / self.available) / 10
        return None


_SUFFIX = re.compile(r"[-_.]?\d+$")


def parse_domains_radius(text: str) -> dict[str, list[str]]:
    """Domínio AAA → templates RADIUS (`radius-server NOME` dentro de `domain X`, Huawei)."""
    out: dict[str, list[str]] = {}
    cur, indent = None, -1
    for line in text.splitlines():
        ind = len(line) - len(line.lstrip())
        m = re.match(r"^\s*domain\s+(\S+)\s*$", line)
        if m:
            cur, indent = m[1], ind
            continue
        if cur is None or not line.strip():
            continue
        if ind <= indent:
            cur = None
            continue
        m = re.match(r"^\s*radius-server\s+(?:group\s+)?(\S+)\s*$", line)
        if m:
            out.setdefault(cur, []).append(m[1])
    return out


def parse_domains_v6(text: str) -> dict[str, list[str]]:
    """Domínio AAA → pools IPv6 (`ipv6-pool X` dentro de `domain Y`, Huawei)."""
    out: dict[str, list[str]] = {}
    cur, indent = None, -1
    for line in text.splitlines():
        ind = len(line) - len(line.lstrip())
        m = re.match(r"^\s*domain\s+(\S+)\s*$", line)
        if m:
            cur, indent = m[1], ind
            continue
        if cur is None or not line.strip():
            continue
        if ind <= indent:
            cur = None
            continue
        m = re.match(r"^\s*ipv6-pool\s+(\S+)", line)
        if m:
            out.setdefault(cur, []).append(m[1])
    return out


def parse_ip_pool_groups(text: str) -> dict[str, list[str]]:
    """Huawei `ip pool-group NOME [bas]` seguido de ` ip-pool POOL` → {grupo: [pools]}."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        m = re.match(r"^\s*ip\s+pool-group\s+(\S+)", line)
        if m:
            cur = m[1]
            out.setdefault(cur, [])
            continue
        m = re.match(r"^\s+ip-pool\s+(\S+)\s*$", line)
        if m and cur is not None:
            out[cur].append(m[1])
            continue
        cur = None
    return out


def resolve_pool_groups(domains: dict[str, list[str]], groups: dict[str, list[str]]) -> dict[str, list[str]]:
    """Troca as referências "@grupo" dos domínios pelos pools do grupo (grupo desconhecido fica de fora)."""
    out: dict[str, list[str]] = {}
    for dom, names in domains.items():
        exp: list[str] = []
        for n in names:
            exp += groups.get(n[1:], []) if n.startswith("@") else [n]
        out[dom] = list(dict.fromkeys(exp))
    return out


def parse_domains(text: str) -> dict[str, list[str]]:
    """Domínio AAA → pools de IP (Huawei). Aceita dois formatos:
    - configuração (`display current-configuration configuration aaa`): `domain X` seguido de `ip-pool Y`;
    - detalhado (`display domain name X`): `Domain-name : X` e `IP-pool... : Y` (com linhas de continuação)."""
    out: dict[str, list[str]] = {}
    cur: str | None = None
    indent = -1
    cont = False
    for line in text.splitlines():
        if not line.strip() or line.strip() == "#":
            cont = False
            continue
        ind = len(line) - len(line.lstrip())
        m = re.match(r"^\s*domain\s+(\S+)\s*$", line)
        if m:
            cur, indent, cont = m[1], ind, False
            out.setdefault(cur, [])
            continue
        m = re.match(r"^\s*Domain[-_ ]?name\s*:\s*(\S+)", line, re.I)
        if m:
            cur, indent, cont = m[1], -1, False
            out.setdefault(cur, [])
            continue
        if cur is None:
            continue
        if indent >= 0 and ind <= indent:            # saiu do bloco `domain` da configuração
            cur, cont = None, False
            continue
        m = re.match(r"^\s*ip-pool-group\s+(\S+)", line)
        if m and indent >= 0:
            out[cur].append("@" + m[1])       # grupo de pools: resolvido com parse_ip_pool_groups
            continue
        m = re.match(r"^\s*ip-pool\s+(\S+)", line)
        if m and indent >= 0:
            out[cur].append(m[1])
            continue
        if re.match(r"^\s*ipv6-pool\s+\S+", line):
            continue                            # pools IPv6 do domínio: lidos por parse_domains_v6
        m = re.match(r"^\s*IP[-_ ]?(?:address[-_ ]?)?pool(?:[-_ ]?name)?s?\s*:\s*(.*)$", line, re.I)
        if m:
            out[cur] += [x for x in re.split(r"[\s,]+", m[1].strip()) if x and x not in ("-", "--")]
            cont = True
            continue
        if cont and ":" not in line and re.fullmatch(r"\s+[\w.\-/]+(?:\s+[\w.\-/]+)*\s*", line):
            out[cur] += line.split()
            continue
        cont = False
    return {d: list(dict.fromkeys(p)) for d, p in out.items() if p}


def parse_pool_links(text: str) -> dict[str, list[str]]:
    """Pools encadeados do Junos (`link`): quando um pool esgota, o próximo da cadeia passa a ser usado.
    Aceita `set access address-assignment pool A link B` (`| display set`) e o formato hierárquico
    (`pool A { link B; ... }`). Devolve {primeiro pool da cadeia: [A, B, C, ...]}."""
    nxt: dict[str, str] = {}
    cur: str | None = None
    for line in text.splitlines():
        m = re.search(r"\baddress-assignment\s+pool\s+(\S+)\s+link\s+([^\s;]+)", line)
        if m:
            nxt[m[1]] = m[2]
            continue
        m = re.match(r"^\s*pool\s+(\S+)\s*\{", line)
        if m:
            cur = m[1]
            continue
        m = re.match(r"^\s*link\s+([^\s;]+)\s*;", line)
        if m and cur:
            nxt[cur] = m[1]
    if not nxt:
        return {}
    targets = set(nxt.values())
    heads = [a for a in nxt if a not in targets] or [sorted(nxt)[0]]     # sem início claro (ciclo): o menor nome
    out: dict[str, list[str]] = {}
    seen: set[str] = set()
    for h in heads + sorted(nxt):
        if h in seen:
            continue
        chain = [h]
        seen.add(h)
        while chain[-1] in nxt and nxt[chain[-1]] not in chain:
            chain.append(nxt[chain[-1]])
            seen.add(chain[-1])
        if len(chain) >= 2:
            out[h] = chain
    return out


def group_pools(pools: list[Pool], cfg: dict[str, Any],
                domains: dict[str, list[str]] | None = None,
                chains: dict[str, list[str]] | None = None) -> list[PoolGroup]:
    """Agrupa pools que atendem o mesmo domínio, nesta ordem de prioridade:
    1. grupos explícitos (`pool_groups`);
    2. pools encadeados (Junos `link`) e domínios lidos do equipamento (Huawei `domain X` → `ip-pool Y`);
       domínios com o mesmo conjunto de pools viram um grupo só;
    3. nome sem sufixo numérico (`pool_group_auto`).
    Grupos automáticos e de domínio só existem com 2 pools ou mais."""
    groups: dict[str, PoolGroup] = {}
    taken: set[str] = set()
    by_name = {p.name: p for p in pools}
    for gname, pats in (cfg.get("pool_groups") or {}).items():
        rx = [re.compile(x) for x in ([pats] if isinstance(pats, str) else pats or [])]
        members = [p for p in pools if p.name not in taken and any(r.fullmatch(p.name) or r.search(p.name)
                                                                    for r in rx)]
        if members:
            groups[str(gname)] = PoolGroup(str(gname), members, "config")
            taken.update(p.name for p in members)
    for head, names in (chains or {}).items():
        members = [by_name[n] for n in names if n in by_name and n not in taken]
        if len(members) >= 2:
            groups[head] = PoolGroup(head, members, "link")
            taken.update(p.name for p in members)
    if domains:
        sets: dict[tuple[str, ...], list[str]] = {}
        for dom, names in domains.items():
            members = tuple(n for n in names if n in by_name and n not in taken)
            if len(members) >= 2:
                sets.setdefault(members, []).append(dom)
        for members, doms in sets.items():
            gname = ", ".join(doms)
            groups[gname] = PoolGroup(gname, [by_name[n] for n in members], "domain")
        for members in sets:
            taken.update(members)            # pool compartilhado entre domínios fica nos grupos de domínio
    # com cadeias `link` no equipamento, é o link que define os grupos: pools fora da cadeia (ex.: pool-43,
    # pool-98..125 num MX com pools "pool-N") são independentes e não devem ser juntados pelo nome
    if cfg.get("pool_group_auto", True) and not chains:
        auto: dict[str, list[Pool]] = {}
        for p in pools:
            if p.name in taken:
                continue
            base = _SUFFIX.sub("", p.name)
            if base and base != p.name:
                auto.setdefault(base, []).append(p)
        for base, members in auto.items():
            if len(members) >= 2 and base not in groups:
                groups[base] = PoolGroup(base, members, "auto")
    out = [g for g in groups.values() if len(g.pools) >= 2 or g.source == "config"]
    for g in out:
        for p in g.pools:
            p.group = f"{p.group}; {g.name}" if p.group and g.name not in p.group else g.name
    return out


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
        # Huawei (radius-server group): "Authentication-server:  IP:10.1.1.1 Port:1812 Weight[0] [UP] [MASTER]"
        hv = re.search(r"\b(authentication|accounting)-server\s*:\s*IP\s*:\s*(" + _IP + r")\s+Port\s*:\s*(\d+)"
                       r"(?:.*?\[(UP|DOWN|BLOCK(?:ED)?|DEAD)\])?", line, re.I)
        if hv:
            word = (hv[4] or "unknown").lower()
            state = "down" if word in ("down", "block", "blocked", "dead") else "up" if word == "up" else "unknown"
            servers.append(RadiusServer(group or "padrão", hv[2], hv[3],
                                        "autenticação" if hv[1].lower().startswith("auth") else "contabilização",
                                        state, word.upper()))
            continue
        if re.match(r"^\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\s+\[", line):
            continue                     # "Status changing": histórico de UP/DOWN, não é o estado atual
        # o 1º endereço da linha que não seja um horário/duração (ex.: "00:56:49" parece IPv6)
        ip = next((m for m in re.finditer(r"(?<![\d.:])(" + _IP + r")(?:\s*:\s*|\s+)?(\d{2,5}(?![\d.:]))?", line)
                   if not re.fullmatch(r"\d{1,3}(?::\d{2}){1,2}", m[1]) and m[1].count(":") != 1), None)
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


_SUB_LIC = re.compile(r"scale[-_ ]?subscriber|bas[-_ ]?user|basusr|subscriber|access[-_ ]?user|pppoe[-_ ]?user", re.I)
_NOT_SUB_LIC = re.compile(r"l2tp|nat|cgn|session|ipv6|lns|lac", re.I)


def subscriber_license(licenses: list[License]) -> License | None:
    """Licença de assinantes do BNG (Huawei "BAS user"/LME0BASUSR, Junos scale-subscriber)."""
    cands = [x for x in licenses if _SUB_LIC.search(x.feature) and not _NOT_SUB_LIC.search(x.feature)]
    return max(cands, key=lambda x: x.installed) if cands else None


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
                          r"Unrecognized command|% ?Command authori[sz]ation failed)", head, re.I | re.M))


__all__: list[Any] = ["Subscribers", "Pool", "PoolGroup", "subscriber_license", "parse_dhcpv6_bindings", "parse_ipv6_prefixes", "parse_ipv6_pool_list", "parse_ipv6_pool_prefixes", "link_v6_pools", "parse_bgp_route_present", "parse_domains", "parse_domain_users", "parse_ip_pool_usage", "parse_ipv6_pool_usage", "merge_domain_usage", "DomainUsage", "parse_domains_v6", "parse_domains_radius", "parse_ip_pool_groups", "resolve_pool_groups", "parse_pool_links", "group_pools", "RadiusServer", "License", "ServiceCard", "parse_subscribers",
                      "parse_pools", "parse_radius", "parse_license", "parse_sessions", "parse_cards", "command_error"]
