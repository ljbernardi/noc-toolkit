"""Registro das execuções das agendas (state/schedule_runs.jsonl), para conferir no painel o que rodou.

Cada execução de ``noc-toolkit schedule run`` grava uma linha "start" e uma "end" (com o resultado de cada
módulo, a duração e o relatório gerado). Uma "start" sem "end" há muito tempo = execução interrompida (processo
morto, servidor reiniciado). Origem: "cron" (agendamento instalado), "painel:<usuário>" (botão Rodar agora) ou
"terminal". O arquivo é só de acréscimo; passa de MAX_LINES, as linhas mais antigas saem.
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import json
import os
import secrets
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

MAX_LINES = 5000
EXIT_LABEL = {0: "ok", 1: "alerta", 2: "crítico", 3: "erro"}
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
    new = not path.exists()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o660)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
        if new:
            os.chmod(path, 0o660)
            if group:
                with contextlib.suppress(KeyError, OSError):
                    os.chown(path, -1, grp.getgrnam(group).gr_gid)
        if os.fstat(fd).st_size > MAX_LINES * 400:          # aparo de vez em quando (cópia + troca atômica)
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_LINES // 2:]
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            os.chmod(tmp, 0o660)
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
                               seconds=r.get("seconds"), status=EXIT_LABEL.get(r.get("rc", 0), "erro"))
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
