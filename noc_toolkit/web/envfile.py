"""Senhas dos perfis de credencial no .env (600): grava e remove variáveis sem nunca devolver os valores."""
from __future__ import annotations

import os
import re
from pathlib import Path
from ..core.i18n import gettext as _

VAR_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_DOLLAR = "NOC_TOOLKIT_LITERAL"                   # nome que ninguém define (ver _quote)
_BROKEN = re.compile(r"^([A-Z_][A-Z0-9_]*)='([^']*)'$")
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def defined(path: Path) -> set[str]:
    """Nomes das variáveis com valor no .env (só os nomes)."""
    out: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except OSError:
        return out
    for line in lines:
        m = _LINE.match(line)
        if m and line.split("=", 1)[1].strip() not in ("", "''", '""'):
            out.add(m.group(1))
    return out


def _quote(value: str) -> str:
    if any(c in value for c in "\r\n\0"):
        raise ValueError(_("a senha não pode ter quebra de linha"))
    # o python-dotenv, mesmo entre aspas simples, lê \\ e \' como escape e troca ${NOME} pelo valor da variável: a barra e a
    # aspa vão escapadas, e o $ de "${" sai do valor padrão de uma variável que não existe
    text = value.replace("\\", "\\\\").replace("'", "\\'").replace("${", "${" + _DOLLAR + ":-$}{")
    return f"'{text}'"


def _repair(line: str) -> str:
    """Até a 1.27, senha terminada em barra invertida era gravada sem escape (NOME='abc\\'): a aspa final virava parte do
    valor e a variável seguinte se perdia junto. Regrava a linha com o escape; as outras ficam como estão."""
    m = _BROKEN.match(line)
    return f"{m[1]}={_quote(m[2])}" if m and len(m[2]) - len(m[2].rstrip("\\")) & 1 else line


def needs_repair(path: Path) -> bool:
    try:
        return any(_repair(line) != line for line in Path(path).read_text(encoding="utf-8").split("\n"))
    except OSError:
        return False


def set_var(path: Path, name: str | None, value: str | None) -> None:
    """Grava (ou remove, com value=None) a variável no .env, mantendo o resto, o dono e a permissão 600. Com name=None, só
    conserta as linhas que versões antigas gravaram sem escape.

    Com lock (duas gravações ao mesmo tempo não perdem uma variável) e gravação atômica (arquivo novo ao lado +
    rename): uma queda no meio nunca deixa o .env pela metade."""
    import fcntl
    if name is not None and not VAR_RE.match(name):
        raise ValueError(_("nome de variável inválido: {v}", v=name))
    line_new = f"{name}={_quote(value)}" if value is not None else None
    path = Path(path)
    lock = path.with_name("." + path.name + ".lock")
    lfd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lfd, fcntl.LOCK_EX)
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = text.removesuffix("\n").split("\n") if text else []      # splitlines() cortaria senha com U+0085 ou U+2028
        out, done = [], False
        for line in map(_repair, lines):
            m = _LINE.match(line)
            if m and m.group(1) == name:
                if line_new is not None and not done:
                    out.append(line_new)
                done = True
                continue
            out.append(line)
        if line_new is not None and not done:
            out.append(line_new)
        text = "\n".join(out) + ("\n" if out else "")
        st = path.stat() if path.exists() else None
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            if st is not None:
                try:
                    os.chown(tmp, st.st_uid, st.st_gid)     # mesmo dono/grupo (ex.: root gravando o .env do serviço)
                except PermissionError:
                    pass
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise
    finally:
        fcntl.flock(lfd, fcntl.LOCK_UN)
        os.close(lfd)
