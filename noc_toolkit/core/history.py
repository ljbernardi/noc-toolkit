"""Histórico entre execuções: detecta quedas e flaps que aconteceram ENTRE duas verificações.

Como a execução é manual, uma sessão que caiu e voltou entre duas verificações passaria
despercebida. O toolkit guarda, por equipamento, o estado e o uptime de cada objeto
(peer BGP, vizinho IGP, sessão LDP, LSP, PW...) e compara na execução seguinte:

  - estava ativo e o uptime atual é menor que o tempo desde a última verificação
      -> caiu e voltou no intervalo (ALERTA)
  - contador de transições/flaps aumentou -> N novas quedas (ALERTA)
  - estava ativo e sumiu da saída -> desapareceu (ALERTA)
  - estava inativo e agora está ativo -> recuperado (INFO)

Arquivo: <general.state_dir>/history.json (permissão 600). Equipamentos com falha de
coleta mantêm o histórico anterior.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import Finding, RunResult, Severity
from .utils import format_duration

TOLERANCE_S = 120  # margem para relógio/tempo de coleta


class HistoryStore:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, Any] = {}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def apply(self, module, run: RunResult) -> int:
        """Compara com a execução anterior, adiciona ocorrências e atualiza o histórico.

        Retorna o número de ocorrências geradas pelo histórico.
        """
        mod = self.data.setdefault(module.name, {})
        added = 0
        for dr in run.results:
            if dr.error:
                continue  # sem coleta: mantém o histórico anterior deste equipamento
            objs: dict[str, tuple[str, Any]] = module.history_objects(dr)
            prev_dev = mod.get(dr.device.name) or {}
            prev_ts = prev_dev.get("_ts")
            prev_items: dict[str, Any] = prev_dev.get("items") or {}
            elapsed = None
            if prev_ts:
                try:
                    elapsed = (run.started_at - datetime.fromisoformat(prev_ts)).total_seconds()
                except ValueError:
                    elapsed = None
            since = f" (última verificação há {format_duration(int(elapsed))})" if elapsed else ""

            for key, (label, obj) in objs.items():
                p = prev_items.get(key)
                if not p or elapsed is None or elapsed <= 0:
                    continue
                up = bool(getattr(obj, "is_up", True))
                uptime = getattr(obj, "uptime_seconds", None)
                flaps = getattr(obj, "flaps", None)
                msgs: list[tuple[Severity, str]] = []
                already_flap = any("flap" in m or "queda" in m for _, m in getattr(obj, "issues", []))
                if up and p.get("up") and uptime is not None and uptime + TOLERANCE_S < elapsed \
                        and not already_flap:
                    msgs.append((Severity.WARNING, f"Caiu e voltou desde a última verificação: ativo há "
                                                   f"{format_duration(uptime)}{since}"))
                elif up and p.get("up") is False:
                    msgs.append((Severity.INFO, f"Recuperado desde a última verificação{since}"))
                if flaps is not None and p.get("flaps") is not None and flaps > p["flaps"]:
                    msgs.append((Severity.WARNING, f"{flaps - p['flaps']} nova(s) queda(s) desde a última "
                                                   f"verificação{since}"))
                for sev, msg in msgs:
                    if hasattr(obj, "flag"):
                        obj.flag(sev, msg)
                    dr.findings.append(Finding(sev, dr.device.name, label, msg))
                    added += 1

            for key, p in prev_items.items():
                if key not in objs and p.get("up"):
                    msg = f"Desapareceu desde a última verificação (estava ativo){since}"
                    dr.findings.append(Finding(Severity.WARNING, dr.device.name, p.get("label", key), msg))
                    added += 1

            mod[dr.device.name] = {
                "_ts": run.started_at.isoformat(timespec="seconds"),
                "items": {key: {"label": label, "up": bool(getattr(obj, "is_up", True)),
                                "uptime": getattr(obj, "uptime_seconds", None),
                                "flaps": getattr(obj, "flaps", None)}
                          for key, (label, obj) in objs.items()},
            }
        return added
