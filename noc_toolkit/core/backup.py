"""Backup completo dos dados da aplicação (tar.gz) e restauração.

Entra no backup (caminhos relativos à instalação):
    config/          settings.yaml, schedule.yaml, logotipo, backups *.bak-* dos editores
    inventory/       devices.yaml e listas de importação
    .env             senhas dos perfis de credencial
    state/           histórico (events.jsonl, history.json), usuários do painel (hash, 2FA), chave da sessão
                     — sem state/backups, state/web_jobs e state/web_import
    web/config.php   configuração do painel PHP, se houver
    logs/web-audit.log   CÓPIA do log de auditoria (só para arquivo: a restauração nunca o sobrescreve)
    reports/         opcional (with_reports): relatórios HTML/PDF/JSON
mais o MANIFEST.json (versão, data, quem gerou, SHA-256 de cada arquivo).

O arquivo tem as senhas (.env) e os segredos do 2FA: fica em state/backups (pasta 700, arquivo 600) e só quem tem
acesso total baixa ou restaura. A restauração confere o manifesto, recusa caminhos absolutos, "..", links e tipos
especiais, faz antes um backup automático do estado atual ("antes-da-restauracao") e nunca toca no log de auditoria.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable

MANIFEST = "MANIFEST.json"
AUDIT_ARC = "logs/web-audit.log"
NAME_RE = re.compile(r"^noc-toolkit-backup_\d{8}_\d{6}(?:_[a-z0-9-]{1,40})?\.tar\.gz$")
STATE_SKIP = {"backups", "web_jobs", "web_import"}
SECRET_PREFIXES = (".env", "state/")             # restaurados com permissão 600
RESTORABLE = ("config/", "inventory/", "state/", "reports/", "web/config.php", ".env")


class BackupError(Exception):
    pass


def backup_dir(state_dir: Path) -> Path:
    d = state_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(root: Path, state_dir: Path, log_dir: Path, reports_dir: Path | None,
            with_reports: bool = False) -> list[tuple[Path, str]]:
    """(arquivo no disco, nome no backup)."""
    out: list[tuple[Path, str]] = []

    def walk(base: Path, arc: str, skip: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        if not base.is_dir():
            return
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(base)
            if rel.parts and rel.parts[0] in skip:
                continue
            if p.is_file() and not p.is_symlink():
                out.append((p, f"{arc}/{rel.as_posix()}"))

    walk(root / "config", "config")
    walk(root / "inventory", "inventory")
    walk(state_dir, "state", STATE_SKIP)
    for f, arc in ((root / ".env", ".env"), (root / "web" / "config.php", "web/config.php"),
                   (log_dir / "web-audit.log", AUDIT_ARC)):
        if f.is_file() and not f.is_symlink():
            out.append((f, arc))
    if with_reports and reports_dir is not None:
        walk(reports_dir, "reports")
    return out


def create(root: Path, state_dir: Path, log_dir: Path, reports_dir: Path | None, user: str,
           with_reports: bool = False, label: str = "", version: str = "") -> Path:
    files = collect(root, state_dir, log_dir, reports_dir, with_reports)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    lab = re.sub(r"[^a-z0-9-]+", "-", label.lower()).strip("-")[:40]
    dest = backup_dir(state_dir) / f"noc-toolkit-backup_{stamp}{'_' + lab if lab else ''}.tar.gz"
    manifest = {"app": "noc-toolkit", "version": version, "created": datetime.now().isoformat(timespec="seconds"),
                "user": user, "with_reports": with_reports,
                "files": {arc: {"sha256": _sha(p), "size": p.stat().st_size} for p, arc in files}}
    fd = os.open(dest.with_suffix(".tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            data = json.dumps(manifest, ensure_ascii=False, indent=1).encode()
            ti = tarfile.TarInfo(MANIFEST)
            ti.size, ti.mtime, ti.mode = len(data), int(datetime.now().timestamp()), 0o600
            tar.addfile(ti, io.BytesIO(data))
            for p, arc in files:
                ti = tar.gettarinfo(str(p), arcname=arc)
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = ""
                with p.open("rb") as fh:
                    tar.addfile(ti, fh)
        os.replace(dest.with_suffix(".tmp"), dest)
    except BaseException:
        Path(dest.with_suffix(".tmp")).unlink(missing_ok=True)
        raise
    os.chmod(dest, 0o600)
    return dest


def list_backups(state_dir: Path) -> list[dict[str, Any]]:
    d = state_dir / "backups"
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("noc-toolkit-backup_*.tar.gz"), reverse=True):
        st = p.stat()
        out.append({"name": p.name, "size": st.st_size, "mtime": datetime.fromtimestamp(st.st_mtime),
                    "label": p.name[len("noc-toolkit-backup_YYYYmmdd_HHMMSS"):-7].lstrip("_")})
    return out


def _safe_name(name: str) -> str:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts or name.startswith(("/", "\\")) or "\\" in name:
        raise BackupError(f"caminho recusado no backup: {name!r}")
    return p.as_posix()


def inspect(path: Path) -> dict[str, Any]:
    """Confere o arquivo sem extrair: manifesto, tipos e caminhos. Devolve o manifesto."""
    try:
        tar = tarfile.open(path, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise BackupError(f"não é um backup tar.gz válido ({exc})") from exc
    with tar:
        members = tar.getmembers()
        names = {m.name: m for m in members}
        if MANIFEST not in names:
            raise BackupError("backup sem MANIFEST.json — não foi gerado pelo noc-toolkit")
        man = json.loads(tar.extractfile(names[MANIFEST]).read().decode("utf-8"))  # type: ignore[union-attr]
        if man.get("app") != "noc-toolkit" or not isinstance(man.get("files"), dict):
            raise BackupError("MANIFEST.json inválido")
        for m in members:
            n = _safe_name(m.name)
            if m.name == MANIFEST:
                continue
            if not m.isfile():
                raise BackupError(f"tipo de arquivo recusado no backup: {m.name} (só arquivos comuns)")
            if n != AUDIT_ARC and not n.startswith(RESTORABLE):
                raise BackupError(f"caminho fora do que o backup restaura: {n}")
            if n not in man["files"]:
                raise BackupError(f"arquivo fora do manifesto: {n}")
        missing = [n for n in man["files"] if n not in names]
        if missing:
            raise BackupError(f"faltam arquivos do manifesto: {', '.join(missing[:5])}")
    return man


def restore(path: Path, root: Path, state_dir: Path, reports_dir: Path | None,
            progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Restaura sobre a instalação. O log de auditoria do backup é ignorado (o atual continua intacto)."""
    man = inspect(path)
    restored, skipped = [], []
    with tempfile.TemporaryDirectory(prefix="noc-restore-", dir=state_dir) as tmp, \
            tarfile.open(path, mode="r:gz") as tar:
        for m in tar.getmembers():
            n = _safe_name(m.name)
            if n == MANIFEST:
                continue
            if n == AUDIT_ARC:
                skipped.append(n)
                continue
            data = tar.extractfile(m).read()  # type: ignore[union-attr]
            if hashlib.sha256(data).hexdigest() != man["files"][n]["sha256"]:
                raise BackupError(f"arquivo corrompido no backup (SHA-256 não confere): {n}")
            staged = Path(tmp) / n
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(data)
        # tudo conferido: só agora grava na instalação
        for f in sorted(Path(tmp).rglob("*")):
            if not f.is_file():
                continue
            n = f.relative_to(tmp).as_posix()
            if n.startswith("state/"):
                dest = state_dir / n[len("state/"):]
            elif n.startswith("reports/"):
                if reports_dir is None:
                    skipped.append(n)
                    continue
                dest = reports_dir / n[len("reports/"):]
            else:
                dest = root / n
            dest.parent.mkdir(parents=True, exist_ok=True)
            secret = n.startswith(SECRET_PREFIXES)
            mode = 0o600 if secret else 0o640
            if dest.exists():
                with dest.open("r+b") as fh:          # mesmo arquivo: mantém dono, grupo e ACL
                    fh.write(f.read_bytes())
                    fh.truncate()
            else:
                shutil.copyfile(f, dest)
                os.chmod(dest, mode)
            restored.append(n)
            if progress:
                progress(n)
    return {"manifest": {k: v for k, v in man.items() if k != "files"}, "restored": restored, "skipped": skipped}
