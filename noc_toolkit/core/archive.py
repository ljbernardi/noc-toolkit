"""Arquivo mensal dos relatórios antigos.

Relatórios do toolkit (HTML, PDF, JSON e as sugestões .descricoes.txt) com mais de N dias saem da pasta de relatórios
e vão para ``<relatórios>/arquivo/``:

* ``AAAA-MM.tar.gz`` — os arquivos originais do mês, compactados (nada se perde: dá para baixar e abrir);
* ``AAAA-MM.resumo.json`` — as ocorrências de cada relatório de módulo daquele mês (o mesmo que os Totais do servidor
  leem do HTML), para os Totais continuarem contando o histórico sem reabrir milhares de arquivos.

Os originais só são apagados depois que o .tar.gz e o resumo foram gravados e conferidos. Rodar de novo no mesmo mês
acrescenta ao arquivo do mês (não duplica).
"""
from __future__ import annotations

import fcntl
import gzip
import json
import os
import re
import tarfile
import tempfile
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .cleanup import report_time
from .i18n import gettext as _

ARCHIVE_DIR = "arquivo"
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_HEALTH = re.compile(r"^([a-z][a-z0-9-]*)_health_\d{8}_\d{6}(_DEMO)?\.html$")
_DESC = re.compile(r"^(.+_\d{8}_\d{6}(?:_DEMO)?)\.descricoes\.txt$")


@dataclass
class ArchiveResult:
    months: dict[str, dict[str, int]] = field(default_factory=dict)   # mês → arquivos, relatórios, bytes
    moved: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def files(self) -> int:
        return len(self.moved)

    @property
    def freed(self) -> int:
        return sum(m["bytes"] for m in self.months.values())


def archive_dir(reports: Path) -> Path:
    return reports / ARCHIVE_DIR


def _candidates(reports: Path, cutoff: datetime) -> dict[str, list[tuple[Path, datetime]]]:
    by_month: dict[str, list[tuple[Path, datetime]]] = defaultdict(list)
    for p in sorted(reports.iterdir()):
        if not p.is_file() or p.is_symlink():
            continue
        name = p.name
        m = _DESC.match(name)
        info = report_time(p.with_name(m.group(1) + ".html")) if m else report_time(p)
        if info is None:
            continue
        ts = info[0]
        if ts < cutoff:
            by_month[ts.strftime("%Y-%m")].append((p, ts))
    return by_month


@contextmanager
def _locked(folder: Path) -> Iterator[None]:
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _write_tar(target: Path, add: list[Path]) -> set[str]:
    """Reescreve o .tar.gz do mês com o que já tinha + os novos; devolve os nomes que ficaram dentro."""
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".tar.gz", dir=target.parent)
    os.close(fd)
    names: set[str] = set()
    try:
        with tarfile.open(tmp, "w:gz", compresslevel=6) as out:
            if target.exists():
                with tarfile.open(target, "r:gz") as old:
                    for m in old:
                        if not m.isfile() or "/" in m.name or m.name in names:
                            continue
                        out.addfile(m, old.extractfile(m))
                        names.add(m.name)
            for p in add:
                if p.name in names:              # já arquivado antes (mesmo nome): o novo substitui? não — mantém
                    continue
                out.add(str(p), arcname=p.name, recursive=False)
                names.add(p.name)
        with tarfile.open(tmp, "r:gz") as chk:         # confere antes de trocar
            inside = {m.name for m in chk}
        if not {p.name for p in add} <= inside:
            raise OSError(_("conferência do .tar.gz falhou"))
        os.chmod(tmp, 0o640)
        os.replace(tmp, target)
        return inside
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_summary(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "month": path.name[:7], "reports": []}
    with gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write_summary(path: Path, data: dict[str, Any]) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp, 0o640)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def archive(reports: Path, older_than_days: int = 90, now: datetime | None = None,
            dry_run: bool = False) -> ArchiveResult:
    """Arquiva os relatórios com mais de `older_than_days` dias (pela data do nome)."""
    from ..web.totals import _parse_text

    res = ArchiveResult()
    if older_than_days < 1:
        res.errors.append(_("o prazo precisa ser de pelo menos 1 dia"))
        return res
    if not reports.is_dir():
        res.errors.append(_("pasta não encontrada: {reports}", reports=reports))
        return res
    cutoff = (now or datetime.now()) - timedelta(days=older_than_days)
    groups = _candidates(reports, cutoff)
    if not groups:
        return res
    adir = archive_dir(reports)
    if dry_run:
        for month, items in groups.items():
            res.months[month] = {"files": len(items), "reports": sum(1 for p, _unused in items if _HEALTH.match(p.name)),
                                 "bytes": sum(p.stat().st_size for p, _unused in items)}
            res.moved.extend(p for p, _unused in items)
        return res
    with _locked(adir):
        for month, items in sorted(groups.items()):
            files = [p for p, _unused in items]
            try:
                summ_path = adir / f"{month}.resumo.json"
                summ = _read_summary(summ_path)
                known = {r["name"] for r in summ.get("reports", [])}
                added = 0
                for p, ts in items:
                    m = _HEALTH.match(p.name)
                    if not m or p.name in known:
                        continue
                    rows, devs = _parse_text(p.read_text(encoding="utf-8", errors="replace"))
                    summ["reports"].append({"name": p.name, "module": m.group(1), "ts": ts.isoformat(),
                                            "demo": bool(m.group(2)), "rows": [list(r) for r in rows],
                                            "devs": sorted(devs)})
                    added += 1
                summ["reports"].sort(key=lambda r: (r["ts"], r["name"]))
                summ["updated"] = datetime.now().isoformat(timespec="seconds")
                size = sum(p.stat().st_size for p in files)
                _write_tar(adir / f"{month}.tar.gz", files)
                _write_summary(summ_path, summ)
            except (OSError, ValueError, tarfile.TarError) as exc:
                res.errors.append(_("{month}: {exc} — nada apagado deste mês", month=month, exc=exc))
                continue
            for p in files:
                try:
                    p.unlink()
                    res.moved.append(p)
                except OSError as exc:
                    res.errors.append(f"{p.name}: {exc}")
            res.months[month] = {"files": len(files), "reports": added, "bytes": size}
    return res


# ------------------------------------------------------------------ leitura (Totais, página de Relatórios)
_summ_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def months(reports: Path) -> list[dict[str, Any]]:
    """Meses arquivados: [{"month", "tar", "tar_size", "reports", "summary"}], do mais novo ao mais antigo."""
    adir = archive_dir(reports)
    if not adir.is_dir():
        return []
    out = []
    for t in sorted(adir.glob("*.tar.gz"), reverse=True):
        month = t.name[:-7]
        if not MONTH_RE.match(month):
            continue
        s = adir / f"{month}.resumo.json"
        out.append({"month": month, "tar": t.name, "tar_size": t.stat().st_size,
                    "reports": len(load_month(s)) if s.exists() else 0, "summary": s if s.exists() else None})
    return out


def load_month(path: Path) -> list[dict[str, Any]]:
    """Relatórios do resumo de um mês (em memória enquanto o arquivo não muda)."""
    try:
        mt = path.stat().st_mtime
    except OSError:
        return []
    hit = _summ_cache.get(str(path))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        reps = _read_summary(path).get("reports", [])
    except (OSError, ValueError):
        reps = []
    _summ_cache[str(path)] = (mt, reps)
    return reps


_entries_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def totals_entries(reports: Path) -> list[dict[str, Any]]:
    """Entradas no formato dos Totais (com as ocorrências já lidas) para todos os meses arquivados."""
    out: list[dict[str, Any]] = []
    adir = archive_dir(reports)
    if not adir.is_dir():
        return out
    for s in sorted(adir.glob("*.resumo.json")):
        month = s.name[:7]
        if not MONTH_RE.match(month):
            continue
        try:
            mt = s.stat().st_mtime
        except OSError:
            continue
        hit = _entries_cache.get(str(s))
        if hit and hit[0] == mt:
            out.extend(hit[1])
            continue
        ents = []
        for r in load_month(s):
            try:
                ts = datetime.fromisoformat(r["ts"])
            except (KeyError, ValueError):
                continue
            ents.append({"name": r["name"], "module": r["module"], "ts": ts, "demo": bool(r.get("demo")),
                         "path": s, "mtime": mt, "archived": month,
                         "rows": [tuple(x) for x in r.get("rows", [])], "devs": set(r.get("devs", []))})
        _entries_cache[str(s)] = (mt, ents)
        out.extend(ents)
    return out
