"""Configuração de logs: arquivo rotativo + console, com mascaramento de segredos."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .credentials import SecretRedactor
from .i18n import gettext as _


def setup_logging(log_dir: Path, level: str = "INFO", verbose: bool = False) -> None:
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG)
    redactor = SecretRedactor()

    # sem permissão no arquivo de log (ex.: o painel web, como www-data, gerando o executivo): segue sem ele
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(log_dir / "noc-toolkit.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    except OSError as exc:
        import sys
        print(_("AVISO: sem log em arquivo ({log}: {strerror}); seguindo só com o console", log=log_dir / 'noc-toolkit.log', strerror=exc.strerror),
              file=sys.stderr)
    else:
        fh.setLevel(getattr(logging, level.upper(), logging.INFO))
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        fh.addFilter(redactor)
        root.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG if verbose else logging.ERROR)
    ch.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    ch.addFilter(redactor)
    root.addHandler(ch)

    # -v mostra o diálogo com o equipamento (netmiko em DEBUG: o que foi enviado e lido no canal) e as etapas
    # do SSH (paramiko em INFO: métodos de autenticação aceitos). Senhas são mascaradas pelo SecretRedactor.
    logging.getLogger("netmiko").setLevel(logging.DEBUG if verbose else logging.WARNING)
    logging.getLogger("paramiko").setLevel(logging.INFO if verbose else logging.WARNING)
    # sem -v, o paramiko registraria o traceback inteiro de cada falha de negociação (ERROR); a falha já sai,
    # resumida, no relatório e na linha de progresso (classify_error)
    logging.getLogger("paramiko.transport").setLevel(logging.INFO if verbose else logging.CRITICAL)
