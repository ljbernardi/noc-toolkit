"""Backup completo dos dados da aplicação (tar.gz) e restauração.

Entra no backup (caminhos relativos à instalação):
    config/          settings.yaml, schedule.yaml, logotipo, backups *.bak-* dos editores
    inventory/       devices.yaml e listas de importação
    .env             senhas dos perfis de credencial
    state/           histórico (events.jsonl, history.json), usuários do painel (hash, 2FA), chave da sessão
                     — sem state/backups, state/web_jobs e state/web_import
    web/config.php   configuração do painel PHP, se houver
    logs/web-audit.log   CÓPIA do log de auditoria (só para arquivo: a restauração nunca o sobrescreve)
    ssh/known_hosts  as host keys SSH conhecidas (ssh.known_hosts_file); na restauração entram só as dos
                     equipamentos que ainda não estão no known_hosts atual — nenhuma chave existente é trocada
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
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable
from .atomicwrite import rewrite
from .filelock import locked
from .i18n import gettext as _

MANIFEST = "MANIFEST.json"
AUDIT_ARC = "logs/web-audit.log"
KH_ARC = "ssh/known_hosts"
NAME_RE = re.compile(r"^noc-toolkit-backup_\d{8}_\d{6}(?:_[a-z0-9-]{1,40})?\.tar\.gz$")
# arquivos em state/backups: .tar.gz, ou .tar.gz.enc com backup.encrypt_local (cifrado com a senha do .env)
LOCAL_NAME_RE = re.compile(r"^noc-toolkit-backup_\d{8}_\d{6}(?:_[a-z0-9-]{1,40})?\.tar\.gz(?:\.enc)?$")
# chave que assina os cookies de sessão do painel: quem tem a chave forja a sessão de qualquer usuário (sem senha
# nem 2FA). Nunca vai no backup; na restauração, a de um backup antigo é ignorada e a atual é trocada.
SESSION_KEY = "web_secret.key"
SESSION_KEY_PREV = "web_secret.prev.key"
# cifra das chaves de API do chat com IA (web/aistore.py): fora do backup, as chaves que vão nele não podem ser lidas
AI_KEY = "web_ai.key"
STATE_SKIP = {"backups", "web_jobs", "web_import", SESSION_KEY, SESSION_KEY_PREV, "web_secret.key.tmp",
              "web_secret.prev.key.tmp", ".web_secret.lock", "web_throttle.json", "web_throttle.json.tmp",
              ".web_throttle.json.lock", AI_KEY}
SECRET_PREFIXES = (".env", "state/")             # restaurados com permissão 600
RESTORABLE = ("config/", "inventory/", "state/", "reports/")
RESTORABLE_FILES = ("web/config.php", ".env")    # nome exato: "web/config.phpx.php" também é código PHP
# arquivos que outros processos leem, alteram e gravam: a restauração usa a mesma trava deles (core/filelock.py)
SHARED = ("config/settings.yaml", "config/schedule.yaml", "inventory/devices.yaml", ".env", "state/web_users.json",
          "state/history.json", "state/bng_cache.json", "state/settings_backups.json", "state/hostkeys.json",
          "state/schedule_runs.jsonl", "state/web_sessions.json", "state/ssh_algos.json", "state/web_ai.json")
PHP_CONFIG = "web/config.php"      # código PHP (o painel PHP faz require): só restaurado com pedido explícito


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
            with_reports: bool = False, known_hosts: Path | None = None) -> list[tuple[Path, str]]:
    """(arquivo no disco, nome no backup)."""
    out: list[tuple[Path, str]] = []

    def walk(base: Path, arc: str, skip: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        if not base.is_dir():
            return
        for p in sorted(base.rglob("*")):
            rel = p.relative_to(base)
            if rel.parts and rel.parts[0] in skip:
                continue
            # travas (core/filelock.py, sempre vazias) e sobra de uma gravação interrompida da cifra do chat com IA
            if p.name.startswith(".") and (p.name.endswith(".lock") or p.name.startswith(f".{AI_KEY}.")):
                continue
            if p.is_file() and not p.is_symlink():
                out.append((p, f"{arc}/{rel.as_posix()}"))

    walk(root / "config", "config")
    walk(root / "inventory", "inventory")
    walk(state_dir, "state", STATE_SKIP)
    for f, arc in ((root / ".env", ".env"), (root / "web" / "config.php", "web/config.php"),
                   (log_dir / "web-audit.log", AUDIT_ARC), (known_hosts, KH_ARC)):
        if f is None:
            continue
        if f.is_file() and not f.is_symlink():
            out.append((f, arc))
    if with_reports and reports_dir is not None:
        walk(reports_dir, "reports")
    return out


def create(root: Path, state_dir: Path, log_dir: Path, reports_dir: Path | None, user: str,
           with_reports: bool = False, label: str = "", version: str = "", known_hosts: Path | None = None,
           encrypt_password: str | None = None) -> Path:
    """Gera o backup em state/backups. Com encrypt_password, o arquivo final é o .tar.gz.enc (o .tar.gz em claro é
    apagado assim que a cifragem termina)."""
    files = collect(root, state_dir, log_dir, reports_dir, with_reports, known_hosts)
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
    if encrypt_password:
        from .backup_crypt import SUFFIX, encrypt_file
        enc = dest.with_name(dest.name + SUFFIX)
        try:
            encrypt_file(dest, enc, encrypt_password)
            os.chmod(enc, 0o600)
        except BaseException:
            enc.unlink(missing_ok=True)
            raise
        finally:
            dest.unlink(missing_ok=True)
        return enc
    return dest


def local_password(settings: dict[str, Any], env: dict[str, str]) -> str | None:
    """Senha para cifrar o backup local: None se backup.encrypt_local estiver desligado. Ligado e sem a senha no
    .env, recusa (melhor não gerar do que gerar em claro achando que está cifrado)."""
    from .backup_crypt import PASSWORD_ENV
    if not ((settings.get("backup") or {}).get("encrypt_local")):
        return None
    pw = (env or {}).get(PASSWORD_ENV) or os.environ.get(PASSWORD_ENV)
    if not pw:
        raise BackupError(_("backup.encrypt_local está ligado, mas falta a senha de criptografia ({password_env} no .env; gere em Backup → Servidor externo → Criptografia)", password_env=PASSWORD_ENV))
    return pw


def list_backups(state_dir: Path) -> list[dict[str, Any]]:
    d = state_dir / "backups"
    if not d.is_dir():
        return []
    out = []
    files = [p for p in d.glob("noc-toolkit-backup_*") if LOCAL_NAME_RE.match(p.name) and p.is_file()]
    for p in sorted(files, key=lambda x: x.name, reverse=True):
        st = p.stat()
        enc = p.name.endswith(".enc")
        base = p.name[:-4] if enc else p.name
        out.append({"name": p.name, "size": st.st_size, "mtime": datetime.fromtimestamp(st.st_mtime),
                    "encrypted": enc, "label": base[len("noc-toolkit-backup_YYYYmmdd_HHMMSS"):-7].lstrip("_")})
    return out


def _safe_name(name: str) -> str:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts or name.startswith(("/", "\\")) or "\\" in name:
        raise BackupError(_("caminho recusado no backup: {v!r}", v=name))
    return p.as_posix()


def inspect(path: Path) -> dict[str, Any]:
    """Confere o arquivo sem extrair: manifesto, tipos e caminhos. Devolve o manifesto."""
    try:
        tar = tarfile.open(path, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise BackupError(_("não é um backup tar.gz válido ({exc})", exc=exc)) from exc
    with tar:
        members = tar.getmembers()
        names = {m.name: m for m in members}
        if MANIFEST not in names:
            raise BackupError(_("backup sem MANIFEST.json — não foi gerado pelo noc-toolkit"))
        man = json.loads(tar.extractfile(names[MANIFEST]).read().decode("utf-8"))  # type: ignore[union-attr]
        if man.get("app") != "noc-toolkit" or not isinstance(man.get("files"), dict):
            raise BackupError(_("MANIFEST.json inválido"))
        for m in members:
            n = _safe_name(m.name)
            if m.name == MANIFEST:
                continue
            if not m.isfile():
                raise BackupError(_("tipo de arquivo recusado no backup: {m} (só arquivos comuns)", m=m.name))
            if n not in (AUDIT_ARC, KH_ARC, *RESTORABLE_FILES) and not n.startswith(RESTORABLE):
                raise BackupError(_("caminho fora do que o backup restaura: {n}", n=n))
            if n not in man["files"]:
                raise BackupError(_("arquivo fora do manifesto: {n}", n=n))
        missing = [n for n in man["files"] if n not in names]
        if missing:
            raise BackupError(_("faltam arquivos do manifesto: {missing}", missing=', '.join(missing[:5])))
    return man


def merge_known_hosts(data: bytes, dest: Path) -> int:
    """Acrescenta ao known_hosts atual as entradas do backup de hosts que ele ainda não conhece.

    Host já conhecido nunca tem a chave trocada (se for diferente, a verificação depois alerta). Entradas com hash
    (|1|...) não dá para comparar pelo nome: ficam de fora.
    """
    import paramiko

    cur = paramiko.HostKeys()
    if dest.is_file():
        try:
            cur.load(str(dest))
        except (OSError, UnicodeDecodeError):
            pass
    add = []
    for ln in data.decode("utf-8", "replace").splitlines():
        parts = ln.split()
        if len(parts) < 3 or ln.lstrip().startswith(("#", "@", "|")):
            continue
        hosts = parts[0].split(",")
        if any(cur.lookup(h) for h in hosts):
            continue
        add.append(ln.strip())
    if add:
        if not dest.parent.exists():
            dest.parent.mkdir(parents=True)
            os.chmod(dest.parent, 0o700)
        new = not dest.exists()
        old = dest.read_bytes() if not new else b""
        with dest.open("ab") as fh:
            if old and not old.endswith(b"\n"):
                fh.write(b"\n")
            fh.write(("\n".join(add) + "\n").encode())
        if new:
            os.chmod(dest, 0o600)
    return len(add)


def restore(path: Path, root: Path, state_dir: Path, reports_dir: Path | None,
            progress: Callable[[str], None] | None = None, known_hosts: Path | None = None,
            php_config: bool = False) -> dict[str, Any]:
    """Restaura sobre a instalação. O log de auditoria do backup é ignorado (o atual continua intacto).

    ``web/config.php`` é código PHP executado pelo painel PHP (``require``): só volta com ``php_config=True``;
    sem isso fica em ``skipped`` e o atual não muda."""
    man = inspect(path)
    restored, skipped = [], []
    kh_added = 0
    with tempfile.TemporaryDirectory(prefix="noc-restore-", dir=state_dir) as tmp, \
            tarfile.open(path, mode="r:gz") as tar:
        for m in tar.getmembers():
            n = _safe_name(m.name)
            if n == MANIFEST:
                continue
            if n in (AUDIT_ARC, f"state/{SESSION_KEY}", f"state/{SESSION_KEY_PREV}", f"state/{AI_KEY}") or \
                    (n == PHP_CONFIG and not php_config):
                skipped.append(n)
                continue
            data = tar.extractfile(m).read()  # type: ignore[union-attr]
            if hashlib.sha256(data).hexdigest() != man["files"][n]["sha256"]:
                raise BackupError(_("arquivo corrompido no backup (SHA-256 não confere): {n}", n=n))
            staged = Path(tmp) / n
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(data)
        # tudo conferido: só agora grava na instalação
        for f in sorted(Path(tmp).rglob("*")):
            if not f.is_file():
                continue
            n = f.relative_to(tmp).as_posix()
            if n == KH_ARC:
                if known_hosts is None:
                    skipped.append(n)
                else:
                    with locked(known_hosts):
                        kh_added = merge_known_hosts(f.read_bytes(), known_hosts)
                continue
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
            with locked(dest, mode=mode) if n in SHARED else nullcontext():
                if dest.exists():
                    rewrite(dest, f.read_bytes())         # mantém dono, grupo e ACL
                else:
                    shutil.copyfile(f, dest)
                    os.chmod(dest, mode)
            restored.append(n)
            if progress:
                progress(n)
    rotated = rotate_session_key(state_dir)
    return {"manifest": {k: v for k, v in man.items() if k != "files"}, "restored": restored, "skipped": skipped,
            "known_hosts_added": kh_added, "session_key_rotated": rotated}


def rotate_session_key(state_dir: Path) -> bool:
    """Apaga a chave de sessão do painel: no próximo início o painel gera outra e todas as sessões abertas (e
    qualquer cookie forjado com a chave antiga) deixam de valer. True se havia chave."""
    had = False
    for name in (SESSION_KEY, SESSION_KEY_PREV):        # a anterior também: cookie antigo não pode sobreviver
        try:
            (Path(state_dir) / name).unlink()
            had = True
        except FileNotFoundError:
            pass
    return had


def remote_plain_problem(name: str, path: Path, password: str | None, plain_ok: bool = False) -> str:
    """Backup baixado do servidor externo: motivo para recusar (ou '' se pode seguir).

    Só a criptografia (AES-256-GCM) prova que o arquivo foi gerado por quem tem a senha; o SHA-256 do manifesto
    confere apenas o arquivo com ele mesmo. Quem controla o destino (ou intercepta a conexão) poderia trocar o backup
    por um montado à mão (usuários do painel, .env, settings). Por isso:

    - nome ``.enc`` com conteúdo sem criptografia: sempre recusado (arquivo trocado);
    - sem criptografia com a senha de criptografia configurada: recusado (os envios saem cifrados);
    - sem criptografia e sem senha configurada: só com confirmação explícita (``plain_ok``).
    """
    from .backup_crypt import is_encrypted
    if is_encrypted(path):
        return ""
    if name.endswith(".enc"):
        return (_("{v} tem nome de backup cifrado, mas o conteúdo não está cifrado — o arquivo no servidor externo foi trocado. Restauração recusada.", v=name))
    if len(password or "") >= 12:
        return (_("{v} não está cifrado, e a senha de criptografia está configurada (os backups enviados saem cifrados). Um backup sem criptografia vindo do servidor externo não tem como provar a origem: restauração recusada. Se tiver certeza de que o arquivo é legítimo, baixe-o, confira e use 'Restaurar de um arquivo'.", v=name))
    if not plain_ok:
        return (_("{v} não está cifrado: não dá para provar que foi gerado por este toolkit. Confirme marcando 'Restaurar mesmo sem criptografia' (e configure a senha de criptografia dos backups).", v=name))
    return ""


def decrypt_for_restore(src: Path, state_dir: Path, password: str | None) -> Path:
    """Backup cifrado (.enc, local ou do servidor externo): decifra em state/backups e devolve o .tar.gz (cópia
    temporária: quem chama apaga depois da restauração). Não cifrado: devolve o próprio arquivo."""
    from .backup_crypt import CryptError, decrypt_file, is_encrypted, plain_name
    if not is_encrypted(src):
        return src
    if not password:
        raise BackupError(_("backup cifrado: informe a senha de criptografia (ou grave NOC_BACKUP_ENCRYPTION_PASSWORD no .env)"))
    name = plain_name(src.name)
    if not NAME_RE.match(name) or name == src.name or (backup_dir(state_dir) / name).exists():
        name = "noc-toolkit-backup_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "_decifrado.tar.gz"
    dest = backup_dir(state_dir) / name
    try:
        decrypt_file(src, dest, password)
    except CryptError as exc:
        raise BackupError(str(exc)) from exc
    return dest
