#!/usr/bin/python3 -I
"""Aplica no nftables os bloqueios "de servidor" do firewall do painel (noc-toolkit). Roda como root, num timer.

Instalado por ``scripts/install_server_ban.sh nftables`` como /usr/local/sbin/noc-toolkit-nft-sync (root:root 755).
Usa só a biblioteca padrão e **não importa nada da instalação**: a pasta do noc-toolkit pertence ao usuário do
serviço, e o root não pode executar código que esse usuário consegue alterar. Do estado lê apenas dados
(``state/web_firewall.json``), conferindo cada endereço; cria/recria de uma vez a tabela ``inet noc_toolkit``:
conjuntos ban4/ban6 (com prazo) e a regra que descarta esses endereços nas portas do painel.

    noc-toolkit-nft-sync --state /opt/sistemas/noc-toolkit/state/web_firewall.json --ports 80,443
    noc-toolkit-nft-sync --state ... --print      # só mostra
    noc-toolkit-nft-sync --remove                 # tira a tabela (desligar)
"""
import argparse
import hashlib
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import time

TABLE = "noc_toolkit"
MAX_ENTRIES = 20000
MAX_GEO = 200000
STATUS = "/run/noc-toolkit/nft-sync.json"
ALWAYS4 = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16")
ALWAYS6 = ("::1/128", "fc00::/7", "fe80::/10")


def sync_digest(ban_keys, geo_updated, ports):
    """Igual a noc_toolkit.web.firewall.sync_digest: o painel compara para saber se está sincronizado."""
    raw = json.dumps({"bans": sorted(ban_keys), "geo": round(geo_updated, 3) if geo_updated else None,
                      "ports": sorted(ports)}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def geo_sets(geo_data, allow):
    v4, v6 = list(ALWAYS4), list(ALWAYS6)
    nets = list(geo_data.get("v4") or [])[:MAX_GEO] + list(geo_data.get("v6") or [])[:MAX_GEO] + list(allow)
    for n in nets:
        try:
            net = ipaddress.ip_network(str(n), strict=False)
        except ValueError:
            continue
        (v4 if net.version == 4 else v6).append(str(net))
    return v4, v6


def write_status(path, info):
    """Status para o painel (só leitura lá). Pasta do root; arquivo novo + rename, sem seguir links."""
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o755, exist_ok=True)
    tmp = os.path.join(d, f".{os.path.basename(path)}.{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(info, fh)
    os.replace(tmp, path)


def bans_from_state(data, now):
    """{endereço: prazo|None} do estado, sem expirados nem o que está na lista branca."""
    allow = []
    for k in (data.get("allow") or {}):
        try:
            allow.append(ipaddress.ip_network(str(k), strict=False))
        except ValueError:
            continue
    out = {}
    for k, v in list((data.get("server") or {}).items())[:MAX_ENTRIES]:
        try:
            net = ipaddress.ip_network(str(k), strict=False)
        except ValueError:
            continue
        until = v.get("until") if isinstance(v, dict) else None
        if until is not None and (not isinstance(until, (int, float)) or until <= now):
            continue
        if any(w.version == net.version and (net.subnet_of(w) or w.subnet_of(net)) for w in allow):
            continue
        out[str(k)] = until
    return out


def nft_script(bans, ports, now=None, geo=None):
    """Mesma saída de noc_toolkit.web.firewall.nft_script (conferido nos testes)."""
    now = now or time.time()
    v4, v6 = [], []
    for k, until in sorted(bans.items()):
        try:
            net = ipaddress.ip_network(k, strict=False)
        except ValueError:
            continue
        el = str(net) if net.num_addresses > 1 else str(net.network_address)
        if until is not None:
            left = int(until - now)
            if left <= 0:
                continue
            el += f" timeout {left}s"
        (v4 if net.version == 4 else v6).append(el)
    pl = ", ".join(str(p) for p in ports)

    def setdef(name, typ, els):
        body = f"\t\tset {name} {{ type {typ}; flags interval, timeout;"
        if els:
            body += " elements = { " + ", ".join(els) + " };"
        return body + " }"
    lines = [
        f"table inet {TABLE} {{}}",
        f"delete table inet {TABLE}",
        f"table inet {TABLE} {{",
        "\t# gerado por: noc-toolkit web-firewall nft-sync — não edite à mão",
        setdef("ban4", "ipv4_addr", v4),
        setdef("ban6", "ipv6_addr", v6)]
    if geo is not None:
        lines += [f"\t\tset geo4 {{ type ipv4_addr; flags interval; auto-merge; elements = {{ {', '.join(geo[0])} }}; }}",
                  f"\t\tset geo6 {{ type ipv6_addr; flags interval; auto-merge; elements = {{ {', '.join(geo[1])} }}; }}"]
    lines += [
        "\t\tchain input { type filter hook input priority -5; policy accept;",
        f"\t\t\ttcp dport {{ {pl} }} ip saddr @ban4 counter drop",
        f"\t\t\ttcp dport {{ {pl} }} ip6 saddr @ban6 counter drop"]
    if geo is not None:
        lines += [f"\t\t\ttcp dport {{ {pl} }} ip saddr != @geo4 counter drop",
                  f"\t\t\ttcp dport {{ {pl} }} ip6 saddr != @geo6 counter drop"]
    return "\n".join(lines + ["\t\t}", "}", ""])


def main():
    ap = argparse.ArgumentParser(description="bloqueios do firewall do painel no nftables")
    ap.add_argument("--state", help="state/web_firewall.json da instalação")
    ap.add_argument("--ports", default="80,443", help="portas do painel no nginx (padrão 80,443)")
    ap.add_argument("--print", dest="show", action="store_true", help="só mostra as regras")
    ap.add_argument("--remove", action="store_true", help="remove a tabela inet noc_toolkit")
    ap.add_argument("--status-file", default=STATUS, help=f"status para o painel (padrão {STATUS})")
    a = ap.parse_args()
    nft = shutil.which("nft") or "/usr/sbin/nft"
    if a.remove:
        r = subprocess.run([nft, "-f", "-"], input=f"table inet {TABLE} {{}}\ndelete table inet {TABLE}\n",
                           text=True, capture_output=True, check=False)
        print("tabela removida" if r.returncode == 0 else f"ERRO: {r.stderr.strip()}")
        return r.returncode
    if not a.state:
        ap.error("--state é obrigatório")
    try:
        ports = [int(p) for p in a.ports.split(",") if p.strip()]
        if not ports or any(not 1 <= p <= 65535 for p in ports):
            raise ValueError
    except ValueError:
        print(f"ERRO: --ports inválido: {a.ports}", file=sys.stderr)
        return 2
    try:
        with open(a.state, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise ValueError("formato")
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as exc:
        print(f"ERRO: {a.state}: {exc} — nada mudou no nftables", file=sys.stderr)
        return 1
    now = time.time()
    bans = bans_from_state(data, now)
    geo, geo_upd, note = None, None, ""
    gcfg = data.get("geo") if isinstance(data.get("geo"), dict) else {}
    if gcfg.get("server"):
        gpath = os.path.join(os.path.dirname(os.path.abspath(a.state)), "geoip", "allow.json")
        try:
            with open(gpath, encoding="utf-8") as fh:
                gdata = json.load(fh)
            if not isinstance(gdata, dict) or not (gdata.get("v4") or gdata.get("v6")):
                raise ValueError("vazio")
            geo = geo_sets(gdata, (data.get("allow") or {}).keys())
            geo_upd = gdata.get("updated")
        except (OSError, ValueError) as exc:          # sem lista: não bloqueia por país (nunca tranca todo mundo)
            note = f"bloqueio por país sem a lista de redes ({exc}) — rode: noc-toolkit web-firewall geo-update"
    script = nft_script(bans, ports, now, geo)
    if a.show:
        print(script, end="")
        return 0
    r = subprocess.run([nft, "-f", "-"], input=script, text=True, capture_output=True, check=False)
    info = {"ts": now, "ok": r.returncode == 0, "error": r.stderr.strip()[:500] if r.returncode else "",
            "bans": len(bans), "geo": bool(geo), "geo_nets": (len(geo[0]) + len(geo[1])) if geo else 0,
            "countries": gcfg.get("countries") or [], "ports": ports, "note": note,
            "digest": sync_digest(bans.keys(), geo_upd, ports)}
    try:
        write_status(a.status_file, info)
    except OSError as exc:
        print(f"AVISO: status {a.status_file}: {exc}", file=sys.stderr)
    if r.returncode != 0:
        print(f"ERRO: nft: {r.stderr.strip()}", file=sys.stderr)
        return 1
    print(f"nftables: {len(bans)} endereço(s) bloqueado(s) nas portas {a.ports}"
          + (f"; país: só {', '.join(info['countries'])} ({info['geo_nets']} redes)" if geo else "")
          + (f" — {note}" if note else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
