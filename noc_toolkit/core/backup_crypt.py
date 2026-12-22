"""Criptografia dos backups enviados para fora do servidor: AES-256-GCM com chave derivada da senha por scrypt.

Formato do arquivo ``.tar.gz.enc``::

    MAGIC (9 bytes "NOCTKENC1") | log2(N) (1) | r (1) | p (1) | sal (16) | nonce (12) | dados cifrados | tag GCM (16)

A senha fica só no .env (``NOC_BACKUP_ENCRYPTION_PASSWORD``). Sem ela o backup não pode ser restaurado: guarde-a
fora do servidor. Decifrar: ``noc-toolkit backup --decrypt ARQUIVO.tar.gz.enc`` (ou a restauração, que decifra
sozinha). A tag GCM confere o arquivo inteiro: senha errada ou arquivo alterado não geram saída.

Os parâmetros do scrypt ficam no cabeçalho de cada arquivo, então arquivos antigos continuam abrindo quando o padrão
sobe. ``noc-toolkit backup re-encrypt`` regrava os ``.enc`` com os parâmetros atuais (``CURRENT_PARAMS``) e, se
pedido, com outra senha, sem gravar o backup em claro no disco (decifra e cifra em fluxo; só troca o arquivo depois
de conferir a tag do original).

Histórico dos parâmetros: até a 1.10 N=2^15, r=8, p=1 (32 MiB); desde a 1.11 N=2^17, r=8, p=1 (128 MiB, o mínimo
recomendado pela OWASP para scrypt).
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from .i18n import gettext as _

MAGIC = b"NOCTKENC1"
PASSWORD_ENV = "NOC_BACKUP_ENCRYPTION_PASSWORD"
SUFFIX = ".enc"
CURRENT_PARAMS = (17, 8, 1)          # (log2 N, r, p) dos arquivos novos
_N_LOG2, _R, _P = CURRENT_PARAMS
_HEADER = len(MAGIC) + 3 + 16 + 12
_TAG = 16
_CHUNK = 1 << 20


class CryptError(Exception):
    pass


def _key(password: str, salt: bytes, n_log2: int, r: int, p: int) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if not 10 <= n_log2 <= 22 or not 1 <= r <= 32 or not 1 <= p <= 16:
        raise CryptError(_("cabeçalho do arquivo cifrado inválido"))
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


def params_of(path: Path) -> tuple[int, int, int]:
    """(log2 N, r, p) do cabeçalho de um .enc."""
    with Path(path).open("rb") as fh:
        head = fh.read(len(MAGIC) + 3)
    if head[:len(MAGIC)] != MAGIC or len(head) < len(MAGIC) + 3:
        raise CryptError(_("o arquivo não é um backup cifrado pelo noc-toolkit"))
    return head[len(MAGIC)], head[len(MAGIC) + 1], head[len(MAGIC) + 2]


def outdated(path: Path, params: tuple[int, int, int] = CURRENT_PARAMS) -> bool:
    """True se o arquivo usa scrypt mais fraco que ``params`` (N, r ou p menores)."""
    n, r, p = params_of(path)
    return n < params[0] or r < params[1] or p < params[2]


def _encryptor(password: str, params: tuple[int, int, int]):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if len(password or "") < 12:
        raise CryptError(_("senha de criptografia curta (mínimo 12 caracteres)"))
    n, r, p = params
    salt, nonce = os.urandom(16), os.urandom(12)
    enc = Cipher(algorithms.AES(_key(password, salt, n, r, p)), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(MAGIC)
    return enc, MAGIC + bytes([n, r, p]) + salt + nonce


def encrypt_file(src: Path, dst: Path, password: str,
                 params: tuple[int, int, int] = CURRENT_PARAMS) -> Path:
    enc, header = _encryptor(password, params)
    tmp, out = _open_out(dst)
    try:
        with out, Path(src).open("rb") as fh:
            out.write(header)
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
        raise CryptError(_("arquivo cifrado incompleto"))
    tmp, out = _open_out(dst)
    try:
        with out, src.open("rb") as fh:
            head = fh.read(_HEADER)
            if head[:len(MAGIC)] != MAGIC:
                raise CryptError(_("o arquivo não é um backup cifrado pelo noc-toolkit"))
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
                    raise CryptError(_("arquivo cifrado incompleto"))
                left -= len(chunk)
                out.write(dec.update(chunk))
            try:
                out.write(dec.finalize())
            except InvalidTag as exc:
                raise CryptError(_("senha de criptografia errada ou arquivo alterado/corrompido")) from exc
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return dst


def reencrypt_file(path: Path, password: str, new_password: str | None = None,
                   params: tuple[int, int, int] = CURRENT_PARAMS) -> Path:
    """Regrava ``path`` (.enc) com ``params`` (e ``new_password``, se dada), no mesmo lugar.

    Decifra e cifra em fluxo, sem o conteúdo em claro no disco; o arquivo novo só substitui o original depois que a
    tag GCM do original confere (senha errada ou arquivo alterado: CryptError, original intacto). Mantém a data de
    modificação do original (a ordem dos backups não muda)."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    path = Path(path)
    size = path.stat().st_size
    if size < _HEADER + _TAG:
        raise CryptError(_("arquivo cifrado incompleto"))
    st = path.stat()
    enc, header = _encryptor(new_password or password, params)
    tmp, out = _open_out(path)
    try:
        with out, path.open("rb") as fh:
            head = fh.read(_HEADER)
            if head[:len(MAGIC)] != MAGIC:
                raise CryptError(_("o arquivo não é um backup cifrado pelo noc-toolkit"))
            n_log2, r, p = head[len(MAGIC)], head[len(MAGIC) + 1], head[len(MAGIC) + 2]
            salt = head[len(MAGIC) + 3:len(MAGIC) + 19]
            nonce = head[len(MAGIC) + 19:_HEADER]
            fh.seek(size - _TAG)
            tag = fh.read(_TAG)
            fh.seek(_HEADER)
            dec = Cipher(algorithms.AES(_key(password, salt, n_log2, r, p)), modes.GCM(nonce, tag)).decryptor()
            dec.authenticate_additional_data(MAGIC)
            out.write(header)
            left = size - _HEADER - _TAG
            while left:
                chunk = fh.read(min(_CHUNK, left))
                if not chunk:
                    raise CryptError(_("arquivo cifrado incompleto"))
                left -= len(chunk)
                out.write(enc.update(dec.update(chunk)))
            try:
                last = dec.finalize()
            except InvalidTag as exc:
                raise CryptError(_("senha de criptografia errada ou arquivo alterado/corrompido")) from exc
            out.write(enc.update(last) + enc.finalize() + enc.tag)
        os.utime(tmp, (st.st_atime, st.st_mtime))
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def plain_name(name: str) -> str:
    return name[:-len(SUFFIX)] if name.endswith(SUFFIX) else name
