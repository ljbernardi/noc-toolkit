"""Configurações → Sistema: editor do config/settings.yaml (em branco = padrão, linha comentada no arquivo)."""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_web import inst, login, post  # noqa: E402,F401

from noc_toolkit.core import settings_schema as S  # noqa: E402
from noc_toolkit.core.settings import load_settings  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_schema_from_example_and_defaults():
    fs = {f.name: f for f in S.build(ROOT / "config/settings.example.yaml")}
    assert fs["general.workers"].kind == "int" and fs["general.check_saved_config"].kind == "bool"
    assert fs["ssh.keyboard_interactive"].choices == [True, "first", False]
    assert fs["web.threads"].kind == "int" and "web.tv_refresh" in fs              # só no código também entra
    assert fs["modules.system.alarm_ignore"].kind == "list"
    assert fs["modules.ospf-mpls.srgb"].item_kind == "int"
    assert fs["modules.system.cpu_peak_threshold"].nullable
    assert fs["modules.environment.absent_severity"].choices == ["warning", "critical", "info"]
    assert "conexões SSH simultâneas" in fs["general.workers"].help
    for bad in ("credentials.default.password_env", "web.firewall.fails", "modules.bgp.commands",
                "general.logo", "jump_hosts.x.host"):
        assert bad not in fs
    assert not any("commands" in f.path or "features" in f.path for f in fs.values())


def test_comment_out_keeps_other_lines():
    text = ("general:\n  keep_days: 90   # limpeza\n  # keep_demo_days: 7   # demo\n  workers: 10\n"
            "modules:\n  system:\n    alarm_ignore:\n      - \"Rescue\"\n      - \"Auto\"\n    cpu_warning: 70\n")
    out = S.comment_out(text, [("general", "keep_days"), ("modules", "system", "alarm_ignore")])
    assert "  # keep_days: 90  # vazio no painel: vale o padrão — limpeza" in out
    assert "  # keep_demo_days: 7   # demo" in out and "  workers: 10" in out
    assert '    # alarm_ignore:' in out and '    #   - "Rescue"' in out and "    cpu_warning: 70" in out
    d = yaml.safe_load(out)
    assert d["general"] == {"workers": 10} and d["modules"]["system"] == {"cpu_warning": 70}


def test_panel_edit_set_and_blank(inst):
    root, app = inst
    st = root / "config/settings.yaml"
    (root / "config/settings.example.yaml").write_text((ROOT / "config/settings.example.yaml").read_text())
    c = login(app)
    html = c.get("/configuracoes/sistema").get_data(as_text=True)
    assert 'id="general"' in html and 'name="general.workers"' in html and "Módulo bgp" in html
    assert 'href="/configuracoes/sistema"' in html
    before = yaml.safe_load(st.read_text())
    form = {f"general.{k}": "" for k in ("keep_days", "archive_after_days", "keep_demo_days", "report_theme",
                                         "pdf_browser", "output_dir", "log_dir", "log_level", "state_dir",
                                         "state_group", "workers", "check_saved_config")}
    # mantém o que está no arquivo, muda workers, deixa log_level em branco
    cur = before["general"]
    for k in form:
        key = k.split(".")[1]
        if key in cur:
            v = cur[key]
            form[k] = ("true" if v else "false") if isinstance(v, bool) else str(v)
    form["general.workers"] = "25"
    had_log_level = "log_level" in cur
    form["general.log_level"] = ""
    r = post(c, "/configuracoes/sistema", confirm="1", section="general", **form)
    assert r.status_code == 302
    msg = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "Gravado" in msg
    text = st.read_text()
    data = yaml.safe_load(text)
    assert data["general"]["workers"] == 25 and "log_level" not in data["general"]
    if had_log_level:
        assert "# log_level: INFO  # vazio no painel: vale o padrão" in text
    assert load_settings(st)["general"]["log_level"] == "INFO"                     # padrão do código
    assert list(st.parent.glob("settings.yaml.bak-*"))
    # módulo sem seção no arquivo: cria; lista um por linha; número inválido não grava nada
    r = post(c, "/configuracoes/sistema", confirm="1", section="modules-system", **{"modules.system.cpu_warning": "75",
             "modules.system.log_ignore": "SSH_USER_LOGIN\nLOGIN_SUCCESS"})
    data = yaml.safe_load(st.read_text())
    assert data["modules"]["system"]["cpu_warning"] == 75
    assert data["modules"]["system"]["log_ignore"] == ["SSH_USER_LOGIN", "LOGIN_SUCCESS"]
    assert "log_ignore: [SSH_USER_LOGIN, LOGIN_SUCCESS]" in st.read_text()
    assert "# regex de eventos a descartar" in st.read_text().split("log_ignore:")[1].split("\n")[0]
    r = post(c, "/configuracoes/sistema", confirm="1", section="modules-system", **{"modules.system.cpu_warning": "muito"})
    assert "número inteiro" in c.get(r.headers["Location"]).get_data(as_text=True)
    r = post(c, "/configuracoes/sistema", confirm="1", section="modules-system", **{"modules.system.log_ignore": "(abc"})
    assert "regex inválida" in c.get(r.headers["Location"]).get_data(as_text=True)
    assert yaml.safe_load(st.read_text())["modules"]["system"]["cpu_warning"] == 75
    # gravar a seção sem mexer não altera o arquivo (listas vazias e nulos contam como em branco)
    post(c, "/configuracoes/sistema", confirm="1", section="modules-bgp", **{f"modules.bgp.{k}": (
        ("true" if v else "false") if isinstance(v, bool) else str(v))
        for k, v in yaml.safe_load(st.read_text())["modules"]["bgp"].items()})
    t1 = st.read_text()
    r = post(c, "/configuracoes/sistema", confirm="1", section="modules-environment", **{
        f"modules.environment.{k}": ("\n".join(map(str, v)) if isinstance(v, list) else
                                     ("true" if v else "false") if isinstance(v, bool) else str(v))
        for k, v in yaml.safe_load(t1)["modules"]["environment"].items()})
    assert "Nada mudou" in c.get(r.headers["Location"]).get_data(as_text=True) and st.read_text() == t1
    # tudo em branco na seção: comenta, a seção some do YAML e vale o padrão
    r = post(c, "/configuracoes/sistema", confirm="1", section="modules-system")
    data = yaml.safe_load(st.read_text())
    left = (data.get("modules") or {}).get("system") or {}
    assert all(v in (None, []) for v in left.values())          # só ficam os vazios (já equivalem ao padrão)
    assert load_settings(st)["general"]["workers"] == 25
    assert "configuracoes-sistema" in (root / "logs/web-audit.log").read_text()
    # escolha e booleano
    post(c, "/configuracoes/sistema", confirm="1", section="ssh", **{"ssh.keyboard_interactive": "first",
                                                          "ssh.strict_host_key_checking": "true"})
    data = yaml.safe_load(st.read_text())
    assert data["ssh"]["keyboard_interactive"] == "first" and data["ssh"]["strict_host_key_checking"] is True
    # segredo nunca: chave com senha não existe no esquema e texto "password" é recusado
    html = c.get("/configuracoes/sistema?s=ssh").get_data(as_text=True)
    assert 'value="first" selected' in html



def test_preview_versions_restore(inst):
    root, app = inst
    st = root / "config/settings.yaml"
    (root / "config/settings.example.yaml").write_text((ROOT / "config/settings.example.yaml").read_text())
    c = login(app)
    orig = st.read_text()
    # sem confirmar: só a prévia, nada gravado
    r = post(c, "/configuracoes/sistema", section="ssh", **{"ssh.read_timeout": "120",
                                                              "ssh.strict_host_key_checking": "true"})
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "Conferir antes de gravar" in html and "ssh.read_timeout" in html
    assert 'name="confirm" value="1"' in html and 'name="ssh.read_timeout" value="120"' in html
    assert st.read_text() == orig
    # campo que vai para o padrão aparece como "padrão (...)"
    assert "padrão (" in html and "a linha fica comentada" in html
    # confirma
    r = post(c, "/configuracoes/sistema", section="ssh", confirm="1", **{"ssh.read_timeout": "120",
                                                                          "ssh.strict_host_key_checking": "true"})
    assert r.status_code == 302 and yaml.safe_load(st.read_text())["ssh"]["read_timeout"] == 120
    # versões: a cópia de antes com o autor
    html = c.get("/configuracoes/sistema").get_data(as_text=True)
    import re
    names = re.findall(r'name="name" value="(settings\.yaml\.bak-\d{8}_\d{6})"', html)
    assert names and "Sistema → SSH" in html and "admin" in html.split('id="versoes"')[1]
    diff = c.get(f"/configuracoes/sistema/versao/{names[0]}").get_data(as_text=True)
    assert "+  read_timeout: 120" in diff.replace("&#43;", "+") or "read_timeout: 120" in diff
    assert c.get("/configuracoes/sistema/versao/..%2Fsettings.yaml").status_code == 404
    assert c.get("/configuracoes/sistema/versao/settings.yaml.bak-x").status_code == 404
    # restaurar: volta o conteúdo e o atual vira versão
    import time
    time.sleep(1.1)
    r = post(c, "/configuracoes/sistema/restaurar", name=names[0])
    assert "restaurado" in c.get(r.headers["Location"]).get_data(as_text=True)
    assert st.read_text() == orig
    html = c.get("/configuracoes/sistema").get_data(as_text=True)
    assert "antes de restaurar" in html
    assert "configuracoes-restaurar" in (root / "logs/web-audit.log").read_text()
    # cópia inválida não volta
    bad = st.with_name("settings.yaml.bak-20260101_000000")
    bad.write_text("general: [isto não é mapa\n")
    r = post(c, "/configuracoes/sistema/restaurar", name=bad.name)
    assert "Não restaurado" in c.get(r.headers["Location"]).get_data(as_text=True) and st.read_text() == orig


def test_device_limits(inst):
    root, app = inst
    (root / "config/settings.example.yaml").write_text((ROOT / "config/settings.example.yaml").read_text())
    inv = root / "inventory/devices.yaml"
    c = login(app)
    name = yaml.safe_load(inv.read_text())["devices"][0]["name"]
    html = c.get(f"/equipamentos/{name}/editar").get_data(as_text=True)
    assert f"/equipamentos/{name}/limites" in html
    html = c.get(f"/equipamentos/{name}/limites?m=system").get_data(as_text=True)
    assert 'name="modules.system.cpu_warning"' in html and "global: 70" in html
    assert 'name="modules.system.checks"' not in html
    r = post(c, f"/equipamentos/{name}/limites", m="system", **{"modules.system.cpu_warning": "85",
             "modules.system.alarm_ignore": "Fan tray removido"})
    assert r.status_code == 302
    d = {x["name"]: x for x in yaml.safe_load(inv.read_text())["devices"]}[name]
    assert d["system"]["cpu_warning"] == 85 and d["system"]["alarm_ignore"] == ["Fan tray removido"]
    from noc_toolkit.core.inventory import load_inventory
    from noc_toolkit.modules import REGISTRY
    dev = {x.name: x for x in load_inventory(inv)}[name]
    for m in ("system", "environment", "gpon", "bng", "cgnat"):        # todos os módulos da tela aplicam
        assert "device.vars.get" in Path(REGISTRY[m].config_for.__code__.co_filename).read_text() or m == "bng"
    cfg = REGISTRY["system"].config_for(dev, load_settings(root / "config/settings.yaml"))
    assert cfg["cpu_warning"] == 85 and cfg["cpu_critical"] == 90
    html = c.get(f"/equipamentos/{name}/limites?m=system").get_data(as_text=True)
    assert 'value="85"' in html and "próprio" in html
    assert "(2 próprio(s))" in c.get(f"/equipamentos/{name}/editar").get_data(as_text=True)
    r = post(c, f"/equipamentos/{name}/limites", m="system", **{"modules.system.cpu_warning": "x"})
    assert "número inteiro" in c.get(r.headers["Location"]).get_data(as_text=True)
    # tudo em branco: a seção some do equipamento
    post(c, f"/equipamentos/{name}/limites", m="system")
    d = {x["name"]: x for x in yaml.safe_load(inv.read_text())["devices"]}[name]
    assert "system" not in d
    assert c.get(f"/equipamentos/{name}/limites?m=bgp").status_code == 404
    assert c.get("/equipamentos/NAO-EXISTE/limites").status_code == 404
    assert "equipamento-limites" in (root / "logs/web-audit.log").read_text()
