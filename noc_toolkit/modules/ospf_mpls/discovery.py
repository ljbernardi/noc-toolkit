"""Descoberta de objetos esperados do ospf-mpls a partir da rede real.

Gera, por equipamento, as listas que o health check usa para detectar o que SUMIU:
  ospf/ospfv3/isis.expected_neighbors · ldp.expected_peers · te.expected_lsps · sr.expected_prefixes
  srte.expected_policies · l2vpn.expected_services · evpn.expected_instances

Status (mesma regra do bgp-discover):
  - disabled: fora do ar há mais de N dias (quando o equipamento informa o tempo)
  - enabled:  todos os demais — inclusive objetos com problema agora, que devem continuar alarmando
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ...core.i18n import _
from ...core.utils import format_duration

# (seção, lista, campos-chave, rótulo)
SECTIONS: list[tuple[str, str, tuple[str, ...], str]] = [
    ("ospf", "expected_neighbors", ("router_id",), "OSPF "),
    ("ospfv3", "expected_neighbors", ("router_id",), "OSPFv3 "),
    ("isis", "expected_neighbors", ("system_id",), "IS-IS "),
    ("ldp", "expected_peers", ("lsr_id",), "LDP "),
    ("te", "expected_lsps", ("name",), "TE "),
    ("sr", "expected_prefixes", ("prefix",), "SR "),
    ("srte", "expected_policies", ("name",), "SR-TE "),
    ("l2vpn", "expected_services", ("name",), "L2VPN "),
    ("evpn", "expected_instances", ("name",), "EVPN "),
]


def _status(up: bool, down_seconds: int | None, days: int, state: str, today: str) -> tuple[str, str]:
    if up:
        return "enabled", f"{state or 'up'} ({today})"
    if down_seconds is not None and down_seconds > days * 86_400:
        return "disabled", _("{state} há {t}", state=state, t=format_duration(down_seconds)) + f" ({today})"
    tail = _(" há {t}", t=format_duration(down_seconds)) if down_seconds is not None else ""
    return "enabled", f"{state or 'down'}{tail} ({today})"


def discover(data: dict[str, Any], days: int = 30, today: str | None = None) -> dict[str, list[dict]]:
    today = today or datetime.now().strftime("%Y-%m-%d")
    out: dict[str, list[dict]] = {s: [] for s, *_unused in SECTIONS}

    # ---- IGP: uma entrada por vizinho (interface só quando única)
    per: dict[tuple[str, str], list] = {}
    for n in data.get("neighbors", []):
        per.setdefault((n.protocol, n.router_id), []).append(n)
    for (proto, rid), group in per.items():
        up = any(n.full for n in group)
        best = next((n for n in group if n.full), group[0])
        ifaces = sorted({n.interface for n in group if n.interface})
        status, disc = _status(up, None, days, best.state, today)
        key = "system_id" if proto == "isis" else "router_id"
        e = {key: rid, "interface": ifaces[0] if len(ifaces) == 1 else None,
             "description": best.description or None, "status": status, "discovery": disc}
        out[proto].append(e)

    for s in data.get("sessions", []):
        status, disc = _status(s.operational, None, days, s.state_raw or s.state, today)
        out["ldp"].append({"lsr_id": s.peer, "description": s.description or None, "status": status,
                           "discovery": disc})
    for t in data.get("lsps", []):
        status, disc = _status(t.is_up, None, days, t.state_raw or t.state, today)
        out["te"].append({"name": t.name, "destination": t.destination or None, "status": status, "discovery": disc})
    for p in data.get("sr", []):
        out["sr"].append({"prefix": p.prefix, "label": p.label, "status": "enabled", "discovery": f"SID ({today})"})
    for p in data.get("srte", []):
        status, disc = _status(p.is_up, None, days, p.state_raw or p.state, today)
        color = int(p.color) if p.color.isdigit() else (p.color or None)
        out["srte"].append({"name": p.key, "color": color, "endpoint": p.endpoint or None,
                            "status": status, "discovery": disc})

    # ---- L2VPN: um item por serviço (VPLS) ou circuito (VPWS)
    services: dict[str, dict] = {}
    for s in data.get("l2_services", []):
        services[s.name] = {"name": s.name, "type": s.service_type, "up": s.state != "DOWN",
                            "state": s.state_raw or s.state, "down": None}
    for p in data.get("l2_pws", []):
        svc = services.setdefault(p.service, {"name": p.service, "type": p.service_type, "up": False,
                                              "state": "", "down": None})
        svc["up"] = svc["up"] or p.is_up or p.state == "STANDBY"
        svc["state"] = svc["state"] or (p.state_raw or p.state)
        svc.setdefault("peers", set()).add(p.peer)
    for svc in services.values():
        status, disc = _status(svc["up"], svc["down"], days, svc["state"], today)
        peers = sorted(svc.get("peers", set()))
        out["l2vpn"].append({"name": svc["name"], "type": svc["type"], "peers": peers or None,
                             "status": status, "discovery": disc})

    for i in data.get("evpn", []):
        status, disc = _status(i.state != "DOWN", None, days, i.state_raw or i.state, today)
        out["evpn"].append({"name": i.name, "kind": i.kind, "status": status, "discovery": disc})
    return {k: v for k, v in out.items() if v}


def apply_to_device(device_node, found: dict[str, list[dict]], report) -> None:
    from ...core.yamledit import merge_list

    for section, list_key, keys, label in SECTIONS:
        if section in found:
            merge_list(device_node, section, list_key, found[section], keys, report, label)
