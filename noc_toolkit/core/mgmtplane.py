"""Plano de gerência das caixas (módulo system): Telnet, HTTP e HTTPS habilitados (CRÍTICO) e acesso SSH e SNMP
sem ACL (ALERTA).

Comandos só de leitura, com filtro (include/section), rodados pelo runner FORA do raw_outputs: a configuração de
SNMP tem as comunidades, então a saída nunca vai para o relatório, o JSON ou o --include-raw — só o resultado
interpretado (sim/não e a linha de configuração sem segredos).

Huawei VRP: user-interface vty (acl inbound, protocol inbound), ssh server acl, telnet/http server, snmp-agent acl.
Cisco IOS/XE: line vty (access-class, transport input), ip http server/secure-server, snmp-server community/group.
Juniper: system services (telnet, web-management), filtro de entrada na lo0 (protege SSH/SNMP), snmp clients.
"""
from __future__ import annotations

import re
from typing import Any

from .connection import permission_denied
from .models import Device, Finding, Severity
from . import i18n
from .i18n import N_, mjoin, msg as _

COMMANDS: dict[str, list[str]] = {
    "huawei": ["display current-configuration configuration user-interface",
               "display current-configuration | include ssh",
               "display current-configuration | include telnet",
               "display current-configuration | include http",
               "display current-configuration | include snmp-agent"],
    "cisco_ios": ["show running-config | section line vty",
                  "show running-config | include ip http",
                  "show running-config | include snmp-server"],
    "juniper": ["show configuration system services | display set",
                "show configuration interfaces lo0 | display set",
                "show configuration snmp | display set"],
}
COMMANDS["cisco_xe"] = COMMANDS["cisco_ios"]

CODES = {
    "mgmt.telnet": N_("Telnet habilitado"),
    "mgmt.http": N_("HTTP (gerência web) habilitado"),
    "mgmt.https": N_("HTTPS (gerência web) habilitado"),
    "mgmt.ssh_acl": N_("Acesso SSH/VTY sem ACL"),
    "mgmt.snmp_acl": N_("SNMP sem ACL"),
}


def applies(device: Device, settings: dict[str, Any], module_name: str) -> bool:
    cfg = ((settings.get("modules") or {}).get("system") or {})
    if module_name != "system" or cfg.get("check_management", True) is False:
        return False
    if (device.vars.get("system") or {}).get("check_management") is False:
        return False
    return device.platform in COMMANDS and not (device.platform == "huawei" and device.series == "olt")


def commands(device: Device) -> list[str]:
    return list(COMMANDS.get(device.platform, []))


def _err(out: str) -> bool:
    return bool(re.search(r"^\s*(Error|% ?Invalid|% ?Unrecognized|syntax error|unknown command)", out, re.I | re.M))


def _clean(line: str) -> str:
    """Linha de configuração para o relatório, sem comunidades nem senhas."""
    if isinstance(line, i18n.Msg):          # texto do sistema: limpa as duas versões (tradução e português)
        return i18n.Msg(_clean(str(line)), _clean(line.source))
    s = line.strip()
    s = re.sub(r"(community\s+(?:read|write)?\s*(?:cipher|simple)?\s*)\S+", r"\1***", s, flags=re.I)
    s = re.sub(r"(snmp-server community\s+)\S+", r"\1***", s, flags=re.I)
    s = re.sub(r"(set snmp community\s+)\S+", r"\1***", s, flags=re.I)
    s = re.sub(r"(cipher|password|auth-key|privacy-\w+|authentication-\w+)\s+\S+", r"\1 ***", s, flags=re.I)
    return s[:160]


def _huawei(outs: dict[str, str]) -> dict[str, Any]:
    r: dict[str, Any] = {"evidence": {}}
    ui = outs.get(COMMANDS["huawei"][0], "")
    ssh = outs.get(COMMANDS["huawei"][1], "")
    tel = outs.get(COMMANDS["huawei"][2], "")
    http = outs.get(COMMANDS["huawei"][3], "")
    snmp = outs.get(COMMANDS["huawei"][4], "")
    # VTY: blocos "user-interface vty 0 4" com "acl N inbound" e "protocol inbound ssh|telnet|all"
    vty_blocks, cur = [], None
    for line in ui.splitlines():
        s = line.strip()
        if re.match(r"user-interface\s+vty\s+\d", s):
            cur = {"name": s, "acl": False, "proto": ""}
            vty_blocks.append(cur)
        elif re.match(r"user-interface\s", s) or s == "#":
            cur = None
        elif cur is not None:
            if re.match(r"acl\s+(ipv6\s+)?\S+\s+inbound", s):
                cur["acl"] = True
            m = re.match(r"protocol\s+inbound\s+(\w+)", s)
            if m:
                cur["proto"] = m.group(1).lower()
    ssh_acl_global = bool(re.search(r"^\s*ssh\s+(ipv6\s+)?server\s+acl\s+\S+", ssh, re.M))
    r["ssh_acl"] = ssh_acl_global or (bool(vty_blocks) and all(b["acl"] for b in vty_blocks))
    r["evidence"]["ssh_acl"] = ("ssh server acl" if ssh_acl_global else
                                mjoin("; ", (_("{name}: com acl inbound", name=b['name']) if b['acl']
                                             else _("{name}: sem acl inbound", name=b['name']) for b in vty_blocks))
                                or _("sem user-interface vty na configuração"))
    tel_on = [ln.strip() for ln in tel.splitlines()
              if re.match(r"\s*telnet\s+(ipv6\s+)?server\s+enable\b", ln) and "undo" not in ln]
    vty_tel = [b["name"] for b in vty_blocks if b["proto"] in ("telnet", "all")]
    r["telnet"] = bool(tel_on)
    r["evidence"]["telnet"] = mjoin("; ", tel_on + ([_("protocol inbound telnet/all em {vty}", vty=', '.join(vty_tel))]
                                                    if vty_tel else []))
    http_on = [ln.strip() for ln in http.splitlines() if re.match(r"\s*http\s+server\s+enable\b", ln)]
    https_on = [ln.strip() for ln in http.splitlines() if re.match(r"\s*http\s+secure-server\s+enable\b", ln)]
    r["http"], r["https"] = bool(http_on), bool(https_on)
    r["evidence"]["http"] = "; ".join(http_on)
    r["evidence"]["https"] = "; ".join(https_on)
    lines = [ln for ln in snmp.splitlines() if re.match(r"\s*snmp-agent\b", ln)]
    r["snmp"] = any(re.match(r"\s*snmp-agent\s*$", ln) or re.search(r"community|usm-user|group|sys-info", ln)
                    for ln in lines)
    glob = any(re.match(r"\s*snmp-agent\s+acl\s+\S+", ln) for ln in lines)
    access = [ln for ln in lines if re.search(r"snmp-agent\s+(community|usm-user|group)\b", ln)]
    r["snmp_acl"] = glob or (bool(access) and all(re.search(r"\sacl\s+\S+", ln) for ln in access))
    r["evidence"]["snmp_acl"] = ("snmp-agent acl" if glob else
                                 _("{ln} de {n} comunidade(s)/grupo(s) com acl", ln=sum(1 for ln in access if ' acl ' in ln), n=len(access)) if access else "")
    return r


def _cisco(outs: dict[str, str]) -> dict[str, Any]:
    r: dict[str, Any] = {"evidence": {}}
    vty, http, snmp = (outs.get(c, "") for c in COMMANDS["cisco_ios"])
    blocks, cur = [], None
    for line in vty.splitlines():
        s = line.strip()
        if re.match(r"line\s+vty\s+\d", s):
            cur = {"name": s, "acl": False, "transport": None}
            blocks.append(cur)
        elif cur is not None:
            if re.match(r"access-class\s+\S+\s+in\b", s) or re.match(r"ipv6\s+access-class\s+\S+\s+in\b", s):
                cur["acl"] = True
            m = re.match(r"transport\s+input\s+(.+)", s)
            if m:
                cur["transport"] = m.group(1).lower().split()
    r["ssh_acl"] = bool(blocks) and all(b["acl"] for b in blocks)
    r["evidence"]["ssh_acl"] = (mjoin("; ", (_("{name}: com access-class", name=b['name']) if b['acl']
                                             else _("{name}: sem access-class", name=b['name']) for b in blocks))
                                or _("sem line vty na configuração"))
    tel = [b["name"] for b in blocks if b["transport"] and ({"telnet", "all"} & set(b["transport"]))]
    r["telnet"] = bool(tel)
    r["evidence"]["telnet"] = _("transport input telnet/all em {vty}", vty=', '.join(tel)) if tel else ""
    r["telnet_default"] = [b["name"] for b in blocks if b["transport"] is None]
    on = [ln.strip() for ln in http.splitlines() if re.match(r"\s*ip\s+http\s+server\b", ln)]
    son = [ln.strip() for ln in http.splitlines() if re.match(r"\s*ip\s+http\s+secure-server\b", ln)]
    r["http"], r["https"] = bool(on), bool(son)
    r["evidence"]["http"], r["evidence"]["https"] = "; ".join(on), "; ".join(son)
    comm = [ln for ln in snmp.splitlines() if re.match(r"\s*snmp-server\s+community\s+\S+", ln)]
    groups = [ln for ln in snmp.splitlines() if re.match(r"\s*snmp-server\s+group\s+\S+", ln)]
    r["snmp"] = bool(comm or groups)

    def has_acl(ln: str) -> bool:
        toks = ln.split()
        if toks[1] == "group":
            return "access" in toks
        rest = toks[3:]                       # snmp-server community NOME [view V] RO|RW [ACL] [ipv6 ACL]
        if "view" in rest:
            i = rest.index("view")
            rest = rest[:i] + rest[i + 2:]
        rest = [t for t in rest if t.lower() not in ("ro", "rw")]
        return bool(rest)
    access = comm + groups
    r["snmp_acl"] = bool(access) and all(has_acl(ln) for ln in access)
    r["evidence"]["snmp_acl"] = (_("{ln} de {n} comunidade(s)/grupo(s) com ACL", ln=sum(1 for ln in access if has_acl(ln)), n=len(access))) if access else ""
    return r


def _juniper(outs: dict[str, str]) -> dict[str, Any]:
    r: dict[str, Any] = {"evidence": {}}
    svc, lo0, snmp = (outs.get(c, "") for c in COMMANDS["juniper"])
    r["telnet"] = bool(re.search(r"^set system services telnet\b", svc, re.M))
    r["evidence"]["telnet"] = "set system services telnet" if r["telnet"] else ""
    r["http"] = bool(re.search(r"^set system services web-management http\b", svc, re.M))
    r["https"] = bool(re.search(r"^set system services web-management https\b", svc, re.M))
    r["evidence"]["http"] = "web-management http" if r["http"] else ""
    r["evidence"]["https"] = "web-management https" if r["https"] else ""
    filt = re.findall(r"^set interfaces lo0 unit \d+ family inet6? filter input(?:-list)? (\S+)", lo0, re.M)
    r["ssh_acl"] = bool(filt) or bool(re.search(r"^set system services ssh .*(client|from)", svc, re.M))
    r["evidence"]["ssh_acl"] = (_("filtro de entrada na lo0: {filters}", filters=', '.join(sorted(set(filt)))) if filt
                                else _("sem filtro de entrada na lo0"))
    comm = sorted(set(re.findall(r"^set snmp community (\S+)", snmp, re.M)))
    r["snmp"] = bool(comm) or bool(re.search(r"^set snmp v3", snmp, re.M))
    with_clients = {c for c in comm if re.search(rf"^set snmp community {re.escape(c)} (clients|client-list-name)\b",
                                                 snmp, re.M)}
    r["snmp_acl"] = bool(filt) or (bool(comm) and with_clients == set(comm))
    r["evidence"]["snmp_acl"] = (_("filtro na lo0") if filt else
                                 _("{n} de {n2} comunidade(s) com clients", n=len(with_clients), n2=len(comm)) if comm else "")
    return r


def parse(device: Device, outputs: dict[str, str]) -> dict[str, Any]:
    """Resultado interpretado (sem a saída bruta). status: ok | unknown."""
    bad = [c for c, o in outputs.items() if _err(o)]
    if bad and len(bad) == len(outputs):
        denied = next(filter(None, map(permission_denied, outputs.values())), "")
        if denied:
            return {"status": "unknown", "detail": _("sem permissão para os comandos ({err})", err=denied)}
        return {"status": "unknown", "detail": _("comandos não suportados nesta versão")}
    try:
        res = {"huawei": _huawei, "juniper": _juniper}.get(device.platform, _cisco)(outputs)
    except Exception as exc:  # noqa: BLE001 — nunca derruba a coleta
        return {"status": "unknown", "detail": _("não interpretado ({exc})", exc=exc)}
    res["status"] = "ok"
    res["evidence"] = {k: _clean(v) for k, v in res.get("evidence", {}).items()}
    if bad:
        res["unsupported"] = bad
    return res


def findings(device: Device, info: dict[str, Any]) -> list[Finding]:
    if not info or info.get("status") != "ok":
        if info and info.get("status") == "unknown":
            return [Finding(Severity.INFO, device.name, _("Plano de gerência"),
                            _("não verificado: {detail}", detail=info.get('detail')), code="mgmt.unknown")]
        return []
    ev = info.get("evidence") or {}
    out: list[Finding] = []
    for key, code, name in (("telnet", "mgmt.telnet", "Telnet"), ("http", "mgmt.http", "HTTP"),
                            ("https", "mgmt.https", "HTTPS")):
        if info.get(key):
            out.append(Finding(Severity.CRITICAL, device.name, name,
                               _("{v} habilitado na gerência ({configurado}) — desative e use só SSH", v=name, configurado=ev.get(key) or 'configurado'), code=code))
    if info.get("telnet_default") and not info.get("telnet"):
        out.append(Finding(Severity.WARNING, device.name, "Telnet",
                           _("{telnet_default} sem 'transport input': o padrão de IOS antigos aceita telnet — defina 'transport input ssh'", telnet_default=', '.join(info['telnet_default'])), code="mgmt.telnet"))
    if info.get("ssh_acl") is False:
        out.append(Finding(Severity.WARNING, device.name, _("ACL de SSH"),
                           _("acesso SSH/VTY sem ACL de origem ({ssh_acl}) — restrinja às redes de gerência", ssh_acl=ev.get('ssh_acl', '')), code="mgmt.ssh_acl"))
    if info.get("snmp") and info.get("snmp_acl") is False:
        out.append(Finding(Severity.WARNING, device.name, _("ACL de SNMP"),
                           _("SNMP sem ACL de origem ({acl}) — restrinja aos coletores", acl=ev.get('snmp_acl') or _("nenhuma comunidade/grupo com acl")), code="mgmt.snmp_acl"))
    return out


# ---------------------------------------------------------------------------- demonstração (dados fictícios)
_DEMO = {
    "CORE-HW-01": {
        COMMANDS["huawei"][0]: "#\nuser-interface con 0\n authentication-mode aaa\nuser-interface vty 0 4\n acl 2000 "
                               "inbound\n authentication-mode aaa\n protocol inbound ssh\n#\nreturn\n",
        COMMANDS["huawei"][1]: " stelnet server enable\n ssh server acl 2000\n",
        COMMANDS["huawei"][2]: "",
        COMMANDS["huawei"][3]: " http server enable\n http secure-server enable\n",
        COMMANDS["huawei"][4]: "snmp-agent\nsnmp-agent community read cipher %^%#DEMO%^%# acl 2001\nsnmp-agent sys-info version v2c v3\n",
    },
    "AGG-HW-S-01": {
        COMMANDS["huawei"][0]: "#\nuser-interface vty 0 4\n authentication-mode aaa\n protocol inbound all\n#\n",
        COMMANDS["huawei"][1]: " stelnet server enable\n",
        COMMANDS["huawei"][2]: " telnet server enable\n",
        COMMANDS["huawei"][3]: "",
        COMMANDS["huawei"][4]: "snmp-agent\nsnmp-agent community read cipher %^%#DEMO%^%#\n",
    },
    "CORE-JN-01": {
        COMMANDS["juniper"][0]: "set system services ssh root-login deny\nset system services netconf ssh\n"
                                "set system services web-management https system-generated-certificate\n",
        COMMANDS["juniper"][1]: "set interfaces lo0 unit 0 family inet filter input PROTEGE-RE\n"
                                "set interfaces lo0 unit 0 family inet address 10.255.0.11/32\n",
        COMMANDS["juniper"][2]: "set snmp community demo authorization read-only\n",
    },
    "PE-CSC-01": {
        COMMANDS["cisco_ios"][0]: "line vty 0 4\n access-class 10 in\n transport input ssh telnet\nline vty 5 15\n "
                                  "access-class 10 in\n transport input ssh\n",
        COMMANDS["cisco_ios"][1]: "no ip http server\nip http secure-server\n",
        COMMANDS["cisco_ios"][2]: "snmp-server community demo RO 20\nsnmp-server location Filial Norte\n",
    },
}


def demo_output(device: Device, command: str) -> str:
    return (_DEMO.get(device.name) or {}).get(command, "")
