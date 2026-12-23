"""Módulo Environment Health: fontes, ventiladores, temperatura, ópticos (DDM) e erros/CRC de interface."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import deep_merge, module_settings
from ...core.utils import unparsed_excerpt
from ..base import BaseModule
from ..ospf_mpls.common import norm_if
from .parsers import (Component, IfCounters, Optic, command_error, kinds_of, parse_components, parse_counters,
                      parse_optics)
from ...core.i18n import N_, mjoin, msg as _

CHECKS = ("power", "fans", "temperature", "optics", "errors")
KIND_LABEL = {"power": N_("Fonte"), "fans": N_("Ventilador"), "temperature": N_("Temperatura")}

DEFAULT_COMMANDS: dict[str, dict[str, list[str]]] = {
    "huawei": {"power": ["display power"], "fans": ["display fan"], "temperature": ["display temperature"],
               "optics": ["display interface transceiver verbose"], "errors": ["display interface"]},
    "huawei_s": {"power": ["display power"], "fans": ["display fan"], "temperature": ["display temperature all"],
                 "optics": ["display transceiver verbose"], "errors": ["display interface"]},
    "juniper": {"power": ["show chassis environment | display xml"], "fans": [], "temperature": [],
                "optics": ["show interfaces diagnostics optics | display xml"],
                "errors": ["show interfaces statistics detail | display xml"]},
    "cisco_ios": {"power": ["show environment all"], "fans": [], "temperature": [],
                  "optics": ["show interfaces transceiver"], "errors": ["show interfaces"]},
    "cisco_xe": {"power": ["show environment all"], "fans": [], "temperature": [],
                 "optics": ["show interfaces transceiver"], "errors": ["show interfaces"]},
    "cisco_xr": {"power": ["show environment power"], "fans": ["show environment fan"],
                 "temperature": ["show environment temperatures"], "optics": [], "errors": ["show interfaces"]},
    "cisco_nxos": {"power": ["show environment"], "fans": [], "temperature": [],
                   "optics": ["show interface transceiver details"], "errors": ["show interface"]},
    "datacom": {"power": ["show environment | nomore"], "fans": [], "temperature": [],
                "optics": ["show interface transceivers | nomore"], "errors": ["show interface statistics | nomore"]},
    "extreme_exos": {"power": ["show power"], "fans": ["show fans"], "temperature": ["show temperature"],
                     "optics": ["show ports transceiver information detail"],
                     "errors": ["show ports rxerrors no-refresh", "show ports statistics no-refresh"]},
}

# Interfaces lógicas/agregadas: os erros já aparecem nas portas físicas membro.
DEFAULT_EXCLUDE = (r"^(Eth-Trunk|Vlanif|LoopBack|NULL|InLoopBack|Tunnel|Virtual|Port-channel|Vlan|Loopback|BDI|"
                   r"Null|Bundle-Ether|BVI|nve|mgmt|Mgmt|MEth|ae\d|lo\d|irb|vlan|fxp|em\d|me\d|vme|jsrv|bme|dsc|"
                   r"gr-|ip-|lt-|lsi|mt-|pd-|pe-|pfe-|pfh-|pp\d|sp-|tap|vt-|vtep|esi|cbp|demux|pip|rbeb|fti|gre|"
                   r"ipip|mtun|pime|pimd|sxe|l3-|lag)|\.\d+$")


# descrição: as mesmas interfaces lógicas de fora, mas agregados (Eth-Trunk, ae, Port-channel...) contam
DESC_EXCLUDE = (r"^(Vlanif|LoopBack|NULL|InLoopBack|Tunnel|Virtual|Vlan|Loopback|BDI|Null|BVI|nve|mgmt|Mgmt|MEth|"
                r"lo\d|irb|vlan|fxp|em\d|me\d|vme|jsrv|bme|dsc|gr-|ip-|lt-|lsi|mt-|pd-|pe-|pfe-|pfh-|pp\d|sp-|tap|"
                r"vt-|vtep|esi|cbp|demux|pip|rbeb|fti|gre|ipip|mtun|pime|pimd|sxe|l3-)|\.\d+$")
NODESC_LIST_MAX = 15


class EnvironmentHealthModule(BaseModule):
    name = "environment"
    title = "Environment Health Check"
    description = N_("Fontes, ventiladores, temperatura, ópticos (Rx/Tx/temperatura) e erros/CRC de interfaces")
    template = "environment_health.html"
    platforms = frozenset(k for k in DEFAULT_COMMANDS if k != "huawei_s")
    default_settings: dict[str, Any] = {
        "checks": list(CHECKS),
        "absent_severity": "warning",       # fonte/ventilador ausente: warning | critical | info
        "ignore_components": [],            # regex (nome do componente)
        "temp_warning": 70,                 # sensores sem limiar informado pelo equipamento (°C)
        "temp_critical": 85,
        "optic_temp_warning": 70,           # módulo óptico sem limiar próprio (°C)
        "optic_temp_critical": 80,
        "rx_low_warning": -20.0,            # módulo óptico sem limiar próprio (dBm)
        "rx_low_critical": -25.0,
        "rx_margin_db": 2.0,                # Rx a menos disso do limiar de alarme baixo = ALERTA
        "no_light_severity": "warning",     # Rx ≤ -30 dBm (sem luz) em interface não desativada
        "ignore_interfaces": [],            # regex (ópticos e contadores)
        "interface_exclude": DEFAULT_EXCLUDE,
        "crc_warning": 1,                   # CRCs novos desde a última execução
        "crc_critical": 1000,
        "error_rate_warning": 1e-5,         # erros / pacotes no intervalo
        "error_rate_critical": 1e-3,
        "min_errors": 10,                   # abaixo disso a taxa não alarma
        "check_descriptions": True,         # interfaces ativas (up) sem descrição = ALERTA (usa a saída de "errors")
        "description_exclude": DESC_EXCLUDE,  # regex de interfaces que não precisam de descrição
        "description_commands": True,       # gera <relatório>.descricoes.txt com os comandos sugeridos
        "commands": {},
    }

    # ------------------------------------------------------------------ CLI
    def add_arguments(self, parser) -> None:
        parser.add_argument("-C", "--check", action="append", choices=CHECKS,
                            help=_("verifica só estes itens (repetível): {items}", items=", ".join(CHECKS)))

    def configure(self, args, settings: dict[str, Any]) -> None:
        mod = settings.setdefault("modules", {}).setdefault(self.name, {}) or {}
        settings["modules"][self.name] = mod
        if getattr(args, "check", None):
            mod["checks"] = list(dict.fromkeys(args.check))

    def config_for(self, device: Device, settings: dict[str, Any]) -> dict[str, Any]:
        cfg = module_settings(settings, self.name, self.default_settings)
        return deep_merge(cfg, device.vars.get("environment") or {})

    def _table(self, device: Device, cfg: dict[str, Any]) -> dict[str, list[str]]:
        key = "huawei_s" if device.platform == "huawei" and device.series == "s" else device.platform
        user = cfg.get("commands") or {}
        table = dict(DEFAULT_COMMANDS[key])
        for k in (device.platform, key, f"{device.platform}_{device.series}" if device.series else None):
            if k and user.get(k):
                table.update(user[k])
        return table

    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = self.config_for(device, settings)
        checks = set(cfg.get("checks") or CHECKS)
        cmds: list[str] = []
        for cmd_list in self._table(device, cfg).values():
            for c in cmd_list or []:
                if kinds_of(c) & checks and c not in cmds:
                    cmds.append(c)
        return cmds

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        comps: list[Component] = []
        optics: list[Optic] = []
        notes: list[tuple[Severity, str, str]] = []
        unparsed: dict[str, str] = {}
        counter_outputs: dict[str, str] = {}
        kinds_seen: set[str] = set()
        for cmd, out in outputs.items():
            kinds = kinds_of(cmd)
            kinds_seen |= kinds
            err = command_error(out)
            if err:
                notes.append((Severity.INFO, cmd, _("comando não suportado nesta versão ({err}); ajuste modules.environment.commands.{platform}", err=err, platform=device.platform)))
                continue
            got = 0
            if kinds & {"power", "fans", "temperature"}:
                c = parse_components(device.platform, out, kinds & {"power", "fans", "temperature"})
                comps += c
                got += len(c)
            if "optics" in kinds:
                o = parse_optics(device.platform, out)
                optics += o
                got += len(o) or int(bool(re.search(r"not present|no transceiver|^\s*$", out, re.I)))
            if "errors" in kinds:
                counter_outputs[cmd] = out
                got += 1
            if not got and out.strip():
                notes.append((Severity.WARNING, cmd, _("saída não reconhecida — nada foi interpretado; a saída bruta está anexada no equipamento")))
                unparsed[cmd] = unparsed_excerpt(out)
        counters = parse_counters(device.platform, counter_outputs) if counter_outputs else []
        if counter_outputs and not counters and any(o.strip() for o in counter_outputs.values()):
            notes.append((Severity.WARNING, _("contadores"), _("saída de interfaces não reconhecida; a saída bruta está anexada no equipamento")))
            for c, o in counter_outputs.items():
                if o.strip():
                    unparsed[c] = unparsed_excerpt(o)
        return {"components": comps, "optics": optics, "counters": counters, "notes": notes,
                "unparsed": unparsed, "kinds": sorted(kinds_seen)}

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = self.config_for(device, settings)
        checks = set(cfg.get("checks") or CHECKS)
        f: list[Finding] = []

        def add(sev: Severity, subject: str, msg: str, code: str = "") -> None:
            f.append(Finding(sev, device.name, subject, msg, code=code))

        for sev, cmd, msg in data.get("notes", []):
            add(sev, cmd, msg)

        ign_c = [re.compile(p, re.I) for p in cfg.get("ignore_components") or []]
        absent_sev = _sev(cfg.get("absent_severity", "warning"))
        for c in data["components"]:
            if any(p.search(c.name) for p in ign_c):
                c.detail = (c.detail + _(" · ignorado")).strip(" ·")
                continue
            label = _("{kind} {name}", kind=_(KIND_LABEL[c.kind]), name=c.name)
            if c.kind in ("power", "fans"):
                if c.status == "fail":
                    c.flag(Severity.CRITICAL, _("{kind} com falha ({status_text})", kind=_(KIND_LABEL[c.kind]).lower(), status_text=c.status_text))
                elif c.status == "absent":
                    c.flag(absent_sev, _("{kind} ausente ({status_text}) — sem redundância se o slot deveria estar ocupado", kind=_(KIND_LABEL[c.kind]).lower(), status_text=c.status_text))
                elif c.status == "warning":
                    c.flag(Severity.WARNING, _("estado {status_text}", status_text=c.status_text))
            else:
                warn = c.warn_c if c.warn_c is not None else float(cfg["temp_warning"])
                crit = c.crit_c if c.crit_c is not None else (float(cfg["temp_critical"]) if c.warn_c is None
                                                             else None)
                src = _("limiar do equipamento") if c.warn_c is not None or c.crit_c is not None else _("limiar padrão")
                if c.status == "fail":
                    c.flag(Severity.CRITICAL, _("sensor em estado {status_text}", status_text=c.status_text)
                                              + (f" ({c.celsius:.0f} °C)" if c.celsius is not None else ""))
                elif c.celsius is not None and crit is not None and c.celsius >= crit:
                    c.flag(Severity.CRITICAL, _("{t:.0f} °C ≥ {lim:.0f} °C ({src})", t=c.celsius, lim=crit, src=src))
                elif c.celsius is not None and c.celsius >= warn:
                    c.flag(Severity.WARNING, _("{t:.0f} °C ≥ {lim:.0f} °C ({src})", t=c.celsius, lim=warn, src=src))
                elif c.status == "warning":
                    c.flag(Severity.WARNING, _("sensor em estado {status_text}", status_text=c.status_text))
            for sev, msg in c.issues:
                add(sev, label, msg)

        # Ópticos
        ign_i = [re.compile(p, re.I) for p in cfg.get("ignore_interfaces") or []]
        states = {norm_if(c.interface): c.oper for c in data["counters"]}
        if "optics" in checks:
            for o in data["optics"]:
                if any(p.search(o.interface) for p in ign_i):
                    continue
                self._evaluate_optic(o, cfg, states.get(norm_if(o.interface), ""))
                for sev, msg in o.issues:
                    add(sev, _("Óptico {interface}", interface=o.interface), msg)

        # Interfaces ativas sem descrição (antes do filtro dos contadores: agregados também contam)
        data["nodesc_ifs"] = []
        if cfg.get("check_descriptions", True) and "errors" in checks:
            dx = re.compile(cfg.get("description_exclude") or DESC_EXCLUDE, re.I)
            nodesc = [c.interface for c in data["counters"] if c.oper == "up" and c.description == ""
                      and not dx.search(c.interface) and not any(p.search(c.interface) for p in ign_i)]
            data["nodesc_ifs"] = nodesc
            data["desc_known"] = any(c.description is not None for c in data["counters"])
            data["nodesc_checked"] = data["desc_known"]
            if nodesc:
                more = _(" e mais {n}", n=len(nodesc) - NODESC_LIST_MAX) if len(nodesc) > NODESC_LIST_MAX else ""
                add(Severity.WARNING, _("Interfaces sem descrição"),
                    _("{n} interface(s) ativa(s) sem descrição: {nodesc_list_max}{more}", n=len(nodesc), nodesc_list_max=', '.join(nodesc[:NODESC_LIST_MAX]), more=more),
                    code="if.sem_descricao")

        # Contadores: filtra interfaces lógicas; a comparação com a execução anterior fica no post_run
        excl = re.compile(cfg.get("interface_exclude") or DEFAULT_EXCLUDE, re.I)
        data["counters"] = [c for c in data["counters"] if not excl.search(c.interface)
                            and not any(p.search(c.interface) for p in ign_i)]
        return f

    def _evaluate_optic(self, o: Optic, cfg: dict[str, Any], oper: str) -> None:
        th = dict(o.th)
        if o.rx_dbm is not None and o.no_light:
            if oper == "admin-down":
                o.flag(Severity.INFO, _("sem luz (interface desativada)"))
            else:
                o.flag(_sev(cfg.get("no_light_severity", "warning")),
                       _("sem sinal óptico (Rx {rx_dbm:.1f} dBm){v}: fibra, conector, atenuação ou equipamento remoto", rx_dbm=o.rx_dbm, v=' — interface down' if oper == 'down' else ''))
            return
        flags_sev = {"++": Severity.CRITICAL, "--": Severity.CRITICAL, "+": Severity.WARNING, "-": Severity.WARNING}
        for met, val, unit, name in (("rx", o.rx_dbm, "dBm", "Rx"), ("tx", o.tx_dbm, "dBm", "Tx"),
                                     ("temp", o.temp_c, "°C", _("temperatura"))):
            if val is None:
                continue
            fl = o.flags.get(met, "")
            sev, msg = None, ""
            ha, hw_, la, lw = (th.get(f"{met}_high_alarm"), th.get(f"{met}_high_warn"), th.get(f"{met}_low_alarm"),
                               th.get(f"{met}_low_warn"))
            if ha is not None and val >= ha:
                sev, msg = Severity.CRITICAL, _("{metric} {val:.2f} {unit} ≥ alarme alto {lim:.2f}", metric=name, val=val,
                                                unit=unit, lim=ha)
            elif la is not None and val <= la:
                sev, msg = Severity.CRITICAL, _("{metric} {val:.2f} {unit} ≤ alarme baixo {lim:.2f}", metric=name, val=val,
                                                unit=unit, lim=la)
            elif hw_ is not None and val >= hw_:
                sev, msg = Severity.WARNING, _("{metric} {val:.2f} {unit} ≥ aviso alto {lim:.2f}", metric=name, val=val,
                                                unit=unit, lim=hw_)
            elif lw is not None and val <= lw:
                sev, msg = Severity.WARNING, _("{metric} {val:.2f} {unit} ≤ aviso baixo {lim:.2f}", metric=name, val=val,
                                                unit=unit, lim=lw)
            elif fl in flags_sev or re.search(r"alarm|warn", fl, re.I):
                s = flags_sev.get(fl) or (Severity.CRITICAL if re.search(r"alarm", fl, re.I) else Severity.WARNING)
                sev, msg = s, _("{v} {val:.2f} {unit} fora da faixa (indicação do equipamento: {fl})", v=name, val=val, unit=unit, fl=fl)
            elif met == "rx" and la is None and lw is None:
                if val <= float(cfg["rx_low_critical"]):
                    sev, msg = Severity.CRITICAL, _("Rx {val:.2f} dBm ≤ {rx_low_critical} (limiar padrão)", val=val, rx_low_critical=cfg['rx_low_critical'])
                elif val <= float(cfg["rx_low_warning"]):
                    sev, msg = Severity.WARNING, _("Rx {val:.2f} dBm ≤ {rx_low_warning} (limiar padrão)", val=val, rx_low_warning=cfg['rx_low_warning'])
            elif met == "temp" and ha is None and hw_ is None:
                if val >= float(cfg["optic_temp_critical"]):
                    sev, msg = Severity.CRITICAL, _("temperatura {val:.0f} °C ≥ {lim} °C", val=val, lim=cfg['optic_temp_critical'])
                elif val >= float(cfg["optic_temp_warning"]):
                    sev, msg = Severity.WARNING, _("temperatura {val:.0f} °C ≥ {lim} °C", val=val, lim=cfg['optic_temp_warning'])
            if sev:
                o.flag(sev, msg)
        m = o.rx_margin
        if m is not None and m < float(cfg["rx_margin_db"]) and o.severity < Severity.WARNING:
            o.flag(Severity.WARNING, _("Rx {rx_dbm:.2f} dBm a {m:.1f} dB do alarme baixo ({rx_low_alarm:.2f}): enlace com pouca margem", rx_dbm=o.rx_dbm, m=m, rx_low_alarm=th['rx_low_alarm']))

    # ------------------------------------------------------------------ contadores entre execuções
    def post_run(self, run: RunResult, settings: dict[str, Any], state: dict[str, Any] | None) -> None:
        store = state.setdefault("counters", {}) if state is not None else None
        for dr in run.results:
            if dr.error:
                continue
            cfg = self.config_for(dr.device, settings)
            if "errors" not in (cfg.get("checks") or CHECKS):
                continue
            counters: list[IfCounters] = dr.data.get("counters", [])
            prev = (store or {}).get(dr.device.name) or {}
            prev_ifs, prev_ts = prev.get("ifs") or {}, prev.get("ts")
            dt = None
            if prev_ts:
                try:
                    dt = (run.started_at - datetime.fromisoformat(prev_ts)).total_seconds()
                except ValueError:
                    dt = None
            for c in counters:
                self._evaluate_counters(c, prev_ifs.get(c.interface), dt, cfg)
                if c.issues:
                    dr.findings.append(Finding(c.severity, dr.device.name, f"Interface {c.interface}",
                                               mjoin("; ", (m for _unused, m in c.issues))))
            if store is not None and counters:
                store[dr.device.name] = {"ts": run.started_at.isoformat(timespec="seconds"),
                                         "ifs": {c.interface: c.as_state() for c in counters}}

    def _evaluate_counters(self, c: IfCounters, p: dict[str, Any] | None, dt: float | None,
                           cfg: dict[str, Any]) -> None:
        min_err = int(cfg["min_errors"])
        if p and dt and dt > 0:
            deltas = {k: (getattr(c, k) or 0) - (p.get(k) or 0) for k in
                      ("in_pkts", "out_pkts", "in_errors", "out_errors", "crc")}
            if any(v < 0 for v in deltas.values()):
                c.flag(Severity.INFO, _("contadores zerados ou reiniciados desde a última execução (nova base)"))
                return
            c.cumulative = False
            c.interval_s = dt
            c.d_crc = deltas["crc"]
            c.d_errors = deltas["in_errors"] + deltas["out_errors"]
            c.d_pkts = deltas["in_pkts"] + deltas["out_pkts"]
            c.rate = c.d_errors / c.d_pkts if c.d_pkts else None
            span = _span(dt)
            if c.d_crc >= int(cfg["crc_critical"]):
                c.flag(Severity.CRITICAL, _("{d_crc} CRCs novos em {span}", d_crc=_n(c.d_crc), span=span))
            elif c.d_crc >= int(cfg["crc_warning"]):
                c.flag(Severity.WARNING, _("{d_crc} CRC(s) novo(s) em {span}", d_crc=_n(c.d_crc), span=span))
            if c.rate is not None and c.d_errors >= min_err:
                if c.rate >= float(cfg["error_rate_critical"]):
                    c.flag(Severity.CRITICAL, _("taxa de erros {rate:.1e} em {span} ({d_errors} erros)", rate=c.rate, span=span, d_errors=_n(c.d_errors)))
                elif c.rate >= float(cfg["error_rate_warning"]):
                    c.flag(Severity.WARNING, _("taxa de erros {rate:.1e} em {span} ({d_errors} erros)", rate=c.rate, span=span, d_errors=_n(c.d_errors)))
            return
        # primeira coleta (ou sem histórico): contadores acumulados desde o último clear
        c.cumulative = True
        c.rate = c.errors / c.pkts if c.pkts else None
        if (c.crc or 0) > 0 or c.errors >= min_err:
            c.flag(Severity.INFO, _("acumulado desde o último clear: {errors} erros, {v} CRC", errors=_n(c.errors), v=_n(c.crc or 0))
                                  + (_(" (taxa {rate:.1e})", rate=c.rate) if c.rate else "")
                   + _("; a próxima execução mostra se ainda está aumentando"))

    # ------------------------------------------------------------------ histórico / resumo
    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        objs: dict[str, tuple[str, Any]] = {}
        for c in result.data.get("components", []):
            if c.kind in ("power", "fans"):
                objs[f"{c.kind}|{c.name}"] = (_("{kind} {name}", kind=_(KIND_LABEL[c.kind]), name=c.name), c)
        for o in result.data.get("optics", []):
            objs[f"optic|{o.interface}"] = (_("Óptico {interface}", interface=o.interface), o)
        return objs

    def metrics(self, result) -> dict[str, Any]:
        """Rx de cada óptico com luz (evolução por enlace no relatório executivo)."""
        optics = {o.interface: [o.rx_dbm, o.th.get("rx_low_alarm")] for o in result.data.get("optics", [])
                  if o.rx_dbm is not None and not o.no_light}
        out: dict[str, Any] = {"optics": optics} if optics else {}
        if result.data.get("nodesc_checked"):
            out["nodesc"] = len(result.data.get("nodesc_ifs", []))   # evolução semanal no executivo
        return out

    def summarize(self, run: RunResult) -> dict[str, Any]:
        comps = [c for r in run.results for c in r.data.get("components", [])]
        optics = [o for r in run.results for o in r.data.get("optics", [])]
        counters = [c for r in run.results for c in r.data.get("counters", [])]
        temps = [(c.celsius, r.device.name, c.name) for r in run.results for c in r.data.get("components", [])
                 if c.kind == "temperature" and c.celsius is not None]
        findings = run.findings
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "psu_total": sum(1 for c in comps if c.kind == "power"),
            "psu_bad": sum(1 for c in comps if c.kind == "power" and c.severity >= Severity.WARNING),
            "fan_total": sum(1 for c in comps if c.kind == "fans"),
            "fan_bad": sum(1 for c in comps if c.kind == "fans" and c.severity >= Severity.WARNING),
            "temp_total": len(temps),
            "temp_bad": sum(1 for c in comps if c.kind == "temperature" and c.severity >= Severity.WARNING),
            "temp_max": max(temps) if temps else None,
            "optics_total": len(optics),
            "optics_bad": sum(1 for o in optics if o.severity >= Severity.WARNING),
            "no_light": sum(1 for o in optics if o.no_light),
            "ifs_total": len(counters),
            "ifs_crc": sum(1 for c in counters if (c.d_crc if not c.cumulative else c.crc or 0)),
            "ifs_bad": sum(1 for c in counters if c.severity >= Severity.WARNING),
            "if_nodesc": sum(len(r.data.get("nodesc_ifs", [])) for r in run.results),
            "if_nodesc_devices": sum(1 for r in run.results if r.data.get("nodesc_ifs")),
            "if_nodesc_unknown": [r.device.name for r in run.results
                                  if r.data and r.data.get("counters") and not r.data.get("desc_known")],
            "noc_counts": {"if_nodesc": sum(len(r.data.get("nodesc_ifs", [])) for r in run.results),
                           "if_nodesc_devices": sum(1 for r in run.results if r.data.get("nodesc_ifs"))},
            "critical": sum(1 for x in findings if x.severity == Severity.CRITICAL),
            "warning": sum(1 for x in findings if x.severity == Severity.WARNING),
        }

    def summary_line(self, s: dict[str, Any]) -> str:
        return (_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis) · fontes {psu_bad}/{psu_total} com problema · ventiladores {fan_bad}/{fan_total} · sensores {temp_bad}/{temp_total} · ópticos {optics_bad}/{optics_total} ({no_light} sem luz) · interfaces com erro {ifs_bad} · interfaces ativas sem descrição {if_nodesc} · {critical} críticos · {warning} alertas", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable'], psu_bad=s['psu_bad'], psu_total=s['psu_total'], fan_bad=s['fan_bad'], fan_total=s['fan_total'], temp_bad=s['temp_bad'], temp_total=s['temp_total'], optics_bad=s['optics_bad'], optics_total=s['optics_total'], no_light=s['no_light'], ifs_bad=s['ifs_bad'], if_nodesc=s.get('if_nodesc', 0), critical=s['critical'], warning=s['warning']))

    def report_context(self, settings: dict[str, Any]) -> dict[str, Any]:
        return {"cfg": module_settings(settings, self.name, self.default_settings)}

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.environment") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("CORE-HW-01", "10.255.0.1", "huawei", series="ne", site="Matriz", role="core", tags=["core"]),
            Device("AGG-HW-S-01", "10.255.1.1", "huawei", series="s", site="Matriz", role="agregacao",
                   tags=["agregacao"]),
            Device("CORE-JN-01", "10.255.0.11", "juniper", series="mx", site="Matriz", role="core", tags=["core"]),
            Device("PE-XR-01", "10.255.0.31", "cisco_xr", site="Filial Sul", role="pe", tags=["pe"]),
            Device("PE-CSC-01", "10.255.0.21", "cisco_xe", site="Filial Norte", role="pe", tags=["pe"]),
            Device("DC-NX-01", "10.255.2.1", "cisco_nxos", site="Datacenter", role="dc", tags=["dc"]),
            Device("OLT-DM-01", "10.255.3.1", "datacom", site="Filial Norte", role="acesso", tags=["acesso"]),
            Device("AGG-EX-01", "10.255.0.61", "extreme_exos", site="Filial Sul", role="agregacao",
                   tags=["agregacao"]),
            Device("AGG-DM-02", "10.255.3.2", "datacom", site="Filial Sul", role="acesso", tags=["acesso"]),
        ]
        outputs = {
            "CORE-HW-01": {"display power": read("huawei_ne_power.txt"), "display fan": read("huawei_ne_fan.txt"),
                           "display temperature": read("huawei_ne_temperature.txt"),
                           "display interface transceiver verbose": read("huawei_transceiver_verbose.txt"),
                           "display interface": read("huawei_ne_interface.txt")},
            "AGG-HW-S-01": {"display power": read("huawei_s_power.txt"), "display fan": read("huawei_s_fan.txt"),
                            "display temperature all": read("huawei_s_temperature.txt"),
                            "display transceiver verbose": read("huawei_s_transceiver.txt"),
                            "display interface": read("huawei_s_interface.txt")},
            "CORE-JN-01": {"show chassis environment | display xml": read("juniper_environment.xml"),
                           "show interfaces diagnostics optics | display xml": read("juniper_optics.xml"),
                           "show interfaces statistics detail | display xml": read("juniper_counters.xml")},
            "PE-XR-01": {"show environment power": read("cisco_xr_env_power.txt"),
                         "show environment fan": read("cisco_xr_env_fan.txt"),
                         "show environment temperatures": read("cisco_xr_env_temp.txt"),
                         "show interfaces": read("cisco_xr_interfaces.txt")},
            "PE-CSC-01": {"show environment all": read("cisco_xe_environment.txt"),
                          "show interfaces transceiver": read("cisco_xe_transceiver.txt"),
                          "show interfaces": read("cisco_xe_interfaces.txt")},
            "DC-NX-01": {"show environment": read("nxos_environment.txt"),
                         "show interface transceiver details": read("nxos_transceiver.txt"),
                         "show interface": read("nxos_interfaces.txt")},
            "OLT-DM-01": {"show environment | nomore": read("datacom_environment.txt"),
                          "show interface transceivers | nomore": read("datacom_transceivers.txt"),
                          "show interface statistics | nomore": read("datacom_counters.txt")},
            "AGG-EX-01": {"show power": read("exos_power.txt"), "show fans": read("exos_fans.txt"),
                          "show temperature": read("exos_temperature.txt"),
                          "show ports transceiver information detail": read("exos_transceiver.txt"),
                          "show ports rxerrors no-refresh": read("exos_rxerrors.txt"),
                          "show ports statistics no-refresh": read("exos_statistics.txt")},
        }
        return devices, outputs, {"AGG-DM-02"}

    def demo_state(self, now: datetime) -> dict[str, Any]:
        """Contadores fictícios de 4 horas antes, para o demo mostrar CRC e taxa de erros no intervalo."""
        ts = (now - timedelta(hours=4)).isoformat(timespec="seconds")

        def st(in_pkts, out_pkts, in_err, crc, out_err=0):
            return {"in_pkts": in_pkts, "out_pkts": out_pkts, "in_errors": in_err, "out_errors": out_err, "crc": crc}

        return {"counters": {
            "CORE-HW-01": {"ts": ts, "ifs": {
                "GigabitEthernet0/3/0": st(952340012, 841234556, 0, 0),
                "GigabitEthernet0/3/1": st(1114556120, 1010023400, 47000, 47000),
                "GigabitEthernet0/3/2": st(33011200, 35100120, 12, 12)}},
            "AGG-HW-S-01": {"ts": ts, "ifs": {"GigabitEthernet0/0/25": st(95123000, 99200000, 0, 0)}},
            "CORE-JN-01": {"ts": ts, "ifs": {
                "xe-0/1/0": st(8762345001, 7662340012, 15100, 15100),
                "xe-0/1/2": st(5503400999, 4403400111, 0, 0),
                "et-0/0/0": st(21023400999, 19223400111, 2, 2)}},
            "PE-XR-01": {"ts": ts, "ifs": {
                "TenGigE0/0/0/7": st(4362300120, 3262341212, 2120, 2100),
                "TenGigE0/0/0/8": st(3262300120, 2262341212, 0, 0)}},
            "DC-NX-01": {"ts": ts, "ifs": {
                "Ethernet1/1": st(2203402480, 1903402444, 0, 0), "Ethernet1/2": st(1203402480, 1103402444, 2311, 2311)}},
            "OLT-DM-01": {"ts": ts, "ifs": {
                "gigabit-ethernet-1/1/1": st(802300123, 702300456, 0, 0),
                "gigabit-ethernet-1/1/2": st(22000000, 20000000, 600, 600)}},
            "AGG-EX-01": {"ts": ts, "ifs": {"49": st(802345001, 902345001, 0, 0), "50": st(311345001, 411345001, 5112, 5100)}},
        }}


def _sev(name: str) -> Severity:
    return {"critical": Severity.CRITICAL, "warning": Severity.WARNING, "info": Severity.INFO}.get(
        str(name).lower(), Severity.WARNING)


def _n(x: int) -> str:
    return f"{x:,}".replace(",", ".")


def _span(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60}h{m % 60:02d}min" if m >= 60 else f"{m} min"
