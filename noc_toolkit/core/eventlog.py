"""Leitura e arquivo mensal do histórico de eventos (state/events.jsonl).

O arquivo só cresce: uma linha por queda, execução e métrica de equipamento. Para não pesar no servidor:

- ``load`` com ``since`` interpreta só as linhas que entram no relatório. As mais antigas são descartadas pela data, sem
  montar o objeto, menos as que o relatório usa como ponto de partida (última execução de cada módulo e última contagem
  de objetos sem descrição de cada equipamento).
- ``archive_old`` leva os eventos com mais de ``general.events_archive_days`` dias para
  ``state/events_arquivo/AAAA-MM.jsonl.gz``. Nada é apagado: um relatório que peça esse período lê o arquivo do mês.
"""
from __future__ import annotations

import contextlib
import gzip
import json
import logging
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Iterator

log = logging.getLogger(__name__)
FOLDER = "events_arquivo"
_DAY = re.compile(rb'^\{"ts": "(\d{4}-\d\d-\d\d)')
_MONTH = re.compile(r"^(\d{4}-\d\d)\.jsonl\.gz$")
SLACK_DAYS = 31                 # só regrava o arquivo quando há um mês ou mais para tirar


def _day(line: bytes) -> str:
    m = _DAY.match(line)
    return m[1].decode() if m else ""


def _first_day(path: Path) -> str:
    """Data do primeiro evento datado ("" se não houver)."""
    with contextlib.suppress(FileNotFoundError), path.open("rb") as fh:
        for line in fh:
            if d := _day(line):
                return d
    return ""


def _archived(path: Path, first: str, until: str) -> Iterator[bytes]:
    """Linhas dos meses arquivados anteriores a ``until`` (o começo do events.jsonl), a partir do mês de ``first``."""
    folder = path.with_name(FOLDER)
    if not until or not folder.is_dir():
        return
    for p in sorted(folder.iterdir()):
        m = _MONTH.match(p.name)
        if not m or m[1] < first[:7] or m[1] > until[:7]:
            continue
        try:
            with gzip.open(p, "rb") as fh:
                yield from (ln for ln in fh if _day(ln) < until)
        except (OSError, EOFError) as exc:
            log.warning("histórico arquivado %s ilegível: %s", p.name, exc)


def _parse(line: bytes) -> dict[str, Any] | None:
    try:
        e = json.loads(line)
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


def load(path: Path, since: date | None = None) -> list[dict[str, Any]]:
    """Eventos do histórico. Com ``since``, os dessa data em diante e os pontos de partida do período."""
    if not path.exists():
        return []
    cut = since.isoformat() if since else ""
    start: dict[tuple[str, ...], dict[str, Any]] = {}
    out: list[dict[str, Any]] = []

    def take(lines: Iterable[bytes]) -> None:
        for line in lines:
            old = bool(cut) and "" < _day(line) < cut
            if old and b'"type": "execucao"' not in line and b'"nodesc"' not in line:
                continue
            e = _parse(line)
            if e is None:
                continue
            if not old:
                out.append(e)
                continue
            key = (str(e.get("type")), str(e.get("module")), str(e.get("device")))
            if key not in start or str(e.get("ts")) >= str(start[key].get("ts")):
                start[key] = e

    if cut and cut < (first := _first_day(path)):
        take(_archived(path, cut, first))
    with path.open("rb") as fh:
        take(fh)
    return sorted(start.values(), key=lambda e: str(e.get("ts"))) + out


def archive_old(path: Path, keep_days: int, today: date | None = None) -> int:
    """Move os eventos com mais de ``keep_days`` dias para os arquivos mensais. Quem chama segura a trava do histórico.

    Repetir é seguro: o mês é regravado sem duplicar linha, e o events.jsonl só encolhe depois de os meses estarem no
    disco."""
    first = _first_day(path) if keep_days > 0 else ""
    limit = (today or date.today()) - timedelta(days=keep_days)
    if not first or first >= (limit - timedelta(days=SLACK_DAYS)).isoformat():
        return 0
    cut = limit.isoformat()
    months: dict[str, list[bytes]] = {}
    with path.open("rb") as fh:
        for line in fh:
            if "" < (d := _day(line)) < cut:
                months.setdefault(d[:7], []).append(line if line.endswith(b"\n") else line + b"\n")
    folder = path.with_name(FOLDER)
    folder.mkdir(mode=0o700, exist_ok=True)
    st = path.stat()
    for month, lines in months.items():
        _add_month(folder / f"{month}.jsonl.gz", lines, st)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with path.open("rb") as src, open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as dst:
            for line in src:
                if not "" < _day(line) < cut:
                    dst.write(line)
            dst.flush()
            os.fsync(dst.fileno())
        from .atomicwrite import copy_access
        copy_access(path, st, str(tmp))                 # dono, grupo (general.state_group) e ACL iguais
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    n = sum(map(len, months.values()))
    log.info("histórico: %d evento(s) de %s a %s foram para %s", n, min(months), max(months), FOLDER)
    return n


def _add_month(dest: Path, lines: list[bytes], st: os.stat_result) -> None:
    have: list[bytes] = []
    if dest.exists():
        with gzip.open(dest, "rb") as fh:
            have = fh.readlines()
    known = set(have)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", filename="") as gz:
                gz.writelines(have + [ln for ln in lines if ln not in known])
            raw.flush()
            os.fsync(raw.fileno())
        os.chmod(tmp, st.st_mode & 0o660)
        with contextlib.suppress(OSError):
            os.chown(tmp, -1, st.st_gid)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
