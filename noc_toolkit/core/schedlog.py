"""Registro das execuções das agendas (state/schedule_runs.jsonl), para conferir no painel o que rodou.

Cada execução de ``noc-toolkit schedule run`` grava uma linha "start" e uma "end" (com o resultado de cada
módulo, a duração e o relatório gerado). Uma "start" sem "end" há muito tempo = execução interrompida (processo
morto, servidor reiniciado). Origem: "cron" (agendamento instalado), "painel:<usuário>" (botão Rodar agora) ou
"terminal". O arquivo é só de acréscimo; passa de MAX_LINES, as linhas mais antigas saem.
"""
from __future__ import annotations

import contextlib
import grp
import json
import os
import secrets
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from . import filelock
from .i18n import gettext as _

MAX_LINES = 5000
EXIT_LABEL = {0: "ok", 1: "alerta", 2: "crítico", 3: "erro", 4: "pulada"}
RC_SKIPPED = 4            # agenda não rodou: sem vaga (general.schedule_max_parallel) no prazo da fila
STALE = timedelta(hours=6)


def origin() -> str:
    o = os.environ.get("NOC_TOOLKIT_ORIGIN", "").strip()
    if o:
        return o[:80]
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            return "terminal"
    except (ValueError, OSError):
        pass
    return "cron"


def _append(path: Path, rec: dict[str, Any], group: str | None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # trava num arquivo à parte: o aparo troca o log, e quem esperasse uma trava no próprio log gravaria no antigo
    with filelock.locked(path, mode=0o660, group=group):
        _append_locked(path, rec, group)


def _append_locked(path: Path, rec: dict[str, Any], group: str | None) -> None:
    new = not path.exists()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o660)
    try:
        os.write(fd, (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
        if new:
            os.chmod(path, 0o660)  # 660 de propósito: painel e coletas com usuários diferentes (general.state_group)  # nosec B103
            if group:
                with contextlib.suppress(KeyError, OSError):
                    os.chown(path, -1, grp.getgrnam(group).gr_gid)
        if os.fstat(fd).st_size > MAX_LINES * 400:          # aparo de vez em quando (cópia + troca atômica)
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_LINES // 2:]
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            os.chmod(tmp, 0o660)  # 660 de propósito: painel e coletas com usuários diferentes (general.state_group)  # nosec B103
            os.replace(tmp, path)
    finally:
        os.close(fd)


class SchedLog:
    def __init__(self, path: Path, group: str | None = None) -> None:
        self.path, self.group = Path(path), group

    def start(self, job: str, modules: list[str], filters: str) -> str:
        rid = datetime.now().strftime("%Y%m%d%H%M%S-") + secrets.token_hex(3)
        _append(self.path, {"id": rid, "event": "start", "job": job, "modules": modules, "filters": filters,
                            "at": datetime.now().isoformat(timespec="seconds"), "origin": origin(),
                            "pid": os.getpid()}, self.group)
        return rid

    def end(self, rid: str, job: str, results: list[dict[str, Any]], started: datetime) -> None:
        worst = max((r["rc"] for r in results), default=0)
        _append(self.path, {"id": rid, "event": "end", "job": job, "results": results, "rc": worst,
                            "at": datetime.now().isoformat(timespec="seconds"),
                            "seconds": round((datetime.now() - started).total_seconds(), 1)}, self.group)

    def skipped(self, rid: str, job: str, reason: str, started: datetime) -> None:
        _append(self.path, {"id": rid, "event": "end", "job": job, "results": [], "rc": RC_SKIPPED,
                            "reason": reason[:300], "at": datetime.now().isoformat(timespec="seconds"),
                            "seconds": round((datetime.now() - started).total_seconds(), 1)}, self.group)

    def runs(self, limit: int = 100) -> list[dict[str, Any]]:
        """Execuções mais recentes primeiro: start + end juntos; sem end = rodando ou interrompida."""
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        by: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for ln in lines:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            rid = r.get("id")
            if not rid:
                continue
            if r.get("event") == "start":
                by[rid] = {**r, "status": "rodando", "results": [], "end": None, "seconds": None, "rc": None}
                order.append(rid)
            elif r.get("event") == "end" and rid in by:
                by[rid].update(end=r.get("at"), results=r.get("results") or [], rc=r.get("rc", 0),
                               seconds=r.get("seconds"), status=EXIT_LABEL.get(r.get("rc", 0), "erro"),
                               reason=r.get("reason", ""))
        now = datetime.now()
        out = []
        for rid in reversed(order):
            r = by[rid]
            try:
                r["start_dt"] = datetime.fromisoformat(r["at"])
            except (KeyError, ValueError):
                continue
            if r["status"] == "rodando" and now - r["start_dt"] > STALE:
                r["status"] = "interrompida"
            out.append(r)
            if len(out) >= limit:
                break
        return out

    def last_by_job(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for r in self.runs(limit=1000):
            out.setdefault(r.get("job", ""), r)
        return out


def for_settings(settings: dict[str, Any], base: Path | None = None) -> SchedLog:
    gen = settings.get("general") or {}
    d = Path(gen.get("state_dir", "state")).expanduser()
    if base is not None and not d.is_absolute():
        d = base / d
    return SchedLog(d / "schedule_runs.jsonl", gen.get("state_group"))


# ---------------------------------------------------------------------------------------------- agendas atrasadas
_NAMES = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
          "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
          "nov": 11, "dec": 12}
_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


def _field(spec: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in spec.lower().split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            step = max(1, int(s))
        if part in ("*", ""):
            a, b = lo, hi
        elif "-" in part:
            x, y = part.split("-", 1)
            a, b = int(_NAMES.get(x, x)), int(_NAMES.get(y, y))
        else:
            a = int(_NAMES.get(part, part))
            b = hi if step > 1 else a
        out.update(range(a, b + 1, step))
    return out


class Cron:
    """Expressão de 5 campos do cron (números, listas, faixas, passos e nomes em inglês)."""

    def __init__(self, expr: str) -> None:
        f = expr.split()
        if len(f) != 5:
            raise ValueError(_("cron inválido: {expr}", expr=expr))
        self.min, self.hour, self.dom, self.mon, dow = (_field(x, *r) for x, r in zip(f, _RANGES))
        self.dow = {d % 7 for d in dow}
        self.dom_any, self.dow_any = f[2] == "*", f[4] == "*"

    def match(self, t: datetime) -> bool:
        if t.minute not in self.min or t.hour not in self.hour or t.month not in self.mon:
            return False
        dom_ok, dow_ok = t.day in self.dom, (t.weekday() + 1) % 7 in self.dow
        if self.dom_any or self.dow_any:          # cron: com os dois restritos, vale um OU outro
            return dom_ok and dow_ok
        return dom_ok or dow_ok

    def last_before(self, t: datetime, lookback: timedelta = timedelta(days=8)) -> datetime | None:
        cur = t.replace(second=0, microsecond=0)
        stop = cur - lookback
        while cur > stop:
            if cur.hour in self.hour and self.match(cur):
                return cur
            cur -= timedelta(minutes=1)
        return None


def missed(jobs: list[Any], runs: list[dict[str, Any]], now: datetime, since: datetime,
           grace: timedelta = timedelta(minutes=20)) -> list[dict[str, Any]]:
    """Agendas ativas cujo último horário previsto (até agora - grace) passou sem nenhuma execução registrada."""
    out = []
    for j in jobs:
        if not getattr(j, "enabled", True):
            continue
        exp = None
        for expr in j.cron:
            try:
                e = Cron(expr).last_before(now - grace)
            except (ValueError, KeyError):
                continue
            if e and (exp is None or e > exp):
                exp = e
        if exp is None or exp < since:
            continue
        mine = [r for r in runs if r.get("job") == j.name]
        if any(r["start_dt"] >= exp - timedelta(minutes=2) for r in mine):
            continue
        out.append({"job": j.name, "expected": exp, "last": mine[0] if mine else None,
                    "modules": list(j.modules)})
    return out


def tracking_since(log: SchedLog) -> datetime:
    """Desde quando as execuções são registradas (marcador criado na primeira consulta)."""
    mark = log.path.with_name(log.path.name + ".since")
    try:
        return datetime.fromisoformat(mark.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pass
    first = None
    try:
        with log.path.open(encoding="utf-8") as fh:
            first = json.loads(fh.readline()).get("at")
    except (OSError, ValueError, AttributeError):
        first = None
    since = datetime.fromisoformat(first) if first else datetime.now()
    try:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(since.isoformat(timespec="seconds"), encoding="utf-8")
    except OSError:
        pass
    return since
