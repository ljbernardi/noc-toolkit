"""Painel web — Firewall: bloqueio de IP, política e país."""

import pytest

pytest.importorskip("flask")

from webfake import READ_PW, inst, login, post, tok  # noqa: E402,F401


def test_firewall_blocks_ip_and_admin_manages(inst):
    root, app = inst
    fw = app.extensions["noc"]["firewall"]
    bad = app.test_client()
    bad.environ_base["REMOTE_ADDR"] = "203.0.113.9"
    for i in range(5):
        r = bad.post("/login", data={"csrf": tok(bad.get("/login")), "user": f"u{i}", "password": "x"})
    assert r.status_code == 302                                          # a 5ª bloqueou
    r = bad.get("/login")
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and "Acesso bloqueado pelo firewall" in page and "203.0.113.9" in page
    assert 'id="mainnav"' not in page
    assert bad.get("/").status_code == 403 and bad.get("/health").status_code == 200
    log = (root / "logs" / "web-audit.log").read_text()
    assert '"action": "firewall-bloqueio"' in log and '"tempo": "10 min"' in log
    # o administrador (outro IP) vê, desbloqueia, põe na lista branca e bloqueia manualmente
    c = login(app)
    home = c.get("/").get_data(as_text=True)
    assert "5 login(s) com falha nas últimas 24 h" in home and "1 bloqueado(s) agora" in home
    page = c.get("/firewall").get_data(as_text=True)
    assert "203.0.113.9" in page and "automático · 10 min" in page and "Firewall da aplicação" in page
    assert ">Firewall da aplicação</a>" in c.get("/").get_data(as_text=True)
    post(c, "/firewall", action="desbloquear", key="203.0.113.9")
    assert bad.get("/login").status_code == 200
    post(c, "/firewall", action="liberar", key="203.0.113.0/24", note="rede do NOC")
    for i in range(12):
        bad.post("/login", data={"csrf": tok(bad.get("/login")), "user": "x", "password": "x"})
    assert bad.get("/login").status_code == 200                          # lista branca nunca bloqueia
    post(c, "/firewall", action="remover", key="203.0.113.0/24")
    post(c, "/firewall", action="bloquear", key="192.0.2.0/24", duration="perm", note="scanner")
    other = app.test_client()
    other.environ_base["REMOTE_ADDR"] = "192.0.2.55"
    r = other.get("/login")
    assert r.status_code == 403 and "bloqueado pelo administrador" in r.get_data(as_text=True)
    # não deixa o admin se trancar nem bloquear redes enormes
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "bloquear", "key": "127.0.0.0/16", "duration": "1h"},
               follow_redirects=True)
    assert "inclui o seu próprio IP" in r.get_data(as_text=True)
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "bloquear", "key": "10.0.0.0/8", "duration": "1h"},
               follow_redirects=True)
    assert "larga demais" in r.get_data(as_text=True)
    assert login(app, "leitor", READ_PW).get("/firewall").status_code == 403
    log = (root / "logs" / "web-audit.log").read_text()
    for act in ("firewall-desbloqueio", "firewall-lista-branca-add", "firewall-lista-branca-remove",
                "firewall-bloqueio-manual"):
        assert f'"action": "{act}"' in log, act
    assert fw.blocked("192.0.2.55")["kind"] == "manual"


def test_firewall_policy_from_settings(inst):
    root, app = inst
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\nweb:\n  require_2fa_admin: true\n  firewall:\n    fails: 3\n"
                   "    stages: [2m, 1d]\n    server_ban: {method: fail2ban}\n")
    bad = app.test_client()
    bad.environ_base["REMOTE_ADDR"] = "203.0.113.50"
    for _ in range(3):
        r = bad.post("/login", data={"csrf": tok(bad.get("/login")), "user": "x", "password": "y"})
    assert r.status_code == 302 and bad.get("/login").status_code == 403          # 3 falhas já bloqueiam (2 min)
    c = login(app)
    page = c.get("/firewall").get_data(as_text=True)
    assert "3 falhas → 2 min, mais 3 → 1 dia" in page and "<b>fail2ban</b>" in page
    assert "automático · 2 min" in page
    post(c, "/firewall", action="bloquear", key="198.51.100.9", duration="7d")
    assert "noc-toolkit BAN 198.51.100.9" in (root / "logs" / "web-firewall.log").read_text()
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "desbloquear", "key": "198.51.100.9"},
               follow_redirects=True)
    assert "fail2ban-client set noc-toolkit unbanip 198.51.100.9" in r.get_data(as_text=True)
    cfg.write_text(cfg.read_text().replace("fails: 3", "fails: abc"))
    assert "web.firewall.fails: &#39;abc&#39; inválido" in c.get("/firewall").get_data(as_text=True)


def test_geo_block_in_panel(inst, monkeypatch):
    root, app = inst
    from noc_toolkit.web import geo as G
    cfg = root / "config" / "settings.yaml"
    cfg.write_text(cfg.read_text() + "\nweb:\n  require_2fa_admin: true\n  firewall:\n    geo: {allow_countries: [BR]}\n")
    foreign = app.test_client()
    foreign.environ_base["REMOTE_ADDR"] = "8.8.8.8"
    assert foreign.get("/login").status_code == 200                    # sem a lista: ninguém é bloqueado
    c = login(app)                                                     # 127.0.0.1: privado, sempre passa
    page = c.get("/firewall").get_data(as_text=True)
    assert "sem a lista de redes" in page and "Atualizar redes de BR" in page
    monkeypatch.setattr(G, "_fetch", lambda url, t: "2804::/16\n" if "ipv6" in url else
                        "\n".join(f"200.{i}.0.0/16" for i in range(30)))
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "geo-update"}, follow_redirects=True)
    assert "Redes de BR atualizadas: 30 IPv4 e 1 IPv6" in r.get_data(as_text=True)
    r = foreign.get("/login")
    page = r.get_data(as_text=True)
    assert r.status_code == 403 and "só aceita acessos de: BR" in page and 'id="mainnav"' not in page
    br = app.test_client()
    br.environ_base["REMOTE_ADDR"] = "200.5.6.7"
    assert br.get("/login").status_code == 200 and br.get("/health").status_code == 200
    assert foreign.get("/health").status_code == 200
    post(c, "/firewall", action="liberar", key="8.8.8.8")              # lista branca passa
    assert foreign.get("/login").status_code == 200
    page = c.get("/firewall").get_data(as_text=True)
    assert "Só abrem o painel: <b>BR</b>" in page and "30 redes IPv4 e 1 IPv6" in page and "Desligado" in page
    assert '"action": "firewall-paises-atualizado"' in (root / "logs" / "web-audit.log").read_text()


def test_firewall_shows_country(inst):
    root, app = inst
    from noc_toolkit.web import geo as G
    rows = [f"{i}.0.0.0,{i}.255.255.255,{'BR' if i % 2 else 'US'}" for i in range(1, 224)]
    rows += [f"2804:{i:x}::,2804:{i:x}:ffff:ffff:ffff:ffff:ffff:ffff,BR" for i in range(1000)]
    c = login(app)
    assert "Sem a base de países" in c.get("/firewall").get_data(as_text=True)
    G.update_lookup(root / "state" / "geoip", data="\n".join(rows).encode())
    fw = app.extensions["noc"]["firewall"]
    fw.fail("3.4.5.6", "root")                      # 3 = BR (ímpar)
    fw.fail("4.4.4.4", "admin")                     # 4 = US
    page = c.get("/firewall").get_data(as_text=True)
    assert "IP Geolocation by DB-IP" in page
    assert '<td class="mono">3.4.5.6</td><td><span class="pill neutral" title="País pela base DB-IP">BR</span>' in page
    assert '<td class="mono">4.4.4.4</td><td><span class="pill neutral" title="País pela base DB-IP">US</span>' in page
    assert "4.4.4.4</span> US (1)" in c.get("/").get_data(as_text=True)


def test_firewall_shows_geo_update_status(inst):
    root, app = inst
    from noc_toolkit.web import geo as G
    c = login(app)
    page = c.get("/firewall").get_data(as_text=True)
    assert "Atualização automática das listas de países" in page and "Sem agendamento" in page
    G.record_run(root / "state" / "geoip", "agendamento", False, ["ERRO na base de países: 403"])
    page = c.get("/firewall").get_data(as_text=True)
    assert "Última falhou" in page and "ERRO na base de países: 403" in page and "FALHOU" in page
    r = c.post("/firewall", data={"csrf": c.csrf, "action": "geo-update"}, follow_redirects=True)
    page = r.get_data(as_text=True)
    assert "painel (admin)" in page                                    # o botão também entra no histórico
