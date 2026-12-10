"""Mensagens de erro de SSH dizem em que etapa a sessão parou; -v não vaza senha."""
import logging
import socket

from netmiko.exceptions import NetmikoAuthenticationException, NetmikoTimeoutException, ReadTimeout

from noc_toolkit.core.connection import classify_error
from noc_toolkit.core.credentials import SecretRedactor


def test_stages():
    tcp = NetmikoTimeoutException("TCP connection to device failed.\\n\\nCommon causes...")
    assert "conexão TCP" in classify_error(tcp)
    prep = ReadTimeout("Pattern not detected: 'A10\\\\-01\\\\#' in output.")
    assert "não mostrou o prompt esperado" in classify_error(prep)                   # enable/paginação
    cmd = ReadTimeout("Pattern not detected: 'A10' in output.")
    msg = classify_error(cmd, "o comando 'show cgnv6 nat pool statistics'")
    assert "durante o comando 'show cgnv6 nat pool statistics'" in msg and "read_timeout" in msg
    assert "modo enable" in classify_error(ValueError("Failed to enter enable mode. Please ensure ..."))
    assert "Falha de autenticação" in classify_error(NetmikoAuthenticationException("Authentication failed."))
    assert "Timeout na autenticação" in classify_error(Exception("Authentication timeout."))
    assert "banner" in classify_error(Exception("Error reading SSH protocol banner: timed out"))
    assert "inalcançável" in classify_error(socket.timeout("timed out"))
    assert "Timeout durante o comando 'x'" in classify_error(socket.timeout("timed out"), "o comando 'x'")


def test_redactor_masks_channel_reprs(caplog):
    pw = "Ab'c\\\\d"                         # aspas e barra: escapadas no repr dos logs de canal
    SecretRedactor.register(pw)
    log = logging.getLogger("netmiko")
    log.addFilter(SecretRedactor())
    try:
        with caplog.at_level(logging.DEBUG, logger="netmiko"):
            log.debug("write_channel: %r", (pw + "\\n").encode())
            log.debug("write_channel: %r", pw + "\\n")
            log.debug("plain %s", pw)
        text = caplog.text
        assert "Ab" not in text and text.count("******") == 3
    finally:
        log.filters.clear()


def test_verbose_shows_netmiko_dialog(tmp_path):
    from noc_toolkit.core.logging_setup import setup_logging
    setup_logging(tmp_path, "INFO", verbose=True)
    assert logging.getLogger("netmiko").level == logging.DEBUG
    setup_logging(tmp_path, "INFO", verbose=False)
    assert logging.getLogger("netmiko").level == logging.WARNING


def test_incompatible_kex_message_and_quiet_log(monkeypatch, tmp_path):
    """paramiko 5 removeu os algoritmos SHA-1: erro claro em vez do traceback do paramiko."""
    import logging

    import paramiko

    from noc_toolkit.core.connection import classify_error
    from noc_toolkit.core.logging_setup import setup_logging
    exc = paramiko.ssh_exception.IncompatiblePeer("Incompatible ssh peer (no acceptable kex algorithm)")
    monkeypatch.setattr(paramiko, "__version__", "5.1.0")
    msg = classify_error(exc)
    assert "algoritmos antigos (SHA-1" in msg and "paramiko 5.1.0" in msg and "pip install -e ." in msg
    monkeypatch.setattr(paramiko, "__version__", "4.0.0")
    assert "atualize o SSH do equipamento" in classify_error(exc)
    setup_logging(tmp_path, verbose=False)
    assert logging.getLogger("paramiko.transport").level == logging.CRITICAL
    setup_logging(tmp_path, verbose=True)
    assert logging.getLogger("paramiko.transport").level == logging.INFO


def test_paramiko_pinned_below_5():
    import re
    from pathlib import Path
    txt = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'"paramiko>=3\.4,<5"', txt)


def test_logging_without_permission_on_log_file(tmp_path, capsys):
    """Painel web (www-data) gerando o executivo: sem escrita no logs/, segue só com o console."""
    import logging
    from noc_toolkit.core.logging_setup import setup_logging
    d = tmp_path / "logs"
    d.mkdir()
    (d / "noc-toolkit.log").mkdir()                 # abrir como arquivo falha (IsADirectoryError, como sem permissão)
    setup_logging(d, "INFO")
    assert "AVISO: sem log em arquivo" in capsys.readouterr().err
    assert not any(isinstance(h, logging.FileHandler) for h in logging.getLogger().handlers)
    logging.getLogger("x").error("segue funcionando")
