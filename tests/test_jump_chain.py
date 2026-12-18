"""Jump hosts encadeados (via): até 5 saltos até o equipamento, cada um com login e host key conferidos daqui."""
import pytest
import yaml

from noc_toolkit.core import jumphost
from noc_toolkit.core.connection import SSHSession
from noc_toolkit.core.credentials import Credential
from noc_toolkit.core.models import Device
from test_huawei_paging import FakeHuawei
from test_jumphost import FakeJump
from test_web import inst  # noqa: F401


@pytest.fixture
def chain_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JUMP_PASS", "s3nha")
    (tmp_path / ".ssh").mkdir()
    dev = FakeHuawei([])
    jumps = [FakeJump() for _ in range(5)]
    yield tmp_path, dev, jumps
    jumphost.close_all()
    dev.close()
    for j in jumps:
        j.close()


def _chain_settings(jumps, n=5):
    names = [f"salto{i + 1}" for i in range(n)]
    return names, {
        "ssh": {"strict_host_key_checking": True, "read_timeout": 20},
        "credentials": {"bastiao": {"username": "bastiao", "password_env": "JUMP_PASS"}},
        "jump_hosts": {nm: {"host": "127.0.0.1", "port": jumps[i].port, "credential": "bastiao",
                            **({"via": names[i - 1]} if i else {})} for i, nm in enumerate(names)}}


def test_collects_through_five_chained_jump_hosts(chain_env):
    home, dev, jumps = chain_env
    names, s = _chain_settings(jumps)
    for j in jumps:
        jumphost.save_known_host({}, "127.0.0.1", j.port, j.key)
    jumphost.save_known_host({}, "127.0.0.1", dev.port, dev.key)
    assert jumphost.chain("salto5", s) == names and jumphost.problems(s) == []
    d = Device("BNG-LONGE", "127.0.0.1", "huawei", port=dev.port, jump_host="salto5")
    with SSHSession(d, Credential("teste", "noc", "segredo"), s["ssh"], settings=s) as sess:
        out = sess.run("display version")
    assert "Versatile Routing Platform" in out and sess.jump_key == "conhecida"
    # cada salto abriu o canal só para o próximo; o último, para o equipamento
    for i, j in enumerate(jumps[:-1]):
        assert ("127.0.0.1", jumps[i + 1].port) in j.forwards
    assert ("127.0.0.1", dev.port) in jumps[-1].forwards
    assert all(("127.0.0.1", dev.port) not in j.forwards for j in jumps[:-1])
    assert jumphost.fingerprint(jumphost.hop_key("salto5", s)) == jumphost.fingerprint(jumps[-1].key)


def test_chained_hop_key_must_be_known(chain_env):
    home, dev, jumps = chain_env
    names, s = _chain_settings(jumps, 3)
    for j in jumps[:2]:                                   # o 3º salto ainda não foi confiado
        jumphost.save_known_host({}, "127.0.0.1", j.port, j.key)
    with pytest.raises(jumphost.JumpHostError, match="salto3.*desconhecida"):
        jumphost.open_channel("salto3", s, "127.0.0.1", dev.port)


def test_chain_limits_and_loops():
    def s(**via):
        return {"credentials": {"c": {}},
                "jump_hosts": {f"j{i}": {"host": f"192.0.2.{i}", "credential": "c",
                                         **({"via": via[f"j{i}"]} if f"j{i}" in via else {})} for i in range(1, 8)}}
    five = s(j2="j1", j3="j2", j4="j3", j5="j4")
    assert jumphost.chain("j5", five) == ["j1", "j2", "j3", "j4", "j5"] and jumphost.problems(five) == []
    six = s(j2="j1", j3="j2", j4="j3", j5="j4", j6="j5")
    with pytest.raises(jumphost.JumpHostError, match="mais de 5"):
        jumphost.chain("j6", six)
    assert any("j6" in p and "mais de 5" in p for p in jumphost.problems(six))
    with pytest.raises(jumphost.JumpHostError, match="mais de 5"):
        jumphost.client("j6", six)                        # recusa antes de conectar em qualquer salto
    loop = s(j1="j3", j2="j1", j3="j2")
    assert any("laço" in p for p in jumphost.problems(loop))
    assert any("não existe" in p for p in jumphost.problems(s(j1="sumiu")))
    assert any("ele mesmo" in p for p in jumphost.problems(s(j1="j1")))
    assert jumphost.users_of("j1", five) == ["j2"]



def _post(c, url, **data):
    from test_web import tok
    data["csrf"] = tok(c.get("/jump-hosts"))
    return c.post(url, data=data)


def test_panel_chain_crud(inst):
    root, app = inst
    from test_web import login
    c = login(app)
    st = root / "config" / "settings.yaml"
    _post(c, "/jump-hosts/gravar", name="j1", host="192.0.2.1", port="22", credential="default")
    for i in range(2, 6):
        _post(c, "/jump-hosts/gravar", name=f"j{i}", host=f"192.0.2.{i}", port="22", credential="default",
              via=f"j{i - 1}")
    jh = yaml.safe_load(st.read_text())["jump_hosts"]
    assert jh["j5"]["via"] == "j4" and "via" not in jh["j1"]
    page = c.get("/jump-hosts").get_data(as_text=True)
    assert "j1 → j2 → j3 → j4 → j5" in page and "(5 saltos)" in page
    r = _post(c, "/jump-hosts/gravar", name="j6", host="192.0.2.6", port="22", credential="default", via="j5")
    assert "j6" not in yaml.safe_load(st.read_text())["jump_hosts"]
    assert "mais de 5" in c.get(r.headers["Location"]).get_data(as_text=True)
    _post(c, "/jump-hosts/gravar", old="j1", name="j1", host="192.0.2.1", port="22", credential="default", via="j3")
    assert "via" not in yaml.safe_load(st.read_text())["jump_hosts"]["j1"]          # laço recusado
    r = _post(c, "/jump-hosts/j2/apagar")
    assert "j2" in yaml.safe_load(st.read_text())["jump_hosts"]                         # j3 passa por ele
    _post(c, "/jump-hosts/gravar", old="j2", name="j2b", host="192.0.2.2", port="22", credential="default", via="j1")
    jh = yaml.safe_load(st.read_text())["jump_hosts"]
    assert "j2" not in jh and jh["j3"]["via"] == "j2b"                                  # renomear leva o via junto
