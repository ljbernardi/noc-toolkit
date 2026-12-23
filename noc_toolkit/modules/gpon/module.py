"""Módulo GPON Health: ONUs offline e sinal ruim por PON (Huawei, ZTE, Nokia, FiberHome, Datacom)."""
from __future__ import annotations

import re
from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import deep_merge, module_settings
from ...core.utils import unparsed_excerpt
from ..base import BaseModule
from .parsers import STATE_LABEL, Onu, Pon, build_pons, merge, parse_output, ports_in, split_port
from ...core.i18n import N_, mjoin, msg as _

CHECKS = ("status", "signal")

# status / signal: comandos globais · *_port: um por PON ({port}, {slot}, {pon}, {frame})
# discovery: só para descobrir as PONs quando o status também é por porta
PROFILES: dict[str, dict[str, list[str]]] = {
    "huawei_olt": {"status": ["display ont info 0 all"],
                   "signal_port": ["display ont info summary {port}"]},
    "zte_c300": {"status": ["show gpon onu state"],
                 "signal_port": ["show pon power onu-rx gpon-olt_{port}", "show pon power olt-rx gpon-olt_{port}"]},
    "zte_c600": {"status": ["show gpon onu state"],
                 "signal_port": ["show pon power onu-rx gpon_olt-{port}", "show pon power olt-rx gpon_olt-{port}"]},
    "nokia": {"status": ["show equipment ont status pon"], "signal": ["show equipment ont optics"]},
    "fiberhome_an5000": {"status": ["show authorization slot all link all"],
                         "signal_port": ["show onu optical-info slot {slot} link {pon}"]},
    "fiberhome_an6000": {"status": ["show onu state"],
                         "signal_port": ["show onu optical-info slot {slot} pon {pon}"]},
    "datacom": {"discovery": ["show interface gpon brief | nomore"],
                "status_port": ["show interface gpon {port} onu | nomore"],
                "signal_port": ["show interface gpon {port} onu optical-info | nomore"]},
}
KIND_CHECK = {"status": "status", "status_port": "status", "signal": "signal", "signal_port": "signal"}


def profile_of(device: Device) -> str:
    if device.platform == "huawei":
        return "huawei_olt"
    if device.platform == "zte":
        return "zte_c600" if device.series == "c600" else "zte_c300"
    if device.platform == "fiberhome":
        return "fiberhome_an6000" if device.series == "an6000" else "fiberhome_an5000"
    return device.platform


def expand(template: str, port: str) -> str:
    return template.format(**split_port(port))


def template_regex(template: str) -> re.Pattern:
    rx = re.escape(template)
    for name, grp in (("port", r"(?P<port>[\w/.-]+?)"), ("slot", r"(?P<slot>\d+)"), ("pon", r"(?P<pon>\d+)"),
                      ("frame", r"(?P<frame>\d+)")):
        rx = rx.replace(re.escape("{" + name + "}"), grp)
    return re.compile("^" + rx + "$")


def expand_ports(spec: list[Any]) -> list[str]:
    """['0/1/0-3', '0/2/1'] -> ['0/1/0', '0/1/1', '0/1/2', '0/1/3', '0/2/1']."""
    out: list[str] = []
    for item in spec or []:
        s = str(item).strip()
        m = re.match(r"^(.*?)(\d+)-(\d+)$", s)
        if m and "/" in m[1]:
            out += [f"{m[1]}{i}" for i in range(int(m[2]), int(m[3]) + 1)]
        elif s:
            out.append(s)
    return list(dict.fromkeys(out))


class GponHealthModule(BaseModule):
    name = "gpon"
    title = "GPON Health Check"
    description = N_("ONUs offline e sinal ruim por PON (Huawei, ZTE, Nokia, FiberHome, Datacom)")
    template = "gpon_health.html"
    platforms = frozenset({"huawei", "zte", "nokia", "fiberhome", "datacom"})
    default_settings: dict[str, Any] = {
        "checks": list(CHECKS),
        "ports": [],                    # PONs a consultar (vazio = descobre pelas ONUs cadastradas)
        "max_ports": 64,                # limite de PONs consultadas por OLT na 2ª rodada
        "onu_rx_warning": -26.0,        # dBm recebido na ONU
        "onu_rx_critical": -28.0,
        "onu_rx_high": -8.0,            # acima disso = saturação (ONU muito perto / sem atenuação)
        "olt_rx_warning": -28.0,        # dBm recebido na OLT (upstream)
        "olt_rx_critical": -30.0,
        "pon_min_onus": 4,              # mínimo de ONUs ativas para as regras percentuais
        "pon_offline_pct_warning": 20,
        "pon_offline_pct_critical": 50,
        "los_burst": 4,                 # ONUs em LOS na mesma PON = provável rompimento
        "dying_gasp_burst": 4,          # ONUs com dying-gasp na mesma PON = provável falta de energia
        "pon_bad_signal_pct": 30,       # % de ONUs com sinal ruim na PON = problema no feeder/splitter
        "ignore_onus": [],              # regex sobre "porta:id", SN ou nome
        "ignore_ports": [],             # regex sobre a porta PON
        "report_onu_limit": 300,        # ONUs listadas no relatório por OLT
        "commands": {},
    }

    def __init__(self) -> None:
        self._templates: dict[str, dict[str, list[str]]] = {}

    def supports(self, device: Device) -> bool:
        if device.platform == "huawei":
            return device.series == "olt"
        if device.platform == "datacom":
            return device.series == "olt"           # datacom_olt; switches/roteadores DmOS ficam de fora
        return device.platform in self.platforms

    # ------------------------------------------------------------------ CLI
    def add_arguments(self, parser) -> None:
        parser.add_argument("-C", "--check", action="append", choices=CHECKS,
                            help=_("verifica só: status (ONUs offline) ou signal (sinal óptico); repetível"))
        parser.add_argument("--port", action="append", metavar="PON",
                            help=_("consulta só estas PONs (repetível; aceita faixa, ex.: 0/1/0-7)"))

    def configure(self, args, settings: dict[str, Any]) -> None:
        mod = settings.setdefault("modules", {}).setdefault(self.name, {}) or {}
        settings["modules"][self.name] = mod
        if getattr(args, "check", None):
            mod["checks"] = list(dict.fromkeys(args.check))
        if getattr(args, "port", None):
            mod["ports"] = list(args.port)

    def config_for(self, device: Device, settings: dict[str, Any]) -> dict[str, Any]:
        cfg = module_settings(settings, self.name, self.default_settings)
        return deep_merge(cfg, device.vars.get("gpon") or {})

    def _table(self, device: Device, cfg: dict[str, Any]) -> dict[str, list[str]]:
        prof = profile_of(device)
        table = {k: list(v) for k, v in PROFILES[prof].items()}
        user = cfg.get("commands") or {}
        for k in (device.platform, prof):
            if user.get(k):
                table.update(user[k])
        self._templates[device.name] = table
        return table

    # ------------------------------------------------------------------ coleta (2 rodadas)
    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = self.config_for(device, settings)
        table = self._table(device, cfg)
        checks = set(cfg.get("checks") or CHECKS)
        ports = expand_ports(cfg.get("ports"))
        cmds: list[str] = []
        for kind in ("status", "signal"):
            if kind in checks:
                cmds += table.get(kind) or []
        per_port = [t for k in ("status_port", "signal_port") if KIND_CHECK[k] in checks for t in table.get(k) or []]
        if per_port and ports:
            cmds += [expand(t, p) for p in ports for t in per_port]
        elif per_port and not any(table.get(k) for k in ("status", "signal") if k in checks):
            cmds += table.get("discovery") or []
        elif per_port and "status" not in checks:
            cmds += (table.get("status") or []) + (table.get("discovery") or [])
        return list(dict.fromkeys(cmds))

    def followup_commands(self, device: Device, outputs: dict[str, str], settings: dict[str, Any]) -> list[str]:
        cfg = self.config_for(device, settings)
        if expand_ports(cfg.get("ports")):
            return []
        table = self._templates.get(device.name) or self._table(device, cfg)
        checks = set(cfg.get("checks") or CHECKS)
        per_port = [t for k in ("status_port", "signal_port") if KIND_CHECK[k] in checks for t in table.get(k) or []]
        if not per_port:
            return []
        ignore = [re.compile(p) for p in cfg.get("ignore_ports") or []]
        ports = [p for p in ports_in("\n".join(outputs.values()), device.platform)
                 if not any(r.search(p) for r in ignore)][:int(cfg["max_ports"])]
        return [expand(t, p) for p in ports for t in per_port]

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        table = self._templates.get(device.name) or {k: list(v) for k, v in PROFILES[profile_of(device)].items()}
        port_rx = [(template_regex(t), k) for k in ("status_port", "signal_port") for t in table.get(k) or []]
        discovery = set(table.get("discovery") or [])
        onus: list[Onu] = []
        notes: list[tuple[Severity, str, str]] = []
        unparsed: dict[str, str] = {}
        for cmd, out in outputs.items():
            if cmd in discovery:
                continue
            head = "\n".join(out.splitlines()[:4])
            if re.search(r"^\s*(Error|%\s*(Invalid|Unknown|Incomplete)|Unknown command|invalid token|syntax error|\^)",
                         head, re.I | re.M):
                notes.append((Severity.INFO, cmd, _("comando não suportado nesta versão; ajuste modules.gpon.commands.{device}", device=profile_of(device))))
                continue
            hint = ""
            for rx, _unused in port_rx:
                m = rx.match(cmd)
                if m:
                    g = m.groupdict()
                    hint = g.get("port") or (f"{g['slot']}/{g['pon']}" if g.get("slot") and g.get("pon") else "")
                    break
            got = parse_output(device.platform, cmd, out, hint)
            if not got and re.search(r"\d", out) and len(out.strip().splitlines()) > 2:
                notes.append((Severity.WARNING, cmd, _("saída não reconhecida — nenhuma ONU interpretada; a saída bruta está anexada abaixo")))
                unparsed[cmd] = unparsed_excerpt(out)
            onus += got
        merged = list(merge(onus).values())
        merged.sort(key=lambda o: ([int(x) if x.isdigit() else x for x in o.port.split("/")],
                                   int(o.onu_id) if o.onu_id.isdigit() else 0))
        return {"onus": merged, "pons": build_pons(merged), "notes": notes, "unparsed": unparsed}

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = self.config_for(device, settings)
        checks = set(cfg.get("checks") or CHECKS)
        f: list[Finding] = [Finding(sev, device.name, cmd, msg) for sev, cmd, msg in data.get("notes", [])]
        ign_o = [re.compile(p, re.I) for p in cfg.get("ignore_onus") or []]
        ign_p = [re.compile(p) for p in cfg.get("ignore_ports") or []]
        onus: list[Onu] = [o for o in data["onus"] if not any(r.search(o.port) for r in ign_p)
                           and not any(r.search(x) for r in ign_o for x in (o.key, o.sn, o.name) if x)]
        data["onus"] = onus
        data["pons"] = build_pons(onus)
        w, c, hi = float(cfg["onu_rx_warning"]), float(cfg["onu_rx_critical"]), float(cfg["onu_rx_high"])
        ow, oc = float(cfg["olt_rx_warning"]), float(cfg["olt_rx_critical"])
        if "signal" in checks:
            for o in onus:
                if o.state != "online":
                    continue
                if o.rx_dbm is not None:
                    if o.rx_dbm <= c:
                        o.flag(Severity.CRITICAL, _("Rx na ONU {rx_dbm:.2f} dBm ≤ {c:g}", rx_dbm=o.rx_dbm, c=c))
                    elif o.rx_dbm <= w:
                        o.flag(Severity.WARNING, _("Rx na ONU {rx_dbm:.2f} dBm ≤ {w:g}", rx_dbm=o.rx_dbm, w=w))
                    elif o.rx_dbm >= hi:
                        o.flag(Severity.WARNING, _("Rx na ONU {rx_dbm:.2f} dBm ≥ {hi:g} (saturação)", rx_dbm=o.rx_dbm, hi=hi))
                if o.olt_rx_dbm is not None:
                    if o.olt_rx_dbm <= oc:
                        o.flag(Severity.CRITICAL, _("Rx na OLT {olt_rx_dbm:.2f} dBm ≤ {oc:g}", olt_rx_dbm=o.olt_rx_dbm, oc=oc))
                    elif o.olt_rx_dbm <= ow:
                        o.flag(Severity.WARNING, _("Rx na OLT {olt_rx_dbm:.2f} dBm ≤ {ow:g}", olt_rx_dbm=o.olt_rx_dbm, ow=ow))

        min_onus = int(cfg["pon_min_onus"])
        for p in data["pons"]:
            p_onus = [o for o in onus if o.port == p.port]
            active = p.total - p.disabled
            causes = mjoin(", ", (f"{n} " + lbl for n, lbl in ((p.los, _("em LOS")), (p.dying_gasp, _("com dying-gasp")),
                                                                (p.offline, "offline")) if n))
            if "status" in checks and active:
                if active >= 2 and p.online == 0 and p.down_total:
                    p.flag(Severity.CRITICAL, _("PON sem nenhuma ONU online ({down_total} de {active}: {causes}) — rompimento de fibra, splitter ou porta da OLT", down_total=p.down_total, active=active, causes=causes))
                else:
                    if p.los >= int(cfg["los_burst"]) or (active >= min_onus and p.los * 2 >= active):
                        p.flag(Severity.CRITICAL, _("{los} ONUs em LOS na mesma PON — provável rompimento ou atenuação no feeder/splitter", los=p.los))
                    if p.dying_gasp >= int(cfg["dying_gasp_burst"]):
                        p.flag(Severity.WARNING, _("{dying_gasp} ONUs com dying-gasp — provável falta de energia na região atendida", dying_gasp=p.dying_gasp))
                    if active >= min_onus and p.down_total:
                        pct = p.offline_pct
                        msg = _("{down} de {active} ONUs fora ({pct:.0f}%): {causes}", down=p.down_total, active=active, pct=pct, causes=causes)
                        if pct >= float(cfg["pon_offline_pct_critical"]):
                            p.flag(Severity.CRITICAL, msg)
                        elif pct >= float(cfg["pon_offline_pct_warning"]):
                            p.flag(Severity.WARNING, msg)
            if "signal" in checks:
                with_rx = [o for o in p_onus if o.state == "online" and o.rx_dbm is not None]
                bad = [o for o in p_onus if o.state == "online" and o.severity >= Severity.WARNING]
                p.bad_signal = len(bad)
                if bad:
                    worst = min(bad, key=lambda o: o.rx_dbm if o.rx_dbm is not None else 0)
                    worst_txt = (_("pior: ONU {onu} {rx:.2f} dBm", rx=worst.rx_dbm,
                                   onu=f"{worst.onu_id} ({worst.name})" if worst.name else worst.onu_id)
                                 if worst.rx_dbm is not None else
                                 _("pior: ONU {onu} — {issue}", onu=worst.onu_id, issue=worst.issues[0][1]))
                    if len(with_rx) >= min_onus and 100 * len(bad) / len(with_rx) >= float(cfg["pon_bad_signal_pct"]):
                        p.flag(Severity.CRITICAL, _("sinal ruim generalizado: {n} de {n2} ONUs (mediana {rx_median:.2f} dBm; {worst_txt}) — verifique feeder, splitter ou o módulo da porta da OLT", n=len(bad), n2=len(with_rx), rx_median=p.rx_median, worst_txt=worst_txt))
                    else:
                        p.flag(Severity.WARNING, _("{n} ONU(s) com sinal fora da faixa ({worst_txt})", n=len(bad), worst_txt=worst_txt))
            for sev, msg in p.issues:
                f.append(Finding(sev, device.name, f"PON {p.port}", msg))
        return f

    # ------------------------------------------------------------------ histórico, métricas, resumo
    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        return {f"pon|{p.port}": (f"PON {p.port}", p) for p in result.data.get("pons", []) if p.total}

    def history_category(self, label: str) -> str:
        return "PON"

    def metrics(self, result) -> dict[str, Any]:
        pons = result.data.get("pons", [])
        if not pons:
            return {}
        return {"onus_total": sum(p.total for p in pons), "onus_down": sum(p.down_total for p in pons),
                "optics": {f"PON {p.port}": [p.rx_median, float(self.default_settings["onu_rx_warning"])]
                           for p in pons if p.rx_median is not None}}

    def summarize(self, run: RunResult) -> dict[str, Any]:
        pons = [p for r in run.results for p in r.data.get("pons", [])]
        onus = [o for r in run.results for o in r.data.get("onus", [])]
        findings = run.findings
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "pons_total": len(pons),
            "pons_bad": sum(1 for p in pons if p.severity >= Severity.WARNING),
            "pons_down": sum(1 for p in pons if p.total - p.disabled >= 2 and p.online == 0 and p.down_total),
            "onus_total": len(onus),
            "onus_online": sum(1 for o in onus if o.state == "online"),
            "onus_offline": sum(1 for o in onus if o.state == "offline"),
            "onus_los": sum(1 for o in onus if o.state == "los"),
            "onus_dying_gasp": sum(1 for o in onus if o.state == "dying_gasp"),
            "onus_bad_signal": sum(1 for o in onus if o.severity >= Severity.WARNING),
            "critical": sum(1 for x in findings if x.severity == Severity.CRITICAL),
            "warning": sum(1 for x in findings if x.severity == Severity.WARNING),
        }

    def summary_line(self, s: dict[str, Any]) -> str:
        return (_("{devices_total} OLTs ({devices_unreachable} inalcançáveis) · {pons_total} PONs ({pons_bad} com problema, {pons_down} sem ONU online) · ONUs {onus_online}/{onus_total} online · {onus_los} LOS · {onus_dying_gasp} dying-gasp · {onus_bad_signal} com sinal ruim · {critical} críticos · {warning} alertas", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable'], pons_total=s['pons_total'], pons_bad=s['pons_bad'], pons_down=s['pons_down'], onus_online=s['onus_online'], onus_total=s['onus_total'], onus_los=s['onus_los'], onus_dying_gasp=s['onus_dying_gasp'], onus_bad_signal=s['onus_bad_signal'], critical=s['critical'], warning=s['warning']))

    def report_context(self, settings: dict[str, Any]) -> dict[str, Any]:
        return {"cfg": module_settings(settings, self.name, self.default_settings), "state_label": STATE_LABEL}

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.gpon") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("OLT-HW-01", "10.30.0.1", "huawei", series="olt", site="Matriz", role="olt", tags=["olt"]),
            Device("OLT-ZTE-01", "10.30.0.2", "zte", series="c300", site="Filial Norte", role="olt", tags=["olt"]),
            Device("OLT-ZTE-02", "10.30.0.3", "zte", series="c600", site="Filial Norte", role="olt", tags=["olt"]),
            Device("OLT-NOK-01", "10.30.0.4", "nokia", site="Filial Sul", role="olt", tags=["olt"]),
            Device("OLT-FH-01", "10.30.0.5", "fiberhome", series="an5000", site="Filial Sul", role="olt",
                   tags=["olt"]),
            Device("OLT-DM-01", "10.30.0.6", "datacom", series="olt", site="Matriz", role="olt", tags=["olt"]),
            Device("OLT-HW-02", "10.30.0.7", "huawei", series="olt", site="Filial Sul", role="olt", tags=["olt"]),
        ]
        outputs = {
            "OLT-HW-01": {"display ont info 0 all": read("huawei_ont_info_all.txt"),
                          **{f"display ont info summary {p}": read(f"huawei_summary_{p.replace('/', '_')}.txt")
                             for p in ("0/1/0", "0/1/1", "0/1/3")}},
            "OLT-ZTE-01": {"show gpon onu state": read("zte_c300_onu_state.txt"),
                           **{f"show pon power {k}-rx gpon-olt_{p}":
                              read(f"zte_c300_{k}_rx_{p.replace('/', '_')}.txt")
                              for p in ("1/2/1", "1/2/2") for k in ("onu", "olt")}},
            "OLT-ZTE-02": {"show gpon onu state": read("zte_c600_onu_state.txt"),
                           "show pon power onu-rx gpon_olt-1/1/1": read("zte_c600_onu_rx_1_1_1.txt"),
                           "show pon power olt-rx gpon_olt-1/1/1": read("zte_c600_olt_rx_1_1_1.txt")},
            "OLT-NOK-01": {"show equipment ont status pon": read("nokia_ont_status.txt"),
                           "show equipment ont optics": read("nokia_ont_optics.txt")},
            "OLT-FH-01": {"show authorization slot all link all": read("fiberhome_authorization.txt"),
                          "show onu optical-info slot 11 link 1": read("fiberhome_optical_11_1.txt"),
                          "show onu optical-info slot 11 link 2": read("fiberhome_optical_11_2.txt")},
            "OLT-DM-01": {"show interface gpon brief | nomore": read("datacom_gpon_brief.txt"),
                          **{f"show interface gpon {p} onu | nomore": read(f"datacom_onu_{p.replace('/', '_')}.txt")
                             for p in ("1/1/1", "1/1/2")},
                          **{f"show interface gpon {p} onu optical-info | nomore":
                             read(f"datacom_optical_{p.replace('/', '_')}.txt") for p in ("1/1/1", "1/1/2")}},
        }
        return devices, outputs, {"OLT-HW-02"}
