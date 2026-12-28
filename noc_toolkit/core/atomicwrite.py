"""Regravação atômica de um arquivo que já existe, mantendo dono, grupo, permissão e ACL.

Quem lê durante a gravação (coleta, painel PHP, cron) vê o arquivo antigo inteiro ou o novo inteiro, nunca uma parte. O
novo é montado ao lado e troca de lugar com o antigo (rename). O settings.yaml e o inventário podem ser lidos por outro
usuário (www-data) por grupo ou ACL: por isso o novo sai com os mesmos acessos do antigo. Não protege de duas alterações
ao mesmo tempo: para isso, chame dentro da trava (core/filelock.py).
"""
from __future__ import annotations

import contextlib
import errno
import logging
import os
import stat
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)
_ACL = "system.posix_acl_access"


def _copy_access(src: Path, st: os.stat_result, tmp: str) -> None:
    """Dono, grupo, permissão e atributos estendidos (a ACL é um deles). OSError = não deu para igualar os acessos."""
    new = os.stat(tmp)
    if (new.st_uid, new.st_gid) != (st.st_uid, st.st_gid):
        os.chown(tmp, st.st_uid, st.st_gid)
    os.chmod(tmp, stat.S_IMODE(st.st_mode))
    if hasattr(os, "listxattr"):
        names = []
        with contextlib.suppress(OSError):               # sistema de arquivos sem atributos estendidos
            names = os.listxattr(src)
        for name in names:
            try:
                os.setxattr(tmp, name, os.getxattr(src, name))
            except OSError:
                if name == _ACL:
                    raise


def rewrite(path: Path, data: str | bytes) -> bool:
    """Troca o conteúdo de ``path``. True = atômico; False = gravou no próprio arquivo.

    A segunda forma só é usada quando a troca tiraria acesso de alguém ou não é possível: dono diferente sem permissão
    para o chown, pasta sem gravação, ou arquivo montado sozinho num contêiner."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    real = Path(os.path.realpath(path))                  # link simbólico continua link
    st = real.stat()
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.", suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        _copy_access(real, st, tmp)
        os.replace(tmp, real)
        return True
    except PermissionError as exc:
        reason = exc
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT, errno.EIO):                    # disco cheio: o arquivo atual fica como está
            raise
        reason = exc
    finally:
        if tmp is not None:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
    log.debug("%s: sem troca atômica (%s); gravando no próprio arquivo", real, reason)
    with real.open("r+b") as fh:
        fh.write(raw)
        fh.truncate()
    return False
