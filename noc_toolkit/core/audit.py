"""Log de auditoria do painel e dos backups (logs/web-audit.log): só acrescenta, nunca apaga.

Cada linha é um JSON com ``prev`` = SHA-256 da linha anterior: apagar, alterar ou reordenar uma linha quebra a
corrente, e a página Auditoria mostra onde. O arquivo é aberto só em modo de acréscimo (O_APPEND, 600); nenhuma
função do toolkit apaga, trunca ou restaura esse arquivo (a restauração de backup não toca nele). Para impedir
até o dono do arquivo de apagá-lo, o root pode marcá-lo como só-acréscimo: ``sudo chattr +a logs/web-audit.log``
(o scripts/install_web.sh faz isso).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

FILE = "web-audit.log"
_lock = threading.Lock()
GENESIS = "0" * 64


def _h(line: str) -> str:
    return hashlib.sha256(line.rstrip("\n").encode("utf-8")).hexdigest()


def _last_line(path: Path) -> str | None:
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            if not size:
                return None
            fh.seek(max(0, size - 65536))
            lines = fh.read().decode("utf-8", "replace").splitlines()
            return lines[-1] if lines else None
    except OSError:
        return None


def write(log_dir: Path, user: str | None, ip: str | None, action: str, target: str = "", **extra: Any) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    p = log_dir / FILE
    with _lock:
        last = _last_line(p)
        rec = {"ts": datetime.now().isoformat(timespec="seconds"), "user": user, "ip": ip, "action": action,
               "target": target, **extra, "prev": _h(last) if last else GENESIS}
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read(log_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(registros, verificação). A verificação percorre o arquivo inteiro: ok, linhas e onde a corrente quebra."""
    p = log_dir / FILE
    rows: list[dict[str, Any]] = []
    check = {"ok": True, "lines": 0, "broken_at": None, "legacy": 0}
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return rows, check
    prev_line = None
    for i, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            check.update(ok=False, broken_at=check["broken_at"] or i)
            prev_line = line
            continue
        rows.append(rec)
        if "prev" not in rec:                          # linhas de antes da corrente (até a v0.62)
            check["legacy"] += 1
        elif rec["prev"] != (_h(prev_line) if prev_line is not None else GENESIS) and check["broken_at"] is None:
            check.update(ok=False, broken_at=i)
        prev_line = line
    check["lines"] = len(lines)
    return rows, check
