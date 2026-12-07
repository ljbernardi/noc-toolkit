"""Regras de saúde BGP."""
from __future__ import annotations

from typing import Any

from ...core.models import Device, Finding, Severity
from ...core.utils import format_duration, normalize_ip
from .parsers import BgpPeer


def _subject(p: BgpPeer) -> str:
    ctx = p.afi if p.vrf == "default" else f"{p.afi} vrf {p.vrf}"
    desc = f" {p.description}" if p.description else ""
    suffix = f" [{ctx}]" if p.afi != "—" else ""
    return f"{p.address} AS{p.remote_as}{desc}{suffix}"


def load_expected(device: Device) -> dict[tuple[str, str | None], dict]:
    """expected_peers indexados por (endereço, vrf). vrf=None casa com qualquer VRF."""
    expected: dict[tuple[str, str | None], dict] = {}
    for e in (device.vars.get("bgp") or {}).get("expected_peers") or []:
        e = {"address": e} if isinstance(e, str) else dict(e)
        vrf = str(e["vrf"]) if e.get("vrf") else None
        expected[(normalize_ip(str(e["address"])), vrf)] = e
    return expected


def _lookup(expected: dict, p: BgpPeer) -> dict:
    key = normalize_ip(p.address)
    return expected.get((key, p.vrf)) or expected.get((key, None)) or {}


def _afi_list(value: Any) -> list[str]:
    if not value:
        return []
    return [str(value).lower()] if isinstance(value, str) else [str(v).lower() for v in value]


def evaluate_peers(device: Device, peers: list[BgpPeer], cfg: dict[str, Any],
                   command_errors: list[str] | None = None) -> list[Finding]:
    bgp_vars = device.vars.get("bgp") or {}
    ignore = {normalize_ip(str(a)) for a in bgp_vars.get("ignore_peers") or []}
    expected = load_expected(device)

    flap_s = int(cfg.get("flap_threshold_minutes", 60)) * 60
    max_outq = int(cfg.get("max_out_queue", 100))
    warn_zero = bool(cfg.get("warn_zero_prefixes", True))
    report_admin = bool(cfg.get("report_admin_down", True))

    for p in peers:
        key = normalize_ip(p.address)
        exp = _lookup(expected, p)
        if not p.description and exp.get("description"):
            p.description = str(exp["description"])
        if key in ignore:
            p.ignored = True
            continue
        if str(exp.get("status", "enabled")).lower() == "disabled":
            p.ignored = p.disabled = True  # não alarma: peer desabilitado no inventário
            continue

        if exp.get("remote_as") is not None and str(exp["remote_as"]) != str(p.remote_as):
            p.flag(Severity.WARNING, f"AS remoto {p.remote_as} difere do esperado ({exp['remote_as']})")

        if p.admin_down:
            if report_admin:
                p.flag(Severity.INFO, "Sessão desativada administrativamente")
            continue

        if not p.established:
            if "pfxct" in p.state.lower():
                msg = "Sessão derrubada por limite de prefixos (maximum-prefix)"
            else:
                msg = f"Sessão em {p.state}"
            if p.uptime_seconds is not None:
                msg += f" há {format_duration(p.uptime_seconds)}"
            if p.flaps:
                msg += f" — {p.flaps} flaps"
            p.flag(Severity.CRITICAL, msg)
            continue

        if p.uptime_seconds is not None and p.uptime_seconds < flap_s:
            p.flag(Severity.WARNING, f"Sessão estabelecida há apenas {format_duration(p.uptime_seconds)} "
                                     f"(possível flap)")

        afis = _afi_list(exp.get("afi"))
        applies = not afis or p.afi in afis
        minp = exp.get("min_prefixes") if applies else None
        maxp = exp.get("max_prefixes") if applies else None
        rec = p.prefixes_received
        if rec is not None:
            if minp is not None and rec < int(minp):
                p.flag(Severity.WARNING, f"Prefixos recebidos ({rec}) abaixo do mínimo esperado ({minp})")
            elif minp is None and warn_zero and rec == 0:
                p.flag(Severity.WARNING, "Sessão estabelecida sem prefixos recebidos")
            if maxp is not None and rec > int(maxp):
                p.flag(Severity.WARNING, f"Prefixos recebidos ({rec}) acima do máximo esperado ({maxp})")
        if p.out_queue is not None and p.out_queue > max_outq:
            p.flag(Severity.WARNING, f"Fila de saída alta (OutQ={p.out_queue})")

    findings = [Finding(sev, device.name, _subject(p), msg) for p in peers for sev, msg in p.issues]

    for (addr, vrf), e in expected.items():
        if str(e.get("status", "enabled")).lower() == "disabled":
            continue
        if any(normalize_ip(p.address) == addr and (vrf is None or p.vrf == vrf) for p in peers):
            continue
        desc = f" ({e['description']})" if e.get("description") else ""
        where = f" vrf {vrf}" if vrf else ""
        findings.append(Finding(Severity.CRITICAL, device.name, f"{e['address']}{where}{desc}",
                                "Peer esperado não encontrado no equipamento"))

    for err in command_errors or []:
        findings.append(Finding(Severity.INFO, device.name, "comando", err))

    if not peers and not command_errors:
        findings.append(Finding(Severity.WARNING, device.name, "BGP", "Nenhuma sessão BGP encontrada"))
    return findings
