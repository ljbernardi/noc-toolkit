"""Tratativa manual de problemas: marcar como resolvido, ignorar ou alterar a criticidade (state/tratativas.json).

A marcação é feita no painel, direto na linha do relatório, e vale para o **mesmo problema no mesmo equipamento**:
módulo + equipamento + objeto + descrição com os números trocados por "#" (CPU 87% e CPU 95% no mesmo equipamento
são o mesmo problema). Na execução seguinte do módulo:

- **resolvido**: se o problema sumiu (equipamento verificado), a marcação vira "validado"; se continua, ele entra
  no relatório normalmente e a marcação vira "não validado" com "Solução não validada, verifique o relatório X.";
- **ignorar**: o problema sai das ocorrências e da contagem e vai para "Problemas Suprimidos/Ignorados" no fim
  do relatório (até alguém remover a marcação);
- **criticidade**: o problema vem com a criticidade escolhida, só naquele equipamento, com seta ▲/▼ e legenda de
  quem alterou.

O arquivo é pequeno (uma entrada por problema marcado); gravação atômica com trava, permissão 660 e o grupo de
general.state_group (o painel e as coletas podem rodar com usuários diferentes).
"""
from __future__ import annotations

import contextlib
import fcntl
import grp
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from . import i18n
from .models import Finding, RunResult, Severity
from .i18n import N_, msg as _

NUM = re.compile(r"\d+(?:[.,:]\d+)*")
LEVELS = {"critical": Severity.CRITICAL, "warning": Severity.WARNING, "info": Severity.INFO}
ACTIONS = {"resolved": N_("Resolvido"), "ignore": N_("Ignorar"), "severity": N_("Alterar criticidade")}
STATUS_LABEL = {"pendente": N_("Resolvido — aguardando validação"), "validado": N_("Resolvido — validado"),
                "nao_validado": N_("Solução não validada"), "ativo": N_("Ativo"), "removido": N_("Removido")}
MAX_TEXT = 500


def norm(message: str) -> str:
    return NUM.sub("#", message.lower()).strip()


def issue_key(module: str, device: str, subject: str, message: str) -> str:
    # sobre o texto em português (i18n.Msg.source): a chave não muda com o idioma dos relatórios
    subject, message = i18n.source(subject), i18n.source(message)
    raw = "\x1f".join((module, device, subject.strip(), norm(" ".join(message.split()))))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _sev_name(s: Severity) -> str:
    return s.name.lower()


def _fmt(ts: str) -> str:
    return i18n.fmt_dt(ts, "datetime", empty="") if ts else ""


class MarkStore:
    def __init__(self, path: Path, group: str | None = None) -> None:
        self.path = Path(path)
        self.group = group

    def load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        marks = data.get("marks") if isinstance(data, dict) else None
        return marks if isinstance(marks, dict) else {}

    @contextlib.contextmanager
    def edit(self) -> Iterator[dict[str, dict[str, Any]]]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + ".lock")
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o660)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            marks = self.load()
            yield marks
            self._write(marks)
        finally:
            os.close(fd)

    def _write(self, marks: dict[str, dict[str, Any]]) -> None:
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o660)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "marks": marks}, fh, ensure_ascii=False, indent=1)
        if self.group:
            with contextlib.suppress(KeyError, OSError):
                os.chown(tmp, -1, grp.getgrnam(self.group).gr_gid)
        os.chmod(tmp, 0o660)  # 660 de propósito: painel e coletas com usuários diferentes (general.state_group)  # nosec B103
        os.replace(tmp, self.path)

    # ------------------------------------------------------------------ painel
    def set(self, *, key: str, module: str, device: str, subject: str, message: str, severity: str, action: str,
            by: str, report: str, level: str = "", comment: str = "") -> dict[str, Any]:
        if action not in ACTIONS:
            raise ValueError(_("ação inválida"))
        if severity not in ("critical", "warning", "info"):
            raise ValueError(_("criticidade atual inválida"))
        if action == "severity":
            if level not in LEVELS:
                raise ValueError(_("escolha a nova criticidade"))
            if level == severity:
                raise ValueError(_("a nova criticidade é igual à atual"))
        now = datetime.now().isoformat(timespec="seconds")
        m = {"key": key, "module": module, "device": device[:MAX_TEXT], "subject": subject[:MAX_TEXT],
             "message": message[:MAX_TEXT], "severity_orig": severity, "action": action,
             "level": level if action == "severity" else "", "by": by, "at": now, "report": report,
             "comment": comment.strip()[:MAX_TEXT], "active": True,
             "status": "pendente" if action == "resolved" else "ativo", "note": "", "checked_report": ""}
        with self.edit() as marks:
            old = marks.get(key)
            if old:
                m["history"] = (old.get("history") or [])[-19:] + [
                    {k: old.get(k) for k in ("action", "level", "status", "by", "at", "note", "comment")}]
            marks[key] = m
        return m

    def remove(self, key: str, by: str) -> dict[str, Any] | None:
        with self.edit() as marks:
            m = marks.get(key)
            if not m:
                return None
            m["active"] = False
            m["status"] = "removido"
            m["note"] = _("Marcação removida por {by} em {m}.", by=by, m=i18n.fmt_dt(datetime.now()))
            return dict(m)

    # ------------------------------------------------------------------ execução do módulo
    def apply(self, run: RunResult, report: str) -> dict[str, int]:
        """Aplica as marcações ao resultado (antes de gerar o relatório) e valida as de "resolvido"."""
        stats = {"ignored": 0, "severity": 0, "validated": 0, "not_validated": 0}
        if not self.path.exists():
            for dr in run.results:
                for f in dr.findings:
                    f.key = issue_key(run.module, f.device, f.subject, f.message)
            return stats
        with self.edit() as marks:
            for dr in run.results:
                present: set[str] = set()
                keep: list[Finding] = []
                for f in dr.findings:
                    f.key = issue_key(run.module, f.device, f.subject, f.message)
                    present.add(f.key)
                    m = marks.get(f.key)
                    if not m or not m.get("active"):
                        keep.append(f)
                        continue
                    if m["action"] == "ignore":
                        f.mark = _view(m, f.severity)
                        run.suppressed.append(f)
                        m["last_seen"] = report
                        stats["ignored"] += 1
                        continue
                    if m["action"] == "severity" and m.get("level") in LEVELS:
                        new = LEVELS[m["level"]]
                        if new != f.severity:
                            f.mark = _view(m, f.severity, new)
                            f.severity = new
                            stats["severity"] += 1
                        m["last_seen"] = report
                    elif m["action"] == "resolved" and m.get("status") == "pendente":
                        m.update(active=False, status="nao_validado", checked_report=report,
                                 checked_at=datetime.now().isoformat(timespec="seconds"),
                                 note=_("Solução não validada, verifique o relatório {report}.", report=report))
                        f.mark = _view(m, f.severity)
                        stats["not_validated"] += 1
                    keep.append(f)
                dr.findings = keep
                if dr.error or dr.skipped:       # não verificado (todo ou parte): não dá para validar o "resolvido"
                    continue
                for m in marks.values():
                    if (m.get("active") and m.get("action") == "resolved" and m.get("status") == "pendente"
                            and m.get("module") == run.module and m.get("device") == dr.device.name
                            and m.get("key") not in present):
                        m.update(active=False, status="validado", checked_report=report,
                                 checked_at=datetime.now().isoformat(timespec="seconds"),
                                 note=_("Solução validada: o problema não apareceu no relatório {report}.", report=report))
                        stats["validated"] += 1
        run.suppressed.sort(key=lambda f: (-int(f.severity), f.device, f.subject))
        return stats


def _view(m: dict[str, Any], orig: Severity, new: Severity | None = None) -> dict[str, Any]:
    v = {"action": m["action"], "by": m.get("by", ""), "at": _fmt(m.get("at", "")), "comment": m.get("comment", ""),
         "status": m.get("status", ""), "note": m.get("note", ""), "orig": orig.label}
    if new is not None:
        up = new > orig
        v.update(dir="up" if up else "down", new=new.label,
                 tip=(_("Criticidade aumentada de {orig} para {new} por {by} em {at}", orig=orig.label, new=new.label,
                         by=v['by'], at=v['at']) if up else
                      _("Criticidade reduzida de {orig} para {new} por {by} em {at}", orig=orig.label, new=new.label,
                        by=v['by'], at=v['at'])) + (f" — {v['comment']}" if v["comment"] else ""))
    return v


def store_for(settings: dict[str, Any], base: Path | None = None) -> MarkStore:
    gen = settings.get("general") or {}
    d = Path(gen.get("state_dir", "state")).expanduser()
    if base is not None and not d.is_absolute():
        d = base / d
    return MarkStore(d / "tratativas.json", group=gen.get("state_group"))
