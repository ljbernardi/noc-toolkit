"""Contrato que todo módulo de verificação deve implementar."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..core.models import Device, Finding, RunResult
from ..core.i18n import msg as _


class BaseModule(ABC):
    name: str = ""            # usado na CLI: noc-toolkit <name>
    title: str = ""           # título do relatório
    description: str = ""
    template: str = ""        # template HTML em noc_toolkit/templates
    default_settings: dict[str, Any] = {}
    platforms: frozenset[str] = frozenset()  # plataformas suportadas (vazio = todas)

    def supports(self, device: Device) -> bool:
        # OLT Huawei (série olt) tem CLI SmartAX: só o módulo gpon conversa com ela
        if device.platform == "huawei" and device.series == "olt" and self.name != "gpon":
            return False
        return not self.platforms or device.platform in self.platforms

    def followup_commands(self, device: Device, outputs: dict[str, str], settings: dict[str, Any]) -> list[str]:
        """Comandos de uma 2ª rodada, montados a partir das saídas da 1ª (ex.: uma consulta por PON)."""
        return []

    def is_optional(self, command: str) -> bool:
        """True se a falta de resposta a este comando não deve descartar o resto da coleta do equipamento."""
        return False

    def permission_hint(self, device: Device, command: str) -> str:
        """Complemento da mensagem de comando recusado: a permissão que falta no equipamento (opcional)."""
        return ""

    @abstractmethod
    def commands_for(self, device: Device, settings: dict[str, Any]) -> list[str]:
        """Comandos (somente leitura) a executar no equipamento."""

    @abstractmethod
    def parse(self, device: Device, outputs: dict[str, str]) -> dict[str, Any]:
        """Transforma saídas brutas em dados estruturados."""

    @abstractmethod
    def evaluate(self, device: Device, data: dict[str, Any], settings: dict[str, Any]) -> list[Finding]:
        """Aplica regras e devolve ocorrências."""

    @abstractmethod
    def summarize(self, run: RunResult) -> dict[str, Any]:
        """Indicadores para os cards do relatório."""

    def add_arguments(self, parser) -> None:
        """Opções de CLI específicas do módulo (opcional)."""

    def configure(self, args, settings: dict[str, Any]) -> None:
        """Recebe as opções da CLI antes da execução (opcional)."""

    def history_objects(self, result) -> dict[str, tuple[str, Any]]:
        """{chave: (rótulo, objeto)} para o histórico entre execuções. Objeto pode ter
        is_up, uptime_seconds, flaps e flag(). Vazio = módulo não usa histórico."""
        return {}

    def post_run(self, run, settings: dict[str, Any], state: dict[str, Any] | None) -> None:
        """Depois da coleta: comparação com dados guardados da execução anterior (opcional).

        `state` é um dicionário persistido em history.json só para este módulo (None com --no-history).
        """

    def demo_state(self, now) -> dict[str, Any] | None:
        """Estado fictício da "execução anterior" usado no --demo (opcional)."""
        return None

    def metrics(self, result) -> dict[str, float]:
        """Métricas numéricas do equipamento gravadas no log de eventos (tendência no relatório executivo)."""
        return {}

    def report_context(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Variáveis extras para o template do relatório (opcional)."""
        return {}

    def summary_line(self, summary: dict[str, Any]) -> str:
        """Linha de resumo impressa no terminal ao final da execução."""
        return (_("{devices_total} equipamentos ({devices_unreachable} inalcançáveis) · {critical} críticos · {warning} alertas", devices_total=summary.get('devices_total', 0), devices_unreachable=summary.get('devices_unreachable', 0), critical=summary.get('critical', 0), warning=summary.get('warning', 0)))

    def demo(self) -> tuple[list[Device], dict[str, dict[str, str]], set[str]]:
        """(equipamentos, {equipamento: {comando: saída}}, equipamentos inalcançáveis)."""
        raise NotImplementedError
