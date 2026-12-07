"""Regras de saúde OSPF + MPLS (LDP)."""
from __future__ import annotations

from typing import Any

from ...core.models import Device, Finding, Severity
from ...core.utils import format_duration, normalize_ip
from .parsers import LdpSession, OspfNeighbor

STUCK_HINT = {
    "EXSTART": " — típico de MTU divergente ou router-id duplicado",
    "EXCHANGE": " — típico de MTU divergente",
    "INIT": " — hello só em um sentido (ACL, filtro ou autenticação)",
    "LOADING": " — LSAs não sincronizam (MTU, LSA corrompido ou CPU)",
    "ATTEMPT": " — vizinho NBMA sem resposta",
    "DOWN": "",
}


def _entries(items: Any, key: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for e in items or []:
        e = {key: e} if isinstance(e, str) else dict(e)
        out[normalize_ip(str(e[key]))] = e
    return out


def _disabled(entry: dict) -> bool:
    return str(entry.get("status", "enabled")).lower() == "disabled"


def _nbr_subject(n: OspfNeighbor) -> str:
    desc = f" {n.description}" if n.description else ""
    where = f" via {n.interface}" if n.interface else ""
    return f"OSPF {n.router_id}{desc}{where}"


def _ldp_subject(s: LdpSession) -> str:
    desc = f" {s.description}" if s.description else ""
    return f"LDP {s.peer}{desc}"


def evaluate(device: Device, neighbors: list[OspfNeighbor], sessions: list[LdpSession], cfg: dict[str, Any],
             command_errors: list[str] | None = None, ldp_collected: bool = True) -> list[Finding]:
    ospf_vars = device.vars.get("ospf") or {}
    ldp_vars = device.vars.get("ldp") or {}
    exp_nbr = _entries(ospf_vars.get("expected_neighbors"), "router_id")
    exp_ldp = _entries(ldp_vars.get("expected_peers"), "lsr_id")
    ospf_ignore = {normalize_ip(str(a)) for a in ospf_vars.get("ignore_neighbors") or []}
    ldp_ignore = {normalize_ip(str(a)) for a in ldp_vars.get("ignore_peers") or []}
    sync_exclude = {normalize_ip(str(a)) for a in ldp_vars.get("sync_exclude") or []}

    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    two_way_ok = bool(cfg.get("two_way_is_ok", True))
    check_sync = bool(cfg.get("check_ldp_ospf_sync", True))
    findings: list[Finding] = []

    # ------------------------------------------------------------------ OSPF
    for n in neighbors:
        key = normalize_ip(n.router_id)
        exp = exp_nbr.get(key, {})
        if exp.get("description") and not n.description:
            n.description = str(exp["description"])
        if key in ospf_ignore or _disabled(exp):
            n.ignored = True
            continue
        if n.state == "FULL":
            if n.uptime_seconds is not None and n.uptime_seconds < flap_s:
                n.flag(Severity.WARNING, f"Adjacência Full há apenas {format_duration(n.uptime_seconds)} "
                                         f"(possível flap)")
        elif n.state == "2WAY":
            if two_way_ok:
                n.flag(Severity.INFO, "2-Way (normal entre DROthers em rede broadcast)")
            else:
                n.flag(Severity.CRITICAL, "Adjacência parada em 2-Way")
        else:
            shown = (n.state_raw or n.state).split("/")[0]
            n.flag(Severity.CRITICAL, f"Adjacência em {shown}{STUCK_HINT.get(n.state, '')}")
        if exp.get("interface") and n.interface and str(exp["interface"]).lower() != n.interface.lower():
            n.flag(Severity.WARNING, f"Vizinho em {n.interface}, esperado em {exp['interface']} "
                                     f"(rota por caminho alternativo?)")

    found_nbr = {normalize_ip(n.router_id) for n in neighbors}
    for key, e in exp_nbr.items():
        if key not in found_nbr and not _disabled(e):
            desc = f" ({e['description']})" if e.get("description") else ""
            findings.append(Finding(Severity.CRITICAL, device.name, f"OSPF {e['router_id']}{desc}",
                                    "Vizinho OSPF esperado não encontrado"))

    full = [n for n in neighbors if n.full and not n.ignored]
    min_n = ospf_vars.get("min_neighbors")
    if min_n is not None and len(full) < int(min_n):
        findings.append(Finding(Severity.CRITICAL, device.name, "OSPF",
                                f"{len(full)} vizinho(s) Full, mínimo esperado {min_n}"))
    if not neighbors and not command_errors:
        findings.append(Finding(Severity.WARNING, device.name, "OSPF", "Nenhum vizinho OSPF encontrado"))

    # ------------------------------------------------------------------ LDP
    for s in sessions:
        key = normalize_ip(s.peer)
        exp = exp_ldp.get(key, {})
        if exp.get("description") and not s.description:
            s.description = str(exp["description"])
        if not s.description:  # herda descrição do vizinho OSPF de mesmo router-id
            s.description = next((n.description for n in neighbors
                                  if normalize_ip(n.router_id) == key and n.description), "")
        if key in ldp_ignore or _disabled(exp):
            s.ignored = True
            continue
        if not s.operational:
            s.flag(Severity.CRITICAL, f"Sessão LDP em {s.state_raw or s.state}")
        elif s.uptime_seconds is not None and s.uptime_seconds < flap_s:
            s.flag(Severity.WARNING, f"Sessão LDP estabelecida há apenas {format_duration(s.uptime_seconds)} "
                                     f"(possível flap)")

    found_ldp = {normalize_ip(s.peer) for s in sessions}
    for key, e in exp_ldp.items():
        if key not in found_ldp and not _disabled(e):
            desc = f" ({e['description']})" if e.get("description") else ""
            findings.append(Finding(Severity.CRITICAL, device.name, f"LDP {e['lsr_id']}{desc}",
                                    "Sessão LDP esperada não encontrada"))

    if ldp_vars.get("required") and not any(s.operational for s in sessions):
        findings.append(Finding(Severity.CRITICAL, device.name, "LDP",
                                "Nenhuma sessão LDP operacional (ldp.required no inventário)"))

    # ------------------------------------------------------------------ sincronismo OSPF x LDP
    operational = {normalize_ip(s.peer) for s in sessions if s.operational}
    sync_active = check_sync and ldp_collected and (bool(sessions) or ldp_vars.get("required"))
    for n in neighbors:
        key = normalize_ip(n.router_id)
        n.ldp_peer = (key in operational) if (sync_active and n.full) else None
        if not sync_active or n.ignored or not n.full or key in sync_exclude:
            continue
        if key not in operational:
            n.flag(Severity.WARNING, "OSPF Full sem sessão LDP operacional com o mesmo router-id "
                                     "(risco de blackhole de label)")

    findings += [Finding(sev, device.name, _nbr_subject(n), msg) for n in neighbors for sev, msg in n.issues]
    findings += [Finding(sev, device.name, _ldp_subject(s), msg) for s in sessions for sev, msg in s.issues]
    for err in command_errors or []:
        findings.append(Finding(Severity.INFO, device.name, "comando", err))
    return findings
