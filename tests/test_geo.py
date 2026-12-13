"""Bloqueio por país e situação da sincronização do bloqueio no servidor."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from noc_toolkit.web import geo as G
from noc_toolkit.web.firewall import Firewall, parse_policy, server_status, sync_digest

ROOT = Path(__file__).resolve().parents[1]
BR4 = "\n".join(f"200.{i}.0.0/16" for i in range(30)) + "\n177.0.0.0/8\n"
BR6 = "2804::/16\n2801:80::/26\n"


def fake_fetch(url, timeout):
    if "ipv6" in url:
        return BR6
    return BR4


def test_update_and_lookup(tmp_path):
    res = G.update(tmp_path, ["BR"], fetch=fake_fetch)
    assert res["total_v4"] == 31 and res["total_v6"] == 2 and res["per_country"]["BR"]["source"] == "www.ipdeny.com"
    ga = G.GeoAllow(tmp_path)
    assert ga.allowed("177.10.20.30") and ga.allowed("200.29.1.1") and ga.allowed("2804:14c::1")
    assert ga.allowed("8.8.8.8") is False and ga.allowed("2001:4860::8888") is False
    assert ga.allowed("10.1.2.3") and ga.allowed("127.0.0.1") and ga.allowed("fe80::1")      # privadas
    # download quebrado: recusa e mantém o arquivo anterior
    before = (tmp_path / "allow.json").read_text()
    with pytest.raises(G.GeoError, match="parece quebrada"):
        G.update(tmp_path, ["BR"], fetch=lambda u, t: "1.2.3.0/24\n")
    with pytest.raises(G.GeoError, match="não consegui baixar"):
        G.update(tmp_path, ["BR"], fetch=lambda u, t: (_ for _ in ()).throw(OSError("rede")))
    assert (tmp_path / "allow.json").read_text() == before
    with pytest.raises(G.GeoError, match="inválido"):
        G.countries(["Brasil"])
    assert G.countries("br, pt") == ["BR", "PT"]
    # arquivo local (sem internet)
    G.update(tmp_path, ["PT"], files={"PT": "193.136.0.0/15\n2001:690::/32\n"})
    ga2 = G.GeoAllow(tmp_path)
    assert ga2.allowed("193.137.1.1") and ga2.allowed("177.10.20.30") is False
    assert G.GeoAllow(tmp_path / "nada").allowed("8.8.8.8") is None                      # sem lista: não bloqueia


def _nft_mod():
    spec = importlib.util.spec_from_file_location("nft_sync", ROOT / "scripts" / "nft_sync.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_nft_geo_and_status_sync(tmp_path):
    from noc_toolkit.web.firewall import geo_sets, nft_script
    st = tmp_path / "state"
    G.update(st / "geoip", ["BR"], fetch=fake_fetch)
    pol = parse_policy({"server_ban": {"method": "nftables", "status_file": str(tmp_path / "run" / "s.json")},
                        "geo": {"allow_countries": ["BR"]}})[0]
    fw = Firewall(st / "web_firewall.json", pol)
    fw.allow("8.8.8.0/24", "adm")
    fw.sync_geo(pol)
    fw.block("198.51.100.0/24", None, "adm")
    gdata = json.loads((st / "geoip" / "allow.json").read_text())
    m = _nft_mod()
    now = time.time()
    sets = geo_sets(gdata, ["8.8.8.0/24"])
    assert m.geo_sets(gdata, ["8.8.8.0/24"]) == sets
    assert m.nft_script({}, [443], now, sets) == nft_script({}, [443], now, sets)
    assert m.sync_digest(["a"], 1.5, [443]) == sync_digest(["a"], 1.5, [443])
    gmeta = G.GeoAllow(st / "geoip").loaded()
    assert server_status(fw, pol, gmeta)["state"] == "missing"
    # roda o sincronizador de verdade com um "nft" falso que só aceita
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "nft").write_text("#!/bin/sh\ncat > /dev/null\nexit 0\n")
    (fake / "nft").chmod(0o755)
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}")
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "nft_sync.py"), "--state",
                        str(st / "web_firewall.json"), "--ports", "80,443", "--status-file", str(tmp_path / "run" / "s.json")],
                       env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "país: só BR" in r.stdout
    ss = server_status(fw, pol, gmeta)
    assert ss["state"] == "ok" and "batem com o painel" in ss["text"] and ss["geo"] and ss["bans"] == 1
    fw.block("203.0.113.7", None, "adm")                                  # mudou: aguardando
    assert server_status(fw, pol, gmeta)["state"] == "pending"
    s = json.loads((tmp_path / "run" / "s.json").read_text())
    s["ts"] -= 600
    (tmp_path / "run" / "s.json").write_text(json.dumps(s))
    assert server_status(fw, pol, gmeta)["state"] == "stale"
    s.update(ok=False, error="Operation not permitted", ts=time.time())
    (tmp_path / "run" / "s.json").write_text(json.dumps(s))
    assert "falhou: Operation not permitted" in server_status(fw, pol, gmeta)["text"]
    # print com a sintaxe conferida pelo nft de verdade, quando houver
    out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "nft_sync.py"), "--state",
                          str(st / "web_firewall.json"), "--print"], capture_output=True, text=True).stdout
    assert "ip saddr != @geo4 counter drop" in out and "8.8.8.0/24" in out and "177.0.0.0/8" in out
    nft = shutil.which("nft")
    if nft and os.geteuid() == 0:
        f = tmp_path / "g.nft"
        f.write_text(out)
        assert subprocess.run([nft, "-c", "-f", str(f)], capture_output=True).returncode == 0
    # sem a lista: não bloqueia por país e avisa
    (st / "geoip" / "allow.json").unlink()
    r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "nft_sync.py"), "--state",
                        str(st / "web_firewall.json"), "--status-file", str(tmp_path / "run" / "s.json")],
                       env=env, capture_output=True, text=True)
    assert "sem a lista de redes" in r.stdout
    assert json.loads((tmp_path / "run" / "s.json").read_text())["geo"] is False
