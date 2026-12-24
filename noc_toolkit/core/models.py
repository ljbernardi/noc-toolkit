"""Modelos de dados compartilhados entre os módulos."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Any


class Severity(IntEnum):
    OK = 0
    INFO = 1
    WARNING = 2
    CRITICAL = 3

    @property
    def label(self) -> str:
        """Rótulo no idioma atual (i18n.Msg: guarda também o português, usado nas chaves das ocorrências)."""
        from .i18n import msg
        return msg({0: "OK", 1: "INFO", 2: "ALERTA", 3: "CRÍTICO"}[int(self)])

    @property
    def css(self) -> str:
        return self.name.lower()


@dataclass
class Device:
    name: str
    host: str
    platform: str  # huawei | juniper | cisco_ios | cisco_xe | cisco_xr | cisco_nxos
    port: int = 22
    site: str = ""
    role: str = ""
    tags: list[str] = field(default_factory=list)
    credential: str = "default"
    vars: dict[str, Any] = field(default_factory=dict)  # dados específicos de módulos (ex.: bgp)
    series: str = ""  # linha do equipamento: ne/s (Huawei), mx/qfx/ex (Juniper); vazio = genérico
    jump_host: str = ""  # nome em jump_hosts (settings.yaml): acesso pelo gateway SSH; vazio = direto

    @property
    def platform_label(self) -> str:
        return f"{self.platform} {self.series.upper()}" if self.series else self.platform


@dataclass
class Finding:
    severity: Severity
    device: str
    subject: str
    message: str
    code: str = ""          # item estável (ex.: mgmt.telnet) — usado no ajuste de criticidade por equipamento
    key: str = ""           # identidade do problema (core/marks.py) — usada nas tratativas do painel
    mark: dict[str, Any] | None = None   # tratativa aplicada (ignorado, criticidade alterada, resolvido não validado)

    @property
    def shown(self) -> bool:
        """Entra na tabela de ocorrências: alerta/crítico, ou rebaixado manualmente (aparece com a seta)."""
        return self.severity >= Severity.WARNING or bool(self.mark and self.mark.get("dir"))


@dataclass
class DeviceResult:
    device: Device
    reachable: bool = False
    error: str | None = None
    elapsed: float = 0.0
    raw_outputs: dict[str, str] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)    # segundos por comando
    skipped: dict[str, str] = field(default_factory=dict)      # comando sem resposta que não derrubou a coleta: motivo
    denied: dict[str, str] = field(default_factory=dict)       # comando negado por falta de permissão: a recusa
    credential: str = ""                                        # perfil de credencial usado
    ssh: dict[str, str] = field(default_factory=dict)           # algoritmos SSH negociados (core/sshinfo.py)
    ssh_legacy: list[str] = field(default_factory=list)         # o que ainda depende de SHA-1 (vazio = atual)
    saved_config: dict[str, Any] = field(default_factory=dict)  # Huawei: compare configuration (core/savedconfig.py)
    mgmt: dict[str, Any] = field(default_factory=dict)          # plano de gerência (core/mgmtplane.py), sem saída bruta
    data: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    @property
    def severity(self) -> Severity:
        if self.error:
            return Severity.CRITICAL
        return max((f.severity for f in self.findings), default=Severity.OK)


@dataclass
class RunResult:
    module: str
    title: str
    started_at: datetime
    finished_at: datetime | None = None
    operator: str = ""
    filters: dict[str, Any] = field(default_factory=dict)
    demo: bool = False
    results: list[DeviceResult] = field(default_factory=list)
    suppressed: list[Finding] = field(default_factory=list)   # marcados como "ignorar" no painel

    @property
    def duration(self) -> float:
        if not self.finished_at:
            return 0.0
        return (self.finished_at - self.started_at).total_seconds()

    @property
    def severity(self) -> Severity:
        return max((r.severity for r in self.results), default=Severity.OK)

    @property
    def findings(self) -> list[Finding]:
        items = [f for r in self.results for f in r.findings]
        return sorted(items, key=lambda f: (-int(f.severity), f.device, f.subject))
