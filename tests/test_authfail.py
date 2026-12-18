"""Falhas de autenticação: lista sem duplicados, sai quando o login passa, botão de teste no painel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_huawei_paging import FakeHuawei  # noqa: E402
from test_web import inst, login, post  # noqa: E402,F401

from noc_toolkit.core.authfail import AuthFailures, is_auth_error  # noqa: E402
from noc_toolkit.core.models import Device  # noqa: E402

AUTH = "Falha de autenticação (usuário, senha ou chave incorretos / sem permissão; tentados ...)"


def test_store_dedup_and_clear(tmp_path):
    st = AuthFailures(tmp_path)
    a = Device("SW-A", "192.0.2.1", "huawei")
    b = Device("SW-B", "192.0.2.2", "huawei")
    st.record([(a, "default", AUTH), (b, "default", AUTH)], module="system")
    st.record([(a, "default", AUTH)], module="bgp")
    items = st.load()
    assert set(items) == {"SW-A", "SW-B"} and items["SW-A"]["count"] == 2 and items["SW-A"]["module"] == "bgp"
    # rede caiu: não mexe; erro depois do login: a autenticação passou → sai
    st.record([(b, "default", "Sem resposta na porta 22 (timeout)")])
    assert "SW-B" in st.load()
    st.record([(b, "default", "Login aceito, mas o modo enable foi recusado — rode com -v")])
    assert "SW-B" not in st.load()
    st.record([(a, "default", "")])
    assert st.load() == {}
    assert is_auth_error(AUTH) and not is_auth_error("Host key desconhecida")
    assert (tmp_path / "auth_failures.json").stat().st_mode & 0o777 == 0o660


def test_panel_list_and_test_button(inst, monkeypatch):
    from noc_toolkit.core.inventory import load_inventory
    root, app = inst
    monkeypatch.setenv("HOME", str(root))
    (root / ".ssh").mkdir(exist_ok=True)
    dev = FakeHuawei([])
    try:
        from noc_toolkit.core import jumphost
        jumphost.save_known_host({}, "127.0.0.1", dev.port, dev.key)
        c = login(app)
        post(c, "/credenciais/novo", name="certa", username="noc", auth="senha", password="segredo", confirm="segredo")
        post(c, "/credenciais/novo", name="errada", username="noc", auth="senha", password="outra-x", confirm="outra-x")
        post(c, "/equipamentos/novo", name="BNG-SUL", host="127.0.0.1", platform="huawei", port=str(dev.port),
             group="", site="", role="", credential="errada", series="", tags="", jump_host="")
        d = {x.name: x for x in load_inventory(root / "inventory/devices.yaml")}["BNG-SUL"]
        st = AuthFailures(root / "state")
        st.record([(d, "errada", AUTH)], module="system")
        st.record([(d, "errada", AUTH)], module="bgp")
        html = c.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
        assert html.count("<b>BNG-SUL</b>") == 1 and "2×" in html and "Testar autenticação" in html
        assert "Falhas de autenticação <span class=\"pill critical\">1</span>" in c.get("/").get_data(as_text=True)
        # testar com a senha errada: continua, com o resultado do teste
        r = post(c, "/equipamentos/falhas-autenticacao/testar", name="BNG-SUL")
        assert "continua falhando" in c.get(r.headers["Location"]).get_data(as_text=True)
        assert st.load()["BNG-SUL"]["test"]["by"] == "admin"
        # corrige o perfil do equipamento e testa: sai da lista
        post(c, "/equipamentos/lote", sel=["BNG-SUL"], action="set_credential", value="certa")
        r = post(c, "/equipamentos/falhas-autenticacao/testar", name="BNG-SUL")
        assert "saiu da lista" in c.get(r.headers["Location"]).get_data(as_text=True)
        assert st.load() == {}
        assert "Nenhuma falha de autenticação" in c.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
        assert "falha-autenticacao-teste" in (root / "logs/web-audit.log").read_text()
        # equipamento que saiu do inventário: some da tela (GET não grava) e sai do arquivo no próximo Testar
        st.record([(Device("SUMIU", "192.0.2.9", "huawei"), "default", AUTH)])
        assert "SUMIU" not in c.get("/equipamentos/falhas-autenticacao").get_data(as_text=True)
        assert "SUMIU" in st.load()
        post(c, "/equipamentos/falhas-autenticacao/testar", all="1")
        assert "SUMIU" not in st.load()
    finally:
        dev.close()


def test_collection_records_and_clears(inst, monkeypatch):
    """Coleta de verdade (sessão SSH no equipamento de teste): falha grava, login certo limpa."""
    import functools

    from noc_toolkit.core.connection import SSHSession
    from noc_toolkit.core.credentials import Credential
    from noc_toolkit.core.runner import run_module
    from noc_toolkit.core.settings import load_settings
    from noc_toolkit.modules import REGISTRY
    root, app = inst
    monkeypatch.setenv("HOME", str(root))
    (root / ".ssh").mkdir(exist_ok=True)
    dev = FakeHuawei([])
    try:
        from noc_toolkit.core import jumphost
        jumphost.save_known_host({}, "127.0.0.1", dev.port, dev.key)
        s = load_settings(root / "config/settings.yaml")
        s["general"]["state_dir"] = str(root / "state")
        d = Device("BNG-SUL", "127.0.0.1", "huawei", port=dev.port)
        mod = REGISTRY["system"]
        f = functools.partial(SSHSession, settings=s)
        run_module(mod, [d], {"default": Credential("default", "noc", "errada")}, s, f, 1, quiet=True)
        st = AuthFailures(root / "state")
        assert "BNG-SUL" in st.load() and st.load()["BNG-SUL"]["module"] == "system"
        run_module(mod, [d], {"default": Credential("default", "noc", "segredo")}, s, f, 1, quiet=True)
        assert st.load() == {}
    finally:
        dev.close()
