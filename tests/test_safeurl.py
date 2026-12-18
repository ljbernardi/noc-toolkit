"""Redirecionamentos só para caminhos do painel (v1.9.2): nada de //host, /\\host, tab ou CR/LF no meio."""
import pytest

from noc_toolkit.web.safeurl import local_path, same_origin

D = "/padrao"


@pytest.mark.parametrize("good", ["/", "/relatorios", "/relatorios?modulo=bgp&periodo=7d", "/equipamentos#x",
                                  "/coletas/20261218-101500-abc123", "/relat%C3%B3rios?q=a%20b"])
def test_local_paths_pass(good):
    assert local_path(good, D) == good


@pytest.mark.parametrize("bad", ["", "//evil.com", "/\\evil.com", "\\\\evil.com", "/\t/evil.com", "/\n/evil.com",
                                 "/\r/evil.com", "/ /evil.com", "https://evil.com", "http:evil.com", "evil.com",
                                 "javascript:alert(1)", "/\\/evil.com", "/\u2028/evil.com", "/\x00", "/" + "a" * 3000,
                                 None, 123])
def test_external_or_weird_refused(bad):
    assert local_path(bad, D) == D


def test_same_origin_referrer():
    host = "https://noc.exemplo/"
    assert same_origin("https://noc.exemplo/relatorios?modulo=bgp", host, D) == "/relatorios?modulo=bgp"
    assert same_origin("https://NOC.exemplo/", host, D) == "/"
    for bad in ("https://noc.exemplo.evil.com/x", "http://noc.exemplo/x", "https://evil.com/", "", None,
                "https://noc.exemplo/\\evil.com"):
        assert same_origin(bad, host, D) == D
