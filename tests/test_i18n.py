"""Idiomas: catálogo completo, escolha por usuário/navegador/padrão, telas traduzidas e manual por idioma."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from test_web import ADMIN_PW, inst, login, tok  # noqa: F401

from noc_toolkit.core import i18n

ROOT = Path(__file__).resolve().parents[1]


def test_catalog_complete_and_placeholders_match():
    """Todo texto marcado tem tradução em inglês, com os mesmos placeholders (scripts/i18n_check.py --strict)."""
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "i18n_check.py"), "--strict"], capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "en:" in r.stdout and " 0 faltando" in r.stdout


def test_catalog_files_valid():
    for f in (ROOT / "noc_toolkit" / "i18n").glob("*.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(data.get("_meta", {}).get("name"), str)
        assert all(isinstance(v, str) for k, v in data.items() if not k.startswith("_"))


def test_gettext_basics():
    i18n.reload()
    tok_ = i18n.set_lang("en")
    try:
        assert i18n.gettext("Senha alterada.") == "Password changed."
        assert i18n.gettext("Backup {v} apagado.", v="x.tar.gz") == "Backup x.tar.gz deleted."
        assert i18n.gettext("texto sem tradução {n}", n=3) == "texto sem tradução 3"
        assert i18n.gettext("Equipamento {form} gravado.", form="R1", text="ignorado") == "Device R1 saved."
    finally:
        i18n._current.reset(tok_)
    assert i18n.gettext("Senha alterada.") == "Senha alterada."


def test_normalize_and_best_match():
    assert i18n.normalize("pt-br") == "pt_BR" and i18n.normalize("EN-us") == "en" and i18n.normalize("xx") == ""
    assert i18n.normalize("../../etc") == ""
    assert i18n.best_match("en-US,en;q=0.9,pt;q=0.5") == "en"
    assert i18n.best_match("pt-BR,pt;q=0.9,en;q=0.8") == "pt_BR"
    assert i18n.best_match("de-DE") == ""
    assert set(i18n.available()) >= {"pt_BR", "en"}


def test_js_prelude_only_has_script_texts():
    js = "x = _t('Desfazer'); y = _t('não existe no catálogo');"
    pre = i18n.js_prelude(js, "en")
    table = json.loads(re.search(r"var __T = (.*);\n", pre).group(1))
    assert table == {"Desfazer": "Undo"} and "function _t" in pre
    assert i18n.js_prelude(js, "pt_BR").startswith("var __T = {};")


def test_login_page_follows_browser_and_switch(inst):
    _, app = inst
    c = app.test_client()
    html = c.get("/login", headers={"Accept-Language": "en-US,en;q=0.9"}).get_data(as_text=True)
    assert '<html lang="en"' in html and "Sign in" in html and "Português (Brasil)" in html
    html = c.get("/login", headers={"Accept-Language": "pt-BR"}).get_data(as_text=True)
    assert '<html lang="pt-BR"' in html and "Entrar" in html
    r = c.get("/idioma/en?next=/login")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    assert "Sign in" in c.get("/login", headers={"Accept-Language": "pt-BR"}).get_data(as_text=True)
    assert c.get("/idioma/zz").status_code == 404
    assert c.get("/idioma/en?next=https://evil.example/").headers["Location"].startswith("/")


def test_user_preference_and_default(inst):
    root, app = inst
    c = login(app)
    assert "Minha conta" in c.get("/conta").get_data(as_text=True)
    r = c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "en"})
    page = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "My account" in page and "Language updated." in page and '<html lang="en"' in page
    js = c.get("/static/app.js?l=en").get_data(as_text=True)
    assert js.startswith("var __T = ") and "nothing found" in js
    # o idioma do navegador não muda a escolha do usuário
    assert "Device management" in c.get("/equipamentos", headers={"Accept-Language": "pt-BR"}).get_data(as_text=True)
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": ""})
    st = root / "config" / "settings.yaml"
    txt = st.read_text()
    txt = re.sub(r"(?m)^  language: .*\n", "", txt).replace("general:\n", "general:\n  language: en\n", 1)
    st.write_text(txt)
    assert "My account" in c.get("/conta").get_data(as_text=True)          # sem preferência: general.language
    assert c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "xx"}).status_code == 400
    from noc_toolkit.core import audit
    rows, _ = audit.read(root / "logs")
    assert "idioma-usuario" in {x["action"] for x in rows}


def test_pages_render_in_english(inst):
    _, app = inst
    app.extensions["noc"]["users"].set_pref("admin", "language", "en")
    c = login(app)
    pt_words = re.compile(r"\b(Gravar|Apagar|Equipamentos|Configurações|Usuários|Relatórios|Coletas|Senha)\b")
    for url in ("/", "/coletas", "/equipamentos", "/relatorios", "/credenciais", "/jump-hosts", "/usuarios",
                "/grupos", "/backup", "/firewall", "/agendas", "/auditoria", "/conta", "/equipamentos/ssh-sha1",
                "/host-keys", "/desempenho", "/identificacao", "/manual", "/sobre"):
        r = c.get(url)
        assert r.status_code == 200, url
        text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", r.get_data(as_text=True), flags=re.S)
        text = re.sub(r"Nome do Provedor|CGR — Centro de Gerência de Rede", "", text)
        bad = pt_words.findall(text)
        assert not bad, (url, bad[:5])


def test_manual_per_language(inst):
    _, app = inst
    from noc_toolkit.web import manual
    assert manual.path_for("en").name == "MANUAL.en.md" and manual.path_for("pt_BR").name == "MANUAL.md"
    assert manual.path_for("xx").name == "MANUAL.md"
    heads_pt = [t for lvl, t, _ in manual.load("pt_BR")[1] if lvl == 2 and re.match(r"\d+\. ", t)]
    heads_en = [t for lvl, t, _ in manual.load("en")[1] if lvl == 2 and re.match(r"\d+\. ", t)]
    assert len(heads_pt) == len(heads_en) and [h.split(".")[0] for h in heads_pt] == [h.split(".")[0] for h in heads_en]
    app.extensions["noc"]["users"].set_pref("admin", "language", "en")
    c = login(app)
    html = c.get("/manual").get_data(as_text=True)
    assert "Operation manual" in html and "Shift routine" in html
    # o botão ? leva à seção certa no manual em inglês
    assert 'href="/manual#12-administration"' in c.get("/usuarios").get_data(as_text=True)


@pytest.mark.parametrize("doc", ["README.en.md", "noc_toolkit/web/MANUAL.en.md"])
def test_english_docs_exist_and_link_back(doc):
    text = (ROOT / doc).read_text(encoding="utf-8")
    assert len(text) > 5000
    if doc == "README.en.md":
        assert "[Português](README.md)" in text and "## Translations" in text
        assert "[English](README.en.md)" in (ROOT / "README.md").read_text(encoding="utf-8")


MODULES = ["bgp", "ospf-mpls", "system", "environment", "gpon", "bng", "cgnat"]


def _keys(path, module):
    html = next(path.glob(module + "_health_*.html")).read_text(encoding="utf-8")
    return html, re.findall(r'data-k="([0-9a-f]{20})"', html)


@pytest.mark.parametrize("module", MODULES)
def test_report_language_keeps_issue_keys(tmp_path, module):
    """O mesmo problema tem a mesma chave (tratativas) com o relatório em português ou em inglês."""
    from noc_toolkit.cli import main
    out = {}
    for lang in ("pt_BR", "en"):
        d = tmp_path / lang
        assert main([module, "--demo", "-q", "--no-history", "--lang", lang, "-o", str(d)]) in (0, 1, 2)
        out[lang] = _keys(d, module)
    (pt_html, pt_keys), (en_html, en_keys) = out["pt_BR"], out["en"]
    assert pt_keys and sorted(pt_keys) == sorted(en_keys)
    assert '<html lang="pt-BR"' in pt_html and '<html lang="en"' in en_html
    assert "Detalhe por equipamento" in pt_html or "Equipamento" in pt_html
    assert "Equipamento</th>" not in en_html and "Device</th>" in en_html


def test_report_dates_follow_language():
    from datetime import datetime
    d = datetime(2026, 12, 31, 23, 59, 5)
    assert i18n.fmt_dt(d, "datetime", "pt_BR") == "31/12/2026 23:59"
    assert i18n.fmt_dt(d, "datetime", "en") == "2026-12-31 23:59"
    assert i18n.fmt_dt(d, "date_short", "en") == "12-31" and i18n.fmt_dt(None) == "—"
    assert i18n.fmt_dt("2026-01-02T03:04:00", "date", "pt_BR") == "02/01/2026"


def test_msg_keeps_portuguese_source():
    from noc_toolkit.core.marks import issue_key
    i18n.set_default("en")
    m = i18n.msg("Sessão em {state}", state="Idle") + i18n.msg(" há {n}h", n=2)
    assert str(m) != m.source and m.source == "Sessão em Idle há 2h"
    j = i18n.mjoin(", ", [i18n.msg("em LOS"), "offline"])
    assert j.source == "em LOS, offline"
    assert issue_key("bgp", "R1", "x", m) == issue_key("bgp", "R1", "x", "Sessão em Idle há 2h")
    import pickle
    import yaml
    assert pickle.loads(pickle.dumps(m)).source == m.source
    assert "Session in Idle" in yaml.safe_dump({"m": m})
    i18n.set_default("pt_BR")


def test_schedule_lang_option():
    from noc_toolkit.core.schedule import ScheduleError, parse_jobs
    jobs = parse_jobs({"jobs": [{"name": "a", "modules": ["bgp"], "at": "06:00", "lang": "en"}]}, ["bgp"])
    assert jobs[0].argv("bgp")[-2:] == ["--lang", "en"]
    with pytest.raises(ScheduleError):
        parse_jobs({"jobs": [{"name": "a", "modules": ["bgp"], "at": "06:00", "lang": "xx"}]}, ["bgp"])


def test_cli_help_in_english():
    import subprocess
    import sys
    code = "import sys; sys.argv=['noc-toolkit','--lang','en','--help']; from noc_toolkit.cli import main; main()"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT).stdout
    assert "--lang LANGUAGE" in out and "discovers BGP peers" in out
    code = code.replace("'en'", "'pt_BR'")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT).stdout
    assert "--lang IDIOMA" in out and "descobre peers BGP e grava" in out


@pytest.mark.skipif(not __import__("shutil").which("php"), reason="sem php")
def test_php_panel_follows_language(tmp_path):
    import subprocess
    from noc_toolkit.cli import main
    main(["bgp", "--demo", "-q", "-o", str(tmp_path)])

    def page(lang):
        env = {"NOC_REPORTS_DIR": str(tmp_path), "PATH": os.environ["PATH"], "NOC_LANG": lang}
        return subprocess.run(["php", "-r", 'include "web/index.php";'], cwd=ROOT, capture_output=True,
                              text=True, env=env).stdout

    en, pt = page("en"), page("pt_BR")
    assert '<html lang="en">' in en and "BGP peers without description" in en
    assert '<html lang="pt-BR">' in pt and "Peers BGP sem descrição" in pt


def test_i18n_check_covers_php_and_settings_help():
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_check", ROOT / "scripts" / "i18n_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    php, helps = mod.from_php(), mod.from_settings_help()
    assert php and helps
    cat = json.loads((ROOT / "noc_toolkit" / "i18n" / "en.json").read_text(encoding="utf-8"))
    assert not [k for k in list(php) + list(helps) if not cat.get(k)]


def test_no_new_untranslated_portuguese_text():
    """Texto novo em português no código Python precisa passar por _() / N_() (scripts/i18n_untranslated.py)."""
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "i18n_untranslated.py")], capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_untranslated_scanner_flags_new_text(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_untranslated", ROOT / "scripts" / "i18n_untranslated.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    f = tmp_path / "x.py"
    f.write_text('import logging\nlog = logging.getLogger(__name__)\n'
                 'def f(n):\n    """Docstring em português não conta."""\n'
                 '    a = _("Equipamento sem resposta")\n'
                 '    log.warning("falha em %s", n)\n'
                 '    d = {"situação": 1}\n'
                 '    ok = "erro de conexão"  # i18n: ok\n'
                 '    return f"{n} equipamento(s) sem resposta"\n', encoding="utf-8")
    found = [t for _l, t in mod.scan_file(f)]
    assert found == ["{n} equipamento(s) sem resposta"] or found == [" equipamento(s) sem resposta"]


def test_untranslated_scanner_covers_templates_js_and_php(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_untranslated", ROOT / "scripts" / "i18n_untranslated.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    t = tmp_path / "x.html"
    t.write_text('{# comentário não conta #}<p title="{{ _s(\'Situação do módulo\') }}">{{ _("Situação") }}</p>\n'
                 '<input placeholder="procurar função">\n{{ msel(\'t\', \'Seleção de módulos\') }}\n', encoding="utf-8")
    texts = " | ".join(x for _l, x in mod.scan_template(t))
    assert "procurar função" in texts and "Seleção de módulos" in texts
    assert "Situação" not in texts and "comentário" not in texts
    js = " | ".join(x for _l, x in mod.scan_js("a = _t('Situação'); // observação\nb = 'não salvo';"))
    assert js == "não salvo"
    php = tmp_path / "x.php"
    php.write_text("<?php\n// observação\n$a = t('Situação');\n$b = 'não gerado';\n", encoding="utf-8")
    assert [x for _l, x in mod.scan_php(php)] == ["não gerado"]


def test_object_names_translated_only_for_display():
    tok_ = i18n.set_lang("en")
    try:
        name = i18n.object_name("HA grupo 0")
        assert str(name) == "HA group 0" and name.source == "HA grupo 0"
        assert str(i18n.object_name("Pool regra-lista")) == "Pool regra-lista"
    finally:
        i18n._current.reset(tok_)
    assert str(i18n.object_name("HA grupo 0")) == "HA grupo 0"


def test_reports_filters_in_english(inst):
    _root, app = inst
    c = login(app)
    pt = c.get("/relatorios").get_data(as_text=True)
    assert 'data-all="todos"' in pt and "procurar equipamento" in pt
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "en"})
    html = c.get("/relatorios?q=x").get_data(as_text=True)
    assert "active filter" in html and "search device" in html and 'data-all="all"' in html
    for left in ("filtro ativo", "procurar", "Módulos", 'data-all="todos"'):
        assert left not in html, left


def test_log_lines_translated_for_display():
    from noc_toolkit.core import logmsg
    assert logmsg.translate("Conectando em R1 (192.0.2.1:22)", "en") == "Connecting to R1 (192.0.2.1:22)"
    assert logmsg.translate("métodos aceitos: password (0.3s)", "en") == "accepted methods: password (0.3s)"
    assert logmsg.translate("linha de outra biblioteca", "en") == "linha de outra biblioteca"
    assert logmsg.translate("Conectando em R1 (192.0.2.1:22)", "pt_BR") == "Conectando em R1 (192.0.2.1:22)"


def test_tool_logs_shown_in_user_language(inst):
    root, app = inst
    (root / "logs").mkdir(exist_ok=True)
    (root / "logs" / "noc-toolkit.log").write_text(
        "2026-12-22 10:00:00,123 INFO    noc_toolkit.core.connection: Conectando em BORDA-01 (192.0.2.1:22)\n",
        encoding="utf-8")
    c = login(app)
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "en"})
    html = c.get("/auditoria?aba=logs").get_data(as_text=True)
    assert "Connecting to BORDA-01 (192.0.2.1:22)" in html and "Conectando em BORDA-01" in html  # original no title
    # a busca acha pelo texto traduzido e pelo gravado
    assert "BORDA-01" in c.get("/auditoria?aba=logs&q=connecting").get_data(as_text=True)
    assert "BORDA-01" in c.get("/auditoria?aba=logs&q=conectando").get_data(as_text=True)
    # o arquivo continua em português
    assert "Conectando em" in (root / "logs" / "noc-toolkit.log").read_text(encoding="utf-8")


def test_cron_log_header_in_both_date_formats(tmp_path):
    from noc_toolkit.web import toollogs
    (tmp_path / "schedule.log").write_text("=== a · bgp · -t x — 31/12/2026 23:59:01\nERRO: x\n"
                                          "=== b · bgp · -t x — 2026-12-30 08:00:00\nERROR: y\nSKIPPED\n",
                                          encoding="utf-8")
    es = toollogs.read(tmp_path, "cron")
    assert [str(e.ts) for e in es if e.text.startswith("===")] == ["2026-12-30 08:00:00", "2026-12-31 23:59:01"]
    assert {e.text: e.level for e in es}["ERROR: y"] == "ERROR"


def _audit_actions_in_code():
    """Ações gravadas na auditoria: constantes em audit()/audit.write() e as compostas ("usuario-" + ação)."""
    import ast
    found = set()
    for f in (ROOT / "noc_toolkit").rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(n, ast.Call):
                continue
            fn = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            recv = getattr(getattr(n.func, "value", None), "id", "")
            idx = 3 if fn == "write" and recv in ("audit", "_audit") else 0 if fn == "audit" else None
            if idx is None or len(n.args) <= idx:
                continue
            a = n.args[idx]
            for c in ([a] if isinstance(a, ast.Constant) else [a.body, a.orelse] if isinstance(a, ast.IfExp) else []):
                if isinstance(c, ast.Constant) and isinstance(c.value, str):
                    found.add(c.value)
    return found


def test_every_audit_action_has_a_label():
    from noc_toolkit.web.audit_labels import LABELS
    actions = _audit_actions_in_code()
    assert len(actions) > 60
    # compostas: o sufixo vem do formulário
    actions |= {f"usuario-{a}" for a in ("novo", "senha", "perfil", "grupos", "2fa", "2fa-ativar", "2fa-desativar",
                                          "apagar")}
    actions |= {"grupo-salvar", "grupo-apagar", "tags-renomear", "tags-remover", "tags-corrigir", "ssh-sha1-liberar",
                "ssh-sha1-remover", "agenda-nova", "agenda-editada", "equipamento-novo", "equipamento-editado",
                "jump-host-novo", "jump-host-editado", "credencial-chave-gerada", "credencial-chave-definida"}
    assert not sorted(a for a in actions if a not in LABELS)


def test_audit_tab_and_exports_follow_language(inst):
    root, app = inst
    c = login(app)
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "en"})
    html = c.get("/auditoria").get_data(as_text=True)
    assert 'title="idioma-usuario">User language<' in html and 'title="login">Login<' in html
    assert "idioma-usuario" in c.get("/auditoria?q=user+language").get_data(as_text=True)
    csvt = c.get("/auditoria/baixar?formato=csv").get_data(as_text=True)
    assert csvt.startswith("\ufeffWhen;User;IP;Action;Action description;Target;Details")
    assert ";idioma-usuario;User language;" in csvt
    # o arquivo segue com a chave gravada
    assert '"action": "idioma-usuario"' in (root / "logs" / "web-audit.log").read_text()
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "pt_BR"})
    assert c.get("/auditoria/baixar?formato=csv").get_data(as_text=True).startswith(
        "\ufeffQuando;Usuário;IP;Ação;Descrição da ação;Alvo;Detalhes")


def test_problem_csvs_follow_language(inst):
    root, app = inst
    from noc_toolkit.cli import main
    main(["system", "--demo", "-q", "-o", str(root / "reports")])
    c = login(app)
    c.post("/preferencias/idioma", data={"csrf": tok(c.get("/conta")), "language": "en"})
    t = c.get("/relatorios/problemas.csv").get_data(as_text=True)
    assert t.startswith("\ufeffSeverity;Module;Device;Object;Description;Also in;Reading date;Report")
    assert "CRÍTICO" not in t and "ALERTA" not in t


def test_firewall_reasons_and_notes_follow_language(tmp_path):
    from noc_toolkit.core import i18n
    from noc_toolkit.web import firewall as fw
    pol = fw.parse_policy({"fails": 1, "stages": ["1d"], "server_ban": {"method": "nftables", "min_block": "1h"}})[0]
    f = fw.Firewall(tmp_path / "fw.json", pol)
    f.fail("198.51.100.7", "x")
    why = f.load()["server"]["198.51.100.7"]["why"]
    assert why == "auto 86400s"
    f.allow("203.0.113.0/24", "admin", "liberado a partir das falhas")
    tokn = i18n.set_lang("en")
    try:
        s = f.summary()
        assert s["blocks"][0]["server_why"] == "automatic · 1 day"
        assert s["allow"][0]["note"] == "allowed from the failure list"
        assert fw.why_label("automático 1 dia") == "automático 1 dia"      # gravado por versão antiga
    finally:
        i18n.reset(tokn)
    assert f.summary()["allow"][0]["note"] == "liberado a partir das falhas"
