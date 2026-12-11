"""Senhas dos perfis de credencial no .env (600): grava e remove variáveis sem nunca devolver os valores."""
from __future__ import annotations

import os
import re
from pathlib import Path

VAR_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def defined(path: Path) -> set[str]:
    """Nomes das variáveis com valor no .env (só os nomes)."""
    out: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        m = _LINE.match(line)
        if m and line.split("=", 1)[1].strip() not in ("", "''", '""'):
            out.add(m.group(1))
    return out


def _quote(value: str) -> str:
    if any(c in value for c in "\r\n\0"):
        raise ValueError("a senha não pode ter quebra de linha")
    if "'" not in value:
        return f"'{value}'"                       # aspas simples: o python-dotenv não interpreta nada dentro
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def set_var(path: Path, name: str, value: str | None) -> None:
    """Grava (ou remove, com value=None) a variável no .env, no próprio arquivo, mantendo o resto e a permissão 600."""
    if not VAR_RE.match(name):
        raise ValueError(f"nome de variável inválido: {name}")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, done = [], False
    for line in lines:
        m = _LINE.match(line)
        if m and m.group(1) == name:
            if value is not None and not done:
                out.append(f"{name}={_quote(value)}")
            done = True
            continue
        out.append(line)
    if value is not None and not done:
        out.append(f"{name}={_quote(value)}")
    text = "\n".join(out) + ("\n" if out else "")
    if path.exists():
        os.chmod(path, 0o600)
        with path.open("r+", encoding="utf-8") as fh:
            fh.write(text)
            fh.truncate()
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    os.chmod(path, 0o600)
