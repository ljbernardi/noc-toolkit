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

    def demo(self) -> tuple[list[Device], dict[str, dict[str, str]], set[str]]:
        """(equipamentos, {equipamento: {comando: saída}}, equipamentos inalcançáveis)."""
        raise NotImplementedError
