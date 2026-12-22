"""Teste de restauração dos backups, sem restaurar: baixa o backup (do servidor externo, ou o local), decifra se for
``.enc``, confere o manifesto e o SHA-256 de cada arquivo e apaga a cópia temporária.

Periódico pelo cron (``noc-toolkit backup --verify``, configurado em ``backup.verify``) ou manual pelo painel.
Falha gera um ALARME (state/backup_verify.json) que aparece em vermelho para todos os administradores até alguém
reconhecer; reconhecido, ele fica aguardando um teste com sucesso (manual ou periódico), que o encerra.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shlex
import shutil
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import backup as bk
from . import backup_remote as remote
from .i18n import gettext as _

STATE_FILE = "backup_verify.json"
HISTORY = 30
VERIFY_DEFAULTS: dict[str, Any] = {"enabled": False, "frequency": "weekly", "weekday": 1, "time": "04:00"}
ESSENTIAL = ("config/settings.yaml", "inventory/devices.yaml")


class VerifyError(Exception):
    pass


def config(settings: dict[str, Any]) -> dict[str, Any]:
    from .backup_auto import _TIME
    cfg = dict(VERIFY_DEFAULTS)
    cfg.update({k: v for k, v in (((settings.get("backup") or {}).get("verify")) or {}).items() if v is not None})
    cfg["enabled"] = bool(cfg.get("enabled"))
    cfg["frequency"] = "daily" if str(cfg.get("frequency")) == "daily" else "weekly"
    cfg["weekday"] = int(cfg.get("weekday") or 0) % 7
    cfg["time"] = str(cfg.get("time")) if _TIME.match(str(cfg.get("time") or "")) else "04:00"
    return cfg


def when_text(cfg: dict[str, Any]) -> str:
    from .backup_auto import WEEKDAYS
    return (f"toda {WEEKDAYS[cfg['weekday']]}" if cfg["frequency"] == "weekly" else "todo dia") + f" às {cfg['time']}"


def cron_line(cfg: dict[str, Any], root: Path, exe: str, log: str, global_args: list[str] | None = None,
              lock_dir: Path | None = None) -> str | None:
    if not cfg["enabled"]:
        return None
    h, m = (int(x) for x in cfg["time"].split(":"))
    dow = str(cfg["weekday"]) if cfg["frequency"] == "weekly" else "*"
    g = " ".join(shlex.quote(a) for a in (global_args or []))
    ld = shlex.quote(str(lock_dir or (Path(root) / "state" / "locks")))
    cmd = (f"cd {shlex.quote(str(root))} && mkdir -p {ld} && flock -n {ld}/backup-verify-cron.lock {shlex.quote(exe)}"
           f"{' ' + g if g else ''} backup --verify >> {shlex.quote(log)} 2>&1")
    return _("# teste de restauração: {cfg}\n{m} {h} * * {dow} {cmd}", cfg=when_text(cfg), m=m, h=h, dow=dow, cmd=cmd)


# ------------------------------------------------------------------------------------------------- conferência
def verify_archive(path: Path) -> dict[str, Any]:
    """Manifesto, caminhos e SHA-256/tamanho de cada arquivo (lê o .tar.gz inteiro, não grava nada)."""
    man = bk.inspect(path)
    files = man["files"]
    checked, total = 0, 0
    with tarfile.open(path, mode="r:gz") as tar:
        for m in tar:
            if m.name == bk.MANIFEST:
                continue
            exp = files.get(m.name)
            fh = tar.extractfile(m)
            if exp is None or fh is None:
                raise VerifyError(_("arquivo inesperado no backup: {m}", m=m.name))
            h = hashlib.sha256()
            size = 0
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
                size += len(chunk)
            if h.hexdigest() != exp.get("sha256") or size != int(exp.get("size", -1)):
                raise VerifyError(_("conteúdo diferente do manifesto (SHA-256/tamanho): {m}", m=m.name))
            checked += 1
            total += size
    missing = [e for e in ESSENTIAL if e not in files]
    if missing:
        raise VerifyError(_("faltam arquivos essenciais no backup: {missing}", missing=', '.join(missing)))
    return {"files": checked, "bytes": total, "created": man.get("created"), "version": man.get("version"),
            "by": man.get("user"), "with_reports": bool(man.get("with_reports"))}


# ------------------------------------------------------------------------------------------------- estado e alarme
def load(state_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((state_dir / STATE_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state_dir: Path, data: dict[str, Any]) -> None:
    p = state_dir / STATE_FILE
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o660)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _locked_update(state_dir: Path, fn: Callable[[dict[str, Any]], Any]) -> Any:
    state_dir.mkdir(parents=True, exist_ok=True)
    lock = state_dir / (STATE_FILE + ".lock")
    fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o660)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = load(state_dir)
        out = fn(data)
        _save(state_dir, data)
        return out
    finally:
        os.close(fd)


def alarm(state_dir: Path) -> dict[str, Any] | None:
    a = load(state_dir).get("alarm")
    return a if isinstance(a, dict) and a.get("state") in ("ativo", "reconhecido") else None


def acknowledge(state_dir: Path, user: str, note: str = "") -> dict[str, Any] | None:
    def fn(data: dict[str, Any]) -> dict[str, Any] | None:
        a = data.get("alarm")
        if not isinstance(a, dict) or a.get("state") != "ativo":
            return None
        a.update(state="reconhecido", ack_by=user, ack_at=datetime.now().isoformat(timespec="seconds"),
                 ack_note=" ".join(note.split())[:300])
        return dict(a)
    return _locked_update(state_dir, fn)


def _record(state_dir: Path, res: dict[str, Any]) -> dict[str, str]:
    """Grava o resultado e atualiza o alarme. Devolve o que mudou no alarme: {"alarm": "aberto"|"encerrado"|...}."""
    def fn(data: dict[str, Any]) -> dict[str, str]:
        hist = [h for h in (data.get("history") or []) if isinstance(h, dict)]
        hist.insert(0, res)
        data["history"] = hist[:HISTORY]
        data["last"] = res
        a = data.get("alarm") if isinstance(data.get("alarm"), dict) else None
        if a and a.get("state") not in ("ativo", "reconhecido"):
            a = None
        if res["ok"]:
            if a:
                a.update(state="encerrado", closed_at=res["finished"], closed_by=res.get("by", ""),
                         closed_file=res.get("file", ""))
                data["last_alarm"] = a
                data["alarm"] = None
                return {"alarm": "encerrado"}
            return {"alarm": ""}
        fail = {"when": res["finished"], "message": res.get("error", ""), "file": res.get("file", ""),
                "origin": res.get("origin", "")}
        if a:
            a["last_fail"] = fail
            a["fails"] = int(a.get("fails") or 1) + 1
            data["alarm"] = a
            return {"alarm": "atualizado"}
        data["alarm"] = {"state": "ativo", "since": res["finished"], "fails": 1, "last_fail": fail,
                         "first_fail": fail}
        return {"alarm": "aberto"}
    return _locked_update(state_dir, fn)


# ------------------------------------------------------------------------------------------------- execução
def run(state_dir: Path, settings: dict[str, Any], env: dict[str, str], who: str, origin: str = "cron",
        name: str = "", source: str = "", audit: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Um teste completo. source: "remoto" (servidor externo), "local" (state/backups) ou "" (externo se ligado,
    senão o local). name vazio = o backup mais recente. Nunca levanta exceção; grava o resultado e o alarme."""
    from .backup_crypt import PASSWORD_ENV as ENC_ENV, CryptError, decrypt_file, is_encrypted
    rcfg = remote.config(settings)
    if not source:
        source = "remoto" if rcfg["enabled"] else "local"
    res: dict[str, Any] = {"started": datetime.now().isoformat(timespec="seconds"), "origin": origin, "by": who,
                           "source": source, "file": name, "ok": False}
    lock_path = state_dir / "locks" / "backup-verify.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lfd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lfd)
        return dict(res, error=_("outro teste de restauração já está rodando"), skipped=True)
    td = Path(tempfile.mkdtemp(prefix=".teste-restauracao-", dir=bk.backup_dir(state_dir)))
    try:
        if source == "remoto":
            res["target"] = remote.describe(rcfg)
            if not name:
                items = remote.list_remote(rcfg, env, settings.get("ssh") or {})
                if not items:
                    raise VerifyError(_("nenhum backup do toolkit em {target}", target=res['target']))
                name = items[0]["name"]
                res["file"] = name
            path = remote.fetch(rcfg, env, name, td, settings.get("ssh") or {})
            res["downloaded"] = path.stat().st_size
        else:
            if not name:
                rows = bk.list_backups(state_dir)
                if not rows:
                    raise VerifyError(_("nenhum backup em state/backups"))
                name = rows[0]["name"]
                res["file"] = name
            if not bk.LOCAL_NAME_RE.match(name) or not (bk.backup_dir(state_dir) / name).is_file():
                raise VerifyError(_("backup {v} não encontrado em state/backups", v=name))
            path = bk.backup_dir(state_dir) / name
        if source != "local" and not is_encrypted(path) and \
                (str(name).endswith(".enc") or len(env.get(ENC_ENV) or "") >= 12):
            raise VerifyError(bk.remote_plain_problem(str(name), path, env.get(ENC_ENV)))
        if is_encrypted(path):
            pw = env.get(ENC_ENV)
            if not pw:
                raise VerifyError(_("backup cifrado e sem a senha de criptografia ({enc_env} no .env)", enc_env=ENC_ENV))
            plain = td / "decifrado.tar.gz"
            decrypt_file(path, plain, pw)
            res["decrypted"] = True
            path = plain
        res["summary"] = verify_archive(path)
        res["ok"] = True
    except (remote.RemoteError, VerifyError, bk.BackupError, CryptError, OSError, tarfile.TarError,
            ValueError) as exc:
        res["error"] = str(exc) or type(exc).__name__
    except Exception as exc:  # noqa: BLE001 — teste nunca derruba o painel/cron
        res["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        shutil.rmtree(td, ignore_errors=True)
        res["finished"] = datetime.now().isoformat(timespec="seconds")
        try:
            change = _record(state_dir, res)
        except OSError as exc:
            change = {"alarm": ""}
            res["error"] = (res.get("error", "") + _("; resultado não gravado: {exc}", exc=exc)).lstrip("; ")
        fcntl.flock(lfd, fcntl.LOCK_UN)
        os.close(lfd)
    if audit is not None:
        try:
            audit("backup-teste-restauracao", res.get("file", ""), resultado="ok" if res["ok"] else "falhou",
                  origem=source, erro=(res.get("error") or "")[:300], alarme=change.get("alarm", ""))
        except Exception:  # noqa: BLE001
            pass
    res["alarm_change"] = change.get("alarm", "")
    return res
