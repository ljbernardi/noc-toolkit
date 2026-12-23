"""Regras de saúde: IGP (OSPFv2, OSPFv3, IS-IS), LDP, RSVP-TE, SR-MPLS e L2VPN (VPLS/VPWS)."""
from __future__ import annotations

from typing import Any

from ...core.models import Device, Finding, Severity
from ...core.utils import format_duration, normalize_ip
from .common import norm_if
from .l2vpn import L2Pw, L2Service
from .parsers import LdpAdjacency, LdpSession, OspfNeighbor
from .srte_evpn import EvpnItem, SrtePolicy
from .te_sr import SrPrefix, TeLsp
from ...core.i18n import N_, msg as _

PROTO_LABEL = {"ospf": "OSPF", "ospfv3": "OSPFv3", "isis": "IS-IS"}
STUCK_HINT = {
    "EXSTART": N_(" — típico de MTU divergente ou router-id duplicado"),
    "EXCHANGE": N_(" — típico de MTU divergente"),
    "INIT": N_(" — hello só em um sentido (ACL, filtro ou autenticação)"),
    "LOADING": N_(" — LSAs não sincronizam (MTU, LSA corrompido ou CPU)"),
    "ATTEMPT": N_(" — vizinho NBMA sem resposta"),
    "DOWN": "",
}
ISIS_HINT = {
    "INIT": N_(" — hello unidirecional (MTU/padding, autenticação, nível ou área divergentes)"),
    "INITIALIZING": N_(" — hello unidirecional (MTU/padding, autenticação, nível ou área divergentes)"),
    "DOWN": "", "FAILED": "",
}


def _entries(items: Any, key: str, alt: str | None = None) -> dict[tuple[str, str | None], dict]:
    out: dict[tuple[str, str | None], dict] = {}
    for e in items or []:
        e = {key: e} if isinstance(e, str) else dict(e)
        ident = e.get(key) or (e.get(alt) if alt else None)
        if ident is None:
            continue
        out[(normalize_ip(str(ident)), str(e["vrf"]) if e.get("vrf") else None)] = e
    return out


def _disabled(entry: dict) -> bool:
    return str(entry.get("status", "enabled")).lower() == "disabled"


def _named(items: Any, key: str) -> dict[str, dict]:
    """Listas esperadas aceitam texto ('Tunnel1') ou mapa ({name: Tunnel1, status: disabled})."""
    out: dict[str, dict] = {}
    for e in items or []:
        e = {key: e} if not isinstance(e, dict) else dict(e)
        if e.get(key) is not None:
            out[str(e[key]).lower()] = e
    return out


def _flapping(obj, flap_s: int, what: str) -> None:
    if obj.uptime_seconds is not None and obj.uptime_seconds < flap_s:
        obj.flag(Severity.WARNING, _("{what} há apenas {uptime_seconds} (possível flap/queda)", what=what, uptime_seconds=format_duration(obj.uptime_seconds)))


def _subject_igp(n: OspfNeighbor) -> str:
    desc = f" {n.description}" if n.description else ""
    where = f" via {n.interface}" if n.interface else ""
    return f"{PROTO_LABEL.get(n.protocol, n.protocol)} {n.router_id}{desc}{where}"


# =========================================================================== IGP
def _evaluate_igp(device: Device, neighbors: list[OspfNeighbor], cfg: dict, findings: list[Finding],
                  collected: set[str]) -> None:
    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    two_way_ok = bool(cfg.get("two_way_is_ok", True))
    for proto in ("ospf", "ospfv3", "isis"):
        pv = device.vars.get(proto) or {}
        key_name = "system_id" if proto == "isis" else "router_id"
        expected = _entries(pv.get("expected_neighbors"), key_name, "router_id")
        ignore = {normalize_ip(str(a)) for a in pv.get("ignore_neighbors") or []}
        mine = [n for n in neighbors if n.protocol == proto]
        label = PROTO_LABEL[proto]
        for n in mine:
            k = normalize_ip(n.router_id)
            exp = expected.get((k, None), {})
            if exp.get("description") and not n.description:
                n.description = str(exp["description"])
            if k in ignore or _disabled(exp):
                n.ignored = True
                continue
            if n.full:
                _flapping(n, flap_s, _("Adjacência estabelecida"))
            elif proto != "isis" and n.state == "2WAY":
                if two_way_ok:
                    n.flag(Severity.INFO, _("2-Way (normal entre DROthers em rede broadcast)"))
                else:
                    n.flag(Severity.CRITICAL, _("Adjacência parada em 2-Way"))
            else:
                shown = (n.state_raw or n.state).split("/")[0]
                hint = (ISIS_HINT if proto == "isis" else STUCK_HINT).get(n.state, "")
                hint = _(hint) if hint else ""
                n.flag(Severity.CRITICAL, _("Adjacência {label} em {shown}{hint}", label=label, shown=shown, hint=hint))
            if exp.get("interface") and n.interface and norm_if(str(exp["interface"])) != norm_if(n.interface):
                n.flag(Severity.WARNING, _("Vizinho em {interface}, esperado em {interface2} (caminho alternativo?)", interface=n.interface, interface2=exp['interface']))
        found = {normalize_ip(n.router_id) for n in mine}
        for (k, _unused), e in expected.items():
            if k not in found and not _disabled(e):
                desc = f" ({e['description']})" if e.get("description") else ""
                findings.append(Finding(Severity.CRITICAL, device.name,
                                        f"{label} {e.get(key_name) or e.get('router_id')}{desc}",
                                        _("Vizinho {label} esperado não encontrado", label=label)))
        up = [n for n in mine if n.full and not n.ignored]
        if pv.get("min_neighbors") is not None and len(up) < int(pv["min_neighbors"]):
            findings.append(Finding(Severity.CRITICAL, device.name, label,
                                    _("{n} adjacência(s) {label} ativas, mínimo esperado {min_neighbors}", n=len(up), label=label, min_neighbors=pv['min_neighbors'])))
    if "ospf" in collected and not any(n.protocol == "ospf" for n in neighbors) \
            and not (device.vars.get("ospf") or {}).get("optional"):
        findings.append(Finding(Severity.WARNING, device.name, "OSPF", _("Nenhum vizinho OSPF encontrado")))


# =========================================================================== LDP
def _evaluate_ldp(device: Device, neighbors: list[OspfNeighbor], sessions: list[LdpSession],
                  adjacencies: list[LdpAdjacency], cfg: dict, findings: list[Finding],
                  ldp_collected: bool, adj_collected: bool) -> None:
    lv = device.vars.get("ldp") or {}
    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    expected = _entries(lv.get("expected_peers"), "lsr_id")
    ignore = {normalize_ip(str(a)) for a in lv.get("ignore_peers") or []}
    sync_exclude = {normalize_ip(str(a)) for a in lv.get("sync_exclude") or []}
    if_exclude = {norm_if(str(i)) for i in lv.get("sync_exclude_interfaces") or []}

    for s in sessions:
        k = normalize_ip(s.peer)
        exp = expected.get((k, None), {})
        if exp.get("description") and not s.description:
            s.description = str(exp["description"])
        if not s.description:
            s.description = next((n.description for n in neighbors
                                  if normalize_ip(n.router_id) == k and n.description), "")
        if k in ignore or _disabled(exp):
            s.ignored = True
            continue
        if not s.operational:
            s.flag(Severity.CRITICAL, _("Sessão LDP em {state}", state=s.state_raw or s.state))
        else:
            _flapping(s, flap_s, _("Sessão LDP estabelecida"))
    found = {normalize_ip(s.peer) for s in sessions}
    for (k, _unused), e in expected.items():
        if k not in found and not _disabled(e):
            desc = f" ({e['description']})" if e.get("description") else ""
            findings.append(Finding(Severity.CRITICAL, device.name, f"LDP {e['lsr_id']}{desc}",
                                    _("Sessão LDP esperada não encontrada")))
    if lv.get("required") and not any(s.operational for s in sessions):
        findings.append(Finding(Severity.CRITICAL, device.name, "LDP",
                                _("Nenhuma sessão LDP operacional (ldp.required no inventário)")))

    # ---- sincronismo IGP x LDP
    operational = {normalize_ip(s.peer) for s in sessions if s.operational}
    active = ldp_collected and (bool(sessions) or lv.get("required"))
    adj_ifaces = {norm_if(a.interface) for a in adjacencies if a.interface}
    # Huawei sem coluna de interface: a adjacência local traz o endereço do vizinho no enlace (SourceAddr)
    adj_addrs = {normalize_ip(a.address) for a in adjacencies if not a.interface and a.address}
    adj_peers = {normalize_ip(a.peer) for a in adjacencies if not a.interface}

    def has_adj(n: OspfNeighbor) -> bool:
        if norm_if(n.interface) in adj_ifaces:
            return True
        if n.address:
            return normalize_ip(n.address) in adj_addrs
        return n.protocol == "ospf" and normalize_ip(n.router_id) in adj_peers
    adj_active = active and adj_collected and bool(cfg.get("check_ldp_interface_sync", True))
    warned_ifaces: set[str] = set()
    for n in neighbors:
        k = normalize_ip(n.router_id)
        relevant = n.full and not n.ignored and n.protocol in ("ospf", "isis")
        n.ldp_peer = (k in operational) if (active and relevant and n.protocol == "ospf") else None
        n.ldp_adjacency = has_adj(n) if (adj_active and relevant and (n.interface or n.address)) else None
        if not relevant or k in sync_exclude or norm_if(n.interface) in if_exclude:
            continue
        if n.ldp_peer is False and cfg.get("check_ldp_ospf_sync", True):
            n.flag(Severity.WARNING, _("IGP Full sem sessão LDP operacional com o mesmo router-id (risco de blackhole de label)"))
        elif n.ldp_adjacency is False and norm_if(n.interface) not in warned_ifaces:
            warned_ifaces.add(norm_if(n.interface))
            n.flag(Severity.WARNING, _("Adjacência {protocol} em {interface} sem adjacência LDP no enlace (tráfego rotulado pode desviar ou ser descartado)", protocol=PROTO_LABEL[n.protocol], interface=n.interface))


# =========================================================================== RSVP-TE
def _evaluate_te(device: Device, lsps: list[TeLsp], cfg: dict, findings: list[Finding]) -> None:
    tv = device.vars.get("te") or {}
    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    ignore = {str(x).lower() for x in tv.get("ignore_lsps") or []}
    expected = _named(tv.get("expected_lsps"), "name")
    ignore |= {k for k, e in expected.items() if _disabled(e)}
    for t in lsps:
        if t.name.lower() in ignore:
            t.ignored = True
            continue
        if t.state == "ADMINDOWN":
            t.flag(Severity.INFO, _("Túnel/LSP desativado administrativamente"))
        elif not t.is_up:
            t.flag(Severity.CRITICAL, _("LSP RSVP-TE down{v}", v=_(" (para {dest})", dest=t.destination) if t.destination else ''))
        else:
            if t.on_secondary:
                t.flag(Severity.WARNING, _("LSP usando caminho de proteção ({active_path}) — primário indisponível", active_path=t.active_path))
            _flapping(t, flap_s, _("LSP estabelecida"))
    names = {t.name.lower() for t in lsps}
    for key, e in expected.items():
        if key not in names and not _disabled(e):
            findings.append(Finding(Severity.CRITICAL, device.name, f"TE {e['name']}",
                                    _("LSP RSVP-TE esperada não encontrada")))


# =========================================================================== SR-MPLS
def _evaluate_sr(device: Device, prefixes: list[SrPrefix], findings: list[Finding]) -> None:
    sv = device.vars.get("sr") or {}
    have = {p.prefix for p in prefixes}
    for e in _named(sv.get("expected_prefixes"), "prefix").values():
        pfx = str(e["prefix"]) if "/" in str(e["prefix"]) else f"{e['prefix']}/32"
        if pfx not in have and not _disabled(e):
            findings.append(Finding(Severity.CRITICAL, device.name, f"SR {pfx}",
                                    _("Prefix-SID esperado ausente na tabela SR-MPLS")))
    if sv.get("min_prefixes") is not None and len(have) < int(sv["min_prefixes"]):
        findings.append(Finding(Severity.WARNING, device.name, "SR-MPLS",
                                _("{n} prefixo(s) com SID, mínimo esperado {min_prefixes}", n=len(have), min_prefixes=sv['min_prefixes'])))
    if sv.get("required") and not have:
        findings.append(Finding(Severity.CRITICAL, device.name, "SR-MPLS", _("Nenhum prefix-SID na tabela SR-MPLS")))


# =========================================================================== L2VPN
def _evaluate_l2(device: Device, services: list[L2Service], pws: list[L2Pw], cfg: dict,
                 findings: list[Finding]) -> None:
    lv = device.vars.get("l2vpn") or {}
    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    max_flaps = int(cfg.get("l2vpn_max_flaps", 5))
    ignore = {str(x).lower() for x in lv.get("ignore_services") or []}
    expected = _named(lv.get("expected_services"), "name")
    ignore |= {k for k, e in expected.items() if _disabled(e)}
    for s in services:
        if s.name.lower() in ignore:
            s.ignored = True
        elif s.state == "DOWN":
            s.flag(Severity.CRITICAL, _("{service_type} {s} down", service_type=s.service_type.upper(), s=s.name))
    for p in pws:
        kind = p.service_type.upper()
        if p.service.lower() in ignore:
            p.ignored = True
            continue
        if p.state == "ADMINDOWN":
            p.flag(Severity.INFO, _("PW {kind} desativado administrativamente", kind=kind))
        elif p.state == "STANDBY":
            p.flag(Severity.INFO, _("PW {kind} em standby (redundância)", kind=kind))
        elif not p.is_up:
            p.flag(Severity.CRITICAL, _("PW {kind} down ({state_raw})", kind=kind, state_raw=p.state_raw))
        else:
            _flapping(p, flap_s, _("PW {kind} estabelecido", kind=kind))
        if p.flaps is not None and p.flaps >= max_flaps:
            p.flag(Severity.WARNING, _("{flaps} transições para Up desde a criação/limpeza (PW instável)", flaps=p.flaps))
    names = {s.name.lower() for s in services} | {p.service.lower() for p in pws}
    for key, e in expected.items():
        if key not in names and not _disabled(e):
            findings.append(Finding(Severity.CRITICAL, device.name, f"L2VPN {e['name']}",
                                    _("Serviço VPLS/VPWS esperado não encontrado")))


# =========================================================================== SR-TE
def _evaluate_srte(device: Device, policies: list[SrtePolicy], cfg: dict, findings: list[Finding]) -> None:
    sv = device.vars.get("srte") or {}
    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    expected = _named(sv.get("expected_policies"), "name")
    ignore = {str(x).lower() for x in sv.get("ignore_policies") or []} | \
        {k for k, e in expected.items() if _disabled(e)}
    for p in policies:
        if p.key.lower() in ignore:
            p.ignored = True
            continue
        if p.admin == "DOWN":
            p.flag(Severity.INFO, _("SR-TE policy desativada administrativamente"))
        elif not p.is_up:
            p.flag(Severity.CRITICAL, _("SR-TE policy down (color {v} → {v2})", v=p.color or '?', v2=p.endpoint or '?'))
        else:
            if p.active_preference is not None and p.best_preference and p.active_preference < p.best_preference:
                p.flag(Severity.WARNING, _("Candidate path ativo (preferência {active_preference}) não é o de maior preferência ({best_preference}) — caminho preferido indisponível", active_preference=p.active_preference, best_preference=p.best_preference))
            _flapping(p, flap_s, _("SR-TE policy operacional"))
    keys = {p.key.lower() for p in policies}
    for key, e in expected.items():
        if key not in keys and not _disabled(e):
            findings.append(Finding(Severity.CRITICAL, device.name, f"SR-TE {e['name']}",
                                    _("SR-TE policy esperada não encontrada")))


# =========================================================================== EVPN
def _evaluate_evpn(device: Device, items: list[EvpnItem], cfg: dict, findings: list[Finding]) -> None:
    ev = device.vars.get("evpn") or {}
    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    expected = _named(ev.get("expected_instances"), "name")
    ignore = {str(x).lower() for x in ev.get("ignore_instances") or []} | \
        {k for k, e in expected.items() if _disabled(e)}
    for i in items:
        if i.name.lower() in ignore:
            i.ignored = True
            continue
        if i.kind == "bgp":
            if not i.is_up:
                i.flag(Severity.CRITICAL, _("Sessão BGP EVPN em {down}", down=i.state_raw or 'down'))
            else:
                _flapping(i, flap_s, _("Sessão BGP EVPN estabelecida"))
        elif i.state == "DOWN":
            i.flag(Severity.CRITICAL, _("Instância EVPN sem interfaces ativas ({state_raw})", state_raw=i.state_raw))
        elif i.state == "DEGRADED":
            extra = f": {', '.join(i.down_interfaces)}" if i.down_interfaces else ""
            i.flag(Severity.WARNING, _("Instância EVPN degradada ({state_raw}){extra}", state_raw=i.state_raw, extra=extra))
    names = {i.name.lower() for i in items}
    for key, e in expected.items():
        if key not in names and not _disabled(e):
            findings.append(Finding(Severity.CRITICAL, device.name, f"EVPN {e['name']}",
                                    _("Instância/sessão EVPN esperada não encontrada")))


# =========================================================================== entrada
def evaluate(device: Device, neighbors: list[OspfNeighbor], sessions: list[LdpSession], cfg: dict[str, Any],
             command_errors: list[str] | None = None, ldp_collected: bool = True, *,
             adjacencies: list[LdpAdjacency] | None = None, adj_collected: bool = False,
             lsps: list[TeLsp] | None = None, sr: list[SrPrefix] | None = None, sr_collected: bool = False,
             l2_services: list[L2Service] | None = None, l2_pws: list[L2Pw] | None = None,
             srte: list[SrtePolicy] | None = None, evpn: list[EvpnItem] | None = None,
             collected: set[str] | None = None, unrecognized: list[str] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    collected = collected if collected is not None else {"ospf"}
    _evaluate_igp(device, neighbors, cfg, findings, collected)
    _evaluate_ldp(device, neighbors, sessions, adjacencies or [], cfg, findings, ldp_collected, adj_collected)
    _evaluate_te(device, lsps or [], cfg, findings)
    if sr_collected:
        _evaluate_sr(device, sr or [], findings)
    _evaluate_l2(device, l2_services or [], l2_pws or [], cfg, findings)
    _evaluate_srte(device, srte or [], cfg, findings)
    _evaluate_evpn(device, evpn or [], cfg, findings)

    def subj_ldp(s): return f"LDP {s.peer}{f' {s.description}' if s.description else ''}"
    def subj_te(t): return f"TE {t.name}{f' → {t.destination}' if t.destination else ''}"
    def subj_pw(p): return f"{p.service_type.upper()} {p.service} → {p.peer}{f' (pw {p.pw_id})' if p.pw_id else ''}"

    findings += [Finding(sev, device.name, _subject_igp(n), m) for n in neighbors for sev, m in n.issues]
    findings += [Finding(sev, device.name, subj_ldp(s), m) for s in sessions for sev, m in s.issues]
    findings += [Finding(sev, device.name, subj_te(t), m) for t in lsps or [] for sev, m in t.issues]
    findings += [Finding(sev, device.name, f"{s.service_type.upper()} {s.name}", m)
                 for s in l2_services or [] for sev, m in s.issues]
    findings += [Finding(sev, device.name, subj_pw(p), m) for p in l2_pws or [] for sev, m in p.issues]
    findings += [Finding(sev, device.name, f"SR-TE {p.key}", m) for p in srte or [] for sev, m in p.issues]
    findings += [Finding(sev, device.name, f"EVPN {'BGP ' if i.kind == 'bgp' else ''}{i.name}", m)
                 for i in evpn or [] for sev, m in i.issues]
    for msg in unrecognized or []:
        findings.append(Finding(Severity.WARNING, device.name, "parser", msg))
    for err in command_errors or []:
        findings.append(Finding(Severity.INFO, device.name, _("comando"), err))
    return findings
