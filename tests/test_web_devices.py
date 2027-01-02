"""Painel web — Equipamentos: cadastro, importação e tags."""
import re

import pytest

pytest.importorskip("flask")

from webfake import HK_STARTED, READ_PW, inst, login, post  # noqa: E402,F401


def test_host_crud_and_bulk(inst):
    root, app = inst
    inv = root / "inventory" / "devices.yaml"
    before = inv.read_text()
    c = login(app)
    r = post(c, "/equipamentos/novo", name="SW-TESTE-01", host="10.9.9.9", platform="huawei_s", port="22",
             group="agg", site="POP1", role="", credential="default", series="", tags="Regiao Sul, acesso")
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    txt = inv.read_text()
    assert "name: SW-TESTE-01" in txt and "tags: [regiao-sul, acesso]" in txt
    assert txt.startswith(before.split("\n")[0])                         # comentários mantidos
    assert list(inv.parent.glob("devices.yaml.bak-*"))
    # duplicado e grupo inexistente: não grava
    r = post(c, "/equipamentos/novo", name="SW-TESTE-01", host="10.9.9.8", platform="huawei", port="22",
             group="", site="", role="", credential="", series="", tags="")
    assert r.status_code == 400 and "já existe" in r.get_data(as_text=True)
    r = post(c, "/equipamentos/novo", name="SW-X", host="10.9.9.7", platform="huawei", port="22",
             group="nao-existe", site="", role="", credential="", series="", tags="")
    assert r.status_code == 400 and inv.read_text() == txt
    # edição com renome
    r = post(c, "/equipamentos/SW-TESTE-01/editar", name="SW-TESTE-02", host="10.9.9.9", platform="huawei_s",
             port="2222", group="agg", site="POP1", role="acesso", credential="default", series="", tags="acesso")
    assert r.status_code == 302 and "name: SW-TESTE-02" in inv.read_text() and "port: 2222" in inv.read_text()
    # lote: tag e credencial
    r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": ["SW-TESTE-02", "BORDA-HW-01"],
                                         "action": "add_tag", "value": "Senha Nova"})
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    devs = {d.name: d for d in load_inventory(inv)}
    assert "senha-nova" in devs["SW-TESTE-02"].tags and "senha-nova" in devs["BORDA-HW-01"].tags
    r = c.post("/equipamentos/lote", data={"csrf": c.csrf, "sel": ["SW-TESTE-02"], "action": "set_credential",
                                         "value": "inexistente"})
    assert "inexistente" not in inv.read_text()
    post(c, "/equipamentos/SW-TESTE-02/apagar")
    assert "SW-TESTE-02" not in inv.read_text()
    # auditoria
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"action": "equipamento-novo"' in log and '"user": "admin"' in log


def test_import_preview_then_apply(inst):
    root, app = inst
    c = login(app)
    from io import BytesIO
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (BytesIO(
        b"nome;ip;plataforma;grupo\nOLT-NOVA-01;10.50.0.1;huawei_olt;\n"), "eq.txt")},
        content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Novos: <b>1</b>" in page and "OLT-NOVA-01" not in (root / "inventory" /
                                                                                       "devices.yaml").read_text()
    token = re.search(r'name="token" value="([0-9a-f]{32})"', page).group(1)
    r = post(c, "/equipamentos/importar", token=token, fname="eq.txt", apply="1")
    assert r.status_code == 302 and "OLT-NOVA-01" in (root / "inventory" / "devices.yaml").read_text()
    assert not (root / "state" / "web_import" / f"{token}.txt").exists()


def test_tags_rename_and_remove(inst):
    root, app = inst
    c = login(app)
    post(c, "/tags/renomear", old="transito", new="Transito IP")
    txt = (root / "inventory" / "devices.yaml").read_text()
    assert "transito-ip" in txt and "transito," not in txt
    post(c, "/tags/remover", old="transito-ip")
    assert "transito-ip" not in (root / "inventory" / "devices.yaml").read_text()


def test_host_severity_overrides(inst):
    root, app = inst
    inv = root / "inventory" / "devices.yaml"
    c = login(app)
    page = c.get("/equipamentos/SW-HW-S-01/editar").get_data(as_text=True)
    assert "Criticidade por item" in page and 'value="mgmt.https"' in page
    r = c.post("/equipamentos/SW-HW-S-01/editar", data={
        "csrf": c.csrf, "name": "SW-HW-S-01", "host": "10.255.0.71", "platform": "huawei_s", "port": "22",
        "group": "agg", "site": "Matriz", "role": "agregador", "credential": "default", "series": "", "tags": "",
        "ov_key": ["mgmt.https", "GE0/0/1", "", "x"], "ov_level": ["warning", "critical", "info", ""]})
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    from noc_toolkit.core.inventory import load_inventory
    d = {x.name: x for x in load_inventory(inv)}["SW-HW-S-01"]
    assert d.vars["severity_overrides"] == {"GE0/0/1": "critical", "mgmt.https": "warning"}
    assert "2 ajuste(s)" in c.get("/equipamentos?q=SW-HW-S-01").get_data(as_text=True)
    r = c.post("/equipamentos/SW-HW-S-01/editar", data={
        "csrf": c.csrf, "name": "SW-HW-S-01", "host": "10.255.0.71", "platform": "huawei_s", "port": "22",
        "group": "agg", "site": "Matriz", "role": "agregador", "credential": "default", "series": "", "tags": "",
        "ov_key": ["mgmt.https"], "ov_level": ["altissimo"]})
    assert r.status_code == 400 and "ajuste de criticidade inválido" in r.get_data(as_text=True)


def test_import_models_download(inst):
    _, app = inst
    c = login(app, "leitor", READ_PW)
    for kind in ("txt", "csv"):
        r = c.get(f"/equipamentos/modelo/{kind}")
        assert r.status_code == 200 and f"modelo-equipamentos.{kind}" in r.headers["Content-Disposition"]
        assert len(r.data) > 50
    assert c.get("/equipamentos/modelo/yaml").status_code == 404
    page = login(app).get("/equipamentos/importar").get_data(as_text=True)
    assert "Modelo TXT" in page and "Modelo CSV" in page


def test_tag_picker_and_multi_tag(inst):
    root, app = inst
    c = login(app)
    inv = root / "inventory" / "devices.yaml"
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(inv)
    all_tags = sorted({t.lower() for d in devs for t in d.tags})
    assert len(all_tags) >= 2
    page = c.get("/equipamentos").get_data(as_text=True)
    for t in all_tags:
        assert f'<input type="checkbox" value="{t}">' in page
    assert page.count('class="tagpick"') == 2 and 'data-tagpick' in page and 'list="dl-creds"' in page
    form = c.get("/equipamentos/novo").get_data(as_text=True)
    assert 'class="tagpick"' in form and f'value="{all_tags[0]}"' in form
    # filtro com várias tags: qualquer uma
    a, b = all_tags[0], all_tags[-1]
    only = lambda t: {d.name for d in devs if t in [x.lower() for x in d.tags]}   # noqa: E731
    page = c.get(f"/equipamentos?tag={a},%20{b}").get_data(as_text=True)
    assert f"{len(only(a) | only(b))} de {len(devs)} equipamento(s)" in page
    # lote com várias tags marcadas
    name = devs[0].name
    post(c, "/equipamentos/lote", sel=name, action="add_tag", value="x-um, X Dois")
    d = {x.name: x for x in load_inventory(inv)}[name]
    assert {"x-um", "x-dois"} <= set(d.tags)
    post(c, "/equipamentos/lote", sel=name, action="remove_tag", value="x-um, x-dois")
    d = {x.name: x for x in load_inventory(inv)}[name]
    assert not {"x-um", "x-dois"} & set(d.tags)
    # o JavaScript do seletor existe
    assert "nocTagSync" in c.get("/static/app.js").get_data(as_text=True)


def test_tag_picker_counts_similar_and_runs_schedules(inst):
    root, app = inst
    c = login(app)
    inv = root / "inventory" / "devices.yaml"
    from noc_toolkit.core.inventory import load_inventory
    devs = load_inventory(inv)
    name, other = devs[0].name, devs[1].name
    post(c, "/equipamentos/lote", sel=[name, other], action="add_tag", value="regiao-sul")
    post(c, "/equipamentos/lote", sel=other, action="add_tag", value="regiaosul")
    page = c.get("/equipamentos").get_data(as_text=True)
    import re as _re
    m = _re.search(r'value="regiao-sul">.*?<span class="tagdd-c"[^>]*>(\d+)</span>', page)
    assert m and m.group(1) == "2"                                      # contagem
    assert "≈ regiaosul" in page and "≈ regiao-sul" in page and 'class="sim"' in page
    total = {t.lower() for d in load_inventory(inv) for t in d.tags}
    for t in total:
        n = sum(1 for d in load_inventory(inv) if t in [x.lower() for x in d.tags])
        assert _re.search(rf'value="{_re.escape(t)}">.*?<span class="tagdd-c"[^>]*>{n}</span>', page), t
    # Coletas e Agendas usam o mesmo seletor
    runs = c.get("/coletas").get_data(as_text=True)
    assert 'class="tagpick"' in runs and 'name="tag" value="" data-tagpick' in runs and "regiao-sul" in runs
    sched = c.get("/agendas/nova").get_data(as_text=True)
    assert 'class="tagpick"' in sched and 'name="tags" value="" data-tagpick' in sched and "regiaosul" in sched


def test_import_xlsx_mapping_and_new_tags(inst):
    root, app = inst
    c = login(app)
    import io
    import re as _re
    from openpyxl import Workbook
    wb = Workbook()
    for r in (["IP", "Equipamento", "Modelo", "Etiquetas"], ["10.50.0.1", "SW-X1", "huawei_s", "su-rs-capital+regiaosul"],
              ["10.50.0.2", "SW-X2", "huawei_s", "su-rs-litoral"]):
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    post(c, "/equipamentos/lote", sel=load_names(root)[0], action="add_tag", value="regiao-sul")
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (io.BytesIO(buf.getvalue()), "lista.xlsx")},
               content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    token = _re.search(r'name="token" value="([^"]+)"', page).group(1)
    assert page.count('<select name="col">') == 4 and "10.50.0.1" in page and '"Etiquetas"' in page
    assert '<option value="host" selected>' in page                         # coluna de IPs reconhecida
    # mapeia: ip, nome, plataforma, tags
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "token": token, "fname": "lista.xlsx",
                                              "col": ["host", "name", "platform", "tags"], "has_header": "1"})
    page = r.get_data(as_text=True)
    assert "<b>2</b> linha(s) válidas" in page and "Tags novas" in page
    assert "su-rs-capital" in page and "su-rs-litoral" in page and "já existe <b>regiao-sul</b>" in page
    assert page.count('<input type="hidden" name="col"') == 8          # importar + trocar tag
    # mapeamento inválido (sem nome)
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "token": token, "fname": "lista.xlsx",
                                              "col": ["host", "", "platform", "tags"]}, follow_redirects=True)
    assert "precisa de &#39;nome&#39;" in r.get_data(as_text=True) or "precisa de 'nome'" in r.get_data(as_text=True)
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "token": token, "fname": "lista.xlsx", "apply": "1",
                                              "col": ["host", "name", "platform", "tags"], "has_header": "1"})
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    d = {x.name: x for x in load_inventory(root / "inventory" / "devices.yaml")}
    assert d["SW-X1"].host == "10.50.0.1" and set(d["SW-X1"].tags) >= {"su-rs-capital", "regiaosul"}
    assert HK_STARTED[-1] == ["hostkeys", "scan", "-d", "SW-X1", "-d", "SW-X2"]
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (io.BytesIO(b"\xd0\xcf"), "v.xls")},
               content_type="multipart/form-data", follow_redirects=True)
    assert ".xls antiga" in r.get_data(as_text=True)


def load_names(root):
    from noc_toolkit.core.inventory import load_inventory
    return [d.name for d in load_inventory(root / "inventory" / "devices.yaml")]


def test_import_swap_similar_tag(inst):
    root, app = inst
    c = login(app)
    import io
    import re as _re
    post(c, "/equipamentos/lote", sel=load_names(root)[0], action="add_tag", value="regiao-sul")
    txt = b"SW-T1 10.60.0.1 huawei_s acesso POA 22 regiaosul+nova\nSW-T2 10.60.0.2 huawei_s acesso POA 22 regiaosul\n"
    r = c.post("/equipamentos/importar", data={"csrf": c.csrf, "file": (io.BytesIO(txt), "l.txt")},
               content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    token = _re.search(r'name="token" value="([^"]+)"', page).group(1)
    assert "Usar regiao-sul no lugar de regiaosul" in page and "data-confirm=\"Atenção: trocar a tag nova" in page
    base = {"csrf": c.csrf, "token": token, "fname": "l.txt"}
    page = c.post("/equipamentos/importar", data={**base, "tagmap": "regiaosul=regiao-sul"}).get_data(as_text=True)
    assert "Trocas de tag nesta importação" in page and "regiaosul → <b>regiao-sul</b>" in page
    assert "≈ já existe" not in page and "Usar regiao-sul" not in page                    # não é mais tag nova
    assert 'name="tagmap" value="regiaosul=regiao-sul"' in page and "nova" in page
    # destino precisa existir
    page = c.post("/equipamentos/importar", data={**base, "tagmap": "regiaosul=inexistente"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Troca ignorada" in page and "Trocas de tag nesta importação" not in page
    # importa com a troca
    r = c.post("/equipamentos/importar", data={**base, "tagmap": "regiaosul=regiao-sul", "apply": "1"})
    assert r.status_code == 302
    from noc_toolkit.core.inventory import load_inventory
    d = {x.name: x for x in load_inventory(root / "inventory" / "devices.yaml")}
    assert {"regiao-sul", "nova"} <= set(d["SW-T1"].tags) and "regiao-sul" in d["SW-T2"].tags
    assert "regiaosul" not in d["SW-T1"].tags + d["SW-T2"].tags
    assert "regiaosul" not in (root / "inventory" / "devices.yaml").read_text()
    assert "regiaosul->regiao-sul" in (root / "logs" / "web-audit.log").read_text()
