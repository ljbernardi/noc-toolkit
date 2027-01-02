"""Painel web — o que aparece em toda tela: menu no celular, manual e Sobre."""
import re
from pathlib import Path

import pytest

pytest.importorskip("flask")

from webfake import READ_PW, inst, login  # noqa: E402,F401


def test_responsive_shell(inst):
    """Menu ☰ em telas estreitas e escala para telas grandes (a conferência visual foi feita no Chrome headless)."""
    _, app = inst
    c = login(app)
    page = c.get("/").get_data(as_text=True)
    assert 'class="navtoggle"' in page and 'aria-controls="mainnav"' in page and 'id="mainnav"' in page
    assert "@media (max-width:900px)" in page and "@media (min-width:3200px)" in page
    assert "header.top.open nav.main{display:block" in page
    assert "navtoggle" in c.get("/static/app.js").get_data(as_text=True)
    from noc_toolkit.core.report import render_html  # noqa: F401 — relatórios: tabelas roláveis no celular
    css = (Path(__file__).resolve().parents[1] / "noc_toolkit" / "templates" / "base.html").read_text()
    assert "table{display:block;overflow-x:auto" in css and "@media screen and (min-width:3200px)" in css


def test_manual_page(inst):
    import re
    _, app = inst
    anon = app.test_client()
    assert anon.get("/manual").status_code == 302                       # exige login
    c = login(app, "leitor", READ_PW)
    html = c.get("/manual").get_data(as_text=True)
    assert 'href="/manual"' in html and ">Manual</a>" in html          # link no menu, ao lado de Configurações
    assert "<h1" in html and 'id="sumário"' in html and "<table>" in html and "<pre><code>" in html
    ids = set(re.findall(r'id="([^"]+)"', html))
    links = re.findall(r'href="#([^"]+)"', html)
    assert len(links) >= 15 and not [x for x in links if x not in ids]   # sumário sem âncora quebrada
    assert "<script" not in html.split("<article", 1)[1].split("</article>", 1)[0]


def test_about_page(inst):
    _, app = inst
    anon = app.test_client()
    assert anon.get("/sobre").status_code == 302                        # exige login
    assert 'href="/sobre"' not in anon.get("/login").get_data(as_text=True)
    c = login(app, "leitor", READ_PW)
    assert '<a href="/sobre">Sobre</a>' in c.get("/manual").get_data(as_text=True)
    html = c.get("/sobre").get_data(as_text=True)
    assert '<a href="https://carreira.bernardi.inf.br/" rel="noopener" target="_blank">Lucas José Bernardi</a>' in html
    assert 'href="https://github.com/ljbernardi/noc-toolkit"' in html
    assert 'href="https://github.com/ljbernardi/noc-toolkit/blob/main/LICENSE"' in html and ">Apache-2.0</a>" in html


def test_manual_render_escapes():
    from noc_toolkit.web import manual
    body, heads = manual.render("## 2. Início: X\n\nTexto **b** `<x>` [l](javascript:alert(1)) <script>\n")
    s = str(body)
    assert heads == [(2, "2. Início: X", "2-início-x")]
    assert "<script>" not in s and "&lt;x&gt;" in s and 'href="#"' in s and "<b>b</b>" in s


def test_manual_help_search_pdf(inst, monkeypatch):
    import re
    from noc_toolkit.web import manual
    _, app = inst
    heads = {sid for lvl, _t, sid in manual.load()[1] if lvl == 2}
    for _prefixes, num in manual.HELP:                     # toda tela mapeada aponta para uma seção que existe
        assert any(t.startswith(f"{num}. ") for lvl, t, _s in manual.load()[1] if lvl == 2), num
    c = login(app)
    for url, sec in [("/equipamentos", "8-"), ("/agendas", "11-"), ("/auditoria", "12-"), ("/", "3-")]:
        html = c.get(url).get_data(as_text=True)
        m = re.search(r'class="helpq" href="/manual#([^"]+)"', html)
        assert m and m.group(1) in heads and m.group(1).startswith(sec), url
    page = c.get("/manual").get_data(as_text=True)
    assert 'id="manq"' in page and 'href="/manual.pdf"' in page and 'class="helpq"' not in page
    assert page.count('<section class="msec"') >= 15 and 'id="sumario-sec"' in page

    import noc_toolkit.core.pdf as pdf

    def fake(html, path, s, **kw):
        assert "Manual de operação" in html and "<section" in html and "<script" not in html
        path.write_bytes(b"%PDF-1.4 fake")
        return path
    monkeypatch.setattr(pdf, "html_to_pdf", fake)
    r = c.get("/manual.pdf")
    assert r.status_code == 200 and r.data.startswith(b"%PDF") and "manual-noc-toolkit-v" in r.headers["Content-Disposition"]

    def broken(*a, **k):
        raise pdf.PdfError("sem chromium")
    monkeypatch.setattr(pdf, "html_to_pdf", broken)
    r = c.get("/manual.pdf")
    assert r.status_code == 302 and r.headers["Location"].endswith("/manual")
