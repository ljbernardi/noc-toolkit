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


def _dbip_csv() -> bytes:
    import gzip
    rows = [f"{i}.0.0.0,{i}.255.255.255,{'BR' if i % 2 else 'US'}" for i in range(1, 224)]
    rows += [f"2804:{i:x}::,2804:{i:x}:ffff:ffff:ffff:ffff:ffff:ffff,BR" for i in range(1000)]
    rows += ["lixo,x,BR", "9.0.0.0,8.0.0.0,US"]
    return gzip.compress("\n".join(rows).encode())


def test_country_lookup(tmp_path):
    m = G.update_lookup(tmp_path, data=_dbip_csv())
    assert m["v4"] == 223 and m["v6"] == 1000 and m["invalid"] == 2
    L = G.CountryLookup(tmp_path)
    assert L.country("1.2.3.4") == "BR" and L.country("2.2.3.4") == "US" and L.country("2804:3e7::1") == "BR"
    assert L.country("192.168.1.1") == "LAN" and L.country("2001:4860::1") is None and L.country("x") is None
    # já é deste mês: não baixa de novo
    assert G.update_lookup(tmp_path, fetch=lambda u, t: 1 / 0) is None
    # baixando: tenta o mês atual e o anterior; base pequena demais é recusada
    seen = []

    def fetch(url, t):
        seen.append(url)
        if len(seen) == 1:
            raise OSError("404")
        return _dbip_csv()
    m = G.update_lookup(tmp_path / "b", fetch=fetch)
    assert len(seen) == 2 and "dbip-country-lite-" in seen[0] and m["source"] == "download.db-ip.com"
    with pytest.raises(G.GeoError, match="parece quebrada"):
        G.update_lookup(tmp_path / "c", data=b"1.0.0.0,1.0.0.255,BR\n")
    assert G.CountryLookup(tmp_path / "c").country("1.0.0.1") is None


def test_install_geo_timer(tmp_path):
    inst = tmp_path / "opt" / "noc"
    for d in ("scripts", "web", "state"):
        (inst / d).mkdir(parents=True)
    for f in ("scripts/nft_sync.py", "scripts/install_server_ban.sh", "web/noc-toolkit-geo-update.service.example",
              "web/noc-toolkit-geo-update.timer.example"):
        (inst / f).write_bytes((ROOT / f).read_bytes())
    for d in ("systemd", "bin"):
        (tmp_path / d).mkdir()
    (tmp_path / "bin" / "systemctl").write_text('#!/bin/sh\necho "stub systemctl $*"\n')
    (tmp_path / "bin" / "systemctl").chmod(0o755)
    env = dict(os.environ, SYSTEMD_DIR=str(tmp_path / "systemd"), PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    run = lambda *a: subprocess.run(["bash", str(inst / "scripts" / "install_server_ban.sh"), "--dir", str(inst),  # noqa: E731
                                     "--user", "nobody", *a], env=env, capture_output=True, text=True)
    r = run("--dry-run", "geo")
    assert r.returncode == 0 and "noc-toolkit-geo-update.timer" in r.stdout
    if os.geteuid() != 0:
        pytest.skip("precisa de root")
    r = run("geo")
    assert r.returncode == 0, r.stderr
    svc = (tmp_path / "systemd" / "noc-toolkit-geo-update.service").read_text()
    assert "User=nobody" in svc and f"WorkingDirectory={inst}" in svc and "web-firewall geo-update" in svc
    assert "enable --now noc-toolkit-geo-update.timer" in r.stdout and "allow_countries" in r.stdout
    r = run("remove")
    assert not (tmp_path / "systemd" / "noc-toolkit-geo-update.timer").exists()


def test_update_history_and_status(tmp_path, monkeypatch):
    assert G.runs_status(tmp_path)["state"] == "none"
    G.record_run(tmp_path, "linha de comando", True, ["redes de BR"])
    assert G.runs_status(tmp_path)["state"] == "none"                   # manual não conta como agendamento
    monkeypatch.setenv("INVOCATION_ID", "abc")
    assert G.run_origin() == "agendamento"
    G.record_run(tmp_path, G.run_origin(), False, ["ERRO nas redes: 404"])
    st = G.runs_status(tmp_path)
    assert st["state"] == "error" and st["last_auto"]["details"] == ["ERRO nas redes: 404"]
    G.record_run(tmp_path, "agendamento", True, ["ok"])
    assert G.runs_status(tmp_path)["state"] == "ok"
    assert G.runs_status(tmp_path, now=time.time() + 9 * 86400)["state"] == "stale"
    for i in range(40):
        G.record_run(tmp_path, "painel (a)", True, [str(i)])
    assert len(json.loads((tmp_path / G.RUNS_FILE).read_text())) == 30


def test_cli_geo_update_records_run(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "settings.yaml").write_text(
        "web:\n  firewall:\n    geo: {allow_countries: [BR], lookup: false}\n")
    (tmp_path / "br.txt").write_text("200.0.0.0/8\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "INVOCATION_ID": "x"}
    r = subprocess.run([sys.executable, "-m", "noc_toolkit", "web-firewall", "geo-update", "--from-file", "BR=br.txt"],
                       cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    st = G.runs_status(tmp_path / "state" / "geoip")
    assert st["state"] == "ok" and "redes de BR" in st["last_auto"]["details"][0]
    out = subprocess.run([sys.executable, "-m", "noc_toolkit", "web-firewall", "list"], cwd=tmp_path, env=env,
                         capture_output=True, text=True).stdout
    assert "Atualização automática dos países: o agendamento semanal está rodando (última:" in out
