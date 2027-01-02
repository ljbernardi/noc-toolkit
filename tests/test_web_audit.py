"""Painel web — auditoria, falhas de autenticação e logs."""
import re

import pytest

pytest.importorskip("flask")

from webfake import READ_PW, inst, login, post  # noqa: E402,F401


def test_logs_download_and_export(inst):
    import io
    import zipfile
    tmp, app = inst
    logs = tmp / "logs"
    logs.mkdir(exist_ok=True)
    (logs / "noc-toolkit.log.1").write_text("2026-12-05 10:00:00,000 WARNING noc_toolkit.core.runner: X (192.0.2.6): antigo\n")
    (logs / "noc-toolkit.log").write_text(
        "2026-12-06 10:00:00,000 INFO    noc_toolkit: ok\n"
        "2026-12-06 10:00:01,000 ERROR   noc_toolkit.core.runner: X (192.0.2.6): =falha\nTraceback (x)\n")
    c = login(app)
    page = c.get("/auditoria?aba=logs&nivel=WARNING").get_data(as_text=True)
    assert "Exportar filtrado" in page and "/auditoria/logs/exportar?aba=logs&amp;nivel=WARNING&amp;formato=csv" in page
    r = c.get("/auditoria/logs/baixar?fonte=toolkit")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == ["noc-toolkit.log", "noc-toolkit.log.1"]
    r = c.get("/auditoria/logs/exportar?nivel=WARNING&ip=192.0.2.6&formato=txt")
    txt = r.get_data(as_text=True)
    assert "filtrado" in r.headers["Content-Disposition"]
    assert txt.splitlines() == ["2026-12-05 10:00:00 WARNING noc_toolkit.core.runner: X (192.0.2.6): antigo",
                                "2026-12-06 10:00:01 ERROR   noc_toolkit.core.runner: X (192.0.2.6): =falha",
                                "Traceback (x)"]
    csvt = c.get("/auditoria/logs/exportar?formato=csv").get_data(as_text=True)
    assert csvt.startswith("\ufeffQuando;Nível") and csvt.count("\r\n") == 4 and ";'=falha" not in csvt  # mensagem começa com X
    assert c.get("/auditoria/logs/baixar?fonte=cron").status_code == 302        # sem schedule.log ainda
    r = c.get("/auditoria/baixar")
    assert r.status_code == 200 and b"logs-baixar" in r.data and b"logs-exportar" in r.data
    r = c.get("/auditoria/baixar?formato=csv&q=logs-exportar")
    body = r.get_data(as_text=True)
    assert "filtrada" in r.headers["Content-Disposition"] and body.count("logs-exportar") == 2
    leitor = login(app, "leitor", READ_PW)
    for url in ("/auditoria/logs/baixar", "/auditoria/logs/exportar", "/auditoria/baixar"):
        assert leitor.get(url).status_code in (302, 403)


def test_auth_failures_reader_sees_no_profile_and_get_does_not_write(inst):
    import json
    root, app = inst
    st = root / "state" / "auth_failures.json"
    c = login(app)
    devs = c.get("/equipamentos").get_data(as_text=True)
    first = re.search(r"<td><b>([^<]+)</b></td>", devs).group(1)
    st.write_text(json.dumps({"devices": {first: {"count": 2, "first": "2026-12-18T09:00:00", "last": "2026-12-18T10:00:00",
                                      "credential": "perfil-secreto", "jump_host": "bastiao-x", "message": "auth"},
                              "fantasma": {"count": 1, "first": "2026-12-18T09:00:00", "last": "2026-12-18T09:00:00",
                                           "credential": "perfil-secreto", "message": "auth"}}}))
    before = st.read_text()
    leitor = login(app, "leitor", READ_PW)
    page = leitor.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
    assert first in page and "fantasma" not in page
    assert "perfil-secreto" not in page and "bastiao-x" not in page and "Perfil / acesso" not in page
    assert st.read_text() == before                                             # GET não grava
    adm = c.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
    assert "Perfil / acesso" in adm
    # lista e formulário de equipamentos: leitura sem credencial e jump host
    lst = leitor.get("/equipamentos").get_data(as_text=True)
    assert "<th>Credencial</th>" not in lst and "<th>Jump host</th>" not in lst
    assert "<th>Credencial</th>" in c.get("/equipamentos").get_data(as_text=True)
    form = leitor.get(f"/equipamentos/{first}/editar").get_data(as_text=True)
    assert 'name="credential"' not in form and 'name="jump_host"' not in form
    # o Testar (acesso total) limpa quem saiu do inventário
    post(c, "/equipamentos/falhas-autenticacao/testar", name="fantasma")
    assert "fantasma" not in st.read_text()
