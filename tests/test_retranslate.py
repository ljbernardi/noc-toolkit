"""Tradução, na hora de exibir, dos relatórios gravados noutro idioma (noc_toolkit/core/retranslate.py)."""
import re

import pytest
from test_web import inst, login, tok  # noqa: F401, F811

from noc_toolkit.core import i18n, retranslate
from noc_toolkit.web import totals
from noc_toolkit.web.report_csp import allowed, script_hash

PT, EN = "pt_BR", "en"


@pytest.mark.parametrize("pt, en", [
    ("Sessão em Idle há 52d 02h40m", "Session in Idle for 52d 02h40m"),
    ("Sessão em Connect há 1d 02h03m — 37 flaps", "Session in Connect for 1d 02h03m — 37 flaps"),
    ("HA grupo 0", "HA group 0"),
    ("Temperatura MPU9", "Temperature MPU9"),
    ("+2210 em 1h00min — novas conexões sem porta livre no pool (pool esgotando ou fragmentado)",
     "+2210 over 1h00min — new connections without a free port in the pool (pool running out or fragmented)"),
])
def test_known_messages(pt, en):
    assert retranslate.text(pt, PT, EN) == en


@pytest.mark.parametrize("data", ["CORE-HW-01", "Interface GigabitEthernet0/0/1, changed state to up",
                                  "CGR — Centro de Gerência", "pppoe-rede, pppoe-empresas", "PON 11/2", ""])
def test_device_data_is_kept(data):
    assert retranslate.text(data, PT, EN) == data
    assert retranslate.text(data, PT, PT) == data


def _demo(tmp_path, lang, module):
    from noc_toolkit.cli import main
    out = tmp_path / lang
    main(["--lang", lang, module, "--demo", "-q", "-o", str(out)])
    i18n.set_default(PT)
    return next(out.glob(f"{module}_health_*.html")).read_text(encoding="utf-8")


@pytest.mark.parametrize("module", ["bgp", "ospf-mpls", "system", "environment", "gpon", "bng", "cgnat"])
def test_translated_report_matches_one_generated_in_english(tmp_path, module):
    """As ocorrências de um relatório em português, traduzidas, são as mesmas de um gerado em inglês."""
    pt, en = _demo(tmp_path, PT, module), _demo(tmp_path, EN, module)
    doc = retranslate.document(pt, EN, lambda s: script_hash(s) in allowed())
    assert '<html lang="en"' in doc
    # a hora da coleta muda entre as duas gerações
    def norm(d):
        rows = totals._parse_text(re.sub(r' data-orig="[^"]*"', "", d))[0]
        return sorted((s, dev, sub, totals.norm(m)) for s, dev, sub, m in rows)

    assert norm(doc) == norm(en) and norm(doc)
    assert '"Automatic theme"' in doc                          # rótulo do botão de tema, dentro do script
    # chave das tratativas e scripts autorizados continuam os mesmos
    assert re.findall(r'data-k="(\w+)"', doc) == re.findall(r'data-k="(\w+)"', pt)
    for body in re.findall(r"<script>(.*?)</script>", doc, re.S):
        assert script_hash(body) in allowed()


def test_theme_script_is_allowed_in_every_language():
    from noc_toolkit.web import report_csp
    base = (report_csp.TEMPLATES / "base.html").read_text(encoding="utf-8")
    body = next(b for b in re.findall(r"<script>(.*?)</script>", base, re.S) if "theme-btn" in b)
    for lang in i18n.available():
        assert script_hash(report_csp.LABEL.sub(lambda m: report_csp._label(m, lang), body)) in allowed()


def test_markup_in_translated_text_stays_escaped():
    doc = '<html lang="pt-BR"><body><td title="Sessão em &quot;&lt;b&gt;1 há 2d">Sessão em &lt;script&gt;1 há 2d</td></body>'
    out = retranslate.document(doc, EN)
    assert "Session in &lt;script&gt;1 for 2d" in out and "<script" not in out and "<b>" not in out


def test_panel_shows_problems_in_the_user_language(inst):
    from noc_toolkit.cli import main
    root, app = inst
    main(["bgp", "--demo", "-q", "-o", str(root / "reports")])
    name = max(p.name for p in (root / "reports").glob("bgp_health_*.html"))
    stored = (root / "reports" / name).read_text(encoding="utf-8")
    c = login(app)
    assert "Sessão em Idle há" in c.get("/relatorios?modulo=bgp").get_data(as_text=True)
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "en"})
    for url in ("/relatorios?modulo=bgp", "/relatorios/problemas.csv?modulo=bgp", "/?view=totais", "/totais.csv",
                f"/relatorios/{name}"):
        html = c.get(url).get_data(as_text=True)
        assert "Session in Idle for" in html, url
        assert "Sessão em Idle há" not in re.sub(r'data-orig="[^"]*"', "", html), url
    # a célula guarda o texto gravado (identidade da tratativa) e o arquivo baixado é o original
    assert re.search(r'data-orig="Sessão em Idle há', c.get(f"/relatorios/{name}").get_data(as_text=True))
    assert c.get(f"/relatorios/{name}?baixar=1").get_data(as_text=True) == stored
