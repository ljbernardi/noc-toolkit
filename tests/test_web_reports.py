"""Painel web — Relatórios: lista, filtros, PDF, marcas e executivo."""
import re
import time

import pytest

pytest.importorskip("flask")

from webfake import READ_PW, _report, inst, login, post  # noqa: E402,F401


def test_reports_served_safely(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    (rep / "system_health_20261211_100000.html").write_text(
        '<html><h1>System Health Check</h1><div class="banner warning">Status geral: ALERTA — 2 alertas</div></html>')
    c = login(app, "leitor", READ_PW)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "System Health Check" in page and "2 alertas" in page
    r = c.get("/relatorios/system_health_20261211_100000.html")
    csp = r.headers["Content-Security-Policy"]
    assert r.status_code == 200 and "script-src 'self' 'sha256-" in csp and "unsafe-inline'; connect" not in csp \
        and "'unsafe-inline' 'sha" not in csp and "connect-src 'self'" in csp
    assert "default-src 'none'" in csp and 'data-can="0"' in r.get_data(as_text=True)    # leitor não trata
    r = c.get("/relatorios/system_health_20261211_100000.html?baixar=1")
    assert "script-src 'sha256-" in r.headers["Content-Security-Policy"] and b"tratativas" not in r.data
    assert c.get("/relatorios/..%2Fconfig%2Fsettings.yaml").status_code == 404
    assert c.get("/relatorios/.env").status_code == 404


def test_report_pdf_and_titles(inst, monkeypatch):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    (rep / "ospf-mpls_health_20261211_120045.html").write_text(
        '<html><body><main><h1>IGP &amp; MPLS Health Check</h1><div class="banner critical">Status geral: CRÍTICO — '
        '3 ocorrência(s)</div></main></body></html>')
    calls = []

    def fake_pdf(html, pdf_path, settings, timeout=120, only_problems=False, title=None):
        calls.append((pdf_path.name, only_problems, title))
        pdf_path.write_bytes(b"%PDF-1.4 teste")
        return pdf_path
    monkeypatch.setattr("noc_toolkit.core.pdf.html_to_pdf", fake_pdf)
    c = login(app, "leitor", READ_PW)                          # leitura também gera PDF (não mexe em nada)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "IGP &amp; MPLS Health Check" in page and "&amp;amp;" not in page and "Gerar PDF" in page
    r = post(c, "/relatorios/ospf-mpls_health_20261211_120045.html/pdf", title="Chamado 123", only_problems="1",
             open="1")
    assert r.status_code == 302 and r.headers["Location"].endswith("/relatorios/ospf-mpls_health_20261211_120045.pdf")
    assert calls == [("ospf-mpls_health_20261211_120045.pdf", True, "Chamado 123")]
    assert c.get(r.headers["Location"]).data.startswith(b"%PDF")
    assert "Regerar PDF" in c.get("/relatorios").get_data(as_text=True)
    assert post(c, "/relatorios/..%2Fx.html/pdf").status_code == 404
    assert post(c, "/relatorios/nao-existe.html/pdf").status_code == 404
    r = post(c, "/relatorios/ospf-mpls_health_20261211_120045.html/pdf", title="CON", back="/relatorios")
    assert len(calls) == 1 and "nome inválido" in c.get("/relatorios").get_data(as_text=True)
    assert '"action": "pdf"' in (root / "logs" / "web-audit.log").read_text()


def test_executive_menu(inst):
    root, app = inst
    c = login(app, "leitor", READ_PW)
    page = c.get("/executivo").get_data(as_text=True)
    assert "Gerar relatório executivo" in page and ">Relatório executivo</a>" in page
    assert "Relatório executivo" in login(app).get("/coletas").get_data(as_text=True)   # continua em Coletas
    r = post(c, "/executivo", mode="days", days="30", modules="bgp", json="1")
    assert r.status_code == 302
    jid = r.headers["Location"].rsplit("/", 1)[1]
    jobs = app.extensions["noc"]["jobs"]
    for _ in range(100):
        meta, log = jobs.get(jid)
        if meta["status"] != "rodando":
            break
        time.sleep(0.2)
    assert meta["args"] == ["executive-report", "--days", "30", "-m", "bgp", "--json"], meta
    page = c.get(f"/coletas/{jid}").get_data(as_text=True)
    assert "Abrir Relatório" in page and "executivo_" in page
    assert "executivo_" in c.get("/executivo").get_data(as_text=True)
    assert post(c, "/executivo", mode="days", days="999").status_code == 302
    assert post(c, "/executivo", mode="dates", since="2026-13-01").status_code == 302
    r = post(c, "/executivo", mode="dates", since="2026-12-01", until="2026-12-10", pdf_title="CON")
    assert r.headers["Location"].endswith("/executivo")


def test_reports_tag_search(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    _report(rep, "bgp_health_20261211_100000.html", "BGP Health Check", tags="regiao-sul,borda")
    _report(rep, "system_health_20261211_100000.html", "System Health Check", filters="tag=Regiao-Norte")
    _report(rep, "gpon_health_20261211_100000.html", "GPON Health Check", tags="regiao-sul-2")
    c = login(app, "leitor", READ_PW)

    def names(**q):
        return re.findall(r"([a-z-]+_health_\d{8}_\d{6}\.html)</div>", c.get("/relatorios", query_string=q)
                          .get_data(as_text=True))
    assert sorted(names(q="regiao-sul")) == ["bgp_health_20261211_100000.html", "gpon_health_20261211_100000.html"]
    assert names(q="#regiao-sul") == ["bgp_health_20261211_100000.html"]               # exata
    assert names(tag="regiao-norte") == ["system_health_20261211_100000.html"]        # tag do filtro da execução
    assert names(tag="borda", q="bgp") == ["bgp_health_20261211_100000.html"]
    assert '<input type="checkbox" name="t" value="regiao-sul">' in c.get("/relatorios").get_data(as_text=True)


def test_pdf_browser_skips_snap(tmp_path, monkeypatch):
    from noc_toolkit.core import pdf
    (tmp_path / "usr" / "bin").mkdir(parents=True)
    snapbin = tmp_path / "usr" / "bin" / "snap"
    snapbin.write_bytes(b"\x7fELF" + b"\0" * 70000)
    snapbin.chmod(0o755)
    link = tmp_path / "chromium"
    link.symlink_to(snapbin)                                   # como /snap/bin/chromium → /usr/bin/snap
    chrome = tmp_path / "google-chrome"
    chrome.write_bytes(b"\x7fELF" + b"\0" * 70000)
    chrome.chmod(0o755)
    assert pdf.is_snap(str(link)) and pdf.is_snap("/snap/bin/chromium") and not pdf.is_snap(str(chrome))
    monkeypatch.setattr(pdf, "BROWSERS", ("chromium", "google-chrome"))
    monkeypatch.setattr(pdf, "EXTRA_PATHS", ())
    monkeypatch.setenv("PATH", str(tmp_path))
    assert pdf.find_browser({}) == str(chrome)
    assert pdf.find_browser({"general": {"pdf_browser": str(link)}}) == str(chrome)   # configurado snap → .deb
    chrome.unlink()
    assert pdf.find_browser({}) == str(link)


def test_pdf_form_opens_new_tab(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    _report(rep, "bgp_health_20261211_100000.html", "BGP Health Check")
    page = login(app, "leitor", READ_PW).get("/relatorios").get_data(as_text=True)
    assert 'action="/relatorios/bgp_health_20261211_100000.html/pdf" target="_blank"' in page


def test_reports_multiselect_filters(inst):
    root, app = inst
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(root / "inventory" / "devices.yaml")
    a, b = devs[0], devs[1]
    ta = sorted(a.tags)[0]
    tb = next(x for x in sorted({t for d in devs for t in d.tags}) if x not in a.tags)
    rep = root / "reports"
    rep.mkdir(exist_ok=True)

    def mk(name, rows, devices):
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner critical">x</div><h1>T</h1><table>' + body + "</table>" +
                                "".join(f'<details class="device" id="device-{d}"></details>' for d in devices))
    mk("system_health_20261201_080000.html", [("critical", a.name, "10.0.0.1", "Timeout — inalcançável")], [a.name])
    mk("environment_health_20261201_081000.html", [("critical", a.name, "10.0.0.1", "Timeout — inalcançável")],
       [a.name])
    mk("bgp_health_20261201_082000.html", [("critical", b.name, "10.9.9.9", "peer caído")], [b.name])
    c = login(app)

    def names(qs):
        return sorted(re.findall(r"([a-z-]+_health_\d{8}_\d{6}\.html)</div>", c.get("/relatorios?" + qs)
                                 .get_data(as_text=True)))
    page = c.get("/relatorios").get_data(as_text=True)
    assert f'name="h" value="{a.name}"' in page and 'name="modulo" value="bgp"' in page
    assert 'class="rep-op" hidden' in page and page.count("REPETIDO") == 1
    assert "Mesmo problema já listado em" in page
    assert names(f"h={a.name}") == ["environment_health_20261201_081000.html", "system_health_20261201_080000.html"]
    assert len(names(f"h={a.name}&h={b.name}")) == 3                                  # hosts: OU
    assert names("modulo=bgp&modulo=system") == ["bgp_health_20261201_082000.html",
                                                  "system_health_20261201_080000.html"]  # módulos: OU
    assert names(f"t={tb}") == ["bgp_health_20261201_082000.html"] or b.name not in [d.name for d in devs
                                                                                     if tb in d.tags]
    page = c.get(f"/relatorios?t={ta}&t={tb}&op=and").get_data(as_text=True)
    assert 'class="rep-op" hidden' not in page and 'value="and" checked' in page
    both = {d.name for d in devs if ta in d.tags and tb in d.tags}
    got = set(re.findall(r'<tr id="p\d+"><td>.*?</td><td class="nw"><a [^>]*>([^<]+)</a>', page))
    assert got <= both
    assert "nocMselSync" in c.get("/static/app.js").get_data(as_text=True)


def test_report_marks_flow(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    from noc_toolkit.core.marks import issue_key
    k = issue_key("system", "SW-X", "CPU", "CPU 91%")
    name = "system_health_20261214_080000.html"
    (rep / name).write_text(
        '<html><body><h1>System Health Check</h1><div class="banner warning">x</div><table>'
        f'<tr class="sev-warning" data-k="{k}"><td><span class="pill warning">ALERTA</span></td>'
        '<td class="nw"><a href="#device-SW-X" data-jump="SW-X">SW-X</a></td><td class="mono">CPU</td>'
        '<td>CPU 91%</td></tr></table></body></html>')
    c = login(app)
    page = c.get(f"/relatorios/{name}").get_data(as_text=True)
    assert 'src="/static/tratativas.js?l=pt_BR&amp;v=' in page and 'data-can="1"' in page
    csrf = re.search(r'data-csrf="([^"]+)"', page).group(1)
    js = c.get("/static/tratativas.js").get_data(as_text=True)
    assert "Histórico deste problema" in js and "mk-toast" in js and "Enter salva" in js
    assert "Tratar" in js and "var(--panel" in js and "var(--text" in js    # cores do tema do relatório
    assert "var(--card" not in js and "var(--fg" not in js
    hdr = {"X-Requested-With": "fetch"}
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "severity", "level": "warning"})
    assert r.status_code == 400 and "igual" in r.get_json()["error"]
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-Y",
               "subject": "CPU", "message": "x", "severity": "warning", "action": "ignore"})
    assert r.status_code == 400                                              # equipamento fora do relatório
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "resolved", "comment": "trocado"})
    j = r.get_json()
    assert j["ok"] and j["mark"]["key"] == k and j["mark"]["status"] == "pendente" and j["mark"]["by"] == "admin"
    st = c.get(f"/tratativas/estado?r={name}").get_json()
    assert st["marks"][k]["action"] == "resolved" and st["marks"][k]["history"] == []
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "severity", "level": "critical"})
    h = c.get(f"/tratativas/estado?r={name}").get_json()["marks"][k]["history"]
    assert h[-1]["action"] == "resolved" and h[-1]["comment"] == "trocado" and h[-1]["by"] == "admin" and h[-1]["at_fmt"]
    r = c.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf, "report": name, "k": k, "device": "SW-X",
               "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "resolved", "comment": "trocado"})
    page = c.get("/tratativas").get_data(as_text=True)
    assert "AGUARDANDO" in page and "SW-X" in page and "trocado" in page
    assert "Histórico (2 anteriores)" in page
    audit = (root / "logs" / "audit.jsonl").read_text() if (root / "logs" / "audit.jsonl").exists() else ""
    assert not audit or "tratativa" in audit
    # leitor (sem executar) vê, mas não marca
    c2 = login(app, "leitor", READ_PW)
    page = c2.get(f"/relatorios/{name}").get_data(as_text=True)
    csrf2 = re.search(r'data-csrf="([^"]+)"', page).group(1)
    assert 'data-can="0"' in page
    r = c2.post("/tratativas/marcar", headers=hdr, data={"csrf": csrf2, "report": name, "k": k, "device": "SW-X",
                "subject": "CPU", "message": "CPU 91%", "severity": "warning", "action": "ignore"})
    assert r.status_code == 403
    assert c2.post("/tratativas/remover", headers=hdr, data={"csrf": csrf2, "k": k}).status_code == 403
    r = c.post("/tratativas/remover", data={"csrf": csrf, "k": k})
    assert r.status_code == 302
    assert "REMOVIDO" in c.get("/tratativas?ver=todas").get_data(as_text=True)


def test_reports_period_saved_filters_priority_and_export(inst, monkeypatch):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()

    def mk(mod, ts, rows):
        name = f"{mod}_health_{ts.strftime('%Y%m%d_%H%M%S')}.html"
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner critical">x</div><h1>T</h1><table>' + body + "</table>"
                                '<details class="device" id="device-SW-A"></details>')
        return name
    old = mk("system", now - timedelta(days=10), [("warning", "SW-A", "CPU", "CPU velho 80%")])
    s1 = mk("system", now - timedelta(hours=2), [("critical", "SW-A", "10.0.0.1", "Timeout — inalcançável")])
    e1 = mk("environment", now - timedelta(hours=1), [("critical", "SW-A", "10.0.0.1", "Timeout — inalcançável")])
    c = login(app)

    def names(qs):
        return sorted(re.findall(r"([a-z-]+_health_\d{8}_\d{6}\.html)</div>", c.get("/relatorios?" + qs)
                                 .get_data(as_text=True)))
    assert old not in names("periodo=24h") and s1 in names("periodo=24h") and old in names("periodo=30d")
    d = (now - timedelta(days=10)).strftime("%Y-%m-%d")
    assert names(f"periodo=datas&de={d}&ate={d}") == [old]
    page = c.get("/relatorios?periodo=datas&de=" + d).get_data(as_text=True)
    assert 'value="datas" selected' in page and "rep-datas" in page and "período" in page
    # ordem padrão: System antes do Environment → o repetido fica no Environment
    page = c.get("/relatorios?periodo=24h").get_data(as_text=True)
    assert page.index("System Health Check <span") < page.index("REPETIDO")
    assert "System → Environment" in page or "System Health Check → Environment Health Check" in page
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\n" if "web:" not in cfg.read_text() else cfg.read_text())
    txt = cfg.read_text()
    txt = txt.replace("web:\n", "web:\n  module_priority: [environment, bgp]\n", 1) if "\nweb:\n" in txt else \
        txt + "\nweb:\n  module_priority: [environment, bgp]\n"
    cfg.write_text(txt)
    page = c.get("/relatorios?periodo=24h").get_data(as_text=True)
    sec_env = page.index("Environment Health Check <span")
    assert sec_env < page.index("System Health Check <span") and page.index("REPETIDO") > page.index("System Health Check <span")
    # filtros salvos por usuário
    post(c, "/relatorios/filtros", label="Core Sul", qs="periodo=24h&h=SW-A&bogus=1")
    page = c.get("/relatorios").get_data(as_text=True)
    assert ">Core Sul</a>" in page and 'href="/relatorios?periodo=24h&amp;h=SW-A"' in page and "bogus" not in page
    assert ">Core Sul</a>" not in login(app, "leitor", READ_PW).get("/relatorios").get_data(as_text=True)
    post(c, "/relatorios/filtros", label="Core Sul", delete="1")
    assert ">Core Sul</a>" not in c.get("/relatorios").get_data(as_text=True)
    # exportar CSV (só os problemas únicos, com "também em")
    r = c.get("/relatorios/problemas.csv?periodo=24h")
    txt = r.get_data(as_text=True)
    assert txt.startswith("﻿Severidade;Módulo") and txt.count("Timeout") == 1 and "System Health Check" in txt
    assert "Environment Health Check" in txt.split("\r\n")[1] or "System Health Check" in txt.split("\r\n")[1]
    # PDF: sem Chromium aqui, simula o gerador
    from noc_toolkit.core import pdf as pdfmod
    seen = {}

    def fake(html, path, settings, **kw):
        seen["html"], seen["title"] = html, kw.get("title")
        path.write_bytes(b"%PDF-1.4 fake")
        return path
    monkeypatch.setattr(pdfmod, "html_to_pdf", fake)
    r = c.get("/relatorios/problemas.pdf?periodo=24h&titulo=Chamado 12345")
    assert r.status_code == 200 and r.data.startswith(b"%PDF") and "Chamado%2012345.pdf" in r.headers["Content-Disposition"]
    assert "Chamado 12345" in seen["html"] and "REPETIDO" in seen["html"] and "período: Últimas 24 h" in seen["html"]


def test_pagination_counter_and_per_page(inst):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()
    for i in range(45):
        ts = now - timedelta(minutes=i)
        (rep / f"system_health_{ts:%Y%m%d_%H%M%S}.html").write_text("<h1>System</h1>")
    c = login(app)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "Mostrando <b>1–20</b> de <b>45</b> relatório(s)" in page and page.count("_health_") >= 20
    assert 'href="/relatorios?pg=2#lista"' in page and "<b>20</b>" in page
    page = c.get("/relatorios?pg=3").get_data(as_text=True)
    assert "Mostrando <b>41–45</b> de <b>45</b>" in page
    page = c.get("/relatorios?pp=50").get_data(as_text=True)
    assert "Mostrando <b>1–45</b> de <b>45</b>" in page
    assert "Mostrando <b>1–45</b>" in c.get("/relatorios").get_data(as_text=True)      # escolha fica na sessão
    assert "Mostrando <b>1–45</b>" in c.get("/relatorios?pp=todos").get_data(as_text=True)
    assert "Mostrando <b>1–20</b>" in c.get("/relatorios?pp=20&pg=99").get_data(as_text=True).replace("21–40", "")\
        or "Mostrando <b>41–45</b>" in c.get("/relatorios?pp=20&pg=99").get_data(as_text=True)
    for url in ("/auditoria", "/equipamentos", "/tratativas", "/agendas"):
        assert c.get(url).status_code == 200
