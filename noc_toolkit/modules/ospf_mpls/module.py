"""Módulo IGP & MPLS Health Check (comando `ospf-mpls`).

Features (cada uma pode ser ligada/desligada por plataforma, série ou equipamento):
  ospf · ospfv3 · isis · ldp (sessões + adjacências) · rsvp (RSVP-TE) · sr (SR-MPLS) · vpls · vpws
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import ConfigError, module_settings
from ..base import BaseModule
from ..bgp.parsers import command_error
from .common import junos_error, looks_unparsed
from .evaluator import evaluate
from .l2vpn import parse_vpls, parse_vpws
from .parsers import adjacencies_from_sessions, parse_isis, parse_ldp, parse_ldp_adjacency, parse_ospf
from .srte_evpn import parse_evpn, parse_srte
from .te_sr import parse_sr, parse_te
from ...core.i18n import N_, msg as _

FEATURES = ("ospf", "ospfv3", "isis", "ldp", "rsvp", "sr", "srte", "vpls", "vpws", "evpn")
FEATURE_LABEL = {"ospf": "OSPF", "ospfv3": "OSPFv3", "isis": "IS-IS", "ldp": "LDP", "rsvp": "RSVP-TE",
                 "sr": "SR-MPLS", "srte": "SR-TE", "vpls": "VPLS", "vpws": "VPWS", "evpn": "EVPN"}

# plataforma -> feature -> [(tipo de saída, comando)]
COMMANDS: dict[str, dict[str, list[tuple[str, str]]]] = {
    "huawei": {
        "ospf": [("ospf", "display ospf peer")],
        "ospfv3": [("ospfv3", "display ospfv3 peer")],
        "isis": [("isis", "display isis peer")],
        "ldp": [("ldp", "display mpls ldp session"), ("ldp_adj", "display mpls ldp adjacency")],
        "rsvp": [("te", "display mpls te tunnel-interface")],
        "sr": [("sr", "display segment-routing prefix mpls forwarding")],
        "vpls": [("vpls", "display vsi verbose")],
        "vpws": [("vpws", "display mpls l2vc")],
        "srte": [("srte", "display sr-te policy")],
        "evpn": [("evpn", "display bgp evpn peer")],
    },
    "juniper": {
        "ospf": [("ospf", "show ospf neighbor extensive | display xml")],
        "ospfv3": [("ospfv3", "show ospf3 neighbor extensive | display xml")],
        "isis": [("isis", "show isis adjacency extensive | display xml")],
        "ldp": [("ldp", "show ldp session extensive | display xml"), ("ldp_adj", "show ldp neighbor | display xml")],
        "rsvp": [("te", "show mpls lsp ingress | display xml")],
        "sr": [("sr", "show route table inet.3")],
        "vpls": [("vpls", "show vpls connections | display xml")],
        "vpws": [("vpws", "show l2circuit connections | display xml")],
        "srte": [("srte", "show spring-traffic-engineering lsp")],
        "evpn": [("evpn", "show evpn instance extensive")],
    },
    "cisco_ios": {
        "ospf": [("ospf", "show ip ospf neighbor detail")],
        "ospfv3": [("ospfv3", "show ipv6 ospf neighbor detail")],
        "isis": [("isis", "show clns neighbors detail")],
        "ldp": [("ldp", "show mpls ldp neighbor")],
        "rsvp": [("te", "show mpls traffic-eng tunnels brief")],
        "sr": [("sr", "show mpls forwarding-table")],
        "vpls": [("vpls", "show l2vpn vfi")],
        "vpws": [("vpws", "show mpls l2transport vc detail")],
        "srte": [("srte", "show segment-routing traffic-eng policy all")],
        "evpn": [("evpn", "show bgp l2vpn evpn summary")],
    },
    "cisco_xr": {
        "ospf": [("ospf", "show ospf neighbor detail")],
        "ospfv3": [("ospfv3", "show ospfv3 neighbor detail")],
        "isis": [("isis", "show isis adjacency")],
        "ldp": [("ldp", "show mpls ldp neighbor")],
        "rsvp": [("te", "show mpls traffic-eng tunnels brief")],
        "sr": [("sr", "show isis segment-routing label table")],
        "vpls": [("vpls", "show l2vpn bridge-domain")],
        "vpws": [("vpws", "show l2vpn xconnect")],
        "srte": [("srte", "show segment-routing traffic-eng policy")],
        "evpn": [("evpn", "show bgp l2vpn evpn summary")],
    },
    "cisco_nxos": {
        "ospf": [("ospf", "show ip ospf neighbors detail")],
        "ospfv3": [("ospfv3", "show ospfv3 neighbors detail")],
        "isis": [("isis", "show isis adjacency")],
        "ldp": [("ldp", "show mpls ldp neighbor")],
        "rsvp": [("te", "show mpls traffic-eng tunnels brief")],
    },
    "datacom": {
        "ospf": [("ospf", "show ip ospf neighbor | nomore")],
        "ospfv3": [("ospfv3", "show ipv6 ospf neighbor | nomore")],
        "isis": [("isis", "show isis neighbors | nomore")],
        "ldp": [("ldp", "show mpls ldp neighbor | nomore")],
        "rsvp": [("te", "show mpls traffic-eng tunnels | nomore")],
        "vpls": [("vpls", "show mpls l2vpn vpls-group | nomore")],
        "vpws": [("vpws", "show mpls l2vpn vpws-group | nomore")],
    },
    "extreme_exos": {
        "ospf": [("ospf", "show ospf neighbor detail")],
        "ospfv3": [("ospfv3", "show ospfv3 neighbor detail")],
        "isis": [("isis", "show isis adjacency")],
        "ldp": [("ldp", "show mpls ldp peer")],
        "rsvp": [("te", "show mpls rsvp-te lsp")],
        "vpls": [("vpls", "show l2vpn vpls")],
        "vpws": [("vpws", "show l2vpn vpws")],
    },
}
COMMANDS["cisco_xe"] = COMMANDS["cisco_ios"]

# features ligadas por padrão, por (plataforma, série)
DEFAULT_FEATURES: dict[tuple[str, str], tuple[str, ...]] = {
    ("huawei", ""): FEATURES,
    ("huawei", "ne"): FEATURES,
    ("huawei", "s"): ("ospf", "ospfv3", "isis", "ldp", "rsvp", "vpls", "vpws"),
    ("juniper", ""): FEATURES,
    ("juniper", "mx"): FEATURES,
    ("juniper", "qfx"): ("ospf", "ospfv3", "isis", "ldp", "rsvp", "sr", "vpws", "evpn"),
    ("juniper", "ex"): ("ospf", "ospfv3", "isis"),
    ("cisco_ios", ""): ("ospf", "ospfv3", "isis", "ldp", "rsvp", "vpls", "vpws"),
    ("cisco_xe", ""): FEATURES,
    ("cisco_xr", ""): FEATURES,
    ("cisco_nxos", ""): ("ospf", "ospfv3", "isis", "ldp"),
    ("datacom", ""): ("ospf", "ldp", "vpls", "vpws"),
    ("extreme_exos", ""): ("ospf", "ospfv3", "isis", "ldp", "rsvp", "vpls", "vpws"),
}


class OspfMplsHealthModule(BaseModule):
    FEATURES_LIST = FEATURES
    name = "ospf-mpls"
    title = "IGP & MPLS Health Check"
    description = N_("OSPF/OSPFv3/IS-IS, LDP (sessões e adjacências), RSVP-TE, SR-MPLS, SR-TE, VPLS, VPWS e EVPN")
    template = "ospf_mpls_health.html"
    platforms = frozenset(COMMANDS)
    default_settings: dict[str, Any] = {
        "flap_threshold_minutes": 60,
        "two_way_is_ok": True,
        "check_ldp_ospf_sync": True,
        "check_ldp_interface_sync": True,
        "l2vpn_max_flaps": 5,
        "discover_disable_after_days": 30,
        "srgb": [16000, 23999],
        "features": {},
        "commands": {},
    }

    def __init__(self) -> None:
        self._kinds: dict[tuple[str, str], str] = {}
        self._only: set[str] | None = None
        self._now: datetime | None = None
        self._srgb: tuple[int, int] = (16000, 23999)

    # ------------------------------------------------------------------ CLI
    def add_arguments(self, parser) -> None:
        parser.add_argument("-F", "--feature", action="append", choices=FEATURES,
                            help=_("verifica só estas features (repetível): {items}", items=", ".join(FEATURES)))

    def configure(self, args, settings: dict[str, Any]) -> None:
        self._only = set(args.feature) if getattr(args, "feature", None) else None

    # ------------------------------------------------------------------ features e comandos
    def features_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = module_settings(settings, self.name, self.default_settings)
        override = cfg.get("features") or {}
        if device.vars.get("features") is not None:
            feats = device.vars["features"]
        elif device.series and f"{device.platform}_{device.series}" in override:
            feats = override[f"{device.platform}_{device.series}"]
        elif device.platform in override:
            feats = override[device.platform]
        else:
            feats = DEFAULT_FEATURES.get((device.platform, device.series)) \
                or DEFAULT_FEATURES.get((device.platform, ""), ())
        bad = [f for f in feats if f not in FEATURES]
        if bad:
            raise ConfigError(_("{device}: feature(s) inválida(s) {bad}. Use: {features}", device=device.name, bad=bad, features=', '.join(FEATURES)))
        if self._only is not None:
            feats = [f for f in feats if f in self._only]
        return [f for f in FEATURES if f in feats]

    def _commands(self, device: Device, settings: dict[str, Any]) -> list[tuple[str, str]]:
        cfg = module_settings(settings, self.name, self.default_settings)
        plat_override = (cfg.get("commands") or {}).get(device.platform) or {}
        dev_override = device.vars.get("commands") or {}
        out: list[tuple[str, str]] = []
        for feat in self.features_for(device, settings):
            defaults = COMMANDS[device.platform].get(feat, [])
            kinds = list(dict.fromkeys(k for k, _unused in defaults)) or [feat]
            for kind in kinds:
                cmds = [c for k, c in defaults if k == kind]
                legacy = (device.vars.get(kind) or {}).get("commands") if kind in ("ospf", "ldp") else None
                for src in (plat_override.get(kind), legacy, dev_override.get(kind)):
                    if src is not None:
                        cmds = list(src)
                out += [(kind, c) for c in cmds]
        return out

    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        pairs = self._commands(device, settings)
        for kind, cmd in pairs:
            self._kinds[(device.name, cmd)] = kind
        srgb = module_settings(settings, self.name, self.default_settings).get("srgb") or (16000, 23999)
        self._srgb = (int(srgb[0]), int(srgb[1]))
        return [c for _unused, c in pairs]

    # ------------------------------------------------------------------ parsing
    _GUESS = (("ospf3", "ospfv3"), ("ospfv3", "ospfv3"), ("ipv6 ospf", "ospfv3"), ("isis segment", "sr"),
              ("isis", "isis"), ("clns", "isis"), ("ldp neighbor | display", "ldp_adj"), ("adjacency", "ldp_adj"),
              ("ldp", "ldp"), ("traffic-eng", "te"), ("rsvp", "te"), ("mpls te", "te"), ("mpls lsp", "te"),
              ("segment-routing", "sr"), ("inet.3", "sr"), ("forwarding", "sr"), ("vsi", "vpls"), ("vpls", "vpls"),
              ("vfi", "vpls"), ("bridge-domain", "vpls"), ("l2vc", "vpws"), ("l2circuit", "vpws"),
              ("xconnect", "vpws"), ("l2transport", "vpws"), ("vpws", "vpws"))

    def _kind(self, device: Device, cmd: str) -> str:
        if (device.name, cmd) in self._kinds:
            return self._kinds[(device.name, cmd)]
        c = cmd.lower()
        return next((kind for key, kind in self._GUESS if key in c), "ospf")

    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        data: dict[str, Any] = {"neighbors": [], "sessions": [], "adjacencies": [], "lsps": [], "sr": [],
                                "srte": [], "evpn": [], "l2_services": [], "l2_pws": [], "meta": {},
                                "command_errors": [], "unrecognized": [], "collected": set()}
        adj_from_cmd = False
        for cmd, out in outputs.items():
            kind = self._kind(device, cmd)
            err = junos_error(out) or (None if "<rpc-reply" in out else command_error(out))
            if err:
                data["command_errors"].append(_("'{cmd}' não retornou dados: {err}", cmd=cmd, err=err))
                continue
            data["collected"].add(kind)
            count = 0
            if kind in ("ospf", "ospfv3"):
                n, m = parse_ospf(device.platform, out, kind)
                data["neighbors"] += n
                count = len(n)
                for k, v in m.items():
                    data["meta"].setdefault(k, v)
            elif kind == "isis":
                n = parse_isis(device.platform, out)
                data["neighbors"] += n
                count = len(n)
            elif kind == "ldp":
                s = parse_ldp(device.platform, out)
                data["sessions"] += s
                count = len(s)
            elif kind == "ldp_adj":
                a = parse_ldp_adjacency(device.platform, out)
                data["adjacencies"] += a
                adj_from_cmd = True
                count = len(a)
            elif kind == "te":
                t = parse_te(device.platform, out)
                data["lsps"] += t
                count = len(t)
            elif kind == "sr":
                p = parse_sr(device.platform, out, self._srgb)
                data["sr"] += p
                count = len(p)
            elif kind == "vpls":
                svc, pws = parse_vpls(device.platform, out, self._now)
                data["l2_services"] += svc
                data["l2_pws"] += pws
                count = len(svc) + len(pws)
            elif kind == "vpws":
                pws = parse_vpws(device.platform, out, self._now)
                data["l2_pws"] += pws
                count = len(pws)
            elif kind == "srte":
                pol = parse_srte(device.platform, out)
                data["srte"] += pol
                count = len(pol)
            elif kind == "evpn":
                ev = parse_evpn(device.platform, out)
                data["evpn"] += ev
                count = len(ev)
            # SR: tabela de rótulos tem prefixos LDP/dinâmicos que não são SR -> sem rede de segurança
            if kind != "sr" and looks_unparsed(out, count):
                data["unrecognized"].append(_("Saída de '{cmd}' tem dados mas nada foi reconhecido — valide o formato com --include-raw (possível falso OK)", cmd=cmd))
        # adjacências LDP: comando próprio (Huawei/Junos) ou fontes de descoberta das sessões (Cisco/Datacom)
        derived = adjacencies_from_sessions(data["sessions"])
        if not adj_from_cmd and derived:
            data["adjacencies"] = derived
        data["adj_collected"] = adj_from_cmd or bool(derived)
        data["ldp_collected"] = "ldp" in data["collected"]
        data["sr_collected"] = "sr" in data["collected"]
        k2f = {"ospf": "ospf", "ospfv3": "ospfv3", "isis": "isis", "ldp": "ldp", "ldp_adj": "ldp", "te": "rsvp",
               "sr": "sr", "srte": "srte", "vpls": "vpls", "vpws": "vpws", "evpn": "evpn"}
        checked = {k2f[self._kind(device, c)] for c in outputs}
        data["features"] = [FEATURE_LABEL[f] for f in FEATURES if f in checked]
        data["collected"] = sorted(data["collected"])
        return data

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = module_settings(settings, self.name, self.default_settings)
        return evaluate(device, data["neighbors"], data["sessions"], cfg, data.get("command_errors"),
                        data.get("ldp_collected", True), adjacencies=data.get("adjacencies"),
                        adj_collected=data.get("adj_collected", False), lsps=data.get("lsps"),
                        sr=data.get("sr"), sr_collected=data.get("sr_collected", False),
                        l2_services=data.get("l2_services"), l2_pws=data.get("l2_pws"),
                        srte=data.get("srte"), evpn=data.get("evpn"),
                        collected=set(data.get("collected", [])), unrecognized=data.get("unrecognized"))

    # ------------------------------------------------------------------ histórico entre execuções
    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        d = result.data
        out: dict[str, tuple[str, Any]] = {}
        for n in d.get("neighbors", []):
            if not n.ignored:
                proto = {"ospf": "OSPF", "ospfv3": "OSPFv3", "isis": "IS-IS"}.get(n.protocol, n.protocol.upper())
                lbl = f"{proto} {n.router_id}{f' via {n.interface}' if n.interface else ''}"
                out[f"igp|{n.protocol}|{n.router_id.lower()}|{n.interface.lower()}"] = (lbl, n)
        for s in d.get("sessions", []):
            if not s.ignored:
                out[f"ldp|{s.peer}"] = (f"LDP {s.peer}", s)
        for t in d.get("lsps", []):
            if not t.ignored:
                out[f"te|{t.name}"] = (f"TE {t.name}", t)
        for s in d.get("l2_services", []):
            if not s.ignored:
                out[f"l2svc|{s.service_type}|{s.name}"] = (f"{s.service_type.upper()} {s.name}", s)
        for p in d.get("srte", []):
            if not p.ignored:
                out[f"srte|{p.key}"] = (f"SR-TE {p.key}", p)
        for e in d.get("evpn", []):
            if not e.ignored:
                out[f"evpn|{e.kind}|{e.name}"] = (f"EVPN {e.name}", e)
        for p in d.get("l2_pws", []):
            if not p.ignored:
                out[f"pw|{p.service_type}|{p.service}|{p.peer}|{p.pw_id}"] = (
                    f"{p.service_type.upper()} {p.service} → {p.peer}", p)
        return out

    # ------------------------------------------------------------------ resumo
    def summarize(self, run: RunResult) -> dict[str, Any]:
        def items(key):
            return [x for r in run.results for x in r.data.get(key, []) if not getattr(x, "ignored", False)]

        nbrs, sess, lsps, pws = items("neighbors"), items("sessions"), items("lsps"), items("l2_pws")
        srte, evpn = items("srte"), items("evpn")
        findings = run.findings
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "igp_total": len(nbrs),
            "igp_up": sum(1 for n in nbrs if n.full),
            "igp_down": sum(1 for n in nbrs if not n.full and n.state != "2WAY"),
            "ldp_total": len(sess),
            "ldp_operational": sum(1 for s in sess if s.operational),
            "sync_gaps": sum(1 for n in nbrs if n.ldp_peer is False or n.ldp_adjacency is False),
            "te_total": len(lsps),
            "te_up": sum(1 for t in lsps if t.is_up),
            "sr_prefixes": sum(len(r.data.get("sr", [])) for r in run.results),
            "pw_total": len(pws),
            "pw_up": sum(1 for p in pws if p.is_up),
            "srte_total": len(srte),
            "srte_up": sum(1 for p in srte if p.is_up),
            "evpn_total": len(evpn),
            "evpn_ok": sum(1 for e in evpn if e.state == "UP"),
            "critical": sum(1 for f in findings if f.severity == Severity.CRITICAL),
            "warning": sum(1 for f in findings if f.severity == Severity.WARNING),
        }

    def summary_line(self, s: dict[str, Any]) -> str:
        return (_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis) · IGP {igp_up}/{igp_total} · LDP {ldp_operational}/{ldp_total} · TE {te_up}/{te_total} · SR {sr_prefixes} prefixos · SR-TE {srte_up}/{srte_total} · PW {pw_up}/{pw_total} · EVPN {evpn_ok}/{evpn_total} · {sync_gaps} IGP sem LDP · {critical} críticos · {warning} alertas", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable'], igp_up=s['igp_up'], igp_total=s['igp_total'], ldp_operational=s['ldp_operational'], ldp_total=s['ldp_total'], te_up=s['te_up'], te_total=s['te_total'], sr_prefixes=s['sr_prefixes'], srte_up=s['srte_up'], srte_total=s['srte_total'], pw_up=s['pw_up'], pw_total=s['pw_total'], evpn_ok=s['evpn_ok'], evpn_total=s['evpn_total'], sync_gaps=s['sync_gaps'], critical=s['critical'], warning=s['warning']))

    # ------------------------------------------------------------------ demo
    @staticmethod
    def render_sample(text: str, now: datetime | None = None) -> str:
        """Substitui __HW_AGO_<n>m__ / __JN_AGO_<n>m__ por datas relativas (demo estável no tempo)."""
        now = now or datetime.now()

        def hw(m): return (now - timedelta(minutes=int(m.group(1)))).strftime("%Y/%m/%d %H:%M:%S")
        def jn(m): return (now - timedelta(minutes=int(m.group(1)))).strftime("%b %d %H:%M:%S %Y")
        text = re.sub(r"__HW_AGO_(\d+)m__", hw, text)
        return re.sub(r"__JN_AGO_(\d+)m__", jn, text)

    DEMO_FILES = {
        "CORE-HW-01": {"display ospf peer": "huawei_ospf_peer.txt",
                       "display ospfv3 peer": "huawei_ospfv3_peer.txt",
                       "display mpls ldp session": "huawei_mpls_ldp_session.txt",
                       "display mpls ldp adjacency": "huawei_mpls_ldp_adjacency.txt",
                       "display mpls te tunnel-interface": "huawei_te_tunnel.txt",
                       "display segment-routing prefix mpls forwarding": "huawei_sr_prefix.txt",
                       "display vsi verbose": "huawei_vsi_verbose.txt",
                       "display mpls l2vc": "huawei_l2vc.txt",
                       "display sr-te policy": "huawei_srte_policy.txt",
                       "display bgp evpn peer": "huawei_bgp_evpn_peer.txt"},
        "CORE-JN-01": {"show ospf neighbor extensive | display xml": "juniper_ospf_neighbor.xml",
                       "show ospf3 neighbor extensive | display xml": "juniper_ospf3_neighbor.xml",
                       "show ldp session extensive | display xml": "juniper_ldp_session.xml",
                       "show ldp neighbor | display xml": "juniper_ldp_neighbor.xml",
                       "show mpls lsp ingress | display xml": "juniper_mpls_lsp.xml",
                       "show route table inet.3": "juniper_inet3.txt",
                       "show vpls connections | display xml": "juniper_vpls.xml",
                       "show l2circuit connections | display xml": "juniper_l2circuit.xml",
                       "show spring-traffic-engineering lsp": "juniper_srte_lsp.txt",
                       "show evpn instance extensive": "juniper_evpn_instance.txt"},
        "PE-CSC-01": {"show ip ospf neighbor detail": "cisco_ios_ospf_neighbor_detail.txt",
                      "show mpls ldp neighbor": "cisco_ios_mpls_ldp_neighbor.txt",
                      "show mpls traffic-eng tunnels brief": "cisco_ios_te_brief.txt",
                      "show mpls forwarding-table": "cisco_ios_mpls_forwarding.txt",
                      "show l2vpn vfi": "cisco_ios_l2vpn_vfi.txt",
                      "show mpls l2transport vc detail": "cisco_ios_l2transport_detail.txt",
                      "show segment-routing traffic-eng policy all": "cisco_ios_srte_policy.txt"},
        "PE-XR-01": {"show ospf neighbor detail": "cisco_xr_ospf_neighbor_detail.txt",
                     "show isis adjacency": "cisco_xr_isis_adjacency.txt",
                     "show mpls ldp neighbor": "cisco_xr_mpls_ldp_neighbor.txt",
                     "show mpls traffic-eng tunnels brief": "cisco_xr_te_brief.txt",
                     "show isis segment-routing label table": "cisco_xr_sr_label_table.txt",
                     "show l2vpn bridge-domain": "cisco_xr_bridge_domain.txt",
                     "show l2vpn xconnect": "cisco_xr_xconnect.txt",
                     "show segment-routing traffic-eng policy": "cisco_xr_srte_policy.txt",
                     "show bgp l2vpn evpn summary": "cisco_xr_bgp_evpn_summary.txt"},
        "AGG-DM-01": {"show ip ospf neighbor | nomore": "datacom_ospf_neighbor.txt",
                      "show mpls ldp neighbor | nomore": "datacom_mpls_ldp_neighbor.txt",
                      "show mpls l2vpn vpls-group | nomore": "datacom_l2vpn_vpls.txt",
                      "show mpls l2vpn vpws-group | nomore": "datacom_l2vpn_vpws.txt"},
        "AGG-EX-01": {"show ospf neighbor detail": "extreme_ospf_neighbor_detail.txt",
                      "show ospfv3 neighbor detail": "extreme_ospfv3_neighbor_detail.txt",
                      "show mpls ldp peer": "extreme_mpls_ldp_peer.txt",
                      "show l2vpn vpls": "extreme_l2vpn_vpls.txt",
                      "show l2vpn vpws": "extreme_l2vpn_vpws.txt"},
        "SW-HW-S-01": {"display ospf peer": "huawei_s_ospf_peer.txt",
                       "display mpls ldp session": "huawei_s_ldp_session.txt",
                       "display mpls ldp adjacency": "huawei_s_ldp_adjacency.txt",
                       "display vsi verbose": "huawei_s_vsi_verbose.txt",
                       "display mpls l2vc": "huawei_s_l2vc.txt"},
        "LEAF-QFX-01": {"show isis adjacency extensive | display xml": "juniper_qfx_isis.xml",
                        "show ldp session extensive | display xml": "juniper_qfx_ldp_session.xml",
                        "show ldp neighbor | display xml": "juniper_qfx_ldp_neighbor.xml",
                        "show l2circuit connections | display xml": "juniper_qfx_l2circuit.xml",
                        "show evpn instance extensive": "juniper_qfx_evpn_instance.txt"},
    }

    def demo(self):
        samples = resources.files("noc_toolkit.modules.ospf_mpls") / "samples"
        now = datetime.now()
        self._now = now

        def read(name: str) -> str:
            return self.render_sample((samples / name).read_text(encoding="utf-8"), now)

        devices = [
            Device("CORE-HW-01", "10.255.0.1", "huawei", series="ne", site="Matriz", role="core",
                   tags=["core", "p"], vars={
                       "features": ["ospf", "ospfv3", "ldp", "rsvp", "sr", "srte", "vpls", "vpws", "evpn"],
                       "ospf": {"min_neighbors": 3, "expected_neighbors": [
                           {"router_id": "10.255.0.2", "description": "CORE-JN-01"},
                           {"router_id": "10.255.0.21", "description": "PE-CSC-01"},
                           {"router_id": "10.255.0.51", "description": "AGG-DM-01"}]},
                       "ldp": {"required": True},
                       "sr": {"expected_prefixes": ["10.255.0.2", "10.255.0.31", "10.255.0.21"]}}),
            Device("CORE-JN-01", "10.255.0.2", "juniper", series="mx", site="Matriz", role="core",
                   tags=["core", "p"], vars={"features": ["ospf", "ospfv3", "ldp", "rsvp", "sr", "srte", "vpls", "vpws",
                                                         "evpn"]}),
            Device("PE-CSC-01", "10.255.0.21", "cisco_xe", site="Filial Norte", role="pe", tags=["pe"],
                   vars={"features": ["ospf", "ldp", "rsvp", "sr", "srte", "vpls", "vpws"]}),
            Device("PE-XR-01", "10.255.0.31", "cisco_xr", site="Filial Sul", role="pe", tags=["pe"],
                   vars={"features": ["ospf", "isis", "ldp", "rsvp", "sr", "srte", "vpls", "vpws", "evpn"]}),
            Device("AGG-DM-01", "10.255.0.51", "datacom", site="Filial Norte", role="agregador", tags=["agg"],
                   vars={"ospf": {"expected_neighbors": [
                       {"router_id": "10.255.0.1", "description": "CORE-HW-01"},
                       {"router_id": "10.255.0.52", "description": "AGG-DM-02"}]}}),
            Device("AGG-EX-01", "10.255.0.61", "extreme_exos", site="Filial Sul", role="agregador",
                   tags=["agg"], vars={"features": ["ospf", "ospfv3", "ldp", "vpls", "vpws"]}),
            Device("SW-HW-S-01", "10.255.0.71", "huawei", series="s", site="Matriz", role="acesso",
                   tags=["acesso"], vars={"features": ["ospf", "ldp", "vpls", "vpws"]}),
            Device("LEAF-QFX-01", "10.255.0.81", "juniper", series="qfx", site="Datacenter", role="leaf",
                   tags=["dc"], vars={"features": ["isis", "ldp", "vpws", "evpn"]}),
        ]
        outputs = {dev: {cmd: read(f) for cmd, f in cmds.items()} for dev, cmds in self.DEMO_FILES.items()}
        return devices, outputs, set()
