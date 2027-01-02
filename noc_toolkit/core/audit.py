"""Log de auditoria do painel e dos backups (logs/web-audit.log): só acrescenta, nunca apaga.

Cada linha é um JSON com ``prev`` = SHA-256 da linha anterior: apagar, alterar ou reordenar uma linha quebra a
corrente, e a página Auditoria mostra onde. O arquivo é aberto só em modo de acréscimo (O_APPEND, 600); nenhuma
função do toolkit apaga, trunca ou restaura esse arquivo (a restauração de backup não toca nele). Para impedir
até o dono do arquivo de apagá-lo, o root pode marcá-lo como só-acréscimo: ``sudo chattr +a logs/web-audit.log``
(o scripts/install_web.sh faz isso).

Assinatura: cada linha nova leva ``mac`` = HMAC-SHA256 da linha (sem o próprio mac) com a chave
``logs/.web-audit.key`` (600, gerada na primeira vez e que nunca vai no backup). Só o encadeamento não impede quem
tem o arquivo de reescrever a corrente inteira de forma coerente; sem a chave, a linha reescrita não tem como ganhar
um mac válido. Opcional: ``general.audit_syslog: true`` manda cada registro também para o syslog (AUTHPRIV), fora
do alcance de quem só mexe nos arquivos do toolkit.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from . import filelock

FILE = "web-audit.log"
KEY_FILE = ".web-audit.key"
GENESIS = "0" * 64
_cfg = {"syslog": False}


def configure(settings: dict[str, Any] | None) -> None:
    """Liga/desliga a cópia para o syslog (general.audit_syslog)."""
    _cfg["syslog"] = bool(((settings or {}).get("general") or {}).get("audit_syslog", False))


def _key(log_dir: Path, create: bool) -> bytes | None:
    p = log_dir / KEY_FILE
    try:
        k = p.read_bytes()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    if not create:
        return None
    k = os.urandom(32)
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:                      # outro processo criou agora: usa a dele
        return p.read_bytes() or None
    with os.fdopen(fd, "wb") as fh:
        fh.write(k)
    return k


def _mac(key: bytes, rec: dict[str, Any]) -> str:
    body = json.dumps({k: v for k, v in rec.items() if k != "mac"}, ensure_ascii=False)
    return hmac.new(key, body.encode("utf-8"), hashlib.sha256).hexdigest()


def _syslog(line: str) -> None:
    try:
        import syslog
        syslog.openlog("noc-toolkit-audit", 0, syslog.LOG_AUTHPRIV)
        syslog.syslog(syslog.LOG_INFO, line)
    except Exception:  # noqa: BLE001 — syslog indisponível não impede a auditoria no arquivo
        pass


def _h(line: str) -> str:
    return hashlib.sha256(line.rstrip("\n").encode("utf-8")).hexdigest()


def _lines(text: str) -> list[str]:
    """Registros do arquivo. Só \\n separa: str.splitlines() também corta em U+0085, U+2028 e U+2029, que o JSON grava como
    estão, e um nome digitado no login com um deles fazia a corrente parecer violada."""
    return (text[:-1] if text.endswith("\n") else text).split("\n") if text else []


def _linked(prev: str, line: str) -> bool:
    """A linha aponta para a anterior? Até a 1.27 o hash de uma linha com esses separadores cobria só o último pedaço."""
    return prev == _h(line) or (len(parts := line.splitlines()) > 1 and prev == _h(parts[-1]))


def _last_line(path: Path) -> str | None:
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            if not size:
                return None
            fh.seek(max(0, size - 65536))
            return _lines(fh.read().decode("utf-8", "replace"))[-1] or None
    except OSError:
        return None


def write(log_dir: Path, user: str | None, ip: str | None, action: str, target: str = "", **extra: Any) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    p = log_dir / FILE
    # a linha leva o hash da anterior: ler a última e gravar a nova é uma operação só, também entre processos
    with filelock.locked(p):
        last = _last_line(p)
        rec = {"ts": datetime.now().isoformat(timespec="seconds"), "user": user, "ip": ip, "action": action,
               "target": target, **{k: v for k, v in extra.items() if k != "mac"},
               "prev": _h(last) if last else GENESIS}
        key = _key(log_dir, create=True)
        if key:
            rec["mac"] = _mac(key, rec)
        line = json.dumps(rec, ensure_ascii=False)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        if _cfg["syslog"]:
            _syslog(line)


def read(log_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(registros, verificação). A verificação percorre o arquivo inteiro: ok, linhas e onde a corrente quebra."""
    p = log_dir / FILE
    rows: list[dict[str, Any]] = []
    check = {"ok": True, "lines": 0, "broken_at": None, "legacy": 0, "signed": 0, "unsigned": 0,
             "bad_mac_at": None, "key": False, "unverified": 0}
    key = _key(log_dir, create=False)
    check["key"] = key is not None
    try:
        lines = _lines(p.read_text(encoding="utf-8"))
    except OSError:
        return rows, check
    prev_line = None
    for i, line in enumerate(lines, 1):
        try:
            rec = json.loads(line)
        except ValueError:
            check.update(ok=False, broken_at=check["broken_at"] or i)
            prev_line = line
            continue
        rows.append(rec)
        if "mac" in rec:
            if key is None:
                check["unverified"] += 1               # chave ausente (ex.: arquivo de outro servidor)
            elif not hmac.compare_digest(str(rec["mac"]), _mac(key, rec)):
                if check["bad_mac_at"] is None:
                    check.update(ok=False, bad_mac_at=i)
            else:
                check["signed"] += 1
        elif "prev" in rec:
            check["unsigned"] += 1                     # de antes da assinatura (até a v1.4.0)
        if "prev" not in rec:                          # linhas de antes da corrente (até a v0.62)
            check["legacy"] += 1
        elif not (_linked(rec["prev"], prev_line) if prev_line is not None else rec["prev"] == GENESIS) \
                and check["broken_at"] is None:
            check.update(ok=False, broken_at=i)
        prev_line = line
    check["lines"] = len(lines)
    return rows, check
