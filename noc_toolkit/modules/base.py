"""Contrato que todo módulo de verificação deve implementar."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..core.models import Device, Finding, RunResult


class BaseModule(ABC):
    name: str = ""            # usado na CLI: noc-toolkit <name>
    title: str = ""           # título do relatório
    description: str = ""
    template: str = ""        # template HTML em noc_toolkit/templates
    default_settings: dict[str, Any] = {}
    platforms: frozenset[str] = frozenset()  # plataformas suportadas (vazio = todas)

    def supports(self, device: Device) -> bool:
        return not self.platforms or device.platform in self.platforms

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

    def summary_line(self, summary: dict[str, Any]) -> str:
        """Linha de resumo impressa no terminal ao final da execução."""
        return (f"{summary.get('devices_total', 0)} equipamentos "
                f"({summary.get('devices_unreachable', 0)} inalcançáveis) · "
                f"{summary.get('critical', 0)} críticos · {summary.get('warning', 0)} alertas")

    def demo(self) -> tuple[list[Device], dict[str, dict[str, str]], set[str]]:
        """(equipamentos, {equipamento: {comando: saída}}, equipamentos inalcançáveis)."""
        raise NotImplementedError
