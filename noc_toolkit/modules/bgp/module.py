"""Módulo BGP Health Check."""
from __future__ import annotations

from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import module_settings
from ..base import BaseModule
from .evaluator import evaluate_peers
from .parsers import (BgpPeer, command_error, huawei_afi_from_command, parse_cisco_summary,
                      parse_huawei_peers, parse_juniper_summary_xml)

DEFAULT_COMMANDS: dict[str, list[str]] = {
    "huawei": ["display bgp peer", "display bgp ipv6 peer", "display bgp vpnv4 all peer",
               "display bgp vpnv6 all peer"],
    "juniper": ["show bgp summary | display xml"],
    "cisco_ios": ["show bgp all summary"],
    "cisco_xe": ["show bgp all summary"],
    "cisco_xr": ["show bgp all all summary"],
    "cisco_nxos": ["show bgp all summary vrf all"],
}


class BgpHealthModule(BaseModule):
    name = "bgp"
    title = "BGP Health Check"
    description = "Estado das sessões BGP, flaps, prefixos recebidos e peers esperados"
    template = "bgp_health.html"
    platforms = frozenset(DEFAULT_COMMANDS)
    default_settings: dict[str, Any] = {
        "flap_threshold_minutes": 60,
        "warn_zero_prefixes": True,
        "max_out_queue": 100,
        "report_admin_down": True,
        "discover_disable_after_days": 30,
        "commands": {},
    }

    # ------------------------------------------------------------------ coleta
    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = module_settings(settings, self.name, self.default_settings)
        per_device = (device.vars.get("bgp") or {}).get("commands")
        if per_device:
            return list(per_device)
        return list((cfg.get("commands") or {}).get(device.platform) or DEFAULT_COMMANDS[device.platform])

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        peers: list[BgpPeer] = []
        meta: dict[str, str] = {}
        errors: list[str] = []
        for cmd, out in outputs.items():
            err = command_error(out)
            if err and "<rpc-reply" not in out:
                errors.append(f"'{cmd}' não retornou dados: {err}")
                continue
            if device.platform == "huawei":
                p, m = parse_huawei_peers(out, huawei_afi_from_command(cmd))
            elif device.platform == "juniper":
                p, m = parse_juniper_summary_xml(out)
            else:
                p, m = parse_cisco_summary(out)
            peers.extend(p)
            for k, v in m.items():
                meta.setdefault(k, v)
        return {"peers": peers, "meta": meta, "command_errors": errors}

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = module_settings(settings, self.name, self.default_settings)
        return evaluate_peers(device, data["peers"], cfg, data.get("command_errors"))

    # ------------------------------------------------------------------ resumo
    def summarize(self, run: RunResult) -> dict[str, Any]:
        peers = [p for r in run.results for p in r.data.get("peers", [])]
        active = [p for p in peers if not p.ignored]
        findings = run.findings
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "peers_total": len(active),
            "peers_established": sum(1 for p in active if p.established),
            "peers_down": sum(1 for p in active if not p.established and not p.admin_down),
            "peers_admin_down": sum(1 for p in active if p.admin_down),
            "peers_disabled": sum(1 for p in peers if p.disabled),
            "critical": sum(1 for f in findings if f.severity == Severity.CRITICAL),
            "warning": sum(1 for f in findings if f.severity == Severity.WARNING),
        }

    @staticmethod
    def history_category(label: str) -> str:
        return "BGP"

    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        out = {}
        for p in result.data.get("peers", []):
            if p.ignored or p.admin_down:
                continue
            vrf = "" if p.vrf == "default" else f" vrf {p.vrf}"
            out[f"{p.vrf}|{p.afi}|{p.address.lower()}"] = (f"{p.address} AS{p.remote_as} [{p.afi}{vrf}]", p)
        return out

    def summary_line(self, s: dict[str, Any]) -> str:
        return (f"{s['devices_total']} equipamentos ({s['devices_unreachable']} inalcançáveis) · "
                f"{s['peers_established']}/{s['peers_total']} peers established · "
                f"{s['critical']} críticos · {s['warning']} alertas")

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.bgp") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("BORDA-HW-01", "10.255.0.1", "huawei", site="Matriz", role="borda", tags=["borda", "transito"],
                   vars={"bgp": {"expected_peers": [
                       {"address": "10.255.0.2", "description": "RR-01"},
                       {"address": "10.255.0.3", "description": "RR-02"},
                       {"address": "10.255.0.4", "description": "RR-03"},
                       {"address": "198.51.100.1", "description": "TRANSITO-A", "afi": "ipv4",
                        "min_prefixes": 900000},
                   ]}}),
            Device("BORDA-JN-01", "10.255.0.11", "juniper", site="Matriz", role="borda", tags=["borda", "transito"]),
            Device("PE-CSC-01", "10.255.0.21", "cisco_xe", site="Filial Norte", role="pe", tags=["pe"],
                   vars={"bgp": {"ignore_peers": []}}),
            Device("PE-XR-01", "10.255.0.31", "cisco_xr", site="Filial Sul", role="pe", tags=["pe"]),
            Device("CORE-CSC-02", "10.255.0.41", "cisco_ios", site="Filial Sul", role="core", tags=["core"]),
        ]
        outputs = {
            "BORDA-HW-01": {
                "display bgp peer": read("huawei_bgp_peer.txt"),
                "display bgp vpnv4 all peer": read("huawei_bgp_vpnv4.txt"),
                "display bgp ipv6 peer": read("huawei_bgp_ipv6.txt"),
                "display bgp vpnv6 all peer": read("huawei_bgp_vpnv6.txt"),
            },
            "BORDA-JN-01": {"show bgp summary | display xml": read("juniper_bgp_summary.xml")},
            "PE-CSC-01": {"show bgp all summary": read("cisco_xe_bgp_all_summary.txt")},
            "PE-XR-01": {"show bgp all all summary": read("cisco_xr_bgp_summary.txt")},
        }
        return devices, outputs, {"CORE-CSC-02"}
