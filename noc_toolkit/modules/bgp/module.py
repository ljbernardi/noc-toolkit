"""Módulo BGP Health Check."""
from __future__ import annotations

from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import module_settings
from ..base import BaseModule
from .evaluator import evaluate_peers
from .parsers import (BgpPeer, command_error, huawei_afi_from_command, parse_cisco_summary,
                      parse_huawei_peers, parse_juniper_summary_xml, parse_peer_descriptions)
from ...core.utils import normalize_ip
from ...core.i18n import N_, msg as _

DEFAULT_COMMANDS: dict[str, list[str]] = {
    "huawei": ["display bgp peer", "display bgp ipv6 peer", "display bgp vpnv4 all peer",
               "display bgp vpnv6 all peer"],
    "juniper": ["show bgp summary | display xml"],
    "cisco_ios": ["show bgp all summary"],
    "cisco_xe": ["show bgp all summary"],
    "cisco_xr": ["show bgp all all summary"],
    "cisco_nxos": ["show bgp all summary vrf all"],
}
# descrição dos peers (o resumo do Huawei e do Cisco não traz): só as linhas de description da configuração
DESC_COMMANDS: dict[str, str] = {
    "huawei": "display current-configuration configuration bgp | include description",
    "cisco_ios": "show running-config | include description",
    "cisco_xe": "show running-config | include description",
}
DESC_NATIVE = {"juniper"}           # o resumo já traz a descrição
NODESC_LIST_MAX = 10


class BgpHealthModule(BaseModule):
    name = "bgp"
    title = "BGP Health Check"
    description = N_("Estado das sessões BGP, flaps, prefixos recebidos e peers esperados")
    template = "bgp_health.html"
    platforms = frozenset(DEFAULT_COMMANDS)
    default_settings: dict[str, Any] = {
        "flap_threshold_minutes": 60,
        "warn_zero_prefixes": True,
        "max_out_queue": 100,
        "report_admin_down": True,
        "discover_disable_after_days": 30,
        "check_descriptions": True,          # peers sem descrição = INFO (Huawei, Juniper, Cisco IOS/XE)
        "description_commands": True,        # gera <relatório>.descricoes.txt com os comandos sugeridos
        "commands": {},
    }

    # ------------------------------------------------------------------ coleta
    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = module_settings(settings, self.name, self.default_settings)
        per_device = (device.vars.get("bgp") or {}).get("commands")
        cmds = list(per_device or (cfg.get("commands") or {}).get(device.platform) or DEFAULT_COMMANDS[device.platform])
        desc = DESC_COMMANDS.get(device.platform)
        if cfg.get("check_descriptions", True) and desc and desc not in cmds:
            cmds.append(desc)
        return cmds

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        peers: list[BgpPeer] = []
        meta: dict[str, str] = {}
        errors: list[str] = []
        descs: dict[str, str] = {}
        desc_known = device.platform in DESC_NATIVE
        for cmd, out in outputs.items():
            if cmd == DESC_COMMANDS.get(device.platform):
                if not command_error(out):
                    descs.update(parse_peer_descriptions(out))
                    desc_known = True
                continue
            err = command_error(out)
            if err and "<rpc-reply" not in out:
                errors.append(_("'{cmd}' não retornou dados: {err}", cmd=cmd, err=err))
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
        for p in peers:
            if not p.description:
                p.description = descs.get(normalize_ip(p.address), "")
        return {"peers": peers, "meta": meta, "command_errors": errors, "desc_known": desc_known}

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = module_settings(settings, self.name, self.default_settings)
        findings = evaluate_peers(device, data["peers"], cfg, data.get("command_errors"))
        data["nodesc"] = []
        if cfg.get("check_descriptions", True) and data.get("desc_known"):
            # depois do evaluate_peers: a descrição do inventário (expected_peers) também vale
            nodesc = [p for p in data["peers"] if not p.ignored and not p.description]
            data["nodesc"] = nodesc
            data["nodesc_checked"] = True
            if nodesc:
                v6 = sum(1 for p in nodesc if ":" in p.address)
                names = ", ".join(f"{p.address} AS{p.remote_as}" for p in nodesc[:NODESC_LIST_MAX])
                more = _(" e mais {n}", n=len(nodesc) - NODESC_LIST_MAX) if len(nodesc) > NODESC_LIST_MAX else ""
                findings.append(Finding(Severity.INFO, device.name, _("Peers sem descrição"),
                                        _("{n} peer(s) sem descrição (IPv4: {n2} · IPv6: {v6}): {names}{more}", n=len(nodesc), n2=len(nodesc) - v6, v6=v6, names=names, more=more), code="bgp.sem_descricao"))
        return findings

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
            **self._nodesc_summary(run),
        }

    @staticmethod
    def _nodesc_summary(run: RunResult) -> dict[str, Any]:
        nodesc = [(r.device.name, p) for r in run.results for p in r.data.get("nodesc", [])]
        v6 = sum(1 for _unused, p in nodesc if ":" in p.address)
        unknown = [r.device.name for r in run.results if r.data and not r.data.get("desc_known") and not r.error]
        return {"nodesc_total": len(nodesc), "nodesc_v4": len(nodesc) - v6, "nodesc_v6": v6,
                "nodesc_devices": len({d for d, _unused in nodesc}), "nodesc_unknown": unknown,
                # vai para o <meta name="noc-counts"> do relatório: o painel mostra num card
                "noc_counts": {"bgp_nodesc": len(nodesc), "bgp_nodesc_v4": len(nodesc) - v6, "bgp_nodesc_v6": v6,
                               "bgp_nodesc_devices": len({d for d, _unused in nodesc})}}

    @staticmethod
    def history_category(label: str) -> str:
        return "BGP"

    def metrics(self, result) -> dict[str, Any]:
        """Peers sem descrição (evolução semanal no relatório executivo) — só quando a descrição foi verificada."""
        if not result.data.get("nodesc_checked"):
            return {}
        nodesc = result.data.get("nodesc", [])
        return {"nodesc": len(nodesc), "nodesc_v6": sum(1 for p in nodesc if ":" in p.address)}

    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        out = {}
        for p in result.data.get("peers", []):
            if p.ignored or p.admin_down:
                continue
            vrf = "" if p.vrf == "default" else f" vrf {p.vrf}"
            out[f"{p.vrf}|{p.afi}|{p.address.lower()}"] = (f"{p.address} AS{p.remote_as} [{p.afi}{vrf}]", p)
        return out

    def summary_line(self, s: dict[str, Any]) -> str:
        return (_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis) · {peers_established}/{peers_total} peers established · {nodesc_total} sem descrição (IPv4 {nodesc_v4} · IPv6 {nodesc_v6}) · {critical} críticos · {warning} alertas", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable'], peers_established=s['peers_established'], peers_total=s['peers_total'], nodesc_total=s.get('nodesc_total', 0), nodesc_v4=s.get('nodesc_v4', 0), nodesc_v6=s.get('nodesc_v6', 0), critical=s['critical'], warning=s['warning']))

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
                DESC_COMMANDS["huawei"]: read("huawei_bgp_desc.txt"),
            },
            "BORDA-JN-01": {"show bgp summary | display xml": read("juniper_bgp_summary.xml")},
            "PE-CSC-01": {"show bgp all summary": read("cisco_xe_bgp_all_summary.txt"),
                          DESC_COMMANDS["cisco_xe"]: read("cisco_xe_bgp_desc.txt")},
            "PE-XR-01": {"show bgp all all summary": read("cisco_xr_bgp_summary.txt")},
        }
        return devices, outputs, {"CORE-CSC-02"}
