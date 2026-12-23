"""Módulo CGNAT Health: equipamentos de CGNAT dedicados — A10 Thunder CGN, Juniper SRX, Hillstone e F5 BIG-IP.

Cobre NAT dinâmico (PAT/NAPT e PBA, bloco de portas sob demanda) e NAT fixo (determinístico / Fixed-NAT /
estático, bloco pré-calculado por assinante):
- pools: uso de IPs públicos e de portas (ou blocos) — alarma no NAT dinâmico;
- contadores: falhas de tradução, assinantes no limite de portas e uso do pool reserva, pelo aumento desde
  a execução anterior (no NAT fixo, falta de porta = assinante estourando o próprio bloco);
- sessões em uso × máximo e falhas de criação de sessão;
- alta disponibilidade (VRRP-A, chassis cluster, HA group, failover).
CGNAT em placa de roteador (Huawei CGN/VSU, Juniper MX MS-MPC/SPC3) fica no módulo bng.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from importlib import resources
from typing import Any

from ...core.connection import split_partition
from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import deep_merge, module_settings
from ...core.utils import unparsed_excerpt
from ..base import BaseModule
from ..bng.parsers import command_error
from .parsers import (DYNAMIC, FIXED, HA_OK, CgnPool, Counter, HaGroup, Sessions, a10_counters, a10_fixed_in_use,
                      SESSIONS, a10_active_users, a10_fixed_nat_config, a10_ha, a10_partitions, a10_port_stats, a10_pools, fail_pct, a10_sessions, f5_failure_causes, f5_ha, f5_pool_config, f5_pools,
                      hillstone_ha, hillstone_pools, hillstone_sessions, srx_ha, srx_pools, srx_rule_failures,
                      srx_sessions)
from ...core import i18n
from ...core.i18n import N_, msg as _, object_name

CHECKS = ("pools", "counters", "sessions", "ha", "config")

# Comandos por plataforma e tipo de dado. ⚠ formatos ainda não validados em equipamento real.
PROFILES: dict[str, dict[str, list[str]]] = {
    "a10": {"pools": ["show cgnv6 nat pool statistics"],
            "counters": ["show cgnv6 lsn statistics", "show cgnv6 fixed-nat statistics"],
            "sessions": ["show session brief"],
            "ha": ["show vrrp-a"],
            # configuração do NAT fixo: faixas inside/NAT e portas por assinante ⚠
            "config": ["show running-config | include fixed-nat"]},
    "juniper": {"pools": ["show security nat source pool all"],
                "counters": ["show security nat source rule all"],
                "sessions": ["show security flow session summary"],
                "ha": ["show chassis cluster status"]},
    "hillstone": {"pools": ["show snat resource"],
                  "sessions": ["show session generic"],
                  "ha": ["show ha group 0"]},
    "f5": {"pools": ["show ltm lsn-pool raw", "show running-config ltm lsn-pool one-line"],
           "counters": ["show ltm lsn-pool failure-cause"],
           "ha": ["show sys failover"]},
}
# A10: partições L3V — lista no shared e, numa 2ª rodada, as mesmas verificações dentro de cada partição
A10_PARTITIONS_CMD = "show partition"
# plataformas que mostram o estado do par de HA (sem par = sem redundância)
HA_WITH_PEER = {"a10", "juniper", "hillstone"}


class CgnatHealthModule(BaseModule):
    name = "cgnat"
    title = "CGNAT Health Check"
    description = N_("CGNAT dedicado (A10, Juniper SRX, Hillstone, F5): pools, portas, falhas de tradução, NAT dinâmico e fixo, HA")
    template = "cgnat_health.html"
    platforms = frozenset({"a10", "juniper", "hillstone", "f5"})
    default_settings: dict[str, Any] = {
        "checks": list(CHECKS),
        "pool_ports_warning": 80, "pool_ports_critical": 90,   # NAT dinâmico: uso de portas/blocos do pool (%)
        "pool_ips_warning": 90, "pool_ips_critical": 100,      # NAT dinâmico sem dado de portas: uso de IPs (%)
        "sessions_warning": 80, "sessions_critical": 90,       # sessões em uso × máximo (%)
        # contadores: aumento desde a execução anterior
        "failures_warning": 1, "failures_critical": 1000,      # falhas de tradução / porta indisponível
        "limit_warning": 100, "limit_critical": 5000,          # assinantes no limite de portas (quota)
        "reserve_warning": 1,                                  # traduções no pool reserva (NAT fixo)
        "ports_per_ip": 64512,                                 # A10: portas por IP público (1024-65535)
        "ignore_pools": [],                                    # regex de pools ignorados
        "commands": {},                                        # comandos por plataforma: {a10: {pools: [...]}}
        # A10: alarme de falha de porta pela % dos pedidos que falharam (no período; na 1ª execução, o acumulado).
        # Acima do limite = CRÍTICO; nesses protocolos o aumento absoluto do contador deixa de alarmar.
        "port_fail_pct_critical": 15,
        "port_fail_protocols": ["TCP", "UDP"],
        # A10: verifica também dentro das partições L3V (`show partition` + `active-partition NOME`)
        "partitions": True,
        "partition_include": [],                               # regex: só estas partições (vazio = todas)
        "partition_exclude": [],                               # regex: partições ignoradas
        "max_partitions": 32,
    }

    def supports(self, device: Device) -> bool:
        """A10, Hillstone e F5 sempre; Juniper só a série srx (MX com CGNAT fica no módulo bng)."""
        if device.platform == "juniper":
            return device.series == "srx"
        return device.platform in self.platforms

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
        return deep_merge(cfg, device.vars.get("cgnat") or {})

    def _table(self, device: Device, cfg: dict[str, Any]) -> dict[str, list[str]]:
        base = dict(PROFILES.get(device.platform, {}))
        base.update((cfg.get("commands") or {}).get(device.platform) or {})
        checks = set(cfg.get("checks") or CHECKS)
        return {k: v for k, v in base.items() if k in checks}

    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = self.config_for(device, settings)
        cmds = list(dict.fromkeys(c for cmds in self._table(device, cfg).values() for c in cmds or []))
        if device.platform == "a10" and cfg.get("partitions", True) and cmds:
            cmds.append(A10_PARTITIONS_CMD)
        return cmds

    def followup_commands(self, device: Device, outputs: dict[str, str], settings: dict[str, Any]) -> list[str]:
        """A10: repete as verificações dentro de cada partição listada (comando "[partition P] show ...")."""
        if device.platform != "a10" or A10_PARTITIONS_CMD not in outputs:
            return []
        cfg = self.config_for(device, settings)
        if not cfg.get("partitions", True):
            return []
        names = self._partitions(outputs[A10_PARTITIONS_CMD], cfg)
        base = [c for cmds in self._table(device, cfg).values() for c in cmds or []]
        return [f"[partition {p}] {c}" for p in names for c in dict.fromkeys(base)]

    @staticmethod
    def _partitions(text: str, cfg: dict[str, Any]) -> list[str]:
        inc = [re.compile(x) for x in cfg.get("partition_include") or []]
        exc = [re.compile(x) for x in cfg.get("partition_exclude") or []]
        names = [n for n in a10_partitions(text) if (not inc or any(r.search(n) for r in inc))
                 and not any(r.search(n) for r in exc)]
        return names[:int(cfg.get("max_partitions") or 32)]

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        """Shared + partições (A10): cada partição é interpretada à parte e entra com o nome prefixado
        ("PART/pool", "HA PART/grupo"); sessões ficam por partição."""
        groups: dict[str, dict[str, str]] = {}
        plist = outputs.get(A10_PARTITIONS_CMD)
        for cmd, out in outputs.items():
            if cmd == A10_PARTITIONS_CMD:
                continue
            part, inner = split_partition(cmd)
            groups.setdefault(part or "", {})[inner] = out
        data = self._parse_one(device, groups.pop("", {}))
        data["partitions"] = []
        data["partition_sessions"] = {}
        if plist is not None and device.platform == "a10":
            listed = a10_partitions(plist)
            if command_error(plist):
                data["notes"].append((Severity.INFO, A10_PARTITIONS_CMD, _("lista de partições não disponível (sem partições L3V ou sem permissão)")))
            elif not listed and plist.strip() and not re.search(r"\b0\b|no partition", plist, re.I):
                data["notes"].append((Severity.WARNING, A10_PARTITIONS_CMD, _("saída não reconhecida — nenhuma partição interpretada; a saída bruta está anexada abaixo")))
                data["unparsed"][A10_PARTITIONS_CMD] = unparsed_excerpt(plist)
        for part, outs in groups.items():
            sub = self._parse_one(device, outs)
            for p in sub["pools"]:
                p.name = f"{part}/{p.name}"
            for ct in sub["counters"]:
                ct.key = f"{part}|{ct.key}"
                ct.pool = f"{part}/{ct.pool}" if ct.pool else f"{part}"
            for g in sub["ha"]:
                g.name = f"{part}/{g.name}"
            failed = next((o for o in outs.values() if o.startswith("% ") and i18n.has_text(o[:120], N_("não foi possível entrar"))), None)
            if failed:
                data["notes"].append((Severity.WARNING, _("Partição {part}", part=part), failed[2:]))
            data["notes"] += [(sev, f"[partition {part}] {cmd}", msg) for sev, cmd, msg in sub["notes"]
                              if not failed or not msg.startswith(_("comando não aceito"))]
            data["unparsed"].update({f"[partition {part}] {k}": v for k, v in sub["unparsed"].items()})
            data["port_stats"].update({f"{part}/{k}": v for k, v in sub["port_stats"].items()})
            for r in sub["fixed_rules"]:
                r.inside = f"{part}: {r.inside}"
            data["fixed_rules"] += sub["fixed_rules"]
            if sub["fixed_active_users"] is not None:
                data["fixed_active_users"] = (data["fixed_active_users"] or 0) + sub["fixed_active_users"]
            data["pools"] += sub["pools"]
            data["counters"] += sub["counters"]
            data["ha"] += sub["ha"]
            data["fixed_in_use"] = (data["fixed_in_use"] or 0) + sub["fixed_in_use"] \
                if sub["fixed_in_use"] is not None else data["fixed_in_use"]
            if sub["sessions"] is not None:
                data["partition_sessions"][part] = sub["sessions"]
            data["partitions"].append({"name": part, "pools": len(sub["pools"]), "error": bool(failed),
                                       "sessions": sub["sessions"], "pool_objs": sub["pools"], "ha_objs": sub["ha"]})
        data["kinds"] = sorted({p.nat for p in data["pools"]} | {c.nat for c in data["counters"]})
        data["port_rows"] = port_rows(data["port_stats"])
        return data

    def _parse_one(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        data: dict[str, Any] = {"pools": [], "counters": [], "sessions": None, "ha": [], "notes": [],
                                "unparsed": {}, "fixed_in_use": None, "causes": {}, "port_stats": {},
                                "fixed_rules": [], "fixed_active_users": None}
        plat = device.platform
        f5cfg: dict[str, dict[str, Any]] = {}

        def unparsed(cmd: str, out: str, what: str) -> None:
            data["notes"].append((Severity.WARNING, cmd, _("saída não reconhecida — {what}; a saída bruta está anexada abaixo", what=what)))
            data["unparsed"][cmd] = unparsed_excerpt(out)

        for cmd, out in outputs.items():
            c = cmd.lower()
            if command_error(out):
                # comando inexistente: em A10 sem Fixed-NAT licenciado, `show cgnv6 fixed-nat` falha — normal
                if re.search(r"authori[sz]ation failed", out, re.I):
                    data["notes"].append((Severity.WARNING, cmd, _("comando não autorizado (TACACS) — libere os comandos show para o usuário do toolkit")))
                    continue
                what = _("NAT fixo não configurado") if "fixed-nat" in c else _("comando não aceito pelo equipamento")
                data["notes"].append((Severity.INFO, cmd, what))
                continue
            if not out.strip():
                continue
            if plat == "a10":
                if "running-config" in c:
                    data["fixed_rules"] = a10_fixed_nat_config(out)
                    if not data["fixed_rules"] and "fixed-nat" in out:
                        unparsed(cmd, out, _("nenhuma regra cgnv6 fixed-nat interpretada"))
                elif "nat pool" in c:
                    got = a10_pools(out)
                    data["pools"] += got
                    if not got and re.search(r"no nat pool configured", out, re.I):
                        # só NAT fixo (Fixed-NAT): sem pool de NAT dinâmico — normal
                        data["notes"].append((Severity.INFO, cmd, _("nenhum pool de NAT dinâmico (LSN) configurado")))
                    elif not got:
                        unparsed(cmd, out, _("nenhum pool interpretado"))
                elif "fixed-nat" in c:
                    data["counters"] += a10_counters(out, FIXED)
                    data["fixed_in_use"] = a10_fixed_in_use(out)
                    data["fixed_active_users"] = a10_active_users(out)
                    if a10_port_stats(out):
                        data["port_stats"][FIXED] = a10_port_stats(out)
                elif "lsn" in c:
                    got = a10_counters(out, DYNAMIC)
                    data["counters"] += got
                    ps = a10_port_stats(out)
                    if ps and any(v["allocated"] or v["unavailable"] for v in ps.values()):
                        data["port_stats"][DYNAMIC] = ps          # LSN zerado (só NAT fixo) fica de fora
                    if not got:
                        unparsed(cmd, out, _("nenhum contador de falha encontrado"))
                elif "session" in c:
                    data["sessions"] = a10_sessions(out) or data["sessions"]
                elif "vrrp" in c:
                    data["ha"] += a10_ha(out)
                    if re.search(r"vrrp-a not enabled", out, re.I):
                        data["notes"].append((Severity.INFO, cmd, _("VRRP-A não habilitado — equipamento sem par de HA")))
            elif plat == "juniper":
                if "source pool" in c:
                    got = srx_pools(out)
                    data["pools"] += got
                    if not got and "pool name" not in out.lower():
                        unparsed(cmd, out, _("nenhum pool interpretado"))
                elif "source rule" in c:
                    data["counters"] += srx_rule_failures(out)
                elif "session" in c:
                    data["sessions"] = srx_sessions(out) or data["sessions"]
                elif "cluster" in c:
                    data["ha"] += srx_ha(out)
            elif plat == "hillstone":
                if "snat" in c:
                    got = hillstone_pools(out)
                    data["pools"] += got
                    if not got:
                        unparsed(cmd, out, _("nenhuma regra SNAT interpretada"))
                elif "session" in c:
                    data["sessions"] = hillstone_sessions(out) or data["sessions"]
                elif "ha " in c + " ":
                    data["ha"] += hillstone_ha(out)
            elif plat == "f5":
                if "running-config" in c:
                    f5cfg = f5_pool_config(out)
                elif "failure-cause" in c:
                    data["causes"] = f5_failure_causes(out)
                elif "lsn-pool" in c:
                    pools, counters = f5_pools(out)
                    data["pools"] += pools
                    data["counters"] += counters
                    if not pools:
                        unparsed(cmd, out, _("nenhum pool LSN interpretado"))
                elif "failover" in c:
                    data["ha"] += f5_ha(out)
        if plat == "f5":
            _merge_f5(data, f5cfg)
        # contador sem pool, mas o pool é de NAT fixo (SRX determinístico): herda o tipo
        kind_of = {p.name: p.nat for p in data["pools"]}
        for ct in data["counters"]:
            if ct.pool in kind_of:
                ct.nat = kind_of[ct.pool]
        data["kinds"] = sorted({p.nat for p in data["pools"]} | {c.nat for c in data["counters"]})
        return data

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        import re
        cfg = self.config_for(device, settings)
        out: list[Finding] = []

        def add(sev: Severity, subject: str, msg: str) -> None:
            out.append(Finding(sev, device.name, subject, msg))

        for sev, cmd, msg in data.get("notes", []):
            if sev >= Severity.WARNING:
                add(sev, cmd, msg)
        ign = [re.compile(p) for p in cfg.get("ignore_pools") or []]
        data["pools"] = [p for p in data["pools"] if not any(r.search(p.name) for r in ign)]
        pw, pc = float(cfg["pool_ports_warning"]), float(cfg["pool_ports_critical"])
        iw, ic = float(cfg["pool_ips_warning"]), float(cfg["pool_ips_critical"])
        for p in data["pools"]:
            unit = _("blocos") if p.mode == "PBA" and device.platform == "f5" else _("portas")
            if p.nat == FIXED:
                # NAT fixo: os IPs/blocos são pré-distribuídos; o que importa são os contadores (assinante
                # estourando o próprio bloco e uso do pool reserva), avaliados entre execuções
                p.flag(Severity.INFO, _("NAT fixo — avaliado pelos contadores (bloco estourado, pool reserva)"))
                continue
            u = p.port_pct
            if u is not None:
                if u >= pc:
                    p.flag(Severity.CRITICAL, _("{u:.0f}% das {unit} em uso (≥ {pool_ports_critical}%) — novas traduções começam a falhar", u=u, unit=unit, pool_ports_critical=cfg['pool_ports_critical']))
                elif u >= pw:
                    p.flag(Severity.WARNING, _("{u:.0f}% das {unit} em uso (≥ {pool_ports_warning}%)", u=u, unit=unit, pool_ports_warning=cfg['pool_ports_warning']))
            elif p.ip_pct is not None:
                if p.ip_pct >= ic:
                    p.flag(Severity.CRITICAL, _("todos os IPs do pool em uso ({ips_used}/{ips_total})", ips_used=p.ips_used, ips_total=p.ips_total))
                elif p.ip_pct >= iw:
                    p.flag(Severity.WARNING, _("{ip_pct:.0f}% dos IPs em uso ({ips_used}/{ips_total})", ip_pct=p.ip_pct, ips_used=p.ips_used, ips_total=p.ips_total))
            for sev, msg in p.issues:
                if sev >= Severity.WARNING:
                    add(sev, object_name(f"Pool {p.name}"), msg)
        # contadores instantâneos (gauge): avaliados agora, sem depender da execução anterior
        for ct in data["counters"]:
            if ct.gauge and ct.kind == "limite" and ct.value:
                sev = (Severity.CRITICAL if ct.value >= int(cfg["limit_critical"]) else
                       Severity.WARNING if ct.value >= int(cfg["limit_warning"]) else Severity.INFO)
                ct.flag(sev, _("{value} assinante(s) usando o máximo de portas/blocos agora", value=ct.value))
                if sev >= Severity.WARNING:
                    add(sev, _subject(ct), ct.issues[-1][1])
        s: Sessions | None = data.get("sessions")
        if s is not None and s.pct is not None:
            if s.pct >= float(cfg["sessions_critical"]):
                add(Severity.CRITICAL, _("Sessões"), _("{pct:.0f}% da tabela de sessões em uso ({active:,}/{maximum:,})", pct=s.pct, active=s.active, maximum=s.maximum).replace(",", "."))
            elif s.pct >= float(cfg["sessions_warning"]):
                add(Severity.WARNING, _("Sessões"), _("{pct:.0f}% da tabela de sessões em uso ({active:,}/{maximum:,})", pct=s.pct, active=s.active, maximum=s.maximum).replace(",", "."))
        ppi = int(cfg.get("ports_per_ip") or 64512)
        for r in data.get("fixed_rules") or []:
            if not r.configured_ppu and r.inside_ips and r.nat_ips:
                r.ports_per_user = (ppi * r.nat_ips) // r.inside_ips
        data["ppu_whatif"] = ppu_whatif(data.get("fixed_rules") or [], data.get("fixed_active_users"), ppi)
        for part, ps in (data.get("partition_sessions") or {}).items():
            if ps.pct is None:
                continue
            lim = ("sessions_critical", Severity.CRITICAL) if ps.pct >= float(cfg["sessions_critical"]) else \
                  ("sessions_warning", Severity.WARNING) if ps.pct >= float(cfg["sessions_warning"]) else (None, None)
            if lim[0]:
                add(lim[1], _("Sessões {part}", part=part), _("{pct:.0f}% da tabela de sessões da partição em uso ({active:,}/{maximum:,})", pct=ps.pct, active=ps.active, maximum=ps.maximum).replace(",", "."))
        for g in data["ha"]:
            if g.local and g.local not in HA_OK:
                g.flag(Severity.CRITICAL, _("estado {local} — este equipamento não está ativo nem em standby", local=g.local))
            if g.peer and g.peer not in HA_OK:
                g.flag(Severity.CRITICAL, _("par em estado {peer} — sem redundância", peer=g.peer))
            elif not g.peer and device.platform in HA_WITH_PEER:
                g.flag(Severity.WARNING, _("par de HA não aparece — CGNAT sem redundância"))
            if g.monitor:
                g.flag(Severity.WARNING, _("falha de monitoramento: {monitor}", monitor=g.monitor))
            for sev, msg in g.issues:
                add(sev, object_name(f"HA {g.name}"), msg)
        return out

    # ------------------------------------------------------------------ entre execuções
    def post_run(self, run: RunResult, settings: dict[str, Any], state: dict[str, Any] | None) -> None:
        store = state.setdefault("devices", {}) if state is not None else None
        for dr in run.results:
            if dr.error or not dr.data:
                continue
            cfg = self.config_for(dr.device, settings)
            prev = (store or {}).get(dr.device.name) or {}
            pc = prev.get("counters") or {}
            since = ""
            if prev.get("ts"):
                try:
                    since = _span((run.started_at - datetime.fromisoformat(prev["ts"])).total_seconds())
                except ValueError:
                    since = ""
            dr.data["since"] = since
            rows = dr.data.get("port_rows") or []
            pp = prev.get("ports") or {}
            for row in rows:
                old = (pp.get(row["scope"]) or {}).get(row["proto"])
                if old and row["allocated"] >= old[0] and row["unavailable"] >= old[1]:
                    row["d_alloc"], row["d_unavail"] = row["allocated"] - old[0], row["unavailable"] - old[1]
                    row["pct_interval"] = fail_pct(row["d_alloc"], row["d_unavail"])
            by_scope = {(r["scope"], r["proto"]): r for r in rows}
            thr = float(cfg.get("port_fail_pct_critical") or 15)
            protos = {str(p).upper() for p in cfg.get("port_fail_protocols") or []}
            pct_rule = set()                       # (escopo, protocolo) avaliados pela % — sem a regra absoluta
            for row in rows:
                if row["proto"].upper() not in protos:
                    continue
                pct = row["pct_interval"] if row["pct_interval"] is not None else row["pct_total"]
                if pct is None:
                    continue
                pct_rule.add((row["scope"], row["proto"]))
                row["alarm"] = pct > thr
                if pct > thr:
                    per = (_("no período{v}", v=f' ({since})' if since else '') if row["pct_interval"] is not None
                           else _("no acumulado (1ª leitura; o período vem na próxima)"))
                    why = (_("assinantes estourando o bloco fixo de portas — aumente as portas por assinante "
                             "(ports-per-user)") if row["scope"].endswith(FIXED) else
                           _("pool sem porta livre — aumente os IPs do pool ou reduza a quota por assinante"))
                    qty = (_(", {n} falhas", n=f"{row['d_unavail']:,}".replace(",", ".")) if row["d_unavail"]
                           else "")
                    msg = _("{pct:.1f}% dos pedidos de porta {proto} falharam {per} (limite {thr:g}%){qty} — {why}",
                            pct=pct, proto=row['proto'], per=per, thr=thr, qty=qty, why=why)
                    dr.findings.append(Finding(Severity.CRITICAL, dr.device.name,
                                               _("Falha de porta {proto} ({scope})", proto=row['proto'], scope=row['scope']), msg))
            for ct in dr.data.get("counters", []):
                if ct.gauge or ct.key not in pc:
                    continue
                p = int(pc[ct.key])
                ct.delta = ct.value - p if ct.value >= p else ct.value     # contador zerado → conta do zero
                if ct.delta <= 0:
                    continue
                sev, msg = _counter_rule(ct, cfg, since, dr.data.get("causes", {}).get(ct.pool))
                if sev is None:
                    continue
                pm = re.match(r"(TCP|UDP|ICMP) NAT Port Unavailable", ct.label, re.I)
                sq = re.match(r"(?:Data )?Sessions? User[- ]Quota Exceeded", ct.label, re.I)
                parts = ct.key.split("|")
                scope = f"{parts[0]}/{ct.nat}" if len(parts) > 2 else ct.nat
                if pm and (scope, pm[1].upper()) in pct_rule:
                    ct.flag(Severity.INFO, msg)    # avaliado pela % (port_fail_pct_critical)
                    continue
                if pm or sq:
                    row = by_scope.get((scope, pm[1].upper() if pm else SESSIONS))
                    if row and row.get("pct_interval") is not None:
                        what = _("dos pedidos de porta {pm}", pm=pm[1].upper()) if pm else _("das sessões novas (cota do assinante)")
                        msg += (_(" — {pct_interval:.1f}% {what} no período (acumulado {pct_total:.1f}%)", pct_interval=row['pct_interval'], what=what, pct_total=row['pct_total']))
                ct.flag(sev, msg)
                if sev >= Severity.WARNING:
                    dr.findings.append(Finding(sev, dr.device.name, _subject(ct), msg))
            s: Sessions | None = dr.data.get("sessions")
            if s is not None and s.failed is not None and prev.get("sessions_failed") is not None:
                d = s.failed - int(prev["sessions_failed"])
                s.previous = int(prev["sessions_failed"])
                if d > 0 and d >= int(cfg["failures_warning"]):
                    sev = Severity.CRITICAL if d >= int(cfg["failures_critical"]) else Severity.WARNING
                    dr.findings.append(Finding(sev, dr.device.name, _("Sessões"),
                                               _("{d} falha(s) ao criar sessão{v} — tabela cheia ou falta de recurso", d=d, v=_(" em {since}", since=since) if since else '')))
            ph = prev.get("ha") or {}
            for g in dr.data.get("ha", []):
                old = ph.get(g.name) or {}
                if old.get("local") and g.local and old["local"] != g.local:
                    msg = _("mudou de {old} para {new}{when} — houve failover", old=old['local'], new=g.local,
                            when=_(" em {since}", since=since) if since else "")
                    g.flag(Severity.WARNING, msg)
                    dr.findings.append(Finding(Severity.WARNING, dr.device.name, object_name(f"HA {g.name}"), msg))
                elif g.failovers is not None and old.get("failovers") is not None and g.failovers > old["failovers"]:
                    msg = _("{n} failover(s){when} (total {total})", n=g.failovers - old['failovers'],
                            when=_(" em {since}", since=since) if since else "", total=g.failovers)
                    g.flag(Severity.WARNING, msg)
                    dr.findings.append(Finding(Severity.WARNING, dr.device.name, object_name(f"HA {g.name}"), msg))
            if store is not None:
                store[dr.device.name] = {
                    "ts": run.started_at.isoformat(timespec="seconds"),
                    "counters": {c.key: c.value for c in dr.data.get("counters", []) if not c.gauge},
                    "sessions_failed": s.failed if s is not None else None,
                    "ports": {sc: {r["proto"]: [r["allocated"], r["unavailable"]] for r in rows if r["scope"] == sc}
                              for sc in {r["scope"] for r in rows}},
                    "ha": {g.name: {"local": g.local, "failovers": g.failovers} for g in dr.data.get("ha", [])},
                }

    def demo_state(self, now: datetime) -> dict[str, Any]:
        """Leitura anterior simulada (1 hora antes) para a demo mostrar as variações dos contadores."""
        ts = (now - timedelta(hours=1)).isoformat(timespec="seconds")
        devices, outputs, _unused = self.demo()
        state: dict[str, Any] = {"devices": {}}
        # quanto cada contador "andou" na última hora, por equipamento (o resto fica igual = sem variação)
        grew = {"CGN-A10-01": {"a10-lsn|tcp nat port unavailable": 640, "a10-lsn|tcp user quota exceeded": 1800,
                               "a10-fixed|tcp nat port unavailable": 95},
                "CGN-SRX-01": {"srx-rule|r-pba": 2210},
                "CGN-F5-01": {"f5|pool_cgnat_pba|port block allocation failures": 120,
                              "f5|pool_cgnat_det|backup member translations": 340}}
        for d in devices:
            if d.name not in outputs:
                continue
            data = self.parse(d, outputs[d.name])
            counters = {c.key: c.value - grew.get(d.name, {}).get(c.key, 0) for c in data["counters"] if not c.gauge}
            s = data.get("sessions")
            ha = {g.name: {"local": g.local, "failovers": g.failovers} for g in data["ha"]}
            if d.name == "CGN-SRX-01":
                ha["RG 1"]["failovers"] = 3                      # houve 1 failover no RG 1
            if d.name == "CGN-HS-01":
                ha["grupo 0"]["local"] = "backup"             # virou master desde a última execução
            state["devices"][d.name] = {"ts": ts, "counters": counters,
                                        "sessions_failed": (s.failed - 4) if s is not None and s.failed else None,
                                        "ha": ha}
        return state

    # ------------------------------------------------------------------ histórico, métricas, resumo
    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        return {f"ha|{g.name}": (f"HA {g.name}", g) for g in result.data.get("ha", [])}

    def metrics(self, result) -> dict[str, Any]:
        out: dict[str, Any] = {}
        pools: dict[str, list[Any]] = {}
        for p in result.data.get("pools") or []:
            if p.nat != DYNAMIC:
                continue
            if p.ports_total and p.ports_used is not None:
                pools[p.name] = [p.ports_used, p.ports_total, "CGNAT portas"]
            elif p.ips_total and p.ips_used is not None:
                pools[p.name] = [p.ips_used, p.ips_total, "CGNAT IPs"]
        if pools:
            out["pools"] = pools
        pf = {f"{r['scope']} {r['proto']}": r["pct_interval"] for r in result.data.get("port_rows") or []
              if r.get("pct_interval") is not None and (r["d_alloc"] + r["d_unavail"]) >= 1000}
        if pf:
            out["port_fail"] = pf
        s = result.data.get("sessions")
        parts = [ps.active for ps in (result.data.get("partition_sessions") or {}).values() if ps.active is not None]
        if (s is not None and s.active is not None) or parts:
            out["nat_sessions"] = (s.active or 0 if s is not None else 0) + sum(parts)   # shared + partições L3V
        return out

    def summarize(self, run: RunResult) -> dict[str, Any]:
        pools = [p for r in run.results for p in r.data.get("pools", [])]
        counters = [c for r in run.results for c in r.data.get("counters", [])]
        ha = [g for r in run.results for g in r.data.get("ha", [])]
        sess = [r.data.get("sessions") for r in run.results if r.data.get("sessions") is not None]
        sess += [ps for r in run.results for ps in (r.data.get("partition_sessions") or {}).values()]   # A10 L3V
        findings = run.findings
        dyn = [p for p in pools if p.nat == DYNAMIC]
        fix = [p for p in pools if p.nat == FIXED]
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "pools_dynamic": len(dyn),
            "pools_fixed": len(fix),
            "pools_bad": sum(1 for p in dyn if p.severity >= Severity.WARNING),
            "pool_max": max(((p.port_pct, p.name) for p in dyn if p.port_pct is not None), default=None),
            "fail_dynamic": sum(c.delta or 0 for c in counters if c.kind == "falha" and c.nat == DYNAMIC),
            "fail_fixed": sum(c.delta or 0 for c in counters if c.kind in ("falha", "limite") and c.nat == FIXED),
            "limit": sum(c.delta or 0 for c in counters if c.kind == "limite" and c.nat == DYNAMIC and not c.gauge)
                     + sum(c.value for c in counters if c.kind == "limite" and c.gauge),
            "reserve": sum(c.delta or 0 for c in counters if c.kind == "reserva"),
            "first_read": any(c.delta is None and not c.gauge for c in counters),
            "sessions": sum(s.active or 0 for s in sess),
            "ha_bad": sum(1 for g in ha if g.severity >= Severity.WARNING),
            "ha_total": len(ha),
            "critical": sum(1 for x in findings if x.severity == Severity.CRITICAL),
            "warning": sum(1 for x in findings if x.severity == Severity.WARNING),
        }

    def summary_line(self, s: dict[str, Any]) -> str:
        return (_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis) · pools dinâmicos {pools_bad}/{pools_dynamic} com problema · {pools_fixed} pools de NAT fixo · falhas: {fail_dynamic} (dinâmico), {fail_fixed} (fixo) · {sessions} sessões · HA {ha_bad}/{ha_total} com problema · {critical} críticos · {warning} alertas", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable'], pools_bad=s['pools_bad'], pools_dynamic=s['pools_dynamic'], pools_fixed=s['pools_fixed'], fail_dynamic=s['fail_dynamic'], fail_fixed=s['fail_fixed'], sessions=s['sessions'], ha_bad=s['ha_bad'], ha_total=s['ha_total'], critical=s['critical'], warning=s['warning']))

    def report_context(self, settings: dict[str, Any]) -> dict[str, Any]:
        return {"cfg": module_settings(settings, self.name, self.default_settings)}

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.cgnat") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("CGN-A10-01", "10.30.0.1", "a10", site="Datacenter", role="cgnat"),
            Device("CGN-A10-02", "10.30.0.2", "a10", site="Filial Norte", role="cgnat"),
            Device("CGN-SRX-01", "10.30.0.11", "juniper", series="srx", site="Datacenter", role="cgnat"),
            Device("CGN-HS-01", "10.30.0.21", "hillstone", site="Filial Sul", role="cgnat"),
            Device("CGN-F5-01", "10.30.0.31", "f5", site="Datacenter", role="cgnat"),
            Device("CGN-F5-02", "10.30.0.32", "f5", site="Filial Sul", role="cgnat"),
        ]
        a10_err = "              ^\n% Unrecognized command.\n"
        outputs = {
            "CGN-A10-01": {"show cgnv6 nat pool statistics": read("a10_nat_pool_statistics.txt"),
                           "show cgnv6 lsn statistics": read("a10_lsn_statistics.txt"),
                           "show cgnv6 fixed-nat statistics": read("a10_fixed_nat_statistics.txt"),
                           "show session brief": read("a10_session_brief.txt"),
                           "show vrrp-a": read("a10_vrrp_a.txt"),
                           "show running-config | include fixed-nat": read("a10_fixed_nat_config.txt"),
                           # partições L3V: cgn-res normal, cgn-corp com o pool quase cheio
                           A10_PARTITIONS_CMD: read("a10_show_partition.txt"),
                           **{f"[partition cgn-res] {c}": o for c, o in {
                               "show cgnv6 nat pool statistics": read("a10_nat_pool_statistics.txt")
                               .replace("pool-cgn-01", "pool-res-a").replace("pool-cgn-02", "pool-res-b"),
                               "show cgnv6 lsn statistics": read("a10_lsn_statistics.txt"),
                               "show cgnv6 fixed-nat statistics": a10_err,
                               "show session brief": read("a10_session_brief.txt"),
                               "show vrrp-a": read("a10_vrrp_a.txt"),
                               "show running-config | include fixed-nat": ""}.items()},
                           **{f"[partition cgn-corp] {c}": o for c, o in {
                               "show cgnv6 nat pool statistics": read("a10_partition_corp_pool_statistics.txt"),
                               "show cgnv6 lsn statistics": read("a10_lsn_statistics.txt"),
                               "show cgnv6 fixed-nat statistics": a10_err,
                               "show session brief": read("a10_session_brief.txt"),
                               "show vrrp-a": read("a10_vrrp_a.txt"),
                               "show running-config | include fixed-nat": ""}.items()}},
            "CGN-A10-02": {"show cgnv6 nat pool statistics": read("a10_nat_pool_statistics.txt").replace(
                               "pool-cgn-01", "pool-cgn-norte").replace("pool-cgn-02", "pool-cgn-norte-b"),
                           "show cgnv6 lsn statistics": read("a10_lsn_statistics.txt"),
                           "show cgnv6 fixed-nat statistics": a10_err,
                           "show session brief": read("a10_session_brief.txt"),
                           "show vrrp-a": read("a10_2_vrrp_a.txt"),
                           A10_PARTITIONS_CMD: "Total Number of partitions configured: 0\n",
                           "show running-config | include fixed-nat": ""},
            "CGN-SRX-01": {"show security nat source pool all": read("srx_nat_source_pool_all.txt"),
                           "show security nat source rule all": read("srx_nat_source_rule_all.txt"),
                           "show security flow session summary": read("srx_flow_session_summary.txt"),
                           "show chassis cluster status": read("srx_chassis_cluster_status.txt")},
            "CGN-HS-01": {"show snat resource": read("hillstone_snat_resource.txt"),
                          "show session generic": read("hillstone_session_generic.txt"),
                          "show ha group 0": read("hillstone_ha_group.txt")},
            "CGN-F5-01": {"show ltm lsn-pool raw": read("f5_lsn_pool_raw.txt"),
                          "show running-config ltm lsn-pool one-line": read("f5_lsn_pool_config.txt"),
                          "show ltm lsn-pool failure-cause": read("f5_lsn_pool_failure_cause.txt"),
                          "show sys failover": read("f5_sys_failover.txt")},
        }
        return devices, outputs, {"CGN-F5-02"}


def ppu_whatif(rules: list, active: int | None, ports_per_ip: int) -> list[dict[str, Any]]:
    """NAT fixo: quantos IPs NAT cada opção de portas por assinante exige (atual, ×2, ×4, ×8 em cada regra,
    limitado a `ports_per_ip`) — para toda a faixa inside configurada e para os assinantes ativos agora (rateados
    pelas regras na proporção da faixa inside). Não prevê a % de falhas (depende de quantas portas cada
    assinante usa); depois de mudar, a tendência da % de falhas no executivo mostra o efeito."""
    known = [r for r in rules if r.inside_ips and r.nat_ips and r.ports_per_user]
    if not known:
        return []
    inside = sum(r.inside_ips for r in known)
    nat = sum(r.nat_ips for r in known)
    out = []
    for k in (1, 2, 4, 8):
        ppus = [min(r.ports_per_user * k, ports_per_ip) for r in known]
        if k > 1 and ppus == out[-1]["ppus"]:
            break                                       # já no máximo de portas por IP
        need_all = sum(-(-r.inside_ips * p // ports_per_ip) for r, p in zip(known, ppus))
        need_act = None
        if active is not None:
            need_act = sum(-(-round(active * r.inside_ips / inside) * p // ports_per_ip) for r, p in zip(known, ppus))
        lo, hi = min(ppus), max(ppus)
        out.append({"k": k, "ppus": ppus, "ppu": lo if lo == hi else None, "label": str(lo) if lo == hi else f"{lo}–{hi}",
                    "current": k == 1, "need_all": need_all, "need_active": need_act, "nat_ips": nat,
                    "inside_ips": inside, "active": active, "extra_all": max(need_all - nat, 0),
                    "extra_active": max(need_act - nat, 0) if need_act is not None else None})
    return out


def port_rows(stats: dict[str, dict[str, dict[str, int]]]) -> list[dict[str, Any]]:
    """Linhas da tabela "Alocação de portas": por escopo (fixo, dinâmico, PARTIÇÃO/fixo) e protocolo."""
    rows = []
    for scope in sorted(stats):
        for proto, v in stats[scope].items():
            rows.append({"scope": scope, "proto": proto, "allocated": v["allocated"], "unavailable": v["unavailable"],
                         "pct_total": fail_pct(v["allocated"], v["unavailable"]), "d_alloc": None, "d_unavail": None,
                         "pct_interval": None})
    return rows


def _subject(ct: Counter) -> str:
    where = _("pool {pool}", pool=ct.pool) if ct.pool else (_("NAT fixo") if ct.nat == FIXED else _("NAT dinâmico"))
    return _("{label} ({where})", label=ct.label, where=where)


def _counter_rule(ct: Counter, cfg: dict[str, Any], since: str,
                  causes: list[tuple[str, int]] | None) -> tuple[Severity | None, str]:
    """Severidade e mensagem para o aumento de um contador entre execuções."""
    d = ct.delta or 0
    when = _(" em {since}", since=since) if since else _(" desde a última verificação")
    why = ""
    if causes:
        top = sorted(causes, key=lambda x: -x[1])[:2]
        why = _(" · causas no equipamento: ") + "; ".join(f"{c} ({n})" for c, n in top)   # nomes do equipamento
    if ct.kind == "reserva":
        if d < int(cfg["reserve_warning"]):
            return None, ""
        return Severity.WARNING, (_("+{d} traduções no pool reserva{when} — blocos fixos insuficientes para parte dos assinantes (aumente o bloco por assinante ou os IPs do pool){why}", d=d, when=when, why=why))
    if ct.kind == "limite":
        w, c = int(cfg["limit_warning"]), int(cfg["limit_critical"])
    else:
        w, c = int(cfg["failures_warning"]), int(cfg["failures_critical"])
    if d < w:
        return Severity.INFO, _("+{d}{when}", d=d, when=when)
    sev = Severity.CRITICAL if d >= c else Severity.WARNING
    if ct.nat == FIXED:
        return sev, _("+{d}{when} — assinantes estourando o bloco fixo de portas: aumente as portas por "
                      "assinante (ports-per-user / block-size) ou configure o pool reserva{why}", d=d, when=when, why=why)
    if ct.kind == "limite":
        return sev, (_("+{d}{when} — assinantes atingindo o máximo de portas/blocos por usuário (quota); aplicações com muitas conexões podem falhar{why}", d=d, when=when, why=why))
    return sev, _("+{d}{when} — novas conexões sem porta livre no pool (pool esgotando ou fragmentado){why}", d=d, when=when, why=why)


def _merge_f5(data: dict[str, Any], cfg: dict[str, dict[str, Any]]) -> None:
    """F5: modo do pool (running-config) define NAT dinâmico (napt, pba) ou fixo (deterministic); com os IPs
    dos membros e o tamanho do bloco, calcula a capacidade de blocos do PBA."""
    for p in data["pools"]:
        c = cfg.get(p.name) or {}
        mode = (c.get("mode") or "napt").lower()
        if mode.startswith("determ"):
            p.nat, p.mode = FIXED, "determinístico"
        elif mode == "pba":
            p.nat, p.mode = DYNAMIC, "PBA"
        else:
            p.nat, p.mode = DYNAMIC, "PAT"
        p.ips_total = c.get("ips")
        if p.mode == "PBA" and c.get("ips") and c.get("block") and p.blocks is not None:
            p.ports_total = c["ips"] * (64512 // int(c["block"]))
            p.ports_used = p.blocks
        if c.get("backup") and p.nat == FIXED:
            p.detail = (p.detail + _(" · com pool reserva (backup members)")).strip(" ·")
        causes = data["causes"].get(p.name)
        if causes:
            top = sorted(causes, key=lambda x: -x[1])[0]
            p.detail = (p.detail + _(" · principal causa de falha: {top} ({top2})", top=top[0], top2=top[1])).strip(" ·")


def _span(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60}h{m % 60:02d}min" if m >= 60 else f"{m} min"


__all__ = ["CgnatHealthModule", "CgnPool", "Counter", "HaGroup", "Sessions"]
