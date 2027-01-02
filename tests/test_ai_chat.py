"""Chat com IA do painel: quem usa qual integração, chaves cifradas, escolha do modelo e resposta em streaming.

Um servidor HTTP local faz o papel dos quatro fornecedores, no formato de cada API. Nada sai para a rede."""
import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("flask")

from noc_toolkit.core import backup  # noqa: E402
from noc_toolkit.web import aiclient, aistore  # noqa: E402
from test_web import ADMIN_PW, READ_PW, inst, login, tok  # noqa: E402,F401

KEYS = {p: f"chave-{p}-0123456789abcdef" for p in aistore.PROVIDERS}
MODELS = {"claude": ["claude-opus-5-6", "claude-sonnet-5-5", "claude-sonnet-5-10", "claude-sonnet-4-5-20250929", "claude-haiku-5-5"],
          "gemini": ["gemini-4-argon", "gemini-3.8-flash", "gemini-3.10-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview"],
          "openai": ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.4-sol", "gpt-6-luna", "gpt-6.2-sol-healthcare"],
          "nvidia": ["nvidia/nemotron-3.5-embed-1b", "z-ai/glm-5.3-flash", "nvidia/nemotron-3.5-super-vl-120b-a12b",
                     "qwen/qwen4-35b-a3b", "nvidia/llama-3.1-nemotron-safety-guard-8b-v3"]}


class Vendor:
    """Estado do fornecedor falso: pedidos recebidos e o que responder."""

    def __init__(self):
        self.calls, self.down, self.status, self.events = [], set(), {}, None

    def chats(self):
        return [(p, b) for p, _h, b in self.calls if b is not None]


def _events(provider, text):
    a, b = text[:5], text[5:]
    if provider == "claude":
        return [{"type": "message_start"}, {"type": "ping"}, *({"type": "content_block_delta", "delta": {"type": "text_delta", "text": x}} for x in (a, b)),
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}, {"type": "message_stop"}]
    if provider == "openai":
        return [{"type": "response.created"}, *({"type": "response.output_text.delta", "delta": x} for x in (a, b)), {"type": "response.completed"}]
    if provider == "gemini":
        return [{"candidates": [{"content": {"parts": [{"text": a}]}}]},
                {"candidates": [{"content": {"parts": [{"text": b}]}, "finishReason": "STOP"}]}]
    return [{"choices": [{"delta": {"reasoning_content": "hmm"}}]}, {"choices": [{"delta": {"content": "<thi"}}]},
            {"choices": [{"delta": {"content": "nk>segredo</think>" + a}}]}, {"choices": [{"delta": {"content": b}, "finish_reason": "stop"}]}]


@pytest.fixture()
def vendor(monkeypatch):
    v = Vendor()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _do(self, body):
            _e, prov, rest = self.path.split("/", 2)
            v.calls.append((prov, dict(self.headers), body))
            cred = (self.headers.get("x-api-key") or self.headers.get("x-goog-api-key")
                    or (self.headers.get("Authorization") or "").removeprefix("Bearer "))
            model = (body or {}).get("model") or rest.partition("models/")[2].partition(":")[0]
            code = 401 if cred != KEYS[prov] else v.status.get(prov, 200)
            if body is not None and model in v.down:
                code = 404
            if code != 200:
                return self._send(code, json.dumps({"error": {"message": f"nope {cred}"}}))
            if body is None:
                if prov == "gemini":
                    return self._send(200, json.dumps({"models": [{"name": "models/" + m, "supportedGenerationMethods": ["generateContent"]} for m in MODELS[prov]]}))
                return self._send(200, json.dumps({"data": [{"id": m} for m in MODELS[prov]]}))
            if prov == "nvidia" and not body.get("stream"):
                return self._send(200, json.dumps({"choices": [{"message": {"content": "pong"}}]}))
            evs = v.events if v.events is not None else _events(prov, "Olá, **NOC**")
            self._send(200, "".join(f"data: {json.dumps(e)}\n\n" for e in evs))

        def _send(self, code, text):
            raw = text.encode()
            self.send_response(code)
            if code == 302:
                self.send_header("Location", "/openai/roubo")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self._do(None)

        def do_POST(self):
            self._do(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(aiclient, "URLS", {p: f"http://127.0.0.1:{srv.server_port}/{p}" for p in aistore.PROVIDERS})
    aiclient._models.clear()
    aiclient._good.clear()
    yield v
    srv.shutdown()
    srv.server_close()


def ask(provider, **kw):
    return list(aiclient.reply(provider, KEYS[provider], "sys", [{"role": "user", "content": "oi"}], **kw))


# ------------------------------------------------------------------------------------------- fornecedores
@pytest.mark.parametrize("provider, model", [("claude", "claude-sonnet-5-10"), ("gemini", "gemini-3.10-flash"),
                                             ("openai", "gpt-6.4-sol"), ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b")])
def test_resposta_e_modelo(vendor, provider, model):
    out = ask(provider)
    assert out[0] == ("model", model) and out[-1] == ("end", "ok")
    assert "".join(t for k, t in out if k == "text") == "Olá, **NOC**"
    prov, body = vendor.chats()[-1]
    assert prov == provider
    if provider == "claude":       # a API recusa temperature e exige max_tokens
        assert body["max_tokens"] and body["system"] == "sys" and "temperature" not in body
        assert {k.lower(): x for k, x in vendor.calls[-1][1].items()}["anthropic-version"]
    if provider == "openai":
        assert body["store"] is False and body["instructions"] == "sys"


def test_sem_permissao_de_listar_usa_o_modelo_conhecido():
    assert aiclient.pick_mid("claude", []) == ["claude-sonnet-5-6"]
    assert aiclient.pick_mid("gemini", ["gemini-3.8-flash", "gemini-4-flash"]) == ["gemini-4-flash", "gemini-3.8-flash"]


def test_modelo_retirado_cai_para_o_anterior_da_linha(vendor):
    vendor.down = {"claude-sonnet-5-10"}
    out = ask("claude")
    assert [m for k, m in out if k == "model"] == ["claude-sonnet-5-10", "claude-sonnet-5-5"] and out[-1] == ("end", "ok")


def test_nvidia_troca_de_modelo_ao_abrir_e_no_meio(vendor):
    first, second = "nvidia/nemotron-3.5-super-vl-120b-a12b", "z-ai/glm-5.3-flash"
    vendor.down = {first}
    assert aiclient.prepare("nvidia", KEYS["nvidia"]) == second
    vendor.down = {second}                                     # parou depois de aberto
    assert [m for k, m in ask("nvidia") if k == "model"] == [second, first]
    vendor.down = set(MODELS["nvidia"])
    with pytest.raises(aiclient.AIError):
        aiclient.prepare("nvidia", KEYS["nvidia"])
    assert not any("embed" in b["model"] or "guard" in b["model"] for _p, b in vendor.chats())


def test_nvidia_limite_da_chave_nao_sai_testando(vendor):
    aiclient.candidates("nvidia", KEYS["nvidia"])
    vendor.status["nvidia"] = 429
    with pytest.raises(aiclient.AIError) as e:
        aiclient.prepare("nvidia", KEYS["nvidia"])
    assert e.value.kind == "rate" and len(vendor.chats()) == 1


def test_erros_nao_mostram_a_chave(vendor):
    aiclient.candidates("openai", KEYS["openai"])
    vendor.status["openai"] = 400
    with pytest.raises(aiclient.AIError) as e:
        ask("openai")
    assert KEYS["openai"] not in str(e.value) and "***" in str(e.value)
    with pytest.raises(aiclient.AIError) as e:
        aiclient.prepare("claude", "chave-errada-0123456789")
    assert e.value.kind == "auth"


def test_redirecionamento_nao_leva_a_chave(vendor):
    vendor.status["openai"] = 302
    with pytest.raises(aiclient.AIError):
        list(aiclient.stream("openai", KEYS["openai"], "gpt-6.2-sol", "s", [{"role": "user", "content": "oi"}]))
    assert len(vendor.calls) == 1


@pytest.mark.parametrize("provider, events, kind", [
    ("claude", [{"type": "message_delta", "delta": {"stop_reason": "refusal"}}], "refused"),
    ("claude", [{"type": "error", "error": {"type": "overloaded_error"}}], "server"),
    ("gemini", [{"promptFeedback": {"blockReason": "SAFETY"}}], "refused"),
    ("openai", [{"type": "response.failed", "response": {"error": {"code": "rate_limit_exceeded"}}}], "rate"),
    ("openai", [{"type": "response.output_text.delta", "delta": "metade"}], "net"),            # caiu no meio
])
def test_fluxo_com_erro(vendor, provider, events, kind):
    vendor.events = events
    with pytest.raises(aiclient.AIError) as e:
        ask(provider)
    assert e.value.kind == kind


def test_conversa_do_navegador_e_conferida():
    m = lambda r, c: {"role": r, "content": c}  # noqa: E731
    assert aiclient.check_messages([m("user", "a"), m("user", "b")]) == [m("user", "a\n\nb")]
    many = [m("user" if i % 2 == 0 else "assistant", "x" * 5000) for i in range(41)]
    out = aiclient.check_messages(many)
    assert out[0]["role"] == out[-1]["role"] == "user" and sum(len(x["content"]) for x in out) <= 60000
    for bad in ([], "x", [m("system", "a")], [m("user", "a"), m("assistant", "b")], [m("user", "x" * 12001)], [{"role": "user"}]):
        with pytest.raises(aiclient.AIError):
            aiclient.check_messages(bad)


# ------------------------------------------------------------------------------------------- quem usa o quê
ADMIN, READER = {"name": "ana", "role": "admin", "created": "1"}, {"name": "leo", "role": "leitura", "created": "2"}


def test_regra_de_escolha(tmp_path):
    st = aistore.AIStore(tmp_path)
    assert st.resolve(ADMIN) is None and st.status(ADMIN) is None and st.status(READER) is None
    st.set_key("own", "nvidia", KEYS["nvidia"], ADMIN)
    assert st.resolve(ADMIN)[:2] == ("own", "nvidia") and st.resolve(READER) is None
    st.set_key("system", "gemini", KEYS["gemini"], ADMIN)
    st.set_key("system", "claude", KEYS["claude"], ADMIN)
    assert st.resolve(READER) == ("system", "gemini", KEYS["gemini"]) == st.resolve(ADMIN)
    st.set_user_default("own:nvidia", ADMIN)
    assert st.resolve(ADMIN) == ("own", "nvidia", KEYS["nvidia"]) and st.resolve(READER)[1] == "gemini"
    # perdeu o acesso total: volta ao padrão do sistema na hora, mesmo com chave própria gravada
    assert st.resolve({**ADMIN, "role": "leitura"})[:2] == ("system", "gemini")
    # conta nova com o mesmo nome não herda
    assert st.resolve({**ADMIN, "created": "9"})[:2] == ("system", "gemini")
    assert st.remove_key("system", "gemini", ADMIN) == "claude" and st.resolve(READER)[1] == "claude"
    for call in (lambda: st.set_key("own", "claude", KEYS["claude"], READER), lambda: st.set_system_default("claude", READER),
                 lambda: st.set_user_default("own:claude", ADMIN), lambda: st.set_key("system", "claude", "com espaço no meio dela", ADMIN)):
        with pytest.raises(aistore.AIStoreError):
            call()


def test_chaves_cifradas_e_fora_do_backup(tmp_path):
    state = tmp_path / "state"
    st = aistore.AIStore(state)
    st.set_key("system", "claude", KEYS["claude"], ADMIN)
    assert KEYS["claude"] not in st.path.read_text() and KEYS["claude"] not in json.dumps(st.view(ADMIN))
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in (st.path, st.key_path))
    (state / ".web_ai.key.abc.tmp").write_text("x")
    names = {arc for _p, arc in backup.collect(tmp_path, state, tmp_path / "logs", None, False, None)}
    assert "state/web_ai.json" in names and not any("web_ai.key" in n for n in names)
    st.key_path.unlink()                                       # restaurado em outro servidor
    assert st.view(ADMIN)["system"][0]["broken"]
    with pytest.raises(aistore.AIStoreError):
        st.resolve(READER)


def test_cadastros_simultaneos_nao_se_perdem(tmp_path):
    users = [{"name": f"u{i}", "role": "admin", "created": str(i)} for i in range(12)]
    ts = [threading.Thread(target=lambda u=u: aistore.AIStore(tmp_path).set_key("own", "openai", KEYS["openai"], u)) for u in users]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert all(aistore.AIStore(tmp_path).resolve(u) == ("own", "openai", KEYS["openai"]) for u in users)


# ------------------------------------------------------------------------------------------- painel
def send(c, t, text="oi"):
    return c.post("/ia/mensagem", data={"csrf": t, "messages": json.dumps([{"role": "user", "content": text}])})


def test_painel_de_ponta_a_ponta(inst, vendor):  # noqa: F811
    path, app = inst
    a, r = login(app), login(app, "leitor", READ_PW)
    assert "aichat-btn" not in app.test_client().get("/login").get_data(as_text=True)
    assert "aichat-btn" not in a.get("/").get_data(as_text=True) and "aichat-btn" not in r.get("/").get_data(as_text=True)
    ta = tok(a.get("/configuracoes/ia"))

    def act(action, **d):
        return a.post(f"/configuracoes/ia/{action}", data={"csrf": ta, **d}, follow_redirects=True).get_data(as_text=True)
    page = act("gravar", scope="system", provider="claude", key=KEYS["claude"])
    assert "claude-sonnet-5-10" in page and KEYS["claude"] not in page
    act("gravar", scope="own", provider="openai", key=KEYS["openai"])
    act("preferida", choice="own:openai")

    assert a.post("/ia/abrir", data={"csrf": ta}).get_json()["own"] is True
    home = r.get("/").get_data(as_text=True)
    assert "aichat-btn" in home and "aichat-btn" not in r.get("/?tv=1").get_data(as_text=True)
    tr = tok(r.get("/"))
    opened = r.post("/ia/abrir", data={"csrf": tr}).get_json()
    assert opened == {"ok": True, "label": "Claude (Anthropic)", "model": "claude-sonnet-5-10", "own": False, "reports": False, "history": False, "files": False}
    resp = send(r, tr, "minha pergunta sigilosa")
    evs = [json.loads(x) for x in resp.get_data(as_text=True).splitlines()]
    assert evs[0] == {"model": "claude-sonnet-5-10"} and evs[-1] == {"end": "ok"} and resp.headers["X-Accel-Buffering"] == "no"
    assert vendor.chats()[-1][0] == "claude"
    # leitura não chega à configuração nem por fora da interface
    assert r.get("/configuracoes/ia").status_code == 403
    for action in ("gravar", "preferida", "padrao", "remover", "testar", "relatorios"):
        assert r.post(f"/configuracoes/ia/{action}", data={"csrf": tr, "scope": "own", "provider": "openai", "key": KEYS["openai"], "choice": "own:openai"}).status_code == 403
    assert r.post("/ia/mensagem", data={"messages": "[]"}).status_code == 400         # sem CSRF
    log = (path / "logs" / "web-audit.log").read_text()
    assert "ia-conversa" in log and "sigilosa" not in log and not any(k in log for k in KEYS.values())


def test_icone_segue_a_ia_que_a_pessoa_pode_usar(inst, vendor):  # noqa: F811
    _path, app = inst
    a, r = login(app), login(app, "leitor", READ_PW)
    ta = tok(a.get("/configuracoes/ia"))

    def icon(c):
        return "aichat-btn" in c.get("/").get_data(as_text=True)
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "own", "provider": "openai", "key": KEYS["openai"]})
    assert icon(a) and not icon(r)                            # chave própria não serve à leitura
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "system", "provider": "claude", "key": KEYS["claude"]})
    assert icon(a) and icon(r)
    for scope, prov in (("own", "openai"), ("system", "claude")):
        a.post("/configuracoes/ia/remover", data={"csrf": ta, "scope": scope, "provider": prov})
    assert not icon(a) and not icon(r)


def test_autorizacao_dos_relatorios(tmp_path):
    st = aistore.AIStore(tmp_path)
    st.set_key("system", "claude", KEYS["claude"], ADMIN)
    st.set_key("own", "openai", KEYS["openai"], ADMIN, reports=True)
    assert not st.reports("system", "claude") and not st.reports("own", "openai")        # nasce desligado; na própria, só pelo sistema
    st.set_reports("system", "claude", True, ADMIN)
    assert st.status(READER) == {"id": "system:claude", "reports": True, "history": True, "files": False, "look": None} and not st.reports("own", "openai") and not st.reports("system", "gemini")
    st.set_key("system", "claude", KEYS["claude"] + "9", ADMIN)
    assert st.reports("system", "claude")                                                 # trocar a chave mantém
    st.set_reports("own", "", True, ADMIN)
    assert st.reports("own", "openai")
    st.remove_key("system", "claude", ADMIN)
    st.set_key("system", "claude", KEYS["claude"], ADMIN)
    assert not st.reports("system", "claude")                                             # cadastro novo pede de novo
    with pytest.raises(aistore.AIStoreError):
        st.set_reports("system", "claude", True, READER)


def _demo_reports(path):
    from noc_toolkit.cli import main
    import os
    old = os.getcwd()
    os.chdir(path)
    try:
        for m in ("bgp", "system"):
            main([m, "--demo", "-q", "--output-dir", str(path / "reports")])
    finally:
        os.chdir(old)


def test_relatorios_so_com_autorizacao_e_so_o_que_a_pessoa_ve(inst, vendor):  # noqa: F811
    path, app = inst
    _demo_reports(path)
    users = app.extensions["noc"]["users"]
    users.set_group("so-system", "", {"system": "ver"}, ["bgp", "system"])
    users.set_user_groups("leitor", ["so-system"])
    a, r = login(app), login(app, "leitor", READ_PW)
    ta = tok(a.get("/configuracoes/ia"))
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "system", "provider": "claude", "key": KEYS["claude"]})

    def asked(c, text):
        with send(c, tok(c.get("/")), text) as resp:                   # fecha: libera a vaga, como o servidor faz
            assert '"end": "ok"' in resp.get_data(as_text=True)
        return vendor.chats()[-1][1]["system"]
    assert "BORDA-HW-01" not in asked(a, "BGP do BORDA-HW-01?")
    a.post("/configuracoes/ia/relatorios", data={"csrf": ta, "scope": "system", "provider": "claude", "allow": "1"})
    full = asked(a, "BGP do borda-hw-01?")
    assert "TRANSITO-A" in full and "<reports>" in full and "| BGP |" in full and len(full) < 30000
    limited = asked(r, "BGP do BORDA-HW-01?")
    assert "<reports>" in limited and "TRANSITO-A" not in limited and "BGP" not in limited.split("<reports>")[1]
    log = (path / "logs" / "web-audit.log").read_text()
    assert "ia-relatorios" in log and '"relatorios": "sim"' in log
    a.post("/configuracoes/ia/relatorios", data={"csrf": ta, "scope": "system", "provider": "claude", "allow": "0"})
    assert "<reports>" not in asked(a, "BGP do BORDA-HW-01?")


def test_trecho_do_relatorio_sem_saida_bruta_e_com_tamanho_limitado():
    from noc_toolkit.web import aireports
    ok = '<tr class="sev-ok"><td>OK</td><td>peer</td></tr>' * 900
    doc = ('<details class="device" id="device-A"><summary>A</summary><table>' + ok + '<tr class="sev-critical"><td>CRIT</td><td>10.0.0.1</td></tr></table>'
           '<details class="raw"><summary>x</summary><pre>password cipher XYZ</pre></details></details>'
           '<details class="device" id="device-A2"><summary>A2</summary></details><p>rodape</p>')
    text = aireports.section(doc, "A")
    assert "CRIT | 10.0.0.1" in text and "peer" not in text and "XYZ" not in text and "A2" not in text
    assert "rodape" not in aireports.section(doc, "A2") and aireports.section(doc, "B") == ""


def test_autorizacao_da_1230_segue_sem_historico(tmp_path):
    st = aistore.AIStore(tmp_path)
    st.set_key("system", "claude", KEYS["claude"], ADMIN, reports=True)
    data = json.loads(st.path.read_text())
    del data["system"]["providers"]["claude"]["history"]                                  # como a 1.23.0 gravou
    data["system"]["own_reports"] = True
    st.path.write_text(json.dumps(data))
    assert st.reports("system", "claude") and not st.history("system", "claude") and not st.history("own", "openai")
    st.set_key("system", "claude", KEYS["claude"], ADMIN)                                 # trocar a chave não libera
    assert not st.history("system", "claude")
    st.set_reports("system", "claude", True, ADMIN)
    assert st.history("system", "claude")
    st.set_reports("system", "claude", False, ADMIN)
    assert not st.history("system", "claude")


@pytest.mark.parametrize("text, days, dates", [
    ("o que caiu esta semana?", 7, []), ("e ontem?", 7, ["2026-12-28"]), ("quedas nos últimos 30 dias", 30, []),
    ("last 2 weeks", 14, []), ("o que houve em 12/12?", 18, ["2026-12-12"]), ("em 31/12 caiu?", 90, ["2025-12-31"]),
    ("flaps em 2026-12-01", 29, ["2026-12-01"]), ("quedas no mês", 31, []), ("últimos 400 dias", 90, []), ("CPU do PE-01", 7, []),
    ("rede 10.0.0.0/24 e porta 0/1/12", 7, [])])
def test_periodo_da_pergunta(text, days, dates):
    from datetime import date
    from noc_toolkit.web import aireports
    got = aireports.period(["qualquer coisa", text], date(2026, 12, 29))
    assert got[0] == days and sorted(d.isoformat() for d in got[1]) == dates


def _event(ts, module, device, etype, subject="", **kw):
    return json.dumps({"ts": ts, "module": module, "device": device, "type": etype, "category": "", "subject": subject, "count": 1, "detail": "", **kw}) + "\n"


def test_historico_periodo_permissao_e_tamanho(tmp_path):
    from datetime import date
    from noc_toolkit.web import aireports
    f = tmp_path / "events.jsonl"
    today = date(2026, 12, 29)

    def hist(q, can=lambda m: True):
        return aireports.history(f, [q], can, lambda s, _l: s, {"PE-01": ("Norte", ["borda"])}, today)
    assert "Nenhuma coleta" in hist("o que caiu?")                                        # sem arquivo
    f.write_text(_event("2026-11-01T08:00:00", "bgp", "VELHO", "caiu", "peer antigo")
                 + _event("2026-12-27T08:00:00", "bgp", "*", "execucao")
                 + _event("2026-12-27T08:00:00", "bgp", "PE-01", "caiu", "10.0.0.1 AS1", at="2026-12-27T07:10:00", detail="Idle")
                 + _event("2026-12-27T08:00:00", "system", "PE-01", "metrica", values={"cpu": 10})
                 + _event("2026-12-27T08:00:00", "bgp", "PE-01", "credencial", detail="perfil segredo")
                 + "linha quebrada\n"
                 + _event("2026-12-28T08:00:00", "gpon", "OLT-1", "novas_quedas", "PON 0/1", count=4, window_from="2026-12-27T08:00:00"))
    text = hist("o que caiu esta semana?")
    assert "2026-12-23" in text and "5 queda(s)" in text and "~2026-12-27 07:10" in text and "×4" in text
    assert "VELHO" not in text and "segredo" not in text and "metrica" not in text and "Dias sem coleta: 2026-12-23" in text
    assert "VELHO" in hist("quedas dos últimos 60 dias")
    only = hist("o que caiu esta semana?", lambda m: m == "gpon")
    assert "OLT-1" in only and "PE-01" not in only and "10.0.0.1" not in only
    order = hist("o que caiu no site Norte?")
    assert order.index("| PE-01 | 10.0.0.1") < order.index("| OLT-1 | PON 0/1")
    with f.open("a") as fh:
        for i in range(3000):
            fh.write(_event("2026-12-28T09:00:00", "bgp", f"R{i}", "caiu", "10.9.9.9 " + "x" * 60))
    big = hist("quedas?")
    assert len(big) < 10000 and "omitida(s)" in big and len(hist("CPU?")) < 4500


def test_historico_le_do_fim_sem_perder_evento(tmp_path):
    from datetime import date
    from noc_toolkit.web import aireports
    f = tmp_path / "events.jsonl"
    with f.open("w") as fh:
        for m in range(1, 13):
            for d in range(1, 29):
                fh.write(_event(f"2026-{m:02d}-{d:02d}T08:00:00", "bgp", "A", "caiu", "p"))
                fh.write(_event(f"2026-{m:02d}-{d:02d}T08:00:00", "bgp", "A", "metrica", pad="x" * 40000))
    got, older = aireports.load_events(f, date(2026, 12, 1))
    assert len(got) == 28 and older
    assert len(aireports.load_events(f, date(2025, 1, 1))[0]) == 12 * 28


def test_historico_no_painel_exige_o_executivo(inst, vendor):  # noqa: F811
    from datetime import datetime
    path, app = inst
    now = datetime.now().isoformat(timespec="seconds")
    (path / "state" / "events.jsonl").write_text(_event(now, "bgp", "*", "execucao") + _event(now, "bgp", "BORDA-X", "caiu", "peer-secreto")
                                                 + _event(now, "system", "SW-Y", "inacessivel", "SW-Y"))
    users = app.extensions["noc"]["users"]
    mods = ["bgp", "system", "executivo"]
    a, r = login(app), login(app, "leitor", READ_PW)
    a.post("/configuracoes/ia/gravar", data={"csrf": tok(a.get("/configuracoes/ia")), "scope": "system", "provider": "claude", "key": KEYS["claude"], "reports": "1"})

    def asked(c):
        with send(c, tok(c.get("/")), "o que caiu esta semana?") as resp:
            assert '"end": "ok"' in resp.get_data(as_text=True)
        return vendor.chats()[-1][1]["system"]
    assert "peer-secreto" in asked(a) and "SW-Y" in asked(a)
    users.set_group("noc-g", "", {"system": "ver"}, mods)
    users.set_user_groups("leitor", ["noc-g"])
    assert "SW-Y" not in asked(r) and "latest reading: say so when asked about history" in asked(r)
    users.set_group("noc-g", "", {"system": "ver", "executivo": "ver"}, mods)
    text = asked(r)
    assert "SW-Y" in text and "peer-secreto" not in text and "BORDA-X" not in text


def _saved_rows():
    from datetime import datetime
    out = []
    for mod in ("bgp", "environment"):
        for d, h in ((20, 8), (28, 8), (28, 15), (29, 8), (29, 15)):
            ts = datetime(2026, 12, d, h, 30, 54)
            out.append({"name": f"{mod}_health_{ts:%Y%m%d_%H%M%S}.html", "module": mod, "ts": ts, "demo": False})
    return out


@pytest.mark.parametrize("text, read, listed", [
    ("tabela com host e IP do environment_health_20261229_083054.html", ["environment_health_20261229_083054"], 0),
    ("o que tem em /relatorios/bgp_health_20261220_083054.html?", ["bgp_health_20261220_083054"], 0),
    ("relatório de BGP de ontem", ["bgp_health_20261228_153054"], 2),
    ("como estava a temperatura em 28/12 às 9h?", ["environment_health_20261228_083054"], 2),
    ("compare o relatório de ambiente atual com o anterior", ["environment_health_20261229_083054"], 0),
    ("relatórios de BGP da última semana", [], 2),
    ("relatório de BGP da semana anterior", [], 3),
    ("BGP em 28/12 e 20/12", ["bgp_health_20261228_153054", "bgp_health_20261220_083054"], 3),
    ("o que caiu ontem?", [], 0), ("como está o BGP hoje?", [], 0), ("oi", [], 0)])
def test_relatorio_antigo_citado(text, read, listed):
    from datetime import date
    from noc_toolkit.web import aisaved
    got = aisaved.pick(_saved_rows(), [text], date(2026, 12, 29))
    assert [r["name"][:-5] for r in got[0]] == read and len(got[1]) == listed and got[2] == []
    assert [r["name"][:-5] for r in aisaved.pick(_saved_rows(), [text, "e só os críticos?"], date(2026, 12, 29))[0]] == read


def test_relatorio_antigo_nunca_vira_caminho_e_avisa_o_que_faltou():
    from datetime import date
    from noc_toolkit.web import aisaved
    opened = []

    def load(name):
        opened.append(name)
        dev = "".join(f'<details class="device" id="device-R{i}"><summary><span class="muted mono">10.0.0.{i}</span></summary><pre>bruta</pre><table>'
                      f'<tr class="sev-ok"><td>ok</td><td>{"n" * 300}</td></tr><tr class="sev-critical"><td>ruim</td><td>{"p" * 100}</td></tr></table></details>' for i in range(20))
        return ('<main><table><tr class="sev-critical"><td>CRÍTICO</td><td><a href="#device-R3" data-jump="R3">R3</a></td><td>PWR2</td></tr></table>' + dev + "</main>")

    def ask_(q, limit=45000, rows=None):
        return aisaved.saved(rows or _saved_rows(), [q], load, lambda r: "resumo", {"R3": "10.0.0.3"}, date(2026, 12, 29), limit)
    for bad in ("../../etc/passwd", "../state/web_ai.json", "/etc/x_health_20261229_083054.html", "bgp_health_20261111_111111"):
        text = ask_("leia " + bad)
        assert opened == [] and ("health" not in bad or "Não encontrado" in text)
    name = "bgp_health_20261229_083054.html"
    full = ask_(name)
    assert opened == [name] and "CRÍTICO | R3 (10.0.0.3) | PWR2" in full and "bruta" not in full and "nnn" in full and "INCOMPLETO" not in full
    assert "nnn" not in ask_(name, 5500) and "linhas normais" in ask_(name, 5500)
    short = ask_("detalhe do R15 em " + name, 2500)
    assert "RELATÓRIO INCOMPLETO" in short and "10.0.0.15" in short and len(short) < 3000
    old = {**_saved_rows()[0], "name": "bgp_health_20260101_080000.html", "archived": "2026-01", "rows": [("critical", "R3", "peer", "caiu")] * 200}
    text = ask_("bgp_health_20260101_080000", 3000, [old])
    assert "2026-01" in text and "R3 (10.0.0.3) | peer | caiu" in text and "de 200 ocorrências" in text


def test_relatorio_antigo_no_painel_respeita_o_grupo(inst, vendor):  # noqa: F811
    path, app = inst
    _demo_reports(path)
    names = {p.name.split("_")[0]: p.name for p in (path / "reports").glob("*_health_*.html")}
    users = app.extensions["noc"]["users"]
    users.set_group("so-system", "", {"system": "ver"}, ["bgp", "system"])
    users.set_user_groups("leitor", ["so-system"])
    a, r = login(app), login(app, "leitor", READ_PW)
    a.post("/configuracoes/ia/gravar", data={"csrf": tok(a.get("/configuracoes/ia")), "scope": "system", "provider": "claude", "key": KEYS["claude"], "reports": "1"})

    def asked(c, text):
        with send(c, tok(c.get("/")), text) as resp:
            assert '"end": "ok"' in resp.get_data(as_text=True)
        return vendor.chats()[-1][1]["system"]
    assert "TRANSITO-A" in asked(a, "resuma " + names["bgp"]) and "Conteúdo de " + names["bgp"] in asked(a, names["bgp"])
    no = asked(r, "resuma " + names["bgp"])
    assert "Não encontrado" in no and "TRANSITO-A" not in no and "Conteúdo de" not in no
    assert "Conteúdo de " + names["system"] in asked(r, names["system"])


def test_script_do_chat_nao_gasta_o_limite_de_navegacao():
    from noc_toolkit.web import ratelimit
    assert {"app_js", "chat_js"} <= ratelimit.EXEMPT


def test_perguntar_a_ia_em_cada_relatorio(inst, vendor):  # noqa: F811
    path, app = inst
    _demo_reports(path)
    a = login(app)
    ta = tok(a.get("/configuracoes/ia"))

    def buttons():
        return a.get("/relatorios").get_data(as_text=True).count("data-ask-ai=")
    assert buttons() == 0                                                             # sem IA
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "system", "provider": "claude", "key": KEYS["claude"]})
    assert buttons() == 0                                                             # IA sem autorização para ler relatórios
    a.post("/configuracoes/ia/relatorios", data={"csrf": ta, "scope": "system", "provider": "claude", "allow": "1"})
    assert buttons() == len(list((path / "reports").glob("*.html"))) > 0


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


def test_tipo_do_anexo_vem_do_conteudo():
    from noc_toolkit.web import aifiles
    assert aifiles.read("x.txt", PNG)["mime"] == "image/png" and aifiles.read("a", b"%PDF-1.7 x")["kind"] == "pdf"
    f = aifiles.read("C:\\tmp\\../<b>saída.log", "olá\n".encode("cp1252"))
    assert f["text"] == "olá\n" and f["name"] == "b_saída.log" or "/" not in f["name"] and "<" not in f["name"]
    assert "INCOMPLETO" in aifiles.read("g.txt", b"x" * 50000)["text"]
    for raw in (b"", b"PK\x03\x04\0\0", b"GIF89a\0", b"x" * 1_900_001):
        with pytest.raises(aiclient.AIError):
            aifiles.read("a.xlsx", raw)


def test_anexos_presos_a_sessao_e_com_limite(monkeypatch):
    from noc_toolkit.web import aifiles
    monkeypatch.setattr(aifiles, "MAX_OWNER", 250)
    st = aifiles.AIFiles()
    ids = [st.put("s1", f"{i}.txt", b"y" * 100) for i in range(3)]
    q = lambda *f: [{"role": "user", "content": "veja", "files": list(f)}]  # noqa: E731
    assert "no longer available" in st.attach("s1", "claude", q(ids[0]), True)[0]["content"]          # o mais antigo saiu
    assert "yyy" in st.attach("s1", "claude", q(ids[2]), True)[0]["content"]
    assert "yyy" not in st.attach("s2", "claude", q(ids[2]), True)[0]["content"]                      # outra sessão
    assert "yyy" not in st.attach("s1", "claude", q(ids[2]), False)[0]["content"]                     # desativado
    pdf = st.put("s1", "a.pdf", b"%PDF-1")
    assert "media" not in st.attach("s1", "nvidia", q(pdf), True)[0] and st.attach("s1", "claude", q(pdf), True)[0]["media"]
    st.drop("s1")
    assert "no longer available" in st.attach("s1", "claude", q(pdf), True)[0]["content"]


@pytest.mark.parametrize("provider", ["claude", "gemini", "openai", "nvidia"])
def test_formato_do_anexo_em_cada_fornecedor(vendor, provider):
    img = {"name": "m.png", "kind": "image", "mime": "image/png", "data": PNG}
    msgs = [{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá"}, {"role": "user", "content": "veja", "media": [img]}]
    assert list(aiclient.reply(provider, KEYS[provider], "sys", msgs))[-1] == ("end", "ok")
    body = vendor.chats()[-1][1]
    if provider == "claude":
        part = body["messages"][-1]["content"]
        assert part[0]["type"] == "image" and part[0]["source"]["media_type"] == "image/png" and part[1] == {"type": "text", "text": "veja"}
    elif provider == "gemini":
        part = body["contents"][-1]["parts"]
        assert part[0]["inlineData"]["mimeType"] == "image/png" and part[1] == {"text": "veja"}
    elif provider == "openai":
        part = body["input"][-1]["content"]
        assert part[0]["type"] == "input_image" and part[0]["image_url"].startswith("data:image/png;base64,") and part[1]["type"] == "input_text"
    else:
        part = body["messages"][-1]["content"]
        assert part[0]["image_url"]["url"].startswith("data:image/png;base64,") and aiclient.VISION.search(body["model"])


def test_nvidia_sem_modelo_que_leia_imagem(vendor, monkeypatch):
    monkeypatch.setitem(MODELS, "nvidia", ["z-ai/glm-5.3-flash", "openai/gpt-oss-120b"])
    img = {"name": "m.png", "kind": "image", "mime": "image/png", "data": PNG}
    with pytest.raises(aiclient.AIError, match="leia imagem"):
        list(aiclient.reply("nvidia", KEYS["nvidia"], "sys", [{"role": "user", "content": "veja", "media": [img]}]))
    assert list(aiclient.reply("nvidia", KEYS["nvidia"], "sys", [{"role": "user", "content": "oi"}]))[-1] == ("end", "ok")


def test_envio_de_arquivos_so_quando_ativado(inst, vendor):  # noqa: F811
    import io
    path, app = inst
    a, r = login(app), login(app, "leitor", READ_PW)
    ta, tr = tok(a.get("/configuracoes/ia")), tok(r.get("/"))
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "system", "provider": "claude", "key": KEYS["claude"]})

    def up(c, t, raw=PNG, name="modelo.png"):
        return c.post("/ia/anexar", data={"csrf": t, "file": (io.BytesIO(raw), name)}, content_type="multipart/form-data")

    def ask_(c, t, f):
        with c.post("/ia/mensagem", data={"csrf": t, "messages": json.dumps([{"role": "user", "content": "veja", "files": [f]}])}) as resp:
            return resp.status_code, resp.get_data(as_text=True)
    assert up(r, tr).status_code == 403 and 'data-files="0"' in r.get("/").get_data(as_text=True)      # começa desativado

    def allow(v):
        return a.post("/configuracoes/ia/arquivos", data={"csrf": ta, "scope": "system", "provider": "claude", "allow": v}, follow_redirects=True).get_data(as_text=True)
    assert "Desativar envio de arquivos" in allow("1") and 'data-files="1"' in r.get("/").get_data(as_text=True)
    assert r.post("/ia/abrir", data={"csrf": tr}).get_json()["files"] is True
    f = up(r, tr).get_json()["file"]
    assert ask_(r, tr, f)[0] == 200 and vendor.chats()[-1][1]["messages"][-1]["content"][0]["type"] == "image"
    assert ask_(a, ta, f)[0] == 200 and isinstance(vendor.chats()[-1][1]["messages"][-1]["content"], str)  # arquivo de outra sessão
    assert up(r, tr, b"PK\x03\x04\0", "a.xlsx").status_code == 400
    n = len(vendor.chats())
    allow("0")
    assert up(r, tr).status_code == 403 and ask_(r, tr, f)[0] == 403 and len(vendor.chats()) == n
    assert r.post("/configuracoes/ia/arquivos", data={"csrf": tr, "scope": "system", "provider": "claude", "allow": "1"}).status_code == 403
    log = (path / "logs" / "web-audit.log").read_text()
    assert "ia-arquivos" in log and "ia-anexo" in log and "modelo.png" not in log


LOOK = {"title": "Sessões BGP", "columns": ["Host", "Estado"], "footer": "Fonte: NOC", "cards": [{"label": "fora", "value": "3", "background": "#b3261e", "text": "red"}],
        "style": {"header_background": "#0b3d66", "text": "#123;x:url(//a)", "font": "comic", "grid": "full", "radius": 6, "extra": "x"},
        "rules": [{"column": "Estado", "contains": "Idle", "background": "#f8d7d4"}, {"contains": ""}, 3]}


def test_modelo_guardado_so_com_campos_conhecidos():
    look = aistore.clean_look(LOOK)
    assert look["style"] == {"header_background": "#0b3d66", "grid": "full", "radius": 6, "header_uppercase": False}
    assert look["cards"] == [{"label": "fora", "background": "#b3261e"}]
    assert look["rules"] == [{"column": "Estado", "contains": "Idle", "background": "#f8d7d4"}]
    assert aistore.clean_look(look) == look
    assert look["logo"] is True and aistore.clean_look({**LOOK, "logo": False})["logo"] is False
    for bad in (None, [], {}, {"style": {}}, {"style": {"text": "javascript:1"}}, {"style": "x"}):
        with pytest.raises(aistore.AIStoreError):
            aistore.clean_look(bad)


def test_modelo_de_imagem_do_usuario_vale_antes_do_sistema(inst, vendor):  # noqa: F811
    path, app = inst
    a, r = login(app), login(app, "leitor", READ_PW)
    ta, tr = tok(a.get("/configuracoes/ia")), tok(r.get("/"))
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "system", "provider": "claude", "key": KEYS["claude"]})

    def keep(c, t, scope, look):
        return c.post("/ia/modelo", data={"csrf": t, "scope": scope, "look": look if isinstance(look, str) else json.dumps(look)})

    def system(c, t):
        with c.post("/ia/mensagem", data={"csrf": t, "messages": json.dumps([{"role": "user", "content": "imagem"}])}) as resp:
            resp.get_data()
        return vendor.chats()[-1][1]["system"]
    assert "saved default look" not in system(a, ta)
    assert keep(r, tr, "system", LOOK).status_code == 403 and keep(r, tr, "own", LOOK).status_code == 403
    assert [keep(a, ta, "system", b).status_code for b in ("{", "[]", "3", {"style": {}}, "[" * 20000)] == [400] * 5
    assert keep(a, ta, "outro", LOOK).status_code == 400
    # com o envio de arquivos desativado (o normal), o modelo guardado vale do mesmo jeito: nenhuma imagem sai do painel
    assert keep(a, ta, "system", LOOK).get_json()["look"]["title"] == "Sessões BGP"
    assert "#0b3d66" in system(r, tr) and "Only people with full access" in system(r, tr) and "#0b3d66" in r.get("/").get_data(as_text=True)
    assert 'data-model=' not in r.get("/").get_data(as_text=True)
    assert keep(a, ta, "own", {"title": "Meu \"><b>", "style": {"header_background": "#00ff00"}}).status_code == 200
    assert "#00ff00" in system(a, ta) and "#0b3d66" not in system(a, ta) and "#00ff00" not in system(r, tr)
    page = a.get("/configuracoes/ia").get_data(as_text=True)
    assert "Sessões BGP" in page and "background:#00ff00" in page and 'Meu "><b>' not in page
    a.post("/configuracoes/ia/modelo", data={"csrf": ta, "scope": "own"})
    assert "#0b3d66" in system(a, ta)
    assert r.post("/configuracoes/ia/modelo", data={"csrf": tr, "scope": "system"}).status_code == 403
    a.post("/configuracoes/ia/modelo", data={"csrf": ta, "scope": "system"})
    assert "saved default look" not in system(r, tr)
    assert (path / "logs" / "web-audit.log").read_text().count("ia-modelo") == 4


def _wait(cond):
    import time
    for _i in range(200):
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("não aconteceu a tempo")


def test_resposta_continua_ao_trocar_de_tela(inst, vendor, monkeypatch):  # noqa: F811
    """A tela fecha no meio: a seguinte recebe a mesma resposta inteira; outra sessão e quem saiu não recebem."""
    _path, app = inst
    a, other = login(app), login(app)
    ta, to = tok(a.get("/configuracoes/ia")), tok(other.get("/"))
    a.post("/configuracoes/ia/gravar", data={"csrf": ta, "scope": "system", "provider": "claude", "key": KEYS["claude"]})
    app.config["NOC_THREADS"] = 2                                                     # 1 vaga
    gate, calls = threading.Event(), []

    def slow(*_a):
        calls.append(1)
        yield "model", "m"
        yield "text", "come"
        gate.wait(10)
        yield "text", "ço"
        yield "end", "ok"
    monkeypatch.setattr(aiclient, "reply", slow)
    jid = "ab" * 16

    def ask_(c, t, path, i=jid):
        return c.post(path, data={"csrf": t, "id": i, "messages": json.dumps([{"role": "user", "content": "oi"}])}, buffered=False)
    first = ask_(a, ta, "/ia/mensagem")
    assert b"model" in next(iter(first.response))
    first.close()                                                                     # trocou de tela
    assert ask_(a, ta, "/ia/mensagem", "cd" * 16).status_code == 503                  # ainda gera e ocupa a vaga
    assert ask_(other, to, "/ia/continuar").status_code == 404
    old = ask_(a, ta, "/ia/continuar")
    new = ask_(a, ta, "/ia/continuar")
    assert '"moved"' in old.get_data(as_text=True)                                    # a tela anterior solta a thread
    gate.set()
    evs = [json.loads(x) for x in new.get_data(as_text=True).splitlines()]
    assert evs == [{"model": "m"}, {"text": "come"}, {"text": "ço"}, {"end": "ok"}] and calls == [1]
    assert '"end"' in ask_(a, ta, "/ia/continuar").get_data(as_text=True)             # recarregar depois do fim também traz
    a.post("/ia/parar", data={"csrf": ta, "id": jid})
    assert ask_(a, ta, "/ia/continuar").status_code == 404

    gate.clear()
    ask_(a, ta, "/ia/mensagem", "ef" * 16).close()
    a.post("/sair", data={"csrf": ta})
    gate.set()
    a2 = login(app)
    t2 = tok(a2.get("/"))
    assert ask_(a2, t2, "/ia/continuar", "ef" * 16).status_code == 404
    _wait(lambda: ask_(a2, t2, "/ia/mensagem", "12" * 16).status_code == 200)         # a vaga voltou


def test_resposta_sem_tela_nenhuma_para_de_gerar(monkeypatch):
    from noc_toolkit.web import aijobs
    monkeypatch.setattr(aijobs, "ALONE", 0.05)
    jobs, freed, made = aijobs.AIJobs(), [], []

    def endless():
        import time
        while True:
            made.append(1)
            yield "text", "x"
            time.sleep(0.02)
    assert jobs.start("s", "a", endless, lambda: freed.append(1))
    _wait(lambda: freed)
    assert len(made) < 50 and not jobs.start("s", "a", endless, lambda: freed.append(2)) and freed == [1, 2]


def test_rebaixar_usuario_apaga_as_chaves_dele(inst, vendor):  # noqa: F811
    path, app = inst
    app.extensions["noc"]["users"].add("bia", "Senha-Boa-789", "admin")
    b = login(app, "bia", "Senha-Boa-789")
    tb = tok(b.get("/configuracoes/ia"))
    b.post("/configuracoes/ia/gravar", data={"csrf": tb, "scope": "own", "provider": "claude", "key": KEYS["claude"]})
    f = path / "state" / "web_ai.json"
    assert "bia" in json.loads(f.read_text())["users"]
    a = login(app)
    a.post("/usuarios/perfil", data={"csrf": tok(a.get("/usuarios")), "name": "bia", "role": "leitura", "my_password": ADMIN_PW})
    assert "bia" not in json.loads(f.read_text())["users"]
