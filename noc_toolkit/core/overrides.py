"""Ajuste de criticidade por equipamento: ``severity_overrides`` no devices.yaml (editável no painel web).

    devices:
      - name: SW-01
        severity_overrides:
          mgmt.https: warning       # item do catálogo (código)
          "GE0/0/1": info           # ou o assunto exato de uma ocorrência (interface, peer, CPU...)
          mgmt.snmp_acl: ok         # ok = some da contagem (fica registrado como ajustado)

Níveis: critical, warning, info, ok. Vale para todos os módulos; a mensagem mostra o ajuste.
"""
from __future__ import annotations

import logging
from typing import Any

from .models import Finding, Severity
from .i18n import N_, msg as _

log = logging.getLogger(__name__)

LEVELS = {"critical": Severity.CRITICAL, "warning": Severity.WARNING, "info": Severity.INFO, "ok": Severity.OK}
LEVEL_LABEL = {"critical": N_("CRÍTICO"), "warning": N_("ALERTA"), "info": "INFO", "ok": N_("OK (ignorar)")}

# itens com código estável (o assunto livre também vale)
CATALOG = {
    "mgmt.telnet": N_("Telnet habilitado (system)"),
    "mgmt.http": N_("HTTP habilitado (system)"),
    "mgmt.https": N_("HTTPS habilitado (system)"),
    "mgmt.ssh_acl": N_("SSH/VTY sem ACL (system)"),
    "mgmt.snmp_acl": N_("SNMP sem ACL (system)"),
    "config.nao_salva": N_("Configuração não salva (Huawei)"),
    "if.sem_descricao": N_("Interfaces ativas sem descrição (environment)"),
    "bgp.sem_descricao": N_("Peers BGP sem descrição (bgp)"),
}


def overrides_of(vars_: dict[str, Any]) -> dict[str, str]:
    raw = vars_.get("severity_overrides") or {}
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        lv = str(v).strip().lower()
        if lv in LEVELS and str(k).strip():
            out[str(k).strip()] = lv
        else:
            log.warning("severity_overrides: nível inválido %r para %r (use %s)", v, k, ", ".join(LEVELS))
    return out


def apply(findings: list[Finding], vars_: dict[str, Any]) -> list[Finding]:
    """Troca a criticidade dos itens ajustados no inventário (pelo código ou pelo assunto exato)."""
    ov = overrides_of(vars_)
    if not ov:
        return findings
    for f in findings:
        lv = ov.get(f.code) if f.code else None
        if lv is None:
            lv = ov.get(f.subject)
        if lv is None:
            continue
        new = LEVELS[lv]
        if new != f.severity:
            f.message += _(" [criticidade ajustada no inventário: {label} → {label2}]", label=f.severity.label, label2=new.label)
            f.severity = new
    return findings
