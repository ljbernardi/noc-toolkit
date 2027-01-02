"""Painel web — Usuários, grupos e permissões."""
import stat

import pytest

pytest.importorskip("flask")

from noc_toolkit.web import auth  # noqa: E402
from webfake import ADMIN_PW, READ_PW, _report, inst, login, post  # noqa: E402,F401


def test_users_management(inst):
    _, app = inst
    c = login(app)
    assert post(c, "/usuarios/novo", my_password=ADMIN_PW, name="joao", role="leitura", password="curta", confirm="curta").status_code == 302
    assert "joao" not in [u["name"] for u in app.extensions["noc"]["users"].list()]
    post(c, "/usuarios/novo", my_password=ADMIN_PW, name="joao", role="leitura", password="Segura-Pw-123x", confirm="Segura-Pw-123x")
    j = login(app, "joao", "Segura-Pw-123x")
    assert j.get("/equipamentos").status_code == 200
    post(c, "/usuarios/senha", my_password=ADMIN_PW, name="joao", password="Pw-nova-segura", confirm="Pw-nova-segura")
    assert j.get("/equipamentos").status_code == 302                  # sessão antiga derrubada
    post(c, "/usuarios/perfil", my_password=ADMIN_PW, name="admin", role="leitura")         # último admin: recusado
    assert app.extensions["noc"]["users"].get("admin")["role"] == "admin"
    post(c, "/usuarios/apagar", name="admin")                         # o próprio: recusado
    assert app.extensions["noc"]["users"].get("admin")
    post(c, "/usuarios/apagar", name="joao")
    assert app.extensions["noc"]["users"].get("joao") is None


def test_user_store_file_mode(tmp_path):
    s = auth.UserStore(tmp_path / "u.json")
    s.add("ana", "Pw-da-conta-1", "admin")
    assert stat.S_IMODE((tmp_path / "u.json").stat().st_mode) == 0o600
    assert "Pw-da-conta-1" not in (tmp_path / "u.json").read_text()
    assert s.verify("ana", "Pw-da-conta-1") and not s.verify("ana", "x") and not s.verify("ze", "x")
    with pytest.raises(auth.UserError):
        s.add("Ana!", "Pw-da-conta-1", "admin")
    with pytest.raises(auth.UserError):
        s.add("beto", "beto-senha-123", "admin")                     # contém o nome


def test_groups_permissions(inst, monkeypatch):
    root, app = inst
    rep = root / "reports"
    rep.mkdir()
    _report(rep, "bgp_health_20261211_100000.html", "BGP Health Check")
    _report(rep, "system_health_20261211_100000.html", "System Health Check")
    _report(rep, "config-nao-salva_health_20261211_100000.html", "Configuração não salva")
    _report(rep, "gpon_health_20261211_100000.html", "GPON Health Check")
    adm = login(app)
    r = post(adm, "/grupos", name="noc-acesso", desc="só GPON e BGP", perm_bgp="ver", perm_gpon="executar",
             **{"perm_ospf-mpls": "nenhum"})
    assert r.status_code == 302 and "noc-acesso" in adm.get("/grupos").get_data(as_text=True)
    post(adm, "/usuarios/grupos", name="leitor", groups="noc-acesso")
    users = app.extensions["noc"]["users"]
    assert users.get("leitor")["groups"] == ["noc-acesso"]
    c = login(app, "leitor", READ_PW)
    page = c.get("/relatorios").get_data(as_text=True)
    assert "bgp_health" in page and "gpon_health" in page and "system_health" not in page
    assert "config-nao-salva" not in page                                 # segue o system
    assert c.get("/relatorios/system_health_20261211_100000.html").status_code == 403
    assert post(c, "/relatorios/system_health_20261211_100000.html/pdf").status_code == 403
    assert c.get("/executivo").status_code == 403 and ">Relatório executivo</a>" not in c.get("/").get_data(as_text=True)
    started = []
    monkeypatch.setattr(app.extensions["noc"]["jobs"], "start",
                        lambda args, user, label: started.append(args) or "20261211-000000-abc123")
    runs = c.get("/coletas").get_data(as_text=True)
    assert 'value="gpon"' in runs and 'value="bgp"' not in runs and "executive-report" not in runs
    assert post(c, "/coletas", module="bgp").status_code == 403
    assert post(c, "/coletas", module="gpon", tag="olt").status_code == 302 and started == [["gpon", "-t", "olt"]]
    # sem grupo: volta a ver tudo
    post(adm, "/usuarios/grupos", name="leitor")
    c = login(app, "leitor", READ_PW)
    assert "system_health" in c.get("/relatorios").get_data(as_text=True)
    post(adm, "/grupos", name="noc-acesso", action="apagar")
    assert users.groups() == {}


def test_builtin_default_profile_editable_without_section(inst):
    """Perfil "default" só pelo padrão interno (settings.yaml sem credentials.default): editar não pode dar
    KeyError, e o username_env do padrão não pode voltar a valer depois da troca."""
    import yaml as _y
    from noc_toolkit.core.settings import load_settings
    root, app = inst
    cfgp = root / "config" / "settings.yaml"
    data = _y.safe_load(cfgp.read_text())
    data["credentials"] = {"juniper": {"username": "x", "password_env": "NOC_JUNIPER_PASSWORD"}}
    cfgp.write_text(_y.safe_dump(data, allow_unicode=True))
    c = login(app)
    r = post(c, "/credenciais/default/usuario", username="noc-leitura")
    assert r.status_code == 302 and "Usuário do perfil default alterado" in c.get("/credenciais").get_data(as_text=True)
    s = load_settings(cfgp)
    prof = s["credentials"]["default"]
    assert prof["username"] == "noc-leitura" and prof.get("username_env") is None
    assert prof["password_env"] == "NOC_SSH_PASSWORD" and "juniper" in s["credentials"]
    r = post(c, "/credenciais/default/chave", action="gerar")
    assert r.status_code == 302
    prof = load_settings(cfgp)["credentials"]["default"]
    assert prof["key_file"] and prof["password_env"] == "NOC_SSH_PASSWORD"
    post(c, "/credenciais/default/chave", action="remover")
    assert not load_settings(cfgp)["credentials"]["default"].get("key_file")
    # apagar o padrão interno: recusado com mensagem, sem erro
    r = post(c, "/credenciais/default/apagar")
    assert r.status_code == 302 and "default" in load_settings(cfgp)["credentials"]
    page = c.get("/credenciais").get_data(as_text=True)
    assert "não pode ser apagado" in page or "usado por" in page
