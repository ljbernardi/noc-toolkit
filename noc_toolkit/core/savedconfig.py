"""Configuração salva nos Huawei VRP (`compare configuration`), em todos os módulos.

O ``compare configuration`` compara a configuração em execução com o arquivo de inicialização (next-startup) —
é só leitura. Equipamento com configuração **não salva** vira ocorrência CRÍTICA: num reboot ele volta sem as
alterações feitas desde o último ``save``.

Vale para Huawei VRP (NE, linha S, CloudEngine); OLTs SmartAX (MA5600T/MA5800) não têm o comando e ficam de fora.
Desligue com ``general.check_saved_config: false``.
"""
from __future__ import annotations

import re
from typing import Any

from .connection import SAVED_CONFIG_CMD, permission_denied
from .models import Device, Finding, Severity
from .i18n import N_, msg as _

COMMAND = SAVED_CONFIG_CMD          # exceção declarada na política de comandos (core/connection.py)
SUBJECT = N_("Configuração salva")

_DIFF = re.compile(r"\bis not the same as\b|\bnot the same as the next startup\b"
                   r"|=+\s*(?:Current configuration|Configuration file)\s+line", re.I)
_SAME = re.compile(r"\bis the same as the next startup\b|\bconfiguration is the same\b", re.I)
_NOFILE = re.compile(r"next startup configuration file (?:does not exist|is not specified|is null)"
                     r"|no (?:next )?startup configuration|startup (?:configuration )?file (?:does not exist|is null)",
                     re.I)
_ERROR = re.compile(r"^\s*(?:Error:|%\s*\w)|Unrecognized command|Wrong parameter|Incomplete command|authoriz", re.I | re.M)
_DIFF_BLOCK = re.compile(r"=+\s*Current configuration\s+line", re.I)


def applies(device: Device, settings: dict[str, Any]) -> bool:
    """Roda em Huawei VRP (não OLT) se ``general.check_saved_config`` não estiver desligado."""
    if not (settings.get("general") or {}).get("check_saved_config", True):
        return False
    return device.platform == "huawei" and device.series != "olt"


def parse(output: str | None) -> dict[str, Any]:
    """``{"status": "saved" | "unsaved" | "unknown", "diffs": N, "detail": str}``."""
    text = output or ""
    if _NOFILE.search(text):
        return {"status": "unsaved", "diffs": 0, "detail": _("sem arquivo de configuração de inicialização")}
    if _DIFF.search(text):
        n = len(_DIFF_BLOCK.findall(text))
        return {"status": "unsaved", "diffs": n,
                "detail": _("{n} trecho(s) diferente(s) do arquivo de inicialização", n=n) if n else
                          _("diferente do arquivo de inicialização")}
    if _SAME.search(text):
        return {"status": "saved", "diffs": 0, "detail": ""}
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    if permission_denied(text):
        return {"status": "unknown", "diffs": 0, "detail": _("sem permissão para o comando: {first}", first=first[:120])}
    if _ERROR.search(text):
        return {"status": "unknown", "diffs": 0, "detail": _("comando não aceito: {first}", first=first[:120])}
    return {"status": "unknown", "diffs": 0, "detail": _("saída não reconhecida: {first}", first=first[:120]) if first else
            _("saída vazia")}


def finding(device: Device, info: dict[str, Any]) -> Finding | None:
    if info.get("status") == "unsaved":
        return Finding(Severity.CRITICAL, device.name, _(SUBJECT),
                       _("Configuração não salva: running ≠ startup ({detail}). Um reboot perde as alterações — confira e rode 'save'.", detail=info['detail']), code="config.nao_salva")
    if info.get("status") == "unknown":
        return Finding(Severity.INFO, device.name, _(SUBJECT),
                       _("Não foi possível verificar com '{command}' ({detail})", command=COMMAND, detail=info['detail']))
    return None


REPORT_MODULES = ("system",)          # módulos que geram o relatório separado de configuração não salva
REPORT_NAME = "config-nao-salva"     # arquivo: config-nao-salva_health_AAAAMMDD_HHMMSS[_DEMO].html


def write_unsaved_report(run, settings: dict[str, Any], output_dir, source: str = ""):
    """HTML só com os Huawei de configuração não salva — None (nada gravado) quando não há nenhum."""
    import dataclasses

    from .. import __version__
    from .report import _env, claim_run, report_theme, write_html
    from .settings import identity

    bad = [r for r in run.results if (r.saved_config or {}).get("status") == "unsaved"]
    if not bad:
        return None
    checked = [r for r in run.results if r.saved_config]
    sub = dataclasses.replace(run, module=REPORT_NAME, title=_("Configuração não salva — Huawei"), results=bad)
    with claim_run(output_dir, sub) as target:
        html = _env().get_template("config_nao_salva.html").render(
            run=sub, header=identity(settings)["header"], org=identity(settings, with_logo=True), version=__version__,
            theme_default=report_theme(settings), include_raw=False, skip_common_sections=True,
            checked=len(checked), unknown=sum(1 for r in checked if r.saved_config.get("status") == "unknown"),
            source=source,
        )
        return write_html(html, target)


def demo_output(device: Device) -> str:
    """Saída simulada na demo: ~1 em 3 Huawei com configuração não salva (estável entre execuções)."""
    import zlib

    if zlib.crc32(f"{device.name}:cfg".encode()) % 3 == 0:
        return ("Warning: The current configuration is not the same as the next startup configuration file. "
                "There may be several differences, and the following are some of them:\n"
                "====== Current configuration line 112 ======\n interface GigabitEthernet0/3/1\n"
                "  description UPLINK-NOVO\n"
                "====== Configuration file line 111 ======\n interface GigabitEthernet0/3/1\n"
                "  description UPLINK\n")
    return "Info: The current configuration is the same as the next startup configuration file.\n"
