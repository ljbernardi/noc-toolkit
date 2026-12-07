"""Módulo OSPF & MPLS Health Check (adjacências OSPF, sessões LDP e sincronismo entre eles)."""
from __future__ import annotations

from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import module_settings
from ..base import BaseModule
from ..bgp.parsers import command_error
from .evaluator import evaluate
from .parsers import parse_ldp, parse_ospf

DEFAULT_COMMANDS: dict[str, dict[str, list[str]]] = {
    "huawei": {"ospf": ["display ospf peer"], "ldp": ["display mpls ldp session"]},
    "juniper": {"ospf": ["show ospf neighbor extensive | display xml"],
                "ldp": ["show ldp session extensive | display xml"]},
    "cisco_ios": {"ospf": ["show ip ospf neighbor detail"], "ldp": ["show mpls ldp neighbor"]},
    "cisco_xe": {"ospf": ["show ip ospf neighbor detail"], "ldp": ["show mpls ldp neighbor"]},
    "cisco_xr": {"ospf": ["show ospf neighbor detail"], "ldp": ["show mpls ldp neighbor"]},
    "cisco_nxos": {"ospf": ["show ip ospf neighbors detail"], "ldp": ["show mpls ldp neighbor"]},
    "datacom": {"ospf": ["show ip ospf neighbor | nomore"], "ldp": ["show mpls ldp neighbor | nomore"]},
    "extreme_exos": {"ospf": ["show ospf neighbor detail"], "ldp": ["show mpls ldp peer"]},
}


class OspfMplsHealthModule(BaseModule):
    name = "ospf-mpls"
    title = "OSPF & MPLS Health Check"
    description = "Adjacências OSPF, sessões LDP e sincronismo OSPF↔LDP"
    template = "ospf_mpls_health.html"
    platforms = frozenset(DEFAULT_COMMANDS)
    default_settings: dict[str, Any] = {
        "flap_threshold_minutes": 60,
        "two_way_is_ok": True,
        "check_ldp_ospf_sync": True,
        "commands": {},
    }

    # ------------------------------------------------------------------ coleta
    def _commands(self, device: Device, settings: dict[str, Any]) -> dict[str, list[str]]:
        cfg = module_settings(settings, self.name, self.default_settings)
        base = {k: list(v) for k, v in DEFAULT_COMMANDS[device.platform].items()}
        override = (cfg.get("commands") or {}).get(device.platform) or {}
        per_dev = {"ospf": (device.vars.get("ospf") or {}).get("commands"),
                   "ldp": (device.vars.get("ldp") or {}).get("commands")}
        for kind in ("ospf", "ldp"):
            if override.get(kind) is not None:
                base[kind] = list(override[kind])
            if per_dev[kind] is not None:
                base[kind] = list(per_dev[kind])
        return base

    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cmds = self._commands(device, settings)
        self._kinds = getattr(self, "_kinds", {})
        for kind, items in cmds.items():
            for c in items:
                self._kinds[c] = kind
        return cmds["ospf"] + cmds["ldp"]

    # ------------------------------------------------------------------ parsing
    def _kind(self, device: Device, cmd: str) -> str:
        kind = getattr(self, "_kinds", {}).get(cmd)
        if kind:
            return kind
        return "ldp" if "ldp" in cmd.lower() else "ospf"

    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        neighbors, sessions, errors, meta = [], [], [], {}
        ldp_collected = False
        for cmd, out in outputs.items():
            kind = self._kind(device, cmd)
            err = command_error(out)
            if err and "<rpc-reply" not in out:
                errors.append(f"'{cmd}' não retornou dados: {err}")
                continue
            if kind == "ospf":
                n, m = parse_ospf(device.platform, out)
                neighbors.extend(n)
                for k, v in m.items():
                    meta.setdefault(k, v)
            else:
                ldp_collected = True
                sessions.extend(parse_ldp(device.platform, out))
        return {"neighbors": neighbors, "sessions": sessions, "meta": meta,
                "command_errors": errors, "ldp_collected": ldp_collected}

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = module_settings(settings, self.name, self.default_settings)
        return evaluate(device, data["neighbors"], data["sessions"], cfg,
                        data.get("command_errors"), data.get("ldp_collected", True))

    # ------------------------------------------------------------------ resumo
    def summarize(self, run: RunResult) -> dict[str, Any]:
        nbrs = [n for r in run.results for n in r.data.get("neighbors", []) if not n.ignored]
        sess = [s for r in run.results for s in r.data.get("sessions", []) if not s.ignored]
        findings = run.findings
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "ospf_total": len(nbrs),
            "ospf_full": sum(1 for n in nbrs if n.full),
            "ospf_down": sum(1 for n in nbrs if n.state not in ("FULL", "2WAY")),
            "ldp_total": len(sess),
            "ldp_operational": sum(1 for s in sess if s.operational),
            "sync_gaps": sum(1 for n in nbrs if n.full and n.ldp_peer is False
                             and any("blackhole" in m for _, m in n.issues)),
            "critical": sum(1 for f in findings if f.severity == Severity.CRITICAL),
            "warning": sum(1 for f in findings if f.severity == Severity.WARNING),
        }

    def summary_line(self, s: dict[str, Any]) -> str:
        return (f"{s['devices_total']} equipamentos ({s['devices_unreachable']} inalcançáveis) · "
                f"OSPF {s['ospf_full']}/{s['ospf_total']} Full · LDP {s['ldp_operational']}/{s['ldp_total']} "
                f"operacionais · {s['sync_gaps']} OSPF sem LDP · {s['critical']} críticos · {s['warning']} alertas")

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.ospf_mpls") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("CORE-HW-01", "10.255.0.1", "huawei", site="Matriz", role="core", tags=["core", "p"],
                   vars={"ospf": {"min_neighbors": 3, "expected_neighbors": [
                       {"router_id": "10.255.0.2", "description": "CORE-JN-01"},
                       {"router_id": "10.255.0.21", "description": "PE-CSC-01"},
                       {"router_id": "10.255.0.51", "description": "AGG-DM-01"}]},
                         "ldp": {"required": True}}),
            Device("CORE-JN-01", "10.255.0.2", "juniper", site="Matriz", role="core", tags=["core", "p"]),
            Device("PE-CSC-01", "10.255.0.21", "cisco_xe", site="Filial Norte", role="pe", tags=["pe"]),
            Device("PE-XR-01", "10.255.0.31", "cisco_xr", site="Filial Sul", role="pe", tags=["pe"]),
            Device("AGG-DM-01", "10.255.0.51", "datacom", site="Filial Norte", role="agregador", tags=["agg"],
                   vars={"ospf": {"expected_neighbors": [
                       {"router_id": "10.255.0.1", "description": "CORE-HW-01"},
                       {"router_id": "10.255.0.52", "description": "AGG-DM-02"}]}}),
            Device("AGG-EX-01", "10.255.0.61", "extreme_exos", site="Filial Sul", role="agregador",
                   tags=["agg"]),
        ]
        outputs = {
            "CORE-HW-01": {"display ospf peer": read("huawei_ospf_peer.txt"),
                           "display mpls ldp session": read("huawei_mpls_ldp_session.txt")},
            "CORE-JN-01": {"show ospf neighbor extensive | display xml": read("juniper_ospf_neighbor.xml"),
                           "show ldp session extensive | display xml": read("juniper_ldp_session.xml")},
            "PE-CSC-01": {"show ip ospf neighbor detail": read("cisco_ios_ospf_neighbor_detail.txt"),
                          "show mpls ldp neighbor": read("cisco_ios_mpls_ldp_neighbor.txt")},
            "PE-XR-01": {"show ospf neighbor detail": read("cisco_xr_ospf_neighbor_detail.txt"),
                         "show mpls ldp neighbor": read("cisco_xr_mpls_ldp_neighbor.txt")},
            "AGG-DM-01": {"show ip ospf neighbor | nomore": read("datacom_ospf_neighbor.txt"),
                          "show mpls ldp neighbor | nomore": read("datacom_mpls_ldp_neighbor.txt")},
            "AGG-EX-01": {"show ospf neighbor detail": read("extreme_ospf_neighbor_detail.txt"),
                          "show mpls ldp peer": read("extreme_mpls_ldp_peer.txt")},
        }
        return devices, outputs, set()
