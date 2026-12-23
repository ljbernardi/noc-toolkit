"""Tela Rede: matriz de equipamento por protocolo, painel lateral, tratar e coletar sem sair da tela."""
import os
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.core.inventory import load_inventory  # noqa: E402
from noc_toolkit.web import matrix  # noqa: E402
from noc_toolkit.web.app import create_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 23, 12, 0)
PW = "Chave-Forte-123"


def doc(rows=(), devs=()):
    """Relatório mínimo: rows = (severidade, equipamento, objeto, descrição); devs = (equipamento, resumo, erro)."""
    trs = "".join(f'<tr class="sev-{s}"><td>x</td><td><a href="#device-{d}" data-jump="{d}">{d}</a></td>'
                  f'<td class="mono">{o}</td><td>{m}</td></tr>' for s, d, o, m in rows)
    err = '<div class="err">x</div>'
    det = "".join(f'<details class="device" id="device-{d}" data-sev="ok" ><summary><span class="right">{r}</span>'
                  f'</summary><div class="body">{err if e else "<p>ok</p>"}</div></details>' for d, r, e in devs)
    return f'<h1>T</h1><div class="banner critical">x</div><table>{trs}</table>{det}'


def put(rdir, module, minutes_ago, html, filters=None):
    ts = NOW - timedelta(minutes=minutes_ago)
    name = f"{module}_health_{ts:%Y%m%d_%H%M%S}.html"
    (rdir / name).write_text(html, encoding="utf-8")
    return {"name": name, "module": module, "ts": ts, "demo": False, "filters": filters or {}, "lang": ""}


def cells(m, dev):
    return matrix.find(m, dev)[0]["cells"]


@pytest.mark.parametrize("subject,col", [
    ("OSPF 10.0.0.1 via ge-0/0/0", "igp"), ("IS-IS SPINE-02", "igp"), ("LDP 10.0.0.1", "ldp"), ("TE tunnel-te1", "te"),
    ("SR 10.0.0.1/32", "te"), ("SR-TE POL-1", "te"), ("SR-MPLS", "te"), ("VPLS CLIENTE", "l2vpn"), ("VPWS CLI", "l2vpn"),
    ("EVPN BGP 10.0.0.1", "l2vpn"), ("10.0.0.9", "igp")])
def test_column_of_mpls_subject(subject, col):
    assert matrix.column("ospf-mpls", subject) == col
    assert matrix.column("bgp", subject) == "bgp"


def test_fractions_severity_and_groups(tmp_path):
    reps = [put(tmp_path, "bgp", 5, doc([("critical", "R1", "10.0.0.2", "Idle")], [("R1", "11/14 established · AS1", 0),
                                                                                    ("R2", "2/2 established", 0)])),
            put(tmp_path, "ospf-mpls", 5, doc([("warning", "R1", "LDP 1.1.1.1", "flap")],
                                              [("R1", "IGP 3/3 · LDP 1/2 · PW 0/0 · RID 1.1.1.1", 0)])),
            put(tmp_path, "gpon", 5, doc([("warning", "OLT1", "PON 1", "sinal")], [("OLT1", "3 PONs", 0)]))]
    m = matrix.build(reps, tmp_path, now=NOW)
    c = cells(m, "R1")
    assert c["bgp"]["frac"] == (11, 14) and c["bgp"]["sev"] == "critical"
    assert c["igp"]["sev"] == "ok" and c["ldp"]["frac"] == (1, 2) and c["ldp"]["sev"] == "warning"
    assert "l2vpn" not in c                                                 # 0 de 0 não é leitura
    assert [g["id"] for g in m["groups"]] == ["core", "gpon"]
    assert (m["critical"], m["warning"], m["with_problem"], m["devices"]) == (1, 2, 2, 3)
    assert matrix.worst(m)[0]["name"] == "R1" and matrix.worst(m)[1]["col"] == "bgp"


def test_single_device_collection_keeps_the_others(tmp_path):
    """Uma coleta com -d gera um relatório de um equipamento só: os outros seguem com a leitura anterior."""
    full = put(tmp_path, "bgp", 60, doc([("critical", "R1", "p", "Idle"), ("critical", "R2", "p", "Idle")],
                                        [("R1", "0/1 established", 0), ("R2", "0/1 established", 0)]))
    older = put(tmp_path, "bgp", 120, doc([], [("R3", "1/1 established", 0)]))
    one = put(tmp_path, "bgp", 1, doc([], [("R1", "1/1 established", 0)]), {"device": ["R1"]})
    m = matrix.build([one, full, older], tmp_path, now=NOW)
    assert cells(m, "R1")["bgp"]["frac"] == (1, 1) and cells(m, "R1")["bgp"]["sev"] == "ok"
    assert cells(m, "R2")["bgp"]["sev"] == "critical"
    assert matrix.find(m, "R3") is None                                     # antes da última coleta completa não conta


def test_unreachable_counts_once_and_merges_cells(tmp_path):
    row = [("critical", "R1", "10.0.0.1", "Timeout")]
    reps = [put(tmp_path, mod, 5, doc(row, [("R1", "falha na coleta", 1)])) for mod in ("system", "environment")]
    m = matrix.build(reps, tmp_path, now=NOW)
    d = matrix.find(m, "R1")[0]
    assert m["critical"] == 1 and m["errors"] == ["R1"] and d["critical"] == 1
    assert [(n, c["error"]) for n, c in d["spans"]] == [(2, True)]


def test_inventory_filter_stale_and_marks(tmp_path):
    old = put(tmp_path, "bgp", 60 * 30, doc([("critical", "R1", "p", "Idle"), ("critical", "FORA", "p", "Idle")],
                                            [("R1", "0/1 established", 0), ("FORA", "0/1 established", 0)]))
    m = matrix.build([old], tmp_path, {"R1": "Matriz"}, now=NOW)
    assert m["devices"] == 1 and cells(m, "R1")["bgp"]["stale"]
    key = cells(m, "R1")["bgp"]["problems"][0]["key"]
    late = {key: {"active": True, "at": "2099-01-01T00:00:00", "action": "resolved"}}
    assert cells(matrix.build([old], tmp_path, {"R1": ""}, late, NOW), "R1")["bgp"]["treated"]
    before = {key: {"active": True, "at": "2000-01-01T00:00:00", "action": "resolved"}}
    assert not cells(matrix.build([old], tmp_path, {"R1": ""}, before, NOW), "R1")["bgp"]["treated"]


@pytest.fixture()
def panel(tmp_path, monkeypatch):
    for d in ("config", "inventory", "reports"):
        (tmp_path / d).mkdir()
    shutil.copy2(ROOT / "config/settings.example.yaml", tmp_path / "config/settings.yaml")
    shutil.copy2(ROOT / "inventory/devices.example.yaml", tmp_path / "inventory/devices.yaml")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    app = create_app(tmp_path, Path("config/settings.yaml"), Path("inventory/devices.yaml"))
    app.config["TESTING"] = True
    users = app.extensions["noc"]["users"]
    users.add("admin", PW, "admin")
    users.add("leitor", PW, "leitura")
    dev = load_inventory(tmp_path / "inventory/devices.yaml")[0].name
    name = f"bgp_health_{datetime.now():%Y%m%d_%H%M%S}.html"
    (tmp_path / "reports" / name).write_text(
        doc([("critical", dev, "10.0.0.2", "Sessão <b>Idle</b>")], [(dev, "1/2 established", 0)]), encoding="utf-8")

    def login(user):
        c = app.test_client()
        page = c.get("/login").get_data(as_text=True)
        c.csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        c.post("/login", data={"csrf": c.csrf, "user": user, "password": PW})
        c.csrf = re.search(r'name="csrf" value="([^"]+)"', c.get("/conta").get_data(as_text=True)).group(1)
        return c
    return app, login, dev, name, tmp_path


def test_home_and_detail(panel):
    app, login, dev, name, root = panel
    c = login("admin")
    home = c.get("/").get_data(as_text=True)
    assert "1 crítico em 1 de 1 equipamento(s)" in home and f'data-dev="{dev}"' in home and ">1/2</a>" in home
    part = c.get(f"/rede/detalhe?eq={dev}&col=bgp").get_data(as_text=True)
    assert "<html" not in part and "Coletar só este equipamento" in part and "Tratar" in part and f"#device-{dev}" in part
    assert "<b>Idle</b>" not in part                                         # texto do equipamento sai escapado
    ro = login("leitor").get(f"/rede/detalhe?eq={dev}&col=bgp").get_data(as_text=True)
    assert "Coletar só este equipamento" not in ro and "<summary>Tratar" not in ro and "Abrir relatório" in ro
    tv = c.get("/?tv=1").get_data(as_text=True)
    assert "1 crítico em" in tv and 'a class="cell' not in tv


def test_filter_gets_device_and_group_tags(panel):
    """O filtro da tela Rede procura nas tags do inventário, somadas às do grupo; a TV não tem filtro nem tags."""
    _app, login, dev, _name, root = panel
    inv = root / "inventory/devices.yaml"
    s = inv.read_text(encoding="utf-8")
    inv.write_text(s.replace(f"- name: {dev}\n", f"- name: {dev}\n    tags: [Regiao-Sul]\n", 1), encoding="utf-8")
    group = load_inventory(inv)[0].tags
    assert "Regiao-Sul" in group and "transito" in group
    c = login("admin")
    tags = re.search(r'data-tags="([^"]*)"', c.get("/").get_data(as_text=True)).group(1).split(",")
    assert sorted(tags) == sorted(t.lower() for t in group)
    assert "data-tags" not in c.get("/?tv=1").get_data(as_text=True)


def test_mark_and_undo_from_detail(panel):
    app, login, dev, name, root = panel
    c = login("admin")
    url = f"/rede/detalhe?eq={dev}&col=bgp"
    form = c.get(url).get_data(as_text=True)
    f = dict(re.findall(r'name="(report|k|device|subject|message|severity)" value="([^"]*)"', form))
    hdr = {"X-Requested-With": "fetch"}
    r = c.post("/tratativas/marcar", data={**f, "csrf": c.csrf, "action": "resolved", "comment": "ok"}, headers=hdr)
    assert r.get_json()["ok"]
    past = datetime.now().timestamp() - 60                                   # relatório anterior à marcação
    os.utime(root / "reports" / name, (past, past))
    part = c.get(url).get_data(as_text=True)
    assert "Resolvido, aguarda a próxima coleta" in part and 'data-treated="1"' in part and "Desfazer" in part
    assert c.post("/tratativas/remover", data={"csrf": c.csrf, "k": f["k"]}, headers=hdr).get_json()["ok"]
    assert 'data-treated="0"' in c.get(url).get_data(as_text=True)


def test_collect_returns_state(panel, monkeypatch):
    app, login, dev, _name, _root = panel
    jm = app.extensions["noc"]["jobs"]
    seen = []
    orig = jm.start
    monkeypatch.setattr(jm, "start", lambda args, user, label: (seen.append(args), orig(["list-modules"], user, label))[1])
    c = login("admin")
    r = c.post("/coletas", data={"csrf": c.csrf, "module": "bgp", "device": dev}, headers={"X-Requested-With": "fetch"})
    j = r.get_json()
    assert j["ok"] and seen == [["bgp", "-d", dev]]
    s = c.get(j["state"]).get_json()
    assert set(s) == {"status", "running", "failed", "last"}
    assert c.get("/coletas/nao-existe/estado").status_code == 404


def test_fonts_are_served_without_login(panel):
    app, _login, _dev, _name, _root = panel
    c = app.test_client()
    r = c.get("/static/fontes/ibm-plex-mono-400.woff2")
    assert r.status_code == 200 and r.data[:4] == b"wOF2" and "font-src 'self'" in r.headers["Content-Security-Policy"]
    assert c.get("/static/fontes/OFL-Open-Runde.woff2").status_code == 404


def test_identity_page_is_not_in_tv_mode(panel):
    """O tema da TV ia no mesmo nome que a base usa para entrar no modo TV: a tela abria clara e com letra maior."""
    _app, login, _dev, _name, _root = panel
    page = login("admin").get("/identificacao").get_data(as_text=True)
    assert '<body class="tv' not in page and "Tema automático" in page


def test_status_is_read_past_embedded_logo_and_fonts(panel):
    """Logotipo e fontes embutidos empurram o status para depois dos primeiros 96 KB do relatório."""
    _app, login, _dev, name, root = panel
    f = root / "reports" / name
    page = f.read_text(encoding="utf-8").replace('class="banner critical">x', 'class="banner critical">Status geral: X — resumo longe')
    f.write_text(f"<style>/*{'x' * 200_000}*/</style>" + page, encoding="utf-8")
    html = login("admin").get("/relatorios").get_data(as_text=True)
    assert "resumo longe" in html and "CRÍTICO" in html
