"""Histórico entre execuções: detecta quedas e flaps que aconteceram ENTRE duas verificações.

Como a execução é manual, uma sessão que caiu e voltou entre duas verificações passaria
despercebida. O toolkit guarda, por equipamento, o estado e o uptime de cada objeto
(peer BGP, vizinho IGP, sessão LDP, LSP, PW...) e compara na execução seguinte:

  - estava ativo e o uptime atual é menor que o tempo desde a última verificação
      -> caiu e voltou no intervalo (ALERTA)
  - contador de transições/flaps aumentou -> N novas quedas (ALERTA)
  - estava ativo e sumiu da saída -> desapareceu (ALERTA)
  - estava inativo e agora está ativo -> recuperado (INFO)

Arquivo: <general.state_dir>/history.json (permissão 600). Quem compara e grava segura a trava entre processos do
arquivo (core/filelock.py) do carregamento ao save(): duas coletas ao mesmo tempo não perdem o histórico uma da outra. Equipamentos com falha de
coleta mantêm o histórico anterior.

Com general.state_group (ex.: www-data), o events.jsonl é gravado com permissão 640 e esse grupo, para o
painel web gerar o relatório executivo sem ACL. O grupo vem da pasta state/ com setgid (sudo chgrp www-data
state && sudo chmod 2750 state) ou do chgrp do próprio toolkit, quando o usuário é membro do grupo.

Cada mudança também vira um EVENTO em <state_dir>/events.jsonl (uma linha JSON por evento),
base do relatório executivo (`noc-toolkit executive-report`). Tipos:
  caiu · caiu_e_voltou · novas_quedas (count = N) · desapareceu · recuperado
  inacessivel · acessivel (equipamento) · execucao (resumo de cada verificação)
  metrica (valores numéricos por equipamento, ex.: CPU/memória/disco do módulo system)
"""
from __future__ import annotations

import grp
import json
import logging
import os
import stat
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .models import Finding, RunResult, Severity
from .utils import format_duration
from . import eventlog, i18n
from .i18n import msg as _

TOLERANCE_S = 120  # margem para relógio/tempo de coleta
log = logging.getLogger(__name__)


QUEDA_TYPES = ("caiu", "caiu_e_voltou", "novas_quedas", "desapareceu", "inacessivel")


def apply_group(path: Path, group: str) -> list[str]:
    """Deixa o arquivo legível pelo grupo (640 e o grupo informado). Devolve os avisos (também vão para o log).

    Sem permissão para trocar o grupo (o usuário não é membro dele), avisa com o comando que resolve uma vez só.
    """
    warns: list[str] = []
    try:
        gid = grp.getgrnam(group).gr_gid
    except KeyError:
        warns.append(_("general.state_group: o grupo '{group}' não existe neste servidor", group=group))
    else:
        st = path.stat()
        if st.st_gid != gid:
            try:
                os.chown(path, -1, gid)
            except OSError:
                d = path.parent
                warns.append(_("não consegui pôr {path} no grupo {group} (general.state_group) — rode uma vez: sudo chgrp {group} {d} {path2} && sudo chmod 2750 {d} && sudo chmod 640 {path2}", path=path.name, group=group, d=d, path2=path))
        mode = stat.S_IMODE(path.stat().st_mode)
        if not mode & stat.S_IRGRP:
            try:
                os.chmod(path, (mode | stat.S_IRGRP) & ~stat.S_IWGRP & ~stat.S_IRWXO)
            except OSError:
                warns.append(_("não consegui dar leitura ao grupo em {path} — sudo chmod 640 {path}", path=path))
        dmode = stat.S_IMODE(path.parent.stat().st_mode)
        if not dmode & stat.S_IXGRP and path.parent.stat().st_gid == gid:
            try:
                os.chmod(path.parent, dmode | stat.S_IRGRP | stat.S_IXGRP)
            except OSError:
                pass
    for w in warns:
        log.warning(w)
    return warns


class HistoryStore:
    def __init__(self, path: Path, events_path: Path | None = None, group: str | None = None,
                 archive_days: int = 0):
        self.path = path
        self.archive_days = archive_days
        self.events_path = events_path or path.with_name("events.jsonl")
        self.group = (group or "").strip() or None
        self.events: list[dict[str, Any]] = []
        self.data: dict[str, Any] = {}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}

    def _event(self, run: RunResult, module: str, device: str, etype: str, category: str = "", subject: str = "",
               count: int = 1, detail: str = "", **extra: Any) -> None:
        self.events.append({"ts": run.started_at.isoformat(timespec="seconds"), "module": module, "device": device,
                            "type": etype, "category": category, "subject": subject, "count": count,
                            "detail": detail, **extra})

    def record_run(self, module, run: RunResult, summary: dict[str, Any]) -> None:
        """Evento-resumo de cada execução (contagens de crítico/alerta e inalcançáveis)."""
        self._event(run, module.name, "*", "execucao", detail=module.title,
                    devices=len(run.results), critical=int(summary.get("critical", 0)),
                    warning=int(summary.get("warning", 0)),
                    unreachable=sum(1 for r in run.results if r.error))

    def module_state(self, module_name: str) -> dict[str, Any]:
        """Área livre e persistente de um módulo (ex.: contadores de interface do environment)."""
        return self.data.setdefault("_state", {}).setdefault(module_name, {})

    def record_metrics(self, module, run: RunResult) -> None:
        """Uma linha "metrica" por equipamento com os valores de module.metrics() (ex.: CPU e disco)."""
        for dr in run.results:
            if dr.error:
                continue
            m = dict(module.metrics(dr) or {})
            optics = m.pop("optics", None) or {}
            pools = m.pop("pools", None) or {}
            port_fail = m.pop("port_fail", None) or {}
            cpu_peak = m.pop("cpu_peak", None)
            cpu_top = m.pop("cpu_top", None)
            values = {k: round(float(v), 1) for k, v in m.items() if isinstance(v, (int, float))}
            extra: dict[str, Any] = {}
            if values:
                extra["values"] = values
            if optics:
                extra["optics"] = {k: [round(float(v[0]), 2), None if v[1] is None else round(float(v[1]), 2)]
                                   for k, v in optics.items() if v and v[0] is not None}
            if pools:
                extra["pools"] = {k: [int(v[0]), int(v[1]), str(v[2]) if len(v) > 2 else "pool"]
                                  for k, v in pools.items() if v and v[0] is not None and v[1]}
            if port_fail:
                extra["port_fail"] = {k: round(float(v), 2) for k, v in port_fail.items() if v is not None}
            if cpu_peak and cpu_peak[0] is not None and cpu_peak[1]:
                extra["cpu_peak"] = [round(float(cpu_peak[0]), 1), str(cpu_peak[1])]
            if cpu_top:
                extra["cpu_top"] = [[str(n)[:40], round(float(p), 1)] for n, p in cpu_top[:5]]
            if extra:
                self._event(run, module.name, dr.device.name, "metrica", "Métrica", **extra)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.events:
            fd = os.open(self.events_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640 if self.group else 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                for e in self.events:
                    fh.write(json.dumps(e, ensure_ascii=False) + "\n")
            self.events = []
        if self.group and self.events_path.exists():
            apply_group(self.events_path, self.group)
        try:
            eventlog.archive_old(self.events_path, self.archive_days)
        except (OSError, EOFError) as exc:                    # o histórico segue inteiro no events.jsonl
            log.warning("histórico antigo não arquivado: %s", exc)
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
        category_of = getattr(module, "history_category", None) or (lambda label: label.split()[0] if label else "")
        added = 0
        for dr in run.results:
            dev = dr.device.name
            prev_dev = mod.get(dev) or {}
            if dr.error:
                # sem coleta: mantém o histórico anterior; registra a transição para inacessível
                if prev_dev and prev_dev.get("_reachable", True):
                    self._event(run, module.name, dev, "inacessivel", "Equipamento", dev, detail=dr.error)
                if prev_dev:
                    prev_dev["_reachable"] = False
                continue
            if prev_dev and prev_dev.get("_reachable") is False:
                self._event(run, module.name, dev, "acessivel", "Equipamento", dev)
            old_cred = prev_dev.get("_credential")
            if dr.credential and old_cred and old_cred != dr.credential:
                self._event(run, module.name, dev, "credencial", "Equipamento", dev,
                            detail=_("perfil de credencial {old} → {new}", old=old_cred, new=dr.credential))
                dr.findings.append(Finding(Severity.INFO, dev, "Credencial",
                                           _("perfil de credencial mudou desde a última verificação: {old_cred} → {credential}", old_cred=old_cred, credential=dr.credential)))
            objs: dict[str, tuple[str, Any]] = module.history_objects(dr)
            prev_ts = prev_dev.get("_ts")
            prev_items: dict[str, Any] = prev_dev.get("items") or {}
            elapsed = None
            if prev_ts:
                try:
                    elapsed = (run.started_at - datetime.fromisoformat(prev_ts)).total_seconds()
                except ValueError:
                    elapsed = None
            since = _(" (última verificação há {elapsed})", elapsed=format_duration(int(elapsed))) if elapsed else ""

            for key, (label, obj) in objs.items():
                p = prev_items.get(key)
                if not p or elapsed is None or elapsed <= 0:
                    continue
                up = bool(getattr(obj, "is_up", True))
                uptime = getattr(obj, "uptime_seconds", None)
                flaps = getattr(obj, "flaps", None)
                msgs: list[tuple[Severity, str]] = []
                cat = category_of(label)
                already_flap = any("flap" in i18n.source(m) or "queda" in i18n.source(m)
                                   for _unused, m in getattr(obj, "issues", []))
                came_back = up and p.get("up") and uptime is not None and uptime + TOLERANCE_S < elapsed
                # janela em que a queda ocorreu (para cruzar com picos de CPU no executivo): entre a verificação
                # anterior e esta; "caiu e voltou" tem a hora da volta, estimada pelo uptime
                when = {"window_from": prev_ts}
                if came_back:
                    back = run.started_at - timedelta(seconds=int(uptime))
                    self._event(run, module.name, dev, "caiu_e_voltou", cat, label,
                                detail=_("ativo há {uptime}", uptime=format_duration(uptime)),
                                at=back.isoformat(timespec="seconds"), **when)
                    if not already_flap:
                        msgs.append((Severity.WARNING, _("Caiu e voltou desde a última verificação: ativo há {uptime}{since}", uptime=format_duration(uptime), since=since)))
                elif up and p.get("up") is False:
                    self._event(run, module.name, dev, "recuperado", cat, label)
                    msgs.append((Severity.INFO, _("Recuperado desde a última verificação{since}", since=since)))
                elif not up and p.get("up"):
                    # BGP: o "Up/Down" de uma sessão caída é o tempo desde a queda → hora real da queda
                    if module.name == "bgp" and uptime is not None and 0 <= uptime <= elapsed + TOLERANCE_S:
                        when["at"] = (run.started_at - timedelta(seconds=int(uptime))).isoformat(timespec="seconds")
                    self._event(run, module.name, dev, "caiu", cat, label,
                                detail=str(getattr(obj, "state_raw", "") or getattr(obj, "state", "")), **when)
                if flaps is not None and p.get("flaps") is not None and flaps > p["flaps"]:
                    n = flaps - p["flaps"]
                    if not came_back:
                        self._event(run, module.name, dev, "novas_quedas", cat, label, count=n, **when)
                    msgs.append((Severity.WARNING, _("{n} nova(s) queda(s) desde a última verificação{since}", n=n, since=since)))
                for sev, msg in msgs:
                    if hasattr(obj, "flag"):
                        obj.flag(sev, msg)
                    dr.findings.append(Finding(sev, dr.device.name, i18n.object_name(label), msg))
                    added += 1

            for key, p in prev_items.items():
                if key not in objs and p.get("up"):
                    msg = _("Desapareceu desde a última verificação (estava ativo){since}", since=since)
                    dr.findings.append(Finding(Severity.WARNING, dr.device.name, i18n.object_name(p.get("label", key)), msg))
                    self._event(run, module.name, dev, "desapareceu", category_of(p.get("label", key)),
                                p.get("label", key))
                    added += 1

            mod[dr.device.name] = {
                "_ts": run.started_at.isoformat(timespec="seconds"),
                "_reachable": True,
                "_credential": dr.credential or prev_dev.get("_credential", ""),
                "items": {key: {"label": label, "up": bool(getattr(obj, "is_up", True)),
                                "uptime": getattr(obj, "uptime_seconds", None),
                                "flaps": getattr(obj, "flaps", None)}
                          for key, (label, obj) in objs.items()},
            }
        return added
