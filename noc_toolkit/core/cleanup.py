"""Limpeza da pasta de relatórios: apaga HTML, PDF e JSON gerados pelo toolkit com mais de N dias.

Só toca arquivos com o padrão de nome do toolkit (<módulo>_health_AAAAMMDD_HHMMSS[_DEMO].ext e
executivo_quedas_..._AAAAMMDD_HHMMSS[_DEMO].ext); a data vem do nome (ou da modificação, se não der).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from .i18n import gettext as _

_NAME = re.compile(r"^(?:[a-z][a-z0-9-]*_health|executivo_quedas_\d{8}-\d{8})_(\d{8})_(\d{6})(_DEMO)?\.(html|pdf|json)$")


@dataclass
class CleanupResult:
    removed: list[Path] = field(default_factory=list)
    kept: int = 0
    freed: int = 0
    errors: list[str] = field(default_factory=list)


def report_time(path: Path) -> tuple[datetime, bool] | None:
    """(data de geração, é demonstração) para arquivos do toolkit; None para qualquer outro arquivo."""
    m = _NAME.match(path.name)
    if not m:
        return None
    try:
        return datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S"), bool(m[3])
    except ValueError:
        return datetime.fromtimestamp(path.stat().st_mtime), bool(m[3])


def cleanup(directory: Path, keep_days: int, demo_days: int | None = None, dry_run: bool = False,
            now: datetime | None = None) -> CleanupResult:
    now = now or datetime.now()
    res = CleanupResult()
    if not directory.is_dir():
        res.errors.append(_("pasta não encontrada: {directory}", directory=directory))
        return res
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.is_symlink():
            continue
        info = report_time(path)
        if info is None:
            continue
        ts, demo = info
        limit = demo_days if demo and demo_days is not None else keep_days
        if now - ts <= timedelta(days=limit):
            res.kept += 1
            continue
        size = path.stat().st_size
        if not dry_run:
            try:
                path.unlink()
            except OSError as exc:
                res.errors.append(f"{path.name}: {exc}")
                continue
        res.removed.append(path)
        res.freed += size
    return res


def size_label(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"
