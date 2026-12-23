"""Backup automático: gera o backup no horário (cron), mantém os N mais recentes no servidor e, se configurado,
envia para o servidor externo (FTP, SFTP, SCP ou S3) e aplica a retenção remota.

Configuração em ``backup.auto`` e ``backup.remote`` do settings.yaml. O cron roda ``noc-toolkit backup --auto``;
o resultado da última execução fica em state/backup_auto.json (o painel mostra) e na auditoria.
A retenção local só apaga backups automáticos (``*_automatico.tar.gz``); os gerados à mão ficam.
"""
from __future__ import annotations

from .i18n import N_

import fcntl
import json
import os
import re
import shlex
from datetime import datetime
from pathlib import Path
from typing import Any

from . import backup as bk
from . import backup_remote as remote
from .i18n import gettext as _

LABEL = "automatico"
STATUS_FILE = "backup_auto.json"
WEEKDAYS = (N_("domingo"), N_("segunda"), N_("terça"), N_("quarta"), N_("quinta"), N_("sexta"), N_("sábado"))   # cron: 0 = domingo
AUTO_DEFAULTS: dict[str, Any] = {"enabled": False, "frequency": "daily", "weekday": 0, "time": "02:30", "keep": 7,
                                 "with_reports": False}
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def config(settings: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(AUTO_DEFAULTS)
    cfg.update({k: v for k, v in (((settings.get("backup") or {}).get("auto")) or {}).items() if v is not None})
    cfg["frequency"] = "weekly" if str(cfg.get("frequency")) == "weekly" else "daily"
    cfg["weekday"] = int(cfg.get("weekday") or 0) % 7
    cfg["time"] = str(cfg.get("time") or "02:30") if _TIME.match(str(cfg.get("time") or "")) else "02:30"
    cfg["keep"] = max(1, int(cfg.get("keep") or 7))
    cfg["with_reports"] = bool(cfg.get("with_reports"))
    cfg["enabled"] = bool(cfg.get("enabled"))
    return cfg


def valid_time(t: str) -> bool:
    return bool(_TIME.match(t or ""))


def when_text(cfg: dict[str, Any]) -> str:
    if cfg["frequency"] == "weekly":
        return _("toda {weekday} às {time}", weekday=_(WEEKDAYS[cfg["weekday"]]), time=cfg["time"])
    return _("todo dia às {time}", time=cfg["time"])


def cron_block(cfg: dict[str, Any], root: Path, exe: str, log: str, global_args: list[str] | None = None,
               lock_dir: Path | None = None) -> str | None:
    """Linha do cron do backup automático (None = desligado)."""
    if not cfg["enabled"]:
        return None
    h, m = (int(x) for x in cfg["time"].split(":"))
    dow = str(cfg["weekday"]) if cfg["frequency"] == "weekly" else "*"
    g = " ".join(shlex.quote(a) for a in (global_args or []))
    ld = shlex.quote(str(lock_dir or (Path(root) / "state" / "locks")))
    cmd = (f"cd {shlex.quote(str(root))} && mkdir -p {ld} && flock -n {ld}/backup-auto-cron.lock {shlex.quote(exe)}"
           f"{' ' + g if g else ''} backup --auto >> {shlex.quote(log)} 2>&1")
    from .schedule import one_line
    return "\n".join(["# " + one_line(_("backup automático: {cfg}, mantém {keep} no servidor", cfg=when_text(cfg), keep=cfg['keep'])
                                     + ("" if not cfg.get("_remote") else _(", envia para {remote}", remote=cfg['_remote'])), 300),
                      f"{m} {h} * * {dow} {cmd}"])


def prune_local(state_dir: Path, keep: int) -> list[str]:
    d = bk.backup_dir(state_dir)
    autos = sorted((p.name for p in d.glob("noc-toolkit-backup_*_automatico.tar.gz*") if remote.AUTO_RE.match(p.name)),
                   key=lambda n: n[:-4] if n.endswith(".enc") else n)
    gone = autos[:-keep] if keep and len(autos) > keep else []
    for n in gone:
        (d / n).unlink(missing_ok=True)
    return gone


def load_status(state_dir: Path) -> dict[str, Any]:
    try:
        return json.loads((state_dir / STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_status(state_dir: Path, data: dict[str, Any]) -> None:
    p = state_dir / STATUS_FILE
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def run(root: Path, state_dir: Path, log_dir: Path, reports_dir: Path | None, settings: dict[str, Any],
        env: dict[str, str], who: str, version: str = "", known_hosts: Path | None = None,
        audit: Any = None, origin: str = "cron") -> dict[str, Any]:
    """Uma execução completa. Nunca levanta exceção: o resultado (ok/erro de cada etapa) vai no dicionário."""
    cfg = config(settings)
    rcfg = remote.config(settings)
    st: dict[str, Any] = {"started": datetime.now().isoformat(timespec="seconds"), "origin": origin, "by": who,
                          "ok": False, "file": "", "size": 0, "pruned_local": [], "remote": None}
    lock_path = state_dir / "locks" / "backup-auto.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            st["error"] = _("outro backup automático já está rodando")
            return st
        try:
            dest = bk.create(root, state_dir, log_dir, reports_dir, who, with_reports=cfg["with_reports"],
                             label=LABEL, version=version, known_hosts=known_hosts,
                             encrypt_password=bk.local_password(settings, env))
        except (OSError, bk.BackupError) as exc:
            st["error"] = _("backup não gerado: {exc}", exc=exc)
            _audit(audit, "backup-automatico-falhou", "", erro=st["error"][:200])
            return st
        st.update(file=dest.name, size=dest.stat().st_size)
        st["pruned_local"] = prune_local(state_dir, cfg["keep"])
        _audit(audit, "backup-automatico", dest.name, tamanho=st["size"], apagados=len(st["pruned_local"]))
        st["ok"] = True
        if rcfg["enabled"]:
            r: dict[str, Any] = {"target": remote.describe(rcfg), "ok": False}
            try:
                res = remote.send(dest, rcfg, env, settings.get("ssh") or {})
                r.update(ok=True, location=res.location, pruned=res.pruned, note=res.prune_note)
                _audit(audit, "backup-enviado-externo", dest.name, destino=res.location, apagados=len(res.pruned))
            except remote.RemoteError as exc:
                r["error"] = str(exc)
                st["ok"] = False
                _audit(audit, "backup-envio-externo-falhou", dest.name, destino=r["target"], erro=str(exc)[:300])
            st["remote"] = r
        return st
    finally:
        st["finished"] = datetime.now().isoformat(timespec="seconds")
        try:
            os.close(fd)
        except OSError:
            pass
        if st.get("error") != _("outro backup automático já está rodando"):
            try:
                save_status(state_dir, st)
            except OSError:
                pass


def health(settings: dict[str, Any], state_dir: Path, now: datetime | None = None) -> dict[str, str] | None:
    """Aviso para o Início: último backup automático com erro, ou atrasado (mais de um período + 3 h sem rodar).
    None = tudo certo (ou backup automático desligado)."""
    cfg = config(settings)
    if not cfg["enabled"]:
        return None
    st = load_status(state_dir)
    if not st or not st.get("started"):
        return None
    try:
        started = datetime.fromisoformat(str(st["started"]))
    except ValueError:
        return None
    now = now or datetime.now()
    when = started.strftime("%d/%m/%Y %H:%M")
    if not st.get("ok"):
        r = st.get("remote") or {}
        why = st.get("error") or (_("envio para {target}: {error}", target=r.get('target'), error=r.get('error')) if r and not r.get("ok") else "")
        return {"level": "error", "text": _("O último backup automático ({when}) falhou", when=when) + (f": {why}" if why else "")}
    period_h = 24 * (7 if cfg["frequency"] == "weekly" else 1)
    late = (now - started).total_seconds() / 3600 - period_h
    if late > 3:
        return {"level": "warning", "text": _("Backup automático atrasado: o último rodou em {when} e o esperado é {cfg} (confira o crontab do serviço)", when=when, cfg=when_text(cfg))}
    return None


def _audit(fn: Any, action: str, target: str, **kw: Any) -> None:
    if fn is not None:
        try:
            fn(action, target, **kw)
        except Exception:  # noqa: BLE001 — auditoria não derruba o backup
            pass


def send_existing(path: Path, settings: dict[str, Any], env: dict[str, str]) -> remote.Result:
    """Envia um backup já existente (botão 'Enviar agora' no painel)."""
    return remote.send(path, remote.config(settings), env, settings.get("ssh") or {})
