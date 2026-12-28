"""Módulo BNG Health: assinantes, pools de IP, RADIUS e licença; CGNAT opcional (Huawei e Juniper MX)."""
from __future__ import annotations

import re

from datetime import datetime, timedelta
from importlib import resources
from typing import Any

from ...core.models import Device, Finding, RunResult, Severity
from ...core.settings import deep_merge, module_settings
from ..base import BaseModule
from ...core.utils import unparsed_excerpt
from .parsers import (License, Pool, PoolGroup, RadiusServer, ServiceCard, Subscribers, command_error,
                      parse_dhcpv6_bindings, parse_ipv6_prefixes, parse_ipv6_pool_list,
                      parse_domains_v6, parse_domains_radius, parse_ipv6_pool_prefixes, link_v6_pools, parse_bgp_route_present, parse_ip_pool_groups, resolve_pool_groups,
                      parse_domain_users, parse_ip_pool_usage, parse_ipv6_pool_usage, merge_domain_usage,
                      group_pools, parse_cards, parse_domains, parse_license, parse_pool_links, parse_pools,
                      parse_radius, parse_sessions, parse_subscribers, subscriber_license)
from ...core.i18n import N_, msg as _

CHECKS = ("subscribers", "pools", "radius", "license", "cgnat", "ipv6")
BNG_KINDS = ("subscribers", "pools", "radius", "license")
CGNAT_KINDS = ("nat_pools", "sessions", "cards")

AAA_CMD = "display current-configuration configuration aaa | exclude cipher"
LINK_CMD = "show configuration access address-assignment | display set | match link"

# Perfis de comando: huawei (ME60 / NE40E / NE8000 com BRAS), juniper (MX com subscriber management)
# CGNAT: huawei_cgnat (placa CGN/VSU), juniper_cgnat_spc3 (MX-SPC3 / vms-), juniper_cgnat_msmpc (MS-MPC / ms-)
POOL_GROUP_CMD = "display current-configuration | include ip.pool"   # Huawei: `ip pool-group X` → ` ip-pool Y`
DOMAIN_USERS_CMD = "display access-user"            # Huawei NE40: totais + online por domínio (resumo)
DOMAIN_USERS_MAX_LINES = 400                         # mais que isso = a versão lista usuário a usuário
V4_DOMAIN_USAGE = "display ip-pool pool-usage"
V6_DOMAIN_USAGE = "display ipv6-pool pool-usage"
V6_PREFIX_LIST = "display ipv6 prefix"
V6_PREFIX_DETAIL = "display ipv6 prefix {name}"
V6_POOL_LIST = "display ipv6 pool"
V6_POOL_DETAIL = "display ipv6 pool {name}"          # Huawei: prefixo(s) usado(s) pelo pool ⚠
V6_ROUTE_CMD = "display bgp ipv6 routing-table {address} {length}"   # rota do PD na BGP (opcional) ⚠      # Huawei: uso de um prefixo (livres / em uso)

PROFILES: dict[str, dict[str, list[str]]] = {
    "huawei": {"subscribers": ["display access-user online-total-number", DOMAIN_USERS_CMD],
               # pool-usage: uso por domínio AAA calculado pelo próprio equipamento (validado em NE40)
               "pools": ["display ip pool", V4_DOMAIN_USAGE],
               # domínio → pools (para agrupar); `exclude cipher` tira senhas de local-user da saída
               "domains": ["display current-configuration configuration aaa | exclude cipher",  # AAA_CMD
                           POOL_GROUP_CMD],      # domínios com `ip-pool-group`: membros de cada grupo
               "radius": ["display radius-server configuration"], "license": ["display license resource usage"],
               # IPv6: assinantes por pilha vêm no online-total-number; pools/prefixos IPv6 (ND/RA, PD).
               # As listas não trazem uso: cada prefixo é consultado numa 2ª rodada (V6_PREFIX_DETAIL)
               "ipv6": ["display ipv6 pool", "display ipv6 prefix", V6_DOMAIN_USAGE]},
    "huawei_cgnat": {"nat_pools": ["display nat address-group usage"], "sessions": ["display nat session table size"],
                     "cards": ["display nat instance"]},
    "juniper": {"subscribers": ["show subscribers summary"],
                "pools": ["show network-access address-assignment address-pools"],
                "domains": [LINK_CMD],      # pools encadeados (link) → grupo
                "radius": ["show network-access aaa radius-servers"], "license": ["show system license usage"],
                # IPv6: pools inet6 já vêm em address-pools; assinantes com IPv6 = vínculos DHCPv6 (IA_NA/IA_PD)
                "ipv6": ["show dhcpv6 server binding summary"]},
    "juniper_cgnat_spc3": {"nat_pools": ["show services nat source pool all"],
                           "sessions": ["show services sessions count"],
                           "cards": ["show services service-sets summary"]},
    "juniper_cgnat_msmpc": {"nat_pools": ["show services nat pool detail"],
                            "sessions": ["show services sessions count"],
                            "cards": ["show services service-sets summary"]},
}


class BngHealthModule(BaseModule):
    name = "bng"
    title = "BNG Health Check"
    description = N_("Assinantes PPPoE/IPoE, pools de IP, RADIUS e licenças; CGNAT opcional (Huawei e Juniper MX)")
    template = "bng_health.html"
    platforms = frozenset({"huawei", "juniper"})
    default_settings: dict[str, Any] = {
        "checks": list(CHECKS),
        "subscribers": True,            # False = equipamento só de CGNAT (sem assinantes)
        "cgnat": False,                 # True = verifica CGNAT neste equipamento
        "cgnat_card": "spc3",           # Juniper: spc3 (MX-SPC3, vms-) | msmpc (MS-MPC, ms-)
        "drop_pct_warning": 15,         # queda de assinantes desde a execução anterior (%)
        "drop_pct_critical": 30,
        "drop_min_subscribers": 200,    # abaixo disso a queda percentual não alarma
        # IPv6: vai junto com os checks subscribers/pools (ou -C ipv6); ipv6: false desliga
        "ipv6": True,
        "ipv6_drop_pct_warning": 20,    # queda de assinantes com IPv6 desde a execução anterior (%)
        "ipv6_drop_pct_critical": 50,
        "ipv6_drop_min": 100,           # abaixo disso a queda de IPv6 não alarma
        "ipv6_min_share": 0,            # % mínimo de assinantes com IPv6 (0 = não verifica)
        "ipv6_pool_warning": 80, "ipv6_pool_critical": 90,
        "ipv6_only_max": 0,
        "captive_pools": ["suspens", "debito", "bloque"],  # regex: pools/domínios de suspensão (sem alarme)
        "domain_users": True,
        "pool_group_cache_hours": 6,     # Huawei: reusa os membros dos ip-pool-group por N horas (0 = sempre lê)            # Huawei: online por domínio (`display access-user`)
        "unexpected_domains": ["default0", "default1"],   # assinante online aqui = ALERTA              # assinantes só com IPv6 acima disso = ALERTA (-1 desliga)
        "ipv6_prefix_detail": True,      # Huawei: consulta o uso de cada prefixo listado (2ª rodada)
        "ipv6_max_prefixes": 32,
        "ipv6_pool_detail": True,        # Huawei: `display ipv6 pool NOME` → prefixo de cada pool
        "ipv6_route_check": False,       # Huawei: confere se cada prefixo PD público está na BGP IPv6 do BNG
        "ipv6_route_cmd": V6_ROUTE_CMD,   # uso de pools/prefixos IPv6 (%)
        "min_subscribers": 0,           # mínimo esperado (0 = não verifica)
        "stuck_pct_warning": 5,         # Junos: % de sessões fora de ACTIVE (INIT, TERMINATING...)
        "pool_warning": 80, "pool_critical": 90,          # uso de pools de IP (%)
        "license_warning": 80, "license_critical": 90,
        "nat_pool_warning": 80, "nat_pool_critical": 90,  # uso de endereços públicos do pool NAT (%)
        "nat_ports_warning": 80, "nat_ports_critical": 90,
        "card_cpu_warning": 80, "card_cpu_critical": 90,  # CPU das placas de serviço CGNAT
        "nat_sessions_drop_pct": 40,    # queda de sessões NAT desde a execução anterior (%)
        "ignore_pools": [],             # regex de pools ignorados (IP ou NAT)
        # Pools que atendem o mesmo domínio são avaliados pelo total do grupo:
        #   auto: agrupa por nome sem o sufixo numérico (pool-cgnat-01 + pool-cgnat-02 → pool-cgnat)
        #   pool_groups: grupos explícitos {nome_do_grupo: [regex, ...]} — têm prioridade sobre o auto
        "pool_group_auto": True,
        "pool_group_domain": True,      # lê da configuração: Huawei domínio → pools; Juniper pools encadeados (link)
        "pool_groups": {},
        "commands": {},
    }

    def supports(self, device: Device) -> bool:
        """Huawei NE / Juniper MX marcados como BNG ou CGNAT: seção `bng:` no inventário, ou função/tag
        bng, bras, cgnat ou nat. Roteadores de núcleo e borda não recebem comandos de BNG."""
        if device.platform == "huawei":
            ok = device.series in ("", "ne")
        else:
            ok = device.platform == "juniper" and device.series in ("", "mx")
        marks = {device.role.lower(), *(t.lower() for t in device.tags)}
        return ok and ("bng" in device.vars or bool(marks & {"bng", "bras", "cgnat", "nat", "cgn"}))

    # ------------------------------------------------------------------ CLI
    def add_arguments(self, parser) -> None:
        parser.add_argument("-C", "--check", action="append", choices=CHECKS,
                            help=_("verifica só estes itens (repetível): {items}", items=", ".join(CHECKS)))
        parser.add_argument("--cgnat", action="store_true", help=_("verifica CGNAT também nos equipamentos sem 'bng.cgnat: true' no inventário"))

    def configure(self, args, settings: dict[str, Any]) -> None:
        mod = settings.setdefault("modules", {}).setdefault(self.name, {}) or {}
        settings["modules"][self.name] = mod
        if getattr(args, "check", None):
            mod["checks"] = list(dict.fromkeys(args.check))
        if getattr(args, "cgnat", False):
            mod["_force_cgnat"] = True
        if getattr(args, "demo", False):
            self._cache = {}
        else:
            self._load_cache(settings)

    def config_for(self, device: Device, settings: dict[str, Any]) -> dict[str, Any]:
        cfg = module_settings(settings, self.name, self.default_settings)
        cfg = deep_merge(cfg, device.vars.get("bng") or {})
        if cfg.get("_force_cgnat"):
            cfg["cgnat"] = True
        return cfg

    def _table(self, device: Device, cfg: dict[str, Any]) -> dict[str, list[str]]:
        user = cfg.get("commands") or {}
        table: dict[str, list[str]] = {}
        checks = set(cfg.get("checks") or CHECKS)
        if cfg.get("subscribers", True):
            base = dict(PROFILES[device.platform])
            base.update(user.get(device.platform) or {})
            v6 = cfg.get("ipv6", True) and bool(checks & {"ipv6", "subscribers", "pools"})
            table.update({k: v for k, v in base.items()
                          if (k in checks and k != "ipv6") or (k == "ipv6" and v6)
                          or (k == "domains" and "pools" in checks and cfg.get("pool_group_domain", True))})
            if "ipv6" in checks and v6:
                # -C ipv6: precisa do total de assinantes (pilha IP) e dos pools (inet6 no Junos), mesmo junto
                # com outros -C (ex.: -C ipv6 -C pools)
                for k in ("subscribers", "pools"):
                    table.setdefault(k, base.get(k, []))
        if cfg.get("cgnat") and "cgnat" in checks:
            prof = ("huawei_cgnat" if device.platform == "huawei" else
                    "juniper_cgnat_msmpc" if str(cfg.get("cgnat_card")).lower() in ("msmpc", "ms-mpc") else
                    "juniper_cgnat_spc3")
            nat = dict(PROFILES[prof])
            nat.update(user.get(prof) or {})
            table.update(nat)
        return table

    # ------------------------------------------------------------------ cache dos grupos de pools
    # `display current-configuration | include ip.pool` varre a configuração inteira (~30 s num NE40) e o
    # resultado quase nunca muda: fica em state/bng_cache.json e é relido a cada pool_group_cache_hours.
    _cache: dict[str, Any] = {}

    @staticmethod
    def _cache_path(settings: dict[str, Any]):
        from pathlib import Path
        return Path((settings.get("general") or {}).get("state_dir", "state")).expanduser() / "bng_cache.json"

    def _load_cache(self, settings: dict[str, Any]) -> dict[str, Any]:
        import json
        try:
            self._cache = json.loads(self._cache_path(settings).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._cache = {}
        return self._cache

    def _cached_groups(self, device: Device, cfg: dict[str, Any]) -> dict[str, list[str]] | None:
        hours = float(cfg.get("pool_group_cache_hours") or 0)
        ent = (self._cache.get("pool_groups") or {}).get(device.name)
        if not hours or not ent:
            return None
        try:
            age = (datetime.now() - datetime.fromisoformat(ent["ts"])).total_seconds()
        except (KeyError, ValueError):
            return None
        return ent.get("groups") if 0 <= age < hours * 3600 else None

    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        cfg = self.config_for(device, settings)
        cmds = dict.fromkeys(c for cmds in self._table(device, cfg).values() for c in cmds or [])
        if not cfg.get("domain_users", True):
            cmds.pop(DOMAIN_USERS_CMD, None)
        if POOL_GROUP_CMD in cmds and self._cached_groups(device, cfg) is not None:
            cmds.pop(POOL_GROUP_CMD)            # membros dos grupos vêm do cache (parse)
        return list(cmds)

    def followup_commands(self, device: Device, outputs: dict[str, str], settings: dict[str, Any]) -> list[str]:
        """Huawei: as listas IPv6 não trazem uso nem vínculos — 2ª rodada com um comando por prefixo/pool:
        uso do prefixo, prefixo de cada pool e (opcional) a rota BGP de cada PD público."""
        if device.platform != "huawei":
            return []
        cfg = self.config_for(device, settings)
        ign = [re.compile(p) for p in cfg.get("ignore_pools") or []]
        cap = int(cfg.get("ipv6_max_prefixes") or 32)
        cmds: list[str] = []
        prefixes = parse_ipv6_prefixes(outputs[V6_PREFIX_LIST]) if V6_PREFIX_LIST in outputs else []
        if cfg.get("ipv6_prefix_detail", True):
            names = [p.name for p in prefixes if p.total is None and not any(r.search(p.name) for r in ign)]
            cmds += [V6_PREFIX_DETAIL.format(name=n) for n in names[:cap]]
        if cfg.get("ipv6_pool_detail", True) and V6_POOL_LIST in outputs:
            pools = [n for n, _unused in parse_ipv6_pool_list(outputs[V6_POOL_LIST]) if not any(r.search(n) for r in ign)]
            cmds += [V6_POOL_DETAIL.format(name=n) for n in pools[:cap]]
        if cfg.get("ipv6_route_check"):
            tpl = str(cfg.get("ipv6_route_cmd") or V6_ROUTE_CMD)
            for p in prefixes:
                addr, _unused, ln = p.prefix.partition("/")
                if "DELEG" in p.v6_type and ln and re.match(r"^[23]", addr):      # só global unicast (2000::/3)
                    cmds.append(tpl.format(address=addr, length=ln, name=p.name))
        return cmds

    # ------------------------------------------------------------------ parsing
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        kind_of = {}
        for prof in PROFILES.values():
            for k, cmds in prof.items():
                for c in cmds:
                    kind_of.setdefault(c, k)
        data: dict[str, Any] = {"subscribers": None, "pools": [], "pools_v6": [], "v6_bound": None,
                                "v6_pool_list": [], "domains_v6": {}, "ip_pool_groups": {},
                                "usage_v4": {}, "usage_v6": {}, "domain_users": {}, "domain_usage": [],
                                "domains_radius": {}, "captive_users": None, "v6_pool_prefix": {},
                                "v6_routes": {},
                                "domains": {}, "chains": {}, "radius": [],
                                "license": [],
                                "nat_pools": [],
                                "nat_sessions": None, "nat_sessions_per": {}, "cards": [], "notes": [],
                                "kinds": set()}
        for cmd, out in outputs.items():
            kind = kind_of.get(cmd) or _guess_kind(cmd)
            data["kinds"].add(kind)
            if command_error(out):
                data["notes"].append((Severity.INFO, cmd, _("comando não suportado nesta versão; ajuste modules.bng.commands")))
                continue
            got: Any = None
            if cmd.startswith(V6_POOL_LIST + " "):
                data["v6_pool_prefix"][cmd[len(V6_POOL_LIST) + 1:].strip()] = parse_ipv6_pool_prefixes(out)
                continue
            if re.match(r"^display bgp ipv6 routing-table \S+ \d+$", cmd):
                data["v6_routes"][cmd] = out
                continue
            if cmd in (V4_DOMAIN_USAGE, V6_DOMAIN_USAGE):
                got = parse_ip_pool_usage(out) if cmd == V4_DOMAIN_USAGE else parse_ipv6_pool_usage(out)
                data["usage_v4" if cmd == V4_DOMAIN_USAGE else "usage_v6"].update(got)
            elif cmd == DOMAIN_USERS_CMD:
                # só o bloco "Domain-name / Online-user"; os totais vêm do online-total-number
                if len(out.splitlines()) > DOMAIN_USERS_MAX_LINES and not parse_domain_users(out):
                    data["notes"].append((Severity.INFO, cmd, _("nesta versão o comando lista usuário a usuário; desligue 'domain_users' em modules.bng (settings.yaml)")))
                    continue
                got = parse_domain_users(out)
                data["domain_users"].update(got)
                if data["subscribers"] is None and got:
                    data["subscribers"] = parse_subscribers(out)
            elif kind == "subscribers":
                got = data["subscribers"] = parse_subscribers(out)
                data["domain_users"].update(parse_domain_users(out))
            elif kind == "pools":
                got = parse_pools(out, "ip")
                data["pools"] += [p for p in got if p.family != "ipv6"]
                data["pools_v6"] += [p for p in got if p.family == "ipv6"]   # Junos: família inet6
            elif kind == "ipv6":
                if "dhcpv6" in cmd.lower():
                    got = parse_dhcpv6_bindings(out)
                    data["v6_bound"] = got
                else:
                    got = None
                    if re.match(r"^\s*display ipv6 pool\s*$", cmd):
                        got = data["v6_pool_list"] = parse_ipv6_pool_list(out)     # Huawei: só nomes e tipos
                    if not got and device.platform == "huawei":
                        got = parse_ipv6_prefixes(out)
                    if not got:
                        got = parse_pools(out, "ip", family="ipv6")
                    if got and isinstance(got[0], Pool):
                        idx = {p.name: i for i, p in enumerate(data["pools_v6"])}
                        for p in got:
                            if p.name not in idx:
                                idx[p.name] = len(data["pools_v6"])
                                data["pools_v6"].append(p)
                            elif p.total is not None:       # detalhe substitui a linha da lista
                                old = data["pools_v6"][idx[p.name]]
                                p.prefix, p.v6_type = p.prefix or old.prefix, p.v6_type or old.v6_type
                                data["pools_v6"][idx[p.name]] = p
            elif kind == "domains":
                if "address-assignment" in cmd:
                    data["chains"].update(parse_pool_links(out))   # Junos: sem link = sem cadeia, não é erro
                    continue
                if cmd == POOL_GROUP_CMD:
                    data["ip_pool_groups"].update(parse_ip_pool_groups(out))
                    continue
                got = parse_domains(out)
                data["domains"].update(got)
                data["domains_v6"].update(parse_domains_v6(out))
                data["domains_radius"].update(parse_domains_radius(out))
                if not got and out.strip():
                    data["notes"].append((Severity.INFO, cmd, _("nenhum domínio com ip-pool encontrado; agrupando pools pelo nome")))
                continue                    # nunca anexa a saída bruta (configuração)
            elif kind == "radius":
                got = parse_radius(out)
                data["radius"] += got
            elif kind == "license":
                got = parse_license(out)
                data["license"] += got
            elif kind == "nat_pools":
                got = parse_pools(out, "nat")
                data["nat_pools"] += got
            elif kind == "sessions":
                total, per = parse_sessions(out)
                got = total
                if total is not None:
                    data["nat_sessions"] = (data["nat_sessions"] or 0) + total
                    data["nat_sessions_per"].update(per)
            elif kind == "cards":
                got = parse_cards(out)
                data["cards"] += got
            if not got and got != 0 and out.strip() and kind != "license":
                data["notes"].append((Severity.WARNING, cmd, _("saída não reconhecida — nada foi interpretado; a saída bruta está anexada abaixo")))
                data.setdefault("unparsed", {})[cmd] = unparsed_excerpt(out)
        refs = sorted({n[1:] for names in data["domains"].values() for n in names if n.startswith("@")})
        if refs and not data["ip_pool_groups"] and POOL_GROUP_CMD not in outputs:
            ent = (self._cache.get("pool_groups") or {}).get(device.name)
            if ent and ent.get("groups") is not None:
                data["ip_pool_groups"] = {k: list(v) for k, v in ent["groups"].items()}
                data["pool_groups_cached"] = ent.get("ts", "")
        if refs:
            missing = [g for g in refs if g not in data["ip_pool_groups"]]
            if missing and data["ip_pool_groups"]:
                # a configuração dos grupos foi lida e o grupo não existe: domínio sem pool IPv4
                for g in missing:
                    doms = [d for d, v in data["domains"].items() if "@" + g in v]
                    data["notes"].append((Severity.WARNING, _("Grupo de pools {g}", g=g),
                                          _("ip-pool-group '{g}' usado no(s) domínio(s) {doms} não existe na configuração: assinantes desses domínios ficam sem IPv4", g=g, doms=', '.join(doms))))
            elif missing:
                data["notes"].append((Severity.INFO, _("Grupos de pools"), _("membros de ip-pool-group não encontrados (")
                                      + ", ".join(missing) + _("); confira a saída de '{pool_group_cmd}'", pool_group_cmd=POOL_GROUP_CMD)))
            for g in refs:
                if g in data["ip_pool_groups"] and not data["ip_pool_groups"][g]:
                    doms = [d for d, v in data["domains"].items() if "@" + g in v]
                    data["notes"].append((Severity.WARNING, _("Grupo de pools {g}", g=g),
                                          _("ip-pool-group '{g}' está vazio (nenhum ip-pool) e é usado no(s) domínio(s) {doms}: assinantes desses domínios ficam sem IPv4", g=g, doms=', '.join(doms))))
            data["domains"] = {d: v for d, v in resolve_pool_groups(data["domains"], data["ip_pool_groups"]).items()
                               if v}
        if data["usage_v4"] or data["usage_v6"]:
            data["domain_usage"] = merge_domain_usage(data["usage_v4"], data["usage_v6"], data["domain_users"])
        if data["subscribers"] is not None and data["domain_users"]:
            data["subscribers"].by_domain = {d: n for d, n in data["domain_users"].items() if n}
        link_v6_pools(data)
        for p in data["pools_v6"]:                    # rota BGP do PD (ipv6_route_check)
            addr, _unused, ln = p.prefix.partition("/")
            out = next((o for c, o in data["v6_routes"].items()
                        if ln and c.split()[-2].lower() == addr.lower() and c.split()[-1] == ln), None)
            if out is not None:
                ok = parse_bgp_route_present(out, addr)
                p.route = "ok" if ok else "ausente" if ok is False else "?"
        no_use = [p.name for p in data["pools_v6"] if p.total is None]
        if no_use:
            data["notes"].append((Severity.INFO, _("Pools IPv6"), _("uso não informado para {n} prefixo(s) ({no_use}{v}): rode com --include-raw e envie a saída de '{no_use2}'", n=len(no_use), no_use=', '.join(no_use[:4]), v='…' if len(no_use) > 4 else '', no_use2=V6_PREFIX_DETAIL.format(name=no_use[0]))))
        if data["subscribers"] is not None and data["v6_bound"] is not None and not data["subscribers"].by_stack:
            data["subscribers"].v6_bound = data["v6_bound"]
        data["kinds"] = sorted(data["kinds"])
        return data

    # ------------------------------------------------------------------ regras
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        import re
        cfg = self.config_for(device, settings)
        f: list[Finding] = [Finding(s, device.name, c, m) for s, c, m in data.get("notes", [])]

        def add(sev: Severity, subject: str, msg: str) -> None:
            f.append(Finding(sev, device.name, subject, msg))

        s: Subscribers | None = data.get("subscribers")
        if s is not None:
            mn = int(cfg.get("min_subscribers") or 0)
            if mn and s.total < mn:
                s.flag(Severity.CRITICAL, _("{total} assinantes online, abaixo do mínimo esperado ({mn})", total=s.total, mn=mn))
            if s.by_state and s.total:
                pct = 100.0 * s.stuck / s.total
                if pct >= float(cfg["stuck_pct_warning"]):
                    detail = ", ".join(f"{k} {v}" for k, v in s.by_state.items() if k != "ACTIVE" and v)
                    s.flag(Severity.WARNING, _("{stuck} sessões fora de ACTIVE ({pct:.1f}%: {detail}) — RADIUS lento, pool cheio ou sessões presas", stuck=s.stuck, pct=pct, detail=detail))
            for sev, msg in s.issues:
                add(sev, _("Assinantes"), msg)
        elif "subscribers" in data.get("kinds", []):
            add(Severity.WARNING, _("Assinantes"), _("total de assinantes não encontrado na saída"))

        ign = [re.compile(p) for p in cfg.get("ignore_pools") or []]
        cap_rx = [re.compile(x, re.I) for x in cfg.get("captive_pools") or []]

        def captive(name: str) -> bool:
            return any(r.search(name) for r in cap_rx)

        def captive_note(obj, u: float) -> None:
            obj.captive = True
            if u >= float(cfg["pool_warning"]):
                obj.flag(Severity.INFO, _("pool de suspensão/débito com {u:.0f}% em uso — sem alarme de capacidade (captive_pools)", u=u))
        v6w, v6c = float(cfg["ipv6_pool_warning"]), float(cfg["ipv6_pool_critical"])
        data["pools_v6"] = [p for p in data.get("pools_v6", []) if not any(r.search(p.name) for r in ign)]
        for p in data["pools_v6"]:
            if p.route == "ausente" and not captive(p.name):
                p.flag(Severity.WARNING, _("prefixo PD {prefix} não está na tabela BGP IPv6 do BNG: o assinante recebe o prefixo, mas a volta do tráfego pode não chegar (anúncio/agregado)", prefix=p.prefix))
            elif p.route == "?":
                p.flag(Severity.INFO, _("rota BGP de {prefix} não verificada: saída não reconhecida (--include-raw e envie '{ipv6_route_cmd}')", prefix=p.prefix, ipv6_route_cmd=cfg.get('ipv6_route_cmd')))
            u = p.usage
            if u is None:
                for sv, m in p.issues:
                    add(sv, f"Pool IPv6 {p.name}", m)
                continue
            if captive(p.name):
                captive_note(p, u)
                continue
            if u >= 100 or p.free == 0:
                p.flag(Severity.CRITICAL, _("esgotado ({u:.0f}%): novos assinantes ficam sem IPv6 (prefixo/endereço)", u=u))
            elif u >= v6c:
                p.flag(Severity.CRITICAL, _("{u:.0f}% em uso (≥ {ipv6_pool_critical}%)", u=u, ipv6_pool_critical=cfg['ipv6_pool_critical']))
            elif u >= v6w:
                p.flag(Severity.WARNING, _("{u:.0f}% em uso (≥ {ipv6_pool_warning}%)", u=u, ipv6_pool_warning=cfg['ipv6_pool_warning']))
            for sv, m in p.issues:
                add(sv, f"Pool IPv6 {p.name}", m)
        unexpected = [d for d in cfg.get("unexpected_domains") or [] if (data.get("domain_users") or {}).get(d, 0) > 0]
        for d in unexpected:
            add(Severity.WARNING, _("Domínio {d}", d=d),
                _("{d} assinante(s) online no domínio '{d2}': o usuário não caiu no domínio certo — confira o delimitador (domain-name-delimiter), o login no CPE ou o AAA", d=data['domain_users'][d], d2=d))
        if s is not None and s.v6_only is not None and int(cfg.get("ipv6_only_max", 0)) >= 0 \
                and s.v6_only > int(cfg.get("ipv6_only_max", 0)):
            add(Severity.WARNING, _("Assinantes IPv6"), _("{v6_only} assinante(s) só com IPv6 (sem IPv4; esperado até {ipv6_only_max}): falha na entrega do IPv4 — pool IPv4/CGNAT, RADIUS ou perfil do domínio", v6_only=s.v6_only, ipv6_only_max=cfg.get('ipv6_only_max', 0)))
        if s is not None and s.stack_gap and abs(s.stack_gap) > max(5, (s.total or 0) // 100):
            add(Severity.INFO, _("Assinantes IPv6"), _("contagem por pilha incompleta: IPv4 + IPv6 + Dual-stack = {values} de {total} — envie a saída de assinantes (--include-raw) para ajustar o leitor", values=sum(s.by_stack.values()), total=s.total))
        if s is not None and s.v6_share is not None and float(cfg.get("ipv6_min_share") or 0) > 0 \
                and s.total >= int(cfg["drop_min_subscribers"]) and s.v6_share < float(cfg["ipv6_min_share"]):
            add(Severity.WARNING, _("Assinantes IPv6"), _("só {v6_share:.0f}% dos assinantes com IPv6 (mínimo esperado {ipv6_min_share}%)", v6_share=s.v6_share, ipv6_min_share=cfg['ipv6_min_share']))
        pools = [p for p in data["pools"] if not any(r.search(p.name) for r in ign)]
        data["pool_groups"] = groups_ip = group_pools(pools, cfg, data.get("domains"), data.get("chains"))
        pg = {tuple(sorted(v)): k for k, v in (data.get("ip_pool_groups") or {}).items()}
        for g in groups_ip:              # domínios com ip-pool-group: nomeia pelo grupo (ex.: "poolpub")
            name = pg.get(tuple(sorted(p.name for p in g.pools))) if g.source == "domain" else None
            if name:
                g.name, g.ordered = f"{name} ({g.name})", True
        warn, crit = float(cfg["pool_warning"]), float(cfg["pool_critical"])
        for g in groups_ip:
            u = g.usage
            if u is None:
                continue
            if g.pools and all(captive(p.name) for p in g.pools):
                captive_note(g, u)
                continue
            onde = _("na cadeia") if g.source == "link" else _("no grupo")
            if g.free == 0:
                g.flag(Severity.CRITICAL, _("{grupo} esgotado ({u:.0f}%): novos assinantes não recebem IP", grupo=_("cadeia") if g.source == 'link' else _("grupo"), u=u))
            elif u >= crit:
                g.flag(Severity.CRITICAL, _("{u:.0f}% em uso {onde} (≥ {pool_critical}%)", u=u, onde=onde, pool_critical=cfg['pool_critical']))
            elif u >= warn:
                g.flag(Severity.WARNING, _("{u:.0f}% em uso {onde} (≥ {pool_warning}%)", u=u, onde=onde, pool_warning=cfg['pool_warning']))
            for sev, msg in g.issues:
                add(sev, (_("Cadeia de pools {name}", name=g.name) if g.source == 'link'
                          else _("Grupo de pools {name}", name=g.name)), msg)
        # uso por domínio informado pelo equipamento: alarma o que os grupos/prefixos não cobrem
        covered = {frozenset(d.strip() for d in g.name.split("(")[-1].rstrip(")").split(","))
                   for g in groups_ip if g.source == "domain"}
        v6_known = any(p.usage is not None for p in data.get("pools_v6", []))
        label = {"ipv4": "IPv4", "v6_addr": "IPv6 ND/RA", "v6_ndra": _("IPv6 ND/RA (não compart.)"), "v6_pd": "IPv6 PD"}
        for du in data.get("domain_usage", []):
            if all(captive(d) for d in du.domains):
                for p in du.usage.values():
                    p.captive = True
                continue
            for k, p in du.usage.items():
                u = p.usage
                if u is None:
                    continue
                w, c = (warn, crit) if k == "ipv4" else (v6w, v6c)
                if u >= 100 or p.free == 0:
                    p.flag(Severity.CRITICAL, _("{k} esgotado no domínio ({u:.0f}%): novos assinantes ficam sem {ipv6}", k=label[k], u=u, ipv6='IP' if k == 'ipv4' else 'IPv6'))
                elif u >= c:
                    p.flag(Severity.CRITICAL, _("{k}: {u:.0f}% em uso no domínio (≥ {c:g}%)", k=label[k], u=u, c=c))
                elif u >= w:
                    p.flag(Severity.WARNING, _("{k}: {u:.0f}% em uso no domínio (≥ {w:g}%)", k=label[k], u=u, w=w))
                dup = (k == "ipv4" and frozenset(du.domains) in covered) or (k != "ipv4" and v6_known)
                if dup:
                    continue                 # o grupo de pools / prefixo IPv6 já alarma (mesmos números)
                for sv, m in p.issues:
                    add(sv, _("Domínio {d}", d=', '.join(du.domains)), m)
        by_group: dict[str, list] = {}
        for g in groups_ip:
            for p in g.pools:
                by_group.setdefault(p.name, []).append(g)
        for p in pools:
            u = p.usage
            if u is None:
                continue
            if captive(p.name):
                captive_note(p, u)
                continue
            gs = by_group.get(p.name) or []
            if u >= 100 or p.free == 0:
                sev, msg = Severity.CRITICAL, _("pool esgotado ({u:.0f}%): novos assinantes não recebem IP", u=u)
            elif u >= crit:
                sev, msg = Severity.CRITICAL, _("{u:.0f}% em uso (≥ {lim}%)", u=u, lim=cfg['pool_critical'])
            elif u >= warn:
                sev, msg = Severity.WARNING, _("{u:.0f}% em uso (≥ {lim}%)", u=u, lim=cfg['pool_warning'])
            else:
                continue
            if any(x.source == "link" for x in gs):
                # cadeia `link`: encher os pools em sequência é o funcionamento normal — quem alarma é a cadeia
                g = next(x for x in gs if x.source == "link")
                p.flag(Severity.INFO, _("{u:.0f}% em uso — normal em cadeia: o próximo pool do link assume (cadeia {g} com {usage:.0f}%)", u=u, g=g.name, usage=g.usage))
                continue
            if any(x.ordered for x in gs):
                # Huawei ip-pool-group: o BNG esgota um pool antes de usar o próximo — quem alarma é o grupo
                g = next(x for x in gs if x.ordered)
                p.flag(Severity.INFO, _("{u:.0f}% em uso — normal no ip-pool-group: o próximo pool do grupo assume (grupo {g} com {usage:.0f}%, {free} livres)", u=u, g=g.name, usage=g.usage, free=g.free))
                continue
            if gs and all(x.severity < Severity.WARNING for x in gs) and sev > Severity.WARNING:
                g = gs[0]
                # o grupo ainda tem folga: o domínio segue entregando IP pelos outros pools
                sev = Severity.WARNING
                head = (_("pool esgotado ({u:.0f}%)", u=u) if (u >= 100 or p.free == 0)
                        else _("{u:.0f}% em uso", u=u))
                msg = (_("{head} — grupo {g} com {usage:.0f}% ({free} livres); confira a ordem de uso dos pools no domínio", head=head, g=g.name, usage=g.usage, free=g.free))
            p.flag(sev, msg)
            for sv, m in p.issues:
                add(sv, f"Pool {p.name}", m)

        du_users = {d: n for d, n in (data.get("domain_users") or {}).items() if captive(d)}
        cap_pools = [p for p in data["pools"] if captive(p.name) and p.used is not None]
        if du_users:
            data["captive_users"] = sum(du_users.values())
        elif cap_pools:
            data["captive_users"] = sum(p.used for p in cap_pools)
        if s is not None and data["captive_users"] is not None:
            s.captive = data["captive_users"]

        used_tpl = {t for v in (data.get("domains_radius") or {}).values() for t in v}
        groups: dict[str, list[RadiusServer]] = {}
        for r in data["radius"]:
            groups.setdefault(r.group, []).append(r)
        for g, servers in groups.items():
            down = [r for r in servers if r.state == "down"]
            if not down:
                continue
            if used_tpl and g not in used_tpl:
                # template RADIUS que nenhum domínio usa: servidor down não afeta assinantes
                for r in down:
                    r.flag(Severity.INFO, _("servidor RADIUS down — template não usado por nenhum domínio"))
                add(Severity.INFO, f"RADIUS {g}", _("{n} servidor(es) down ({down}) — template não usado por nenhum domínio AAA", n=len({r.address for r in down}), down=', '.join(sorted({r.address for r in down}))))
                continue
            if len(down) == len(servers):
                for r in down:
                    r.flag(Severity.CRITICAL, _("servidor RADIUS down"))
                add(Severity.CRITICAL, _("RADIUS {g}", g=g), _("todos os servidores do grupo estão down ({down}): novas autenticações falham", down=', '.join(sorted({r.address for r in down}))))
            else:
                for r in down:
                    r.flag(Severity.WARNING, _("servidor RADIUS down (há outro no grupo)"))
                add(Severity.WARNING, f"RADIUS {g}", _("{n} servidor(es) down ({down}); grupo sem redundância", n=len({r.address for r in down}), down=', '.join(sorted({r.address for r in down}))))

        for lic in data["license"]:
            if lic.pct is None:
                continue
            if lic.pct >= float(cfg["license_critical"]):
                lic.flag(Severity.CRITICAL, f"{lic.used}/{lic.installed} ({lic.pct:.0f}%)")
            elif lic.pct >= float(cfg["license_warning"]):
                lic.flag(Severity.WARNING, f"{lic.used}/{lic.installed} ({lic.pct:.0f}%)")
            for sev, msg in lic.issues:
                add(sev, _("Licença {feature}", feature=lic.feature), _("licença perto do limite: {msg}", msg=msg))

        for p in data["nat_pools"]:
            if any(r.search(p.name) for r in ign):
                continue
            u = p.usage
            if u is not None:
                if u >= float(cfg["nat_pool_critical"]):
                    p.flag(Severity.CRITICAL, _("{u:.0f}% dos endereços públicos em uso", u=u))
                elif u >= float(cfg["nat_pool_warning"]):
                    p.flag(Severity.WARNING, _("{u:.0f}% dos endereços públicos em uso", u=u))
            if p.ports_pct is not None:
                if p.ports_pct >= float(cfg["nat_ports_critical"]):
                    p.flag(Severity.CRITICAL, _("{ports_pct:.0f}% das portas em uso (risco de falha de tradução)", ports_pct=p.ports_pct))
                elif p.ports_pct >= float(cfg["nat_ports_warning"]):
                    p.flag(Severity.WARNING, _("{ports_pct:.0f}% das portas em uso", ports_pct=p.ports_pct))
            for sev, msg in p.issues:
                add(sev, _("Pool NAT {p}", p=p.name), msg)

        for c in data["cards"]:
            if c.state == "down":
                c.flag(Severity.CRITICAL, _("placa/instância de serviço CGNAT fora de operação"))
            if c.cpu_pct is not None:
                if c.cpu_pct >= float(cfg["card_cpu_critical"]):
                    c.flag(Severity.CRITICAL, _("CPU {cpu_pct:.0f}% (≥ {card_cpu_critical}%)", cpu_pct=c.cpu_pct, card_cpu_critical=cfg['card_cpu_critical']))
                elif c.cpu_pct >= float(cfg["card_cpu_warning"]):
                    c.flag(Severity.WARNING, _("CPU {cpu_pct:.0f}% (≥ {card_cpu_warning}%)", cpu_pct=c.cpu_pct, card_cpu_warning=cfg['card_cpu_warning']))
            for sev, msg in c.issues:
                add(sev, f"CGNAT {c.name}", msg)

        if "sessions" in data.get("kinds", []) and data.get("nat_sessions") == 0 and s is not None and s.total:
            add(Severity.CRITICAL, "CGNAT", _("nenhuma sessão NAT com {total} assinantes online: CGNAT não está traduzindo", total=s.total))
        return f

    # ------------------------------------------------------------------ comparação com a execução anterior
    def post_run(self, run: RunResult, settings: dict[str, Any], state: dict[str, Any] | None) -> None:
        self._save_cache(run, settings)
        store = state.setdefault("counts", {}) if state is not None else None
        for dr in run.results:
            if dr.error or not dr.data:
                continue
            cfg = self.config_for(dr.device, settings)
            prev = (store or {}).get(dr.device.name) or {}
            s: Subscribers | None = dr.data.get("subscribers")
            ts = prev.get("ts", "")
            since = ""
            if ts:
                try:
                    since = _span((run.started_at - datetime.fromisoformat(ts)).total_seconds())
                except ValueError:
                    since = ""
            if s is not None and prev.get("subscribers"):
                p = int(prev["subscribers"])
                s.previous, s.previous_ts = p, ts
                if p >= int(cfg["drop_min_subscribers"]) and s.total < p:
                    drop = 100.0 * (p - s.total) / p
                    sev = (Severity.CRITICAL if drop >= float(cfg["drop_pct_critical"]) else
                           Severity.WARNING if drop >= float(cfg["drop_pct_warning"]) else None)
                    if sev:
                        msg = (_("queda de {drop:.0f}% nos assinantes: {p} → {total}{v} — desconexão em massa (enlace, OLT, RADIUS ou o próprio BNG)", drop=drop, p=p, total=s.total, v=_(" em {since}", since=since) if since else ''))
                        s.flag(sev, msg)
                        dr.findings.append(Finding(sev, dr.device.name, _("Assinantes"), msg))
            v6 = s.v6 if s is not None else None
            if v6 is not None and prev.get("subscribers_v6"):
                p6 = int(prev["subscribers_v6"])
                s.previous_v6 = p6
                if p6 >= int(cfg["ipv6_drop_min"]) and v6 < p6:
                    d6 = 100.0 * (p6 - v6) / p6
                    sev = (Severity.CRITICAL if d6 >= float(cfg["ipv6_drop_pct_critical"]) or v6 == 0 else
                           Severity.WARNING if d6 >= float(cfg["ipv6_drop_pct_warning"]) else None)
                    if sev:
                        p_all = s.previous or 0
                        d_all = 100.0 * (p_all - s.total) / p_all if p_all and s.total < p_all else 0.0
                        when = _(" em {since}", since=since) if since else ""
                        if v6 == 0:
                            msg = _("IPv6 zerou: {p6} → 0 assinantes com IPv6{when}", p6=p6, when=when)
                        else:
                            msg = _("queda de {d6:.0f}% nos assinantes com IPv6: {p6} → {v6}{when}", d6=d6, p6=p6, v6=v6, when=when)
                        v4o, p4o = s.by_stack.get("IPv4"), prev.get("subscribers_v4_only")
                        moved = (v4o - int(p4o)) if v4o is not None and p4o is not None else 0
                        if d_all < d6 / 2:
                            msg += (_(" — só o IPv6 caiu (queda no total: {d_all:.0f}%): DHCPv6/PD, RA ou rota IPv6; os assinantes continuam navegando em IPv4", d_all=d_all))
                            if moved >= (p6 - v6) / 2:
                                msg += (_(". Os só-IPv4 subiram {moved} ({p4o} → {v4o}): os dual-stack estão reconectando sem IPv6 (negociação IPv6CP/DHCPv6 falhando)", moved=moved, p4o=p4o, v4o=v4o))
                        elif v6 > 0:
                            # a queda geral explica a do IPv6: o alarme de "Assinantes" já cobre
                            sev = Severity.INFO
                            msg += _(" — acompanha a queda geral de {d_all:.0f}%", d_all=d_all)
                        s.flag(sev, msg)
                        dr.findings.append(Finding(sev, dr.device.name, _("Assinantes IPv6"), msg))
            n = dr.data.get("nat_sessions")
            if n is not None and prev.get("nat_sessions"):
                p = int(prev["nat_sessions"])
                dr.data["nat_sessions_previous"] = p
                if p >= 1000 and n < p and 100.0 * (p - n) / p >= float(cfg["nat_sessions_drop_pct"]):
                    dr.findings.append(Finding(Severity.CRITICAL, dr.device.name, _("Sessões NAT"),
                                               _("queda de {p:.0f}% nas sessões NAT: {p2} → {n}{v}", p=100.0 * (p - n) / p, p2=p, n=n, v=_(" em {since}", since=since) if since else '')))
            if store is not None:
                store[dr.device.name] = {"ts": run.started_at.isoformat(timespec="seconds"),
                                         "subscribers": s.total if s is not None else None, "nat_sessions": n,
                                         "subscribers_v6": v6,
                                         "subscribers_v4_only": s.by_stack.get("IPv4") if s is not None else None,
                                         "subscribers_v6_only": s.v6_only if s is not None else None}

    def _save_cache(self, run: RunResult, settings: dict[str, Any]) -> None:
        """Grava os membros dos ip-pool-group lidos nesta execução (não na demonstração)."""
        if run.demo:
            return
        fresh = {dr.device.name: {"ts": run.started_at.isoformat(timespec="seconds"),
                                  "groups": dr.data.get("ip_pool_groups") or {}}
                 for dr in run.results if not dr.error and POOL_GROUP_CMD in dr.raw_outputs}
        if not fresh:
            return
        import json
        import os
        from ...core.filelock import locked
        path = self._cache_path(settings)
        try:
            with locked(path):                       # outra coleta do bng pode estar gravando o mesmo cache
                cache = self._load_cache(settings)
                cache.setdefault("pool_groups", {}).update(fresh)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
                os.chmod(tmp, 0o600)
                os.replace(tmp, path)
        except OSError:
            pass

    def demo_state(self, now: datetime) -> dict[str, Any]:
        ts = (now - timedelta(hours=1)).isoformat(timespec="seconds")
        return {"counts": {"BNG-HW-01": {"ts": ts, "subscribers": 18240, "nat_sessions": 1790000,
                                         "subscribers_v6": 13700},
                           "BNG-HW-02": {"ts": ts, "subscribers": 6390, "subscribers_v6": 4880},
                           "BNG-JN-01": {"ts": ts, "subscribers": 5610, "nat_sessions": 805000,
                                         "subscribers_v6": 4310},
                           # JN-02: total estável, IPv6 caiu (DHCPv6/PD) — mostra a regra "só o IPv6 caiu"
                           "BNG-JN-02": {"ts": ts, "subscribers": 3200, "subscribers_v6": 3150},
                           "CGNAT-JN-01": {"ts": ts, "nat_sessions": 760000}}}

    # ------------------------------------------------------------------ histórico, métricas, resumo
    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        objs: dict[str, tuple[str, Any]] = {}
        for r in result.data.get("radius", []):
            objs[f"radius|{r.key}"] = (f"RADIUS {r.address}:{r.port} ({r.group})", r)
        for c in result.data.get("cards", []):
            objs[f"card|{c.name}"] = (f"CGNAT {c.name}", c)
        return objs

    def metrics(self, result) -> dict[str, Any]:
        out: dict[str, Any] = {}
        s = result.data.get("subscribers")
        if s is not None:
            out["subscribers"] = s.total
            if s.v6 is not None:
                out["subscribers_v6"] = s.v6
            if s.v6_only is not None:
                out["subscribers_v6_only"] = s.v6_only
            if getattr(s, "captive", None) is not None:
                out["subscribers_captive"] = s.captive
            lic = subscriber_license(result.data.get("license") or [])
            if lic is not None:
                out["sub_license"] = lic.installed      # limite da licença de assinantes (executivo)
        if result.data.get("nat_sessions") is not None:
            out["nat_sessions"] = result.data["nat_sessions"]
        # capacidade para a tendência no executivo (pools cativos de suspensão/débito ficam de fora):
        # - IPv4: uso por domínio informado pelo equipamento (Huawei) ou, sem ele, grupos e pools fora de grupo;
        # - IPv6: prefixos PD e ND/RA (ou, sem o detalhe, o uso por domínio)
        pools: dict[str, list[Any]] = {}
        dus = [du for du in result.data.get("domain_usage") or []
               if not all(p.captive for p in du.usage.values())]
        v4_dom = [du for du in dus if du.usage.get("ipv4") is not None]
        groups = [g for g in result.data.get("pool_groups") or [] if not g.captive]
        grouped = {p.name for g in result.data.get("pool_groups") or [] for p in g.pools}
        for du in v4_dom:
            p = du.usage["ipv4"]
            pools[f"domínio {', '.join(du.domains)}"] = [p.used, p.total, "domínio IPv4"]   # métrica: texto fixo
        for g in groups:
            if g.used is not None and g.available and not (v4_dom and g.source == "domain"):
                pools[g.name] = [g.used, g.available, "grupo"]
        for p in result.data.get("pools") or []:
            if p.name not in grouped and not p.captive and p.used is not None and p.available:
                pools[p.name] = [p.used, p.available, "pool"]
        v6 = [p for p in result.data.get("pools_v6") or [] if not p.captive and p.used is not None and p.available]
        for p in v6:
            pools[p.name] = [p.used, p.available, "IPv6 PD" if "DELEG" in p.v6_type else "IPv6 ND/RA"]
        if not v6:
            for du in dus:
                for k, kind in (("v6_pd", "IPv6 PD"), ("v6_addr", "IPv6 ND/RA")):
                    p = du.usage.get(k)
                    if p is not None and p.total:
                        pools[f"domínio {', '.join(du.domains)} · {kind}"] = [p.used, p.total, kind]
        if pools:
            out["pools"] = pools
        return out

    def summarize(self, run: RunResult) -> dict[str, Any]:
        subs = [r.data.get("subscribers") for r in run.results if r.data.get("subscribers") is not None]
        pools = [p for r in run.results for p in r.data.get("pools", [])]
        pools_v6 = [p for r in run.results for p in r.data.get("pools_v6", [])]
        v6 = [s.v6 for s in subs if s.v6 is not None]
        nat = [p for r in run.results for p in r.data.get("nat_pools", [])]
        radius = [x for r in run.results for x in r.data.get("radius", [])]
        by_type: dict[str, int] = {}
        for s in subs:
            for k, v in s.by_type.items():
                if k != "VLAN":
                    by_type[k] = by_type.get(k, 0) + v
        findings = run.findings
        return {
            "devices_total": len(run.results),
            "devices_ok": sum(1 for r in run.results if r.severity <= Severity.INFO),
            "devices_unreachable": sum(1 for r in run.results if r.error),
            "subscribers": sum(s.total for s in subs) if subs else None,
            "subscribers_prev": sum(s.previous for s in subs if s.previous is not None) if any(
                s.previous is not None for s in subs) else None,
            "by_type": by_type,
            "subscribers_v6": sum(v6) if v6 else None,
            "v6_share": round(100.0 * sum(v6) / sum(s.total for s in subs if s.v6 is not None), 1)
            if v6 and sum(s.total for s in subs if s.v6 is not None) else None,
            "pools_v6_bad": sum(1 for p in pools_v6 if p.severity >= Severity.WARNING),
            "pools_v6_total": len(pools_v6),
            "pools_bad": sum(1 for p in pools if p.severity >= Severity.WARNING),
            "pools_total": len(pools),
            "pool_max": max(((p.usage, p.name) for p in pools if p.usage is not None), default=None),
            "radius_down": sum(1 for r in radius if r.state == "down"),
            "radius_total": len(radius),
            "nat_sessions": sum(r.data.get("nat_sessions") or 0 for r in run.results),
            "nat_pools_bad": sum(1 for p in nat if p.severity >= Severity.WARNING),
            "nat_pools_total": len(nat),
            "cgnat_devices": sum(1 for r in run.results if "nat_pools" in r.data.get("kinds", [])),
            "critical": sum(1 for x in findings if x.severity == Severity.CRITICAL),
            "warning": sum(1 for x in findings if x.severity == Severity.WARNING),
        }

    def summary_line(self, s: dict[str, Any]) -> str:
        parts = [_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis)", devices_total=s['devices_total'], devices_unreachable=s['devices_unreachable']),
                 (_("{subscribers} assinantes", subscribers=s['subscribers']) if s["subscribers"] is not None else _("assinantes não coletados"))
                 + (_(" ({subscribers_v6} com IPv6)", subscribers_v6=s['subscribers_v6']) if s.get("subscribers_v6") is not None else "")]
        if s["pools_total"]:
            parts.append(_("pools {pools_bad}/{pools_total} com problema", pools_bad=s['pools_bad'], pools_total=s['pools_total']))
        if s.get("pools_v6_total"):
            parts.append(_("pools IPv6 {pools_v6_bad}/{pools_v6_total} com problema", pools_v6_bad=s['pools_v6_bad'], pools_v6_total=s['pools_v6_total']))
        if s["radius_total"]:
            parts.append(f"RADIUS {s['radius_down']}/{s['radius_total']} down")
        if s["cgnat_devices"]:
            parts.append(_("CGNAT em {cgnat_devices} ({nat_sessions} sessões, pools NAT {nat_pools_bad}/{nat_pools_total} com problema)", cgnat_devices=s['cgnat_devices'], nat_sessions=s['nat_sessions'], nat_pools_bad=s['nat_pools_bad'], nat_pools_total=s['nat_pools_total']))
        parts.append(_("{critical} críticos · {warning} alertas", critical=s['critical'], warning=s['warning']))
        return " · ".join(parts)

    def report_context(self, settings: dict[str, Any]) -> dict[str, Any]:
        return {"cfg": module_settings(settings, self.name, self.default_settings)}

    # ------------------------------------------------------------------ demo
    def demo(self):
        samples = resources.files("noc_toolkit.modules.bng") / "samples"

        def read(name: str) -> str:
            return (samples / name).read_text(encoding="utf-8")

        devices = [
            Device("BNG-HW-01", "10.20.0.1", "huawei", series="ne", site="Matriz", role="bng", tags=["bng"],
                   vars={"bng": {"cgnat": True}}),
            Device("BNG-HW-02", "10.20.0.2", "huawei", series="ne", site="Filial Norte", role="bng", tags=["bng"]),
            Device("BNG-JN-01", "10.20.0.11", "juniper", series="mx", site="Matriz", role="bng", tags=["bng"],
                   vars={"bng": {"cgnat": True, "cgnat_card": "spc3"}}),
            Device("BNG-JN-02", "10.20.0.12", "juniper", series="mx", site="Filial Sul", role="bng", tags=["bng"]),
            Device("CGNAT-JN-01", "10.20.0.21", "juniper", series="mx", site="Datacenter", role="cgnat",
                   tags=["cgnat"], vars={"bng": {"subscribers": False, "cgnat": True, "cgnat_card": "msmpc"}}),
            Device("BNG-HW-03", "10.20.0.3", "huawei", series="ne", site="Filial Sul", role="bng", tags=["bng"]),
        ]
        hw = {"display access-user online-total-number": read("huawei_access_user_total.txt"),
              "display ip pool": read("huawei_ip_pool.txt"),
              AAA_CMD: read("huawei_aaa_pool_group.txt"),        # domínios com ip-pool-group + ipv6-pool
              POOL_GROUP_CMD: read("huawei_ip_pool_group.txt"),
              "display radius-server configuration": read("huawei_radius.txt"),
              "display license resource usage": read("huawei_license.txt"),
              DOMAIN_USERS_CMD: read("huawei_access_user_ne40.txt").replace("default1                           : 0",
                                                                           "default1                           : 3")
              .replace("rede-nacional                      : 8703", "rede-nacional                      : 11841"),
              V4_DOMAIN_USAGE: read("huawei_ip_pool_usage_ne40.txt").replace("16378  8561    52%", "36320 25270    69%"),
              V6_DOMAIN_USAGE: read("huawei_ipv6_pool_usage_ne40.txt").replace("7820       2%", "12127       4%")
              .replace("65536    8107      12%", "65536   61815      94%"),
              "display ipv6 pool": read("huawei_ipv6_pool_list.txt"),
              "display ipv6 prefix": read("huawei_ipv6_prefix_list.txt"),
              "display ipv6 prefix prefix_ipv6_ndra": read("huawei_ipv6_prefix_detail_ndra.txt"),
              "display ipv6 prefix prefix_ipv6_pd": read("huawei_ipv6_prefix_detail_pd.txt"),
              "display ipv6 pool pool_ipv6_pd": read("huawei_ipv6_pool_detail_pd.txt"),
              **{f"display ipv6 pool {n}": "" for n in ("pool_ipv6_ndra", "pool-debito-v6", "wan-debito-v6",
                                                        "dhcpv6-pd-suspenso-ipv6", "ndra-suspenso-ipv6")},
              "display ipv6 prefix debito-v6": read("huawei_ipv6_prefix_detail_pd.txt")
              .replace("prefix_ipv6_pd", "debito-v6").replace("2001:DB8:200::", "FD00:DB8::")
              .replace(": 40", ": 48").replace(": 3721", ": 210").replace(": 61815", ": 46"),
              "display ipv6 prefix debito-wan": read("huawei_ipv6_prefix_detail_ndra.txt")
              .replace("prefix_ipv6_ndra", "debito-wan").replace("2001:DB8:D0::", "FD00:DB8:1::")
              .replace(": 44", ": 64").replace(": 250016", ": 65534").replace(": 12127", ": 1"),
              "display nat address-group usage": read("huawei_nat_address_group.txt"),
              "display nat session table size": read("huawei_nat_session.txt"),
              "display nat instance": read("huawei_nat_instance.txt")}
        outputs = {
            "BNG-HW-01": hw,
            "BNG-HW-02": {"display access-user online-total-number": read("huawei2_access_user_total.txt"),
                          "display ip pool": read("huawei_ip_pool_ne40.txt"),
                          AAA_CMD: read("huawei_aaa_domains.txt"),
                          POOL_GROUP_CMD: "",
                          V4_DOMAIN_USAGE: "", V6_DOMAIN_USAGE: "", DOMAIN_USERS_CMD: "",
                          "display radius-server configuration": read("huawei2_radius.txt"),
                          "display license resource usage": read("huawei2_license.txt"),
                          "display ipv6 pool": "",
                          "display ipv6 prefix": "                    ^\nError: Unrecognized command found at '^' position.\n"},
            "BNG-JN-01": {"show subscribers summary": read("juniper_subscribers_summary.txt"),
                          "show network-access address-assignment address-pools": read("juniper_address_pools.txt"),
                          LINK_CMD: read("juniper_pool_links.txt"),
                          "show network-access aaa radius-servers": read("juniper_radius.txt"),
                          "show system license usage": read("juniper_license.txt"),
                          "show dhcpv6 server binding summary": read("juniper_dhcpv6_binding_summary.txt"),
                          "show services nat source pool all": read("juniper_nat_pool_spc3.txt"),
                          "show services sessions count": read("juniper_sessions_count.txt"),
                          "show services service-sets summary": read("juniper_service_sets.txt")},
            "BNG-JN-02": {"show subscribers summary": read("juniper2_subscribers_summary.txt"),
                          "show network-access address-assignment address-pools": read("juniper2_address_pools.txt"),
                          LINK_CMD: "",
                          "show network-access aaa radius-servers": read("juniper2_radius.txt"),
                          "show system license usage": read("juniper2_license.txt"),
                          "show dhcpv6 server binding summary": read("juniper2_dhcpv6_binding_summary.txt")},
            "CGNAT-JN-01": {"show services nat pool detail": read("cgnat_nat_pool_detail.txt"),
                            "show services sessions count": read("cgnat_sessions_count.txt"),
                            "show services service-sets summary": read("cgnat_service_sets.txt")},
        }
        return devices, outputs, {"BNG-HW-03"}


def _guess_kind(cmd: str) -> str:
    c = cmd.lower()
    if "ipv6" in c or "dhcpv6" in c:
        return "ipv6"
    if "domain" in c or "configuration aaa" in c or ("address-assignment" in c and "link" in c):
        return "domains"
    if "nat" in c and ("pool" in c or "address-group" in c):
        return "nat_pools"
    if "session" in c:
        return "sessions"
    if "service-set" in c or "nat instance" in c:
        return "cards"
    if "subscriber" in c or "access-user" in c:
        return "subscribers"
    if "pool" in c:
        return "pools"
    if "radius" in c:
        return "radius"
    if "license" in c:
        return "license"
    return "other"


def _span(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60}h{m % 60:02d}min" if m >= 60 else f"{m} min"


__all__ = ["BngHealthModule", "Pool", "License", "ServiceCard"]
