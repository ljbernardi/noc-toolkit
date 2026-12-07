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
