"""Módulo System Health: CPU, memória, disco, logs e alarmes do equipamento."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import deep_merge, module_settings
from ...core.utils import unparsed_excerpt
from ..base import BaseModule
from .parsers import (SEV_NAMES, Alarm, LogEntry, Resource, command_error, kinds_of, parse_alarms, parse_cpu,
                      parse_disk, parse_logs, parse_memory, summarize_tags)
from ...core.i18n import N_, mdt, msg as _

CHECKS = ("cpu", "memory", "disk", "logs", "alarms")
KIND_LABEL = {"cpu": "CPU", "memory": N_("Memória"), "disk": N_("Disco")}

# Junos: "| last" guarda a saída inteira e fica no paginador (automore) à espera de tecla; "| no-more" volta ao prompt.
DEFAULT_COMMANDS: dict[str, dict[str, list[str]]] = {
    "huawei": {"cpu": ["display cpu-usage"], "memory": ["display memory-usage"], "disk": ["dir"],
               "logs": ["display logbuffer"], "alarms": ["display alarm active"]},
    "juniper": {"cpu": ["show chassis routing-engine | display xml"], "memory": [],
                "disk": ["show system storage | display xml"], "logs": ["show log messages | last 300 | no-more"],
                "alarms": ["show system alarms", "show chassis alarms"]},
    "cisco_ios": {"cpu": ["show processes cpu | include CPU utilization"],
                  "memory": ["show processes memory | include Processor"], "disk": ["show file systems"],
                  "logs": ["show logging"], "alarms": []},
    "cisco_xe": {"cpu": ["show processes cpu | include CPU utilization"],
                 "memory": ["show processes memory | include Processor"], "disk": ["show file systems"],
                 "logs": ["show logging"], "alarms": ["show facility-alarm status"]},
    "cisco_xr": {"cpu": ["show processes cpu | include CPU utilization"], "memory": ["show memory summary"],
                 "disk": ["show filesystem"], "logs": ["show logging last 300"],
                 "alarms": ["show alarms brief system active"]},
    "cisco_nxos": {"cpu": ["show system resources"], "memory": [], "disk": ["dir bootflash:"],
                   "logs": ["show logging last 300"], "alarms": []},
    "datacom": {"cpu": ["show system cpu"], "memory": ["show system memory"], "disk": [],
                "logs": ["show log | nomore"], "alarms": []},
}

_HW = re.compile(r"\b(FAN\w*|POWER|PSU\w*|PEM\w*|TEMP\w*|OVERHEAT\w*|VOLT\w*)\b", re.I)
_RESTART = re.compile(r"SYS-5-RE(START|LOAD)|SNMP_TRAP_(COLD|WARM)_START|cold ?start|warm ?start"
                      r"|system (re)?start(ed)?|system (was )?reboot|reboot (reason|cause)", re.I)


class SystemHealthModule(BaseModule):
    name = "system"
    title = "System Health Check"
    description = N_("CPU, memória, disco, logs e alarmes ativos do equipamento")
    template = "system_health.html"
    platforms = frozenset(DEFAULT_COMMANDS)
    default_settings: dict[str, Any] = {
        "checks": list(CHECKS),
        "cpu_warning": 70, "cpu_critical": 90,
        # pico de CPU registrado pelo equipamento (Huawei "Max"): a partir de cpu_peak_threshold (padrão: o limite
        # crítico), CRÍTICO se ocorreu há até cpu_peak_critical_hours, ALERTA até cpu_peak_warning_hours, depois INFO
        "cpu_peak_threshold": None,
        "cpu_peak_critical_hours": 4, "cpu_peak_warning_hours": 24,
        "memory_warning": 80, "memory_critical": 90,
        "disk_warning": 80, "disk_critical": 90,
        "log_window_hours": 24,
        "log_max_lines": 300,
        "log_error_threshold": 20,          # quantidade de eventos "err" (sev 3) na janela
        "log_reference": "now",             # now | latest (usa o último evento do log como "agora")
        "log_ignore": [],                   # regex; eventos ignorados
        "alarm_ignore": ["Rescue configuration is not set", "Autorecovery information needs to be saved"],
        "alarm_new_hours": 24,
        "expected_alarms": [],
        "junos_mounts": [],                 # regex de pontos de montagem (vazio = padrão: /, /var, /config, /tmp, /.mount)
        "commands": {},                     # {plataforma: {cpu|memory|disk|logs|alarms: [comandos]}}
    }

    # ------------------------------------------------------------------ CLI
    def add_arguments(self, parser) -> None:
        parser.add_argument("-C", "--check", action="append", choices=CHECKS,
                            help=_("verifica só estes itens (repetível): {items}", items=", ".join(CHECKS)))
        parser.add_argument("--hours", type=float, help=_("janela de análise dos logs em horas (padrão 24)"))

    def configure(self, args, settings: dict[str, Any]) -> None:
        mod = settings.setdefault("modules", {}).setdefault(self.name, {}) or {}
        settings["modules"][self.name] = mod
        if getattr(args, "check", None):
            mod["checks"] = list(dict.fromkeys(args.check))
        if getattr(args, "hours", None):
            mod["log_window_hours"] = args.hours
        if getattr(args, "demo", False):
            mod["log_reference"] = "latest"     # amostras têm data fixa
        cfg = module_settings(settings, self.name, self.default_settings)
        self._mounts = list(cfg.get("junos_mounts") or []) or None
        self._max_lines = int(cfg.get("log_max_lines") or 300)

    # ------------------------------------------------------------------ coleta
    def config_for(self, device: Device, settings: dict[str, Any]) -> dict[str, Any]:
        cfg = module_settings(settings, self.name, self.default_settings)
        return deep_merge(cfg, device.vars.get("system") or {})

    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = self.config_for(device, settings)
        table = deep_merge(DEFAULT_COMMANDS[device.platform], (cfg.get("commands") or {}).get(device.platform) or {})
        cmds: list[str] = []
        for kind in cfg.get("checks") or CHECKS:
            for c in table.get(kind) or []:
                if c not in cmds:
                    cmds.append(c)
        # Junos/NX-OS: memória vem do mesmo comando da CPU
        if "memory" in (cfg.get("checks") or CHECKS) and not table.get("memory"):
            for c in table.get("cpu") or []:
                if c not in cmds:
                    cmds.append(c)
        return cmds

    def is_optional(self, command: str) -> bool:
        # log grande ou RE lenta: sem os logs, CPU, disco e alarmes continuam valendo
        return kinds_of(command) == {"logs"}

    def permission_hint(self, device: Device, command: str) -> str:
        if device.platform == "juniper" and kinds_of(command) == {"logs"}:
            return _(" — no Junos, a classe read-only não lê logs: use uma classe com allow-commands \"show log\" "
                     "(README, seção 12)")
        return ""

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        res: list[Resource] = []
        logs: list[LogEntry] = []
        alarms: list[Alarm] = []
        notes: list[tuple[Severity, str, str]] = []
        unparsed: dict[str, str] = {}
        kinds_seen: set[str] = set()
        now = datetime.now()
        for cmd, out in outputs.items():
            kinds = kinds_of(cmd)
            kinds_seen |= kinds
            err = command_error(out)
            if err:
                notes.append((Severity.INFO, cmd, _("comando não suportado nesta versão ({err}); ajuste modules.system.commands.{platform}", err=err, platform=device.platform)))
                continue
            got = 0
            if "cpu" in kinds:
                r = parse_cpu(device.platform, out)
                res += r
                got += len(r)
            if "memory" in kinds:
                r = parse_memory(device.platform, out)
                res += r
                got += len(r)
            if "disk" in kinds:
                r = parse_disk(device.platform, out, self._mounts)
                res += r
                got += len(r)
            if "logs" in kinds:
                e = parse_logs(device.platform, out, now, self._max_lines)
                logs += e
                got += len(e) or (0 if out.strip() else 1)
            if "alarms" in kinds:
                a, ok = parse_alarms(out)
                alarms += a
                got += len(a) or int(ok or not out.strip())
            if not got and out.strip():
                notes.append((Severity.WARNING, cmd, _("saída não reconhecida — nada foi interpretado; a saída bruta está anexada no equipamento")))
                unparsed[cmd] = unparsed_excerpt(out)
        return {"resources": res, "logs": logs, "alarms": alarms, "notes": notes, "unparsed": unparsed,
                "kinds": sorted(kinds_seen)}

    _mounts: list[str] | None = None
    _max_lines: int = 300

    # ------------------------------------------------------------------ regras
    @staticmethod
    def _eval_peak(r: Resource, cfg: dict[str, Any]) -> None:
        """Pico de CPU (Huawei "Max"): pesa pela idade, medida no relógio do próprio equipamento."""
        limit = cfg.get("cpu_peak_threshold")
        limit = float(cfg["cpu_critical"] if limit in (None, "") else limit)
        crit_h, warn_h = float(cfg["cpu_peak_critical_hours"]), float(cfg["cpu_peak_warning_hours"])
        when = ""
        if r.peak_time:
            ref = r.ref_time or datetime.now()
            age = max((ref - r.peak_time).total_seconds(), 0) / 3600
            h, m = int(age), int(round((age - int(age)) * 60))
            if m == 60:
                h, m = h + 1, 0
            r.peak_age = f"{h // 24}d{h % 24:02d}h" if h >= 48 else f"{h}h{m:02d}"
            when = _(" em {peak_time} (há {peak_age}, relógio do equipamento)", peak_time=mdt(r.peak_time, "datetime_short"), peak_age=r.peak_age)
        if r.peak_pct < limit:
            return
        msg = _("pico de {pct:.0f}%{when} ≥ {limit:.0f}%", pct=r.peak_pct, when=when, limit=limit)
        if not r.peak_time:
            r.flag(Severity.INFO, msg + _(" — o equipamento não informou o horário do pico"))
        elif age <= crit_h:
            r.flag(Severity.CRITICAL, msg + _(" — nas últimas {crit_h:g}h", crit_h=crit_h))
        elif age <= warn_h:
            r.flag(Severity.WARNING, msg + _(" — nas últimas {warn_h:g}h", warn_h=warn_h))
        else:
            r.flag(Severity.INFO, msg + _(" — há mais de {warn_h:g}h", warn_h=warn_h))

    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        cfg = self.config_for(device, settings)
        f: list[Finding] = []

        def add(sev: Severity, subject: str, msg: str) -> None:
            f.append(Finding(sev, device.name, subject, msg))

        for sev, cmd, msg in data.get("notes", []):
            add(sev, cmd, msg)

        # Recursos
        for r in data["resources"]:
            warn, crit = float(cfg[f"{r.kind}_warning"]), float(cfg[f"{r.kind}_critical"])
            label = _(KIND_LABEL[r.kind]) + ("" if r.component in ("CPU", "Sistema") else f" {r.component}")
            if r.used_pct >= crit:
                r.flag(Severity.CRITICAL, _("{used_pct:.0f}% ≥ limite crítico {crit:.0f}%", used_pct=r.used_pct, crit=crit))
            elif r.used_pct >= warn:
                r.flag(Severity.WARNING, _("{used_pct:.0f}% ≥ limite de alerta {warn:.0f}%", used_pct=r.used_pct, warn=warn))
            if r.kind == "cpu" and r.peak_pct is not None:
                self._eval_peak(r, cfg)
            r.high = r.used_pct >= warn
            if r.kind == "cpu" and r.top and r.high:
                # CPU alta agora: diz quem está consumindo (o pico antigo não tem como, a tabela é do momento)
                top = " · ".join(f"{n} {p:.0f}%" for n, p in r.top)
                r.issues = [(s, m + (_(" — maiores consumidores agora: {top}", top=top)
                                     if m.startswith(f"{r.used_pct:.0f}%") else "")) for s, m in r.issues]
            for sev, msg in r.issues:
                add(sev, label, msg)

        # Logs dentro da janela
        logs: list[LogEntry] = data["logs"]
        ignore = [re.compile(p, re.I) for p in cfg.get("log_ignore") or []]
        stamps = [e.timestamp for e in logs if e.timestamp]
        ref = datetime.now()
        if stamps and (cfg.get("log_reference") == "latest" or max(stamps) > ref):
            ref = max(stamps)
        start = ref - timedelta(hours=float(cfg["log_window_hours"]))
        window = [e for e in logs if (e.timestamp is None or e.timestamp >= start)
                  and not any(p.search(e.raw) for p in ignore)]
        data["log_window"] = window
        data["log_window_start"], data["log_window_end"] = start, ref
        data["log_counts"] = dict(Counter(e.severity for e in window if e.severity is not None))
        data["log_top"] = summarize_tags([e for e in window if e.severity is not None and e.severity <= 4])
        hours = f"{float(cfg['log_window_hours']):g}h"

        crit = [e for e in window if e.severity is not None and e.severity <= 2]
        for tag, items in _group(crit).items():
            last = items[-1]
            kind = _(" (palavra-chave)") if last.heuristic else ""
            add(Severity.CRITICAL, f"Log {tag}",
                _("{n} evento(s) {sev_name}{kind} em {hours}; último {last}: {text_}", n=len(items), sev_name=last.sev_name, kind=kind, hours=hours, last=_hm(last), text_=last.text[:180]))

        errors = [e for e in window if e.severity == 3]
        if len(errors) >= int(cfg["log_error_threshold"]):
            top = ", ".join(f"{t} ({len(v)})" for t, v in
                            sorted(_group(errors).items(), key=lambda kv: -len(kv[1]))[:3])
            add(Severity.WARNING, "Log", _("{n} eventos de erro em {hours} (limite {log_error_threshold}); principais: {top}", n=len(errors), hours=hours, log_error_threshold=cfg['log_error_threshold'], top=top))

        crit_ids = {id(e) for e in crit}
        hw = [e for e in window if e.severity is not None and e.severity <= 4 and id(e) not in crit_ids
              and _HW.search(f"{e.tag} {e.text}")]
        for tag, items in _group(hw).items():
            last = items[-1]
            add(Severity.WARNING, f"Hardware {tag}",
                _("{n} evento(s) de hardware em {hours}; último {last}: {text_}", n=len(items), hours=hours, last=_hm(last), text_=last.text[:180]))

        restarts = [e for e in window if _RESTART.search(e.raw)]
        if restarts:
            last = restarts[-1]
            add(Severity.WARNING, _("Reinício"), _("reinício/recarga registrado no log em {last}: {text_}", last=_hm(last), text_=last.text[:160]))

        # Alarmes ativos
        def pats(v: Any) -> list[re.Pattern[str]]:
            return [re.compile(re.escape(p) if not _is_regex(p) else p, re.I) for p in v or [] if str(p).strip()]
        # global (settings.yaml) + do equipamento (inventário: vars.system.alarm_ignore substitui a lista no merge)
        glob = module_settings(settings, self.name, self.default_settings).get("alarm_ignore")
        a_ignore = pats(cfg.get("alarm_ignore")) + pats(glob)
        a_expected = pats(cfg.get("expected_alarms"))
        ref = datetime.now()
        new_h = float(cfg.get("alarm_new_hours", 24))
        for a in data["alarms"]:
            text = f"{a.raw}\n{a.description}"
            a.ignored = any(p.search(text) for p in a_ignore)
            a.expected = not a.ignored and any(p.search(text) for p in a_expected)
            if a.since:
                a.age_days = max(0.0, (ref - a.since).total_seconds() / 86400)
            if a.ignored or a.expected:
                continue
            age = ""
            if a.age_days is not None:
                age = (_(" — NOVO (menos de {h} h)", h=f"{new_h:g}") if a.age_days * 24 < new_h
                       else _(" — ativo há {age_days} dia(s), desde {since}", age_days=int(a.age_days), since=mdt(a.since, "date")))
            add(a.level, _("Alarme {sev}", sev=a.severity_text), a.description[:200] + age)
        return f

    # ------------------------------------------------------------------ resumo
    def summarize(self, run: RunResult) -> dict[str, Any]:
        def top(kind: str):
            best = None
            for r in run.results:
                for x in r.data.get("resources", []):
                    if x.kind == kind and (best is None or x.used_pct > best[0]):
                        best = (x.used_pct, r.device.name, x.component)
            return best

        findings = run.findings
        window = [e for r in run.results for e in r.data.get("log_window", [])]
        alarms = [a for r in run.results for a in r.data.get("alarms", []) if not a.ignored and not a.expected]
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "cpu_max": top("cpu"), "memory_max": top("memory"), "disk_max": top("disk"),
            "log_events": len(window),
            "log_critical": sum(1 for e in window if e.severity is not None and e.severity <= 2),
            "log_errors": sum(1 for e in window if e.severity == 3),
            "alarms_active": len(alarms),
            "alarms_critical": sum(1 for a in alarms if a.level == Severity.CRITICAL),
            "critical": sum(1 for x in findings if x.severity == Severity.CRITICAL),
            "warning": sum(1 for x in findings if x.severity == Severity.WARNING),
        }

    def metrics(self, result) -> dict[str, float]:
        """Maior uso de CPU, memória e disco do equipamento (tendência no relatório executivo)."""
        out: dict[str, Any] = {}
        for x in result.data.get("resources", []):
            if x.used_pct > out.get(x.kind, -1):
                out[x.kind] = x.used_pct
            if x.kind == "cpu" and x.peak_pct is not None and x.peak_time is not None:
                out["cpu_peak"] = (x.peak_pct, x.peak_time.isoformat(timespec="seconds"))   # pico (Huawei "Max")
            if x.kind == "cpu" and x.top and x.high:
                out["cpu_top"] = list(x.top)          # maiores consumidores, só com CPU alta
        return out

    def report_context(self, settings: dict[str, Any]) -> dict[str, Any]:
        return {"thresholds": module_settings(settings, self.name, self.default_settings)}

    def summary_line(self, s: dict[str, Any]) -> str:
        def fmt(v):
            return f"{v[0]:.0f}% ({v[1]})" if v else "—"
        return (_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis) · CPU máx {cpu_max} · memória máx {memory_max} · disco máx {disk_max} · {alarms_active} alarmes · {critical} críticos · {warning} alertas", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable'], cpu_max=fmt(s['cpu_max']), memory_max=fmt(s['memory_max']), disk_max=fmt(s['disk_max']), alarms_active=s['alarms_active'], critical=s['critical'], warning=s['warning']))

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.system") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("CORE-HW-01", "10.255.0.1", "huawei", series="ne", site="Matriz", role="core", tags=["core"]),
            Device("AGG-HW-S-01", "10.255.1.1", "huawei", series="s", site="Matriz", role="agregacao",
                   tags=["agregacao"], vars={"system": {"cpu_warning": 60}}),
            Device("CORE-JN-01", "10.255.0.11", "juniper", series="mx", site="Matriz", role="core", tags=["core"]),
            Device("PE-XR-01", "10.255.0.31", "cisco_xr", site="Filial Sul", role="pe", tags=["pe"]),
            Device("PE-CSC-01", "10.255.0.21", "cisco_xe", site="Filial Norte", role="pe", tags=["pe"]),
            Device("DC-NX-01", "10.255.2.1", "cisco_nxos", site="Datacenter", role="dc", tags=["dc"]),
            Device("OLT-DM-01", "10.255.3.1", "datacom", site="Filial Norte", role="acesso", tags=["acesso"]),
            Device("AGG-DM-02", "10.255.3.2", "datacom", site="Filial Sul", role="acesso", tags=["acesso"]),
        ]
        outputs = {
            "CORE-HW-01": {"display cpu-usage": read("huawei_ne_v8_cpu.txt"),
                           "display memory-usage": read("huawei_memory.txt"),
                           "dir": read("huawei_dir.txt"), "display logbuffer": read("huawei_logbuffer.txt"),
                           "display alarm active": read("huawei_alarm.txt")},
            "AGG-HW-S-01": {"display cpu-usage": read("huawei_s_cpu.txt"),
                            "display memory-usage": read("huawei_s_memory.txt"),
                            "dir": read("huawei_s_dir.txt"), "display logbuffer": read("huawei_s_logbuffer.txt"),
                            "display alarm active": "Info: No alarm.\n"},
            "CORE-JN-01": {"show chassis routing-engine | display xml": read("juniper_re.xml"),
                           "show system storage | display xml": read("juniper_storage.xml"),
                           "show log messages | last 300 | no-more": read("juniper_messages.txt"),
                           "show system alarms": read("juniper_system_alarms.txt"),
                           "show chassis alarms": read("juniper_chassis_alarms.txt")},
            "PE-XR-01": {"show processes cpu | include CPU utilization": read("cisco_xr_cpu.txt"),
                         "show memory summary": read("cisco_xr_memory.txt"),
                         "show filesystem": read("cisco_xr_filesystem.txt"),
                         "show logging last 300": read("cisco_xr_logging.txt"),
                         "show alarms brief system active": read("cisco_xr_alarms.txt")},
            "PE-CSC-01": {"show processes cpu | include CPU utilization": read("cisco_xe_cpu.txt"),
                          "show processes memory | include Processor": read("cisco_xe_memory.txt"),
                          "show file systems": read("cisco_xe_filesystems.txt"),
                          "show logging": read("cisco_xe_logging.txt"),
                          "show facility-alarm status": read("cisco_xe_alarms.txt")},
            "DC-NX-01": {"show system resources": read("nxos_resources.txt"),
                         "dir bootflash:": read("nxos_dir.txt"),
                         "show logging last 300": read("nxos_logging.txt")},
            "OLT-DM-01": {"show system cpu": read("datacom_cpu.txt"),
                          "show system memory": read("datacom_memory.txt"),
                          "show log | nomore": read("datacom_log.txt")},
        }
        return devices, outputs, {"AGG-DM-02"}


def _group(entries: list[LogEntry]) -> dict[str, list[LogEntry]]:
    out: dict[str, list[LogEntry]] = {}
    for e in entries:
        out.setdefault(e.tag or e.text[:40], []).append(e)
    return out


def _hm(e: LogEntry) -> str:
    return mdt(e.timestamp, "datetime_short") if e.timestamp else "—"


def _is_regex(p: str) -> bool:
    return any(ch in p for ch in "^$[]()|*+?\\")


__all__ = ["SystemHealthModule", "SEV_NAMES"]
