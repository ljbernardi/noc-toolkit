"""Criptografia dos backups enviados para fora do servidor: AES-256-GCM com chave derivada da senha por scrypt.

Formato do arquivo ``.tar.gz.enc``::

    MAGIC (9 bytes "NOCTKENC1") | log2(N) (1) | r (1) | p (1) | sal (16) | nonce (12) | dados cifrados | tag GCM (16)

A senha fica só no .env (``NOC_BACKUP_ENCRYPTION_PASSWORD``). Sem ela o backup não pode ser restaurado: guarde-a
fora do servidor. Decifrar: ``noc-toolkit backup --decrypt ARQUIVO.tar.gz.enc`` (ou a restauração, que decifra
sozinha). A tag GCM confere o arquivo inteiro: senha errada ou arquivo alterado não geram saída.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

MAGIC = b"NOCTKENC1"
PASSWORD_ENV = "NOC_BACKUP_ENCRYPTION_PASSWORD"
SUFFIX = ".enc"
_N_LOG2, _R, _P = 15, 8, 1
_HEADER = len(MAGIC) + 3 + 16 + 12
_TAG = 16
_CHUNK = 1 << 20


class CryptError(Exception):
    pass


def _key(password: str, salt: bytes, n_log2: int, r: int, p: int) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if not 10 <= n_log2 <= 22 or not 1 <= r <= 32 or not 1 <= p <= 16:
        raise CryptError("cabeçalho do arquivo cifrado inválido")
    return Scrypt(salt=salt, length=32, n=1 << n_log2, r=r, p=p).derive(password.encode("utf-8"))


def is_encrypted(path: Path) -> bool:
    try:
        with Path(path).open("rb") as fh:
            return fh.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def new_password() -> str:
    """Senha aleatória forte (32 caracteres, ~190 bits), sem caracteres que atrapalhem o .env."""
    return secrets.token_urlsafe(24)


def _open_out(dst: Path):
    tmp = dst.with_name(dst.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    return tmp, os.fdopen(fd, "wb")


def encrypt_file(src: Path, dst: Path, password: str) -> Path:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if len(password or "") < 12:
        raise CryptError("senha de criptografia curta (mínimo 12 caracteres)")
    salt, nonce = os.urandom(16), os.urandom(12)
    enc = Cipher(algorithms.AES(_key(password, salt, _N_LOG2, _R, _P)), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(MAGIC)
    tmp, out = _open_out(dst)
    try:
        with out, Path(src).open("rb") as fh:
            out.write(MAGIC + bytes([_N_LOG2, _R, _P]) + salt + nonce)
            for chunk in iter(lambda: fh.read(_CHUNK), b""):
                out.write(enc.update(chunk))
            out.write(enc.finalize() + enc.tag)
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dst


def decrypt_file(src: Path, dst: Path, password: str) -> Path:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    src = Path(src)
    size = src.stat().st_size
    if size < _HEADER + _TAG:
        raise CryptError("arquivo cifrado incompleto")
    tmp, out = _open_out(dst)
    try:
        with out, src.open("rb") as fh:
            head = fh.read(_HEADER)
            if head[:len(MAGIC)] != MAGIC:
                raise CryptError("o arquivo não é um backup cifrado pelo noc-toolkit")
            n_log2, r, p = head[len(MAGIC)], head[len(MAGIC) + 1], head[len(MAGIC) + 2]
            salt = head[len(MAGIC) + 3:len(MAGIC) + 19]
            nonce = head[len(MAGIC) + 19:_HEADER]
            fh.seek(size - _TAG)
            tag = fh.read(_TAG)
            fh.seek(_HEADER)
            dec = Cipher(algorithms.AES(_key(password, salt, n_log2, r, p)), modes.GCM(nonce, tag)).decryptor()
            dec.authenticate_additional_data(MAGIC)
            left = size - _HEADER - _TAG
            while left:
                chunk = fh.read(min(_CHUNK, left))
                if not chunk:
                    raise CryptError("arquivo cifrado incompleto")
                left -= len(chunk)
                out.write(dec.update(chunk))
            try:
                out.write(dec.finalize())
            except InvalidTag as exc:
                raise CryptError("senha de criptografia errada ou arquivo alterado/corrompido") from exc
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dst


def plain_name(name: str) -> str:
    return name[:-len(SUFFIX)] if name.endswith(SUFFIX) else name
