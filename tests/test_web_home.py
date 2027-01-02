"""Painel web — Início e totais."""
import os
import time

import pytest

pytest.importorskip("flask")

from webfake import READ_PW, _report, inst, login, post  # noqa: E402,F401


def test_dashboard_like_panel(inst):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    from datetime import datetime
    st = datetime.now().strftime("%Y%m%d_%H%M%S")
    _report(rep, f"bgp_health_{st}.html", "BGP Health Check", tags="su-pr-parana", filters="tag=su-pr-parana",
            counts="bgp_nodesc=71;bgp_nodesc_v4=61;bgp_nodesc_v6=10;bgp_nodesc_devices=18")
    _report(rep, f"environment_health_{st}.html", "Environment Health Check", status="warning",
            counts="if_nodesc=2;if_nodesc_devices=2")
    _report(rep, "system_health_20200101_000000_DEMO.html", "System Health Check", status="ok")
    c = login(app, "leitor", READ_PW)
    page = c.get("/").get_data(as_text=True)
    assert "3 relatórios guardados, 1 de demonstração. 2 gerados nas últimas 24 h." in page
    assert '<span class="pill critical">CRÍTICO</span>' in page and '<span class="pill warning">ALERTA</span>' in page
    assert "BGP Health Check" in page and "#su-pr-parana" in page and "há " in page or "agora" in page
    assert "Peers BGP sem descrição" in page and "IPv4 61 · IPv6 10 · em 18 equipamento(s)" in page
    assert "Interfaces ativas sem descrição" in page and "#sem-descricao" in page
    assert "Relatórios por dia (últimos 14 dias)" in page and 'class="mark"' in page and "Ver dados" in page


def test_home_totals_view(inst):
    root, app = inst
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(root / "inventory" / "devices.yaml")
    a, b = devs[0], devs[1]
    ta = sorted(a.tags)[0]
    tb = next(x for x in sorted({t for d in devs for t in d.tags}) if x != ta)
    rep = root / "reports"
    rep.mkdir(exist_ok=True)

    def mk(name, rows, devices):
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner warning">x</div><h1>T</h1><table>' + body + "</table>" +
                                "".join(f'<details class="device" id="device-{d}"></details>' for d in devices))
    mk("system_health_20261201_080000.html", [("warning", a.name, "CPU", "CPU 85%")], [a.name, b.name])
    mk("system_health_20261202_080000.html", [("critical", a.name, "CPU", "CPU 97%"),
                                               ("warning", b.name, "Disco", "disco 91%")], [a.name, b.name])
    c = login(app)
    page = c.get("/").get_data(as_text=True)
    assert "Última leitura</a>" in page and "Totais do servidor</a>" in page and "Relatórios por dia" in page
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Problemas diferentes" in page and ">2</div>" in page and "Relatórios por dia" not in page
    assert f'<input type="checkbox" name="t" value="{ta}"' in page and 'class="tot-op" hidden' in page
    page = c.get(f"/?view=totais&t={ta}").get_data(as_text=True)
    assert a.name in page and "Filtro:" in page
    page = c.get(f"/?view=totais&t={ta}&t={tb}&op=and").get_data(as_text=True)
    assert 'class="tot-op" hidden' not in page and 'value="and" checked' in page
    assert "<b>E</b>" in page
    assert "nocTotSync" in c.get("/static/app.js").get_data(as_text=True)


def test_totals_period_status_csv_chart(inst):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()

    def mk(ts, rows):
        name = f"system_health_{ts.strftime('%Y%m%d_%H%M%S')}.html"
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        (rep / name).write_text('<div class="banner warning">x</div><h1>T</h1><table>' + body + "</table>"
                                '<details class="device" id="device-SW-A"></details>'
                                '<details class="device" id="device-SW-B"></details>')
    mk(now - timedelta(days=40), [("warning", "SW-B", "Velho", "problema antigo")])
    mk(now - timedelta(days=3), [("critical", "SW-A", "CPU", "CPU 97%"), ("warning", "SW-B", "Disco", "disco 90%")])
    mk(now - timedelta(hours=1), [("critical", "SW-A", "CPU", "CPU 99%")])
    c = login(app)
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Evolução — problemas abertos por dia" in page and '<polyline class="ln open"' in page
    assert "Últimos 45 dias" in page and "Só resolvidos" in page and "⬇ CSV" in page
    page = c.get("/?view=totais&dias=7").get_data(as_text=True)
    assert "últimos 7 dias" in page and "problema antigo" not in page and "melhorando" in page
    page = c.get("/?view=totais&dias=7&sit=resolvidos").get_data(as_text=True)
    assert "disco 90%" in page and "CPU 99%" not in page and "Mostrando <b>só os resolvidos</b>" in page
    r = c.get("/totais.csv?view=totais&dias=7&sit=abertos")
    txt = r.get_data(as_text=True)
    assert r.headers["Content-Type"].startswith("text/csv") and "attachment" in r.headers["Content-Disposition"]
    assert txt.startswith("﻿Situação;Severidade") and "aberto;CRÍTICO;System Health Check;SW-A" in txt
    assert "disco" not in txt and "antigo" not in txt
    assert (root / "state" / "cache" / "relatorios").is_dir()                     # cache em disco
    assert c.get("/?view=totais&dias=13").status_code == 200                      # período inválido = tudo
    page = c.get("/relatorios/" + sorted(p.name for p in rep.glob("*.html"))[-1]).get_data(as_text=True)
    assert "Manutenção programada" in page                                       # comentários prontos


def test_totals_growth_repeated_and_module_chart(inst):
    root, app = inst
    from datetime import datetime, timedelta
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()

    def mk(mod, ts, rows):
        body = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                       f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
        devs = "".join(f'<details class="device" id="device-SW-{x}"></details>' for x in "ABC")
        (rep / f"{mod}_health_{ts:%Y%m%d_%H%M%S}.html").write_text(f"<h1>T</h1><table>{body}</table>{devs}")
    mk("environment", now - timedelta(days=2), [("warning", "SW-A", "Gi0/1", "sem descrição")])
    mk("environment", now - timedelta(hours=1), [("warning", d, f"Gi0/{i}", "sem descrição")
                                                  for d in ("SW-A", "SW-B", "SW-C") for i in range(1, 4)])
    mk("system", now - timedelta(hours=1), [("critical", "SW-A", "CPU", "CPU 95%")])
    c = login(app)
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "De onde veio a alta" in page and "+3" in page and "Problemas mais repetidos" in page
    assert "<b>9</b>" in page and "SW-A, SW-B, SW-C" in page
    page = c.get("/?view=totais&evo=modulo").get_data(as_text=True)
    assert 'class="seg on" href="/?evo=modulo&amp;view=totais#evolucao"' in page or "Por módulo</a>" in page
    assert page.count('<polyline class="ln" style="stroke:') == 2 and "Environment" in page


def test_totals_result_and_files_are_cached(inst, monkeypatch):
    root, app = inst
    from noc_toolkit.web import totals as T
    from noc_toolkit.core import inventory as inv
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    (rep / "system_health_20261214_080000.html").write_text(
        '<table><tr class="sev-warning"><td>x</td><td><a href="#device-SW-A" data-jump="SW-A">SW-A</a></td>'
        '<td class="mono">CPU</td><td>CPU 85%</td></tr></table>')
    calls = {"agg": 0, "inv": 0}
    real_agg, real_inv = T.aggregate, inv.load_inventory
    monkeypatch.setattr(T, "aggregate", lambda *a, **k: (calls.__setitem__("agg", calls["agg"] + 1), real_agg(*a, **k))[1])
    import noc_toolkit.web.routes.helpers as helpers
    monkeypatch.setattr(helpers, "load_inventory", lambda p: (calls.__setitem__("inv", calls["inv"] + 1), real_inv(p))[1])
    T._agg_cache.clear()
    c = login(app)
    for _ in range(3):
        assert c.get("/?view=totais").status_code == 200
    assert calls["agg"] == 1
    n = calls["inv"]
    c.get("/?view=totais")
    assert calls["inv"] == n                                                      # inventário em cache (mtime)
    inv_file = root / "inventory" / "devices.yaml"
    inv_file.write_text(inv_file.read_text() + "\n")
    c.get("/?view=totais")
    assert calls["inv"] == n + 1 and calls["agg"] == 1             # relê o inventário; tags iguais = mesmo total
    import os
    f = rep / "system_health_20261214_080000.html"
    os.utime(f, (f.stat().st_atime, f.stat().st_mtime + 5))
    c.get("/?view=totais")
    assert calls["agg"] == 2                                       # relatório mudou: recalcula


def test_totals_background_warmup_and_performance_page(inst, monkeypatch):
    """Muitos relatórios ainda não lidos: Totais lê em segundo plano (com progresso) e a página Desempenho grava."""
    import time
    from datetime import datetime, timedelta

    from noc_toolkit.web import totals as T
    root, app = inst
    rep = root / "reports"
    rep.mkdir(exist_ok=True)
    now = datetime.now()
    for i in range(60):
        ts = now - timedelta(hours=i + 1)
        (rep / f"system_health_{ts.strftime('%Y%m%d_%H%M%S')}.html").write_text(
            '<table><tr class="sev-warning"><td>x</td><td><a href="#device-SW-A" data-jump="SW-A">SW-A</a></td>'
            f'<td class="mono">CPU</td><td>CPU {80 + i % 9}%</td></tr></table>'
            '<details class="device" id="device-SW-A"></details>')
    T.clear_cache()
    c = login(app)
    import threading
    go, real = threading.Event(), T.parse_many                # a leitura só anda depois das duas conferências
    monkeypatch.setattr(T, "parse_many", lambda *a, **kw: (go.wait(30), real(*a, **kw))[1])
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Calculando os totais" in page and 'id="tot-warming"' in page
    r = c.get("/totais.csv?view=totais")
    assert r.status_code == 302
    go.set()
    for _ in range(300):
        if not T.warm_status()["running"]:
            break
        time.sleep(0.1)
    page = c.get("/?view=totais").get_data(as_text=True)
    assert "Calculando os totais" not in page and "Evolução — problemas abertos por dia" in page
    # Desempenho
    page = c.get("/desempenho").get_data(as_text=True)
    assert "núcleo" in page and "0 ainda não lido" in page.replace("<b>", "").replace("</b>", "")
    r = post(c, "/desempenho", action="gravar", workers="20", threads="16", totals_workers="3")
    assert "reiniciar o serviço" in c.get(r.headers["Location"]).get_data(as_text=True)
    st = (root / "config/settings.yaml").read_text()
    assert "workers: 20" in st and "threads: 16" in st and "totals_workers: 3" in st
    r = post(c, "/desempenho", action="gravar", workers="0", threads="16", totals_workers="3")
    assert "de 1 a 200" in c.get(r.headers["Location"]).get_data(as_text=True)
    r = post(c, "/desempenho", action="ler", limpar="1")
    assert r.status_code == 302
    for _ in range(300):
        if not T.warm_status()["running"]:
            break
        time.sleep(0.1)
    assert T.warm_status()["total"] == 60
    assert "desempenho" in (root / "logs/web-audit.log").read_text()
