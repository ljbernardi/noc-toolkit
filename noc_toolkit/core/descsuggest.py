"""Comandos sugeridos para descrever interfaces ativas e peers BGP sem descrição.

A cada execução do `bgp` ou do `environment` com pendências, grava ao lado do relatório o arquivo
`<modulo>_health_<data>.descricoes.txt`, com os comandos no formato de cada fabricante e o texto
`<DESCRICAO>` para o time preencher (destino, circuito, cliente, AS...).

O toolkit NÃO aplica nada: o arquivo é só um rascunho para a janela de manutenção. As linhas que
começam com "#" são comentários do arquivo — não cole essas linhas no equipamento.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any
from .i18n import fmt_dt, msg as _

PLACEHOLDER = "<DESCRICAO>"
SUFFIX = ".descricoes.txt"
MODULES = ("bgp", "environment")

VENDOR = {
    "huawei": "Huawei VRP", "huawei_s": "Huawei VRP (S)", "juniper": "Juniper Junos",
    "cisco_ios": "Cisco IOS", "cisco_xe": "Cisco IOS-XE", "cisco_xr": "Cisco IOS-XR", "cisco_nxos": "Cisco NX-OS",
    "datacom": "Datacom DmOS", "extreme_exos": "Extreme EXOS",
}


def file_for(html_path: Path) -> Path:
    """bgp_health_20261211_103000.html -> bgp_health_20261211_103000.descricoes.txt"""
    name = html_path.name
    return html_path.with_name((name[:-5] if name.endswith(".html") else name) + SUFFIX)


def _q(text: str) -> str:
    return f'"{text}"'


# ---------------------------------------------------------------------------- interfaces
def interface_commands(platform: str, interfaces: list[str]) -> list[str]:
    d = PLACEHOLDER
    if platform in ("huawei", "huawei_s"):
        out = ["system-view"]
        for i in interfaces:
            out += [f"interface {i}", f" description {d}", " quit"]
        return out + [_("# VRP8 (NE40/NE8000/CX600): rode 'commit' antes do 'return'"), "return", "save"]
    if platform in ("cisco_ios", "cisco_xe", "cisco_nxos"):
        out = ["configure terminal"]
        for i in interfaces:
            out += [f"interface {i}", f" description {d}", " exit"]
        return out + ["end", "copy running-config startup-config" if platform == "cisco_nxos" else "write memory"]
    if platform == "cisco_xr":
        out = ["configure"]
        for i in interfaces:
            out += [f"interface {i}", f" description {d}", " exit"]
        return out + ["commit", "end"]
    if platform == "juniper":
        return (["configure"] + [f"set interfaces {i} description {_q(d)}" for i in interfaces]
                + ["commit check", "commit", "exit"])
    if platform == "datacom":
        out = ["config"]
        for i in interfaces:
            out += [f"interface {i}", f" description {_q(d)}", " top"]
        return out + [_("# confira o nome da interface no formato do DmOS (ex.: gigabit-ethernet-1/1/1)"), "commit", "end"]
    if platform == "extreme_exos":
        return [f"configure ports {i} description-string {_q(d)}" for i in interfaces] + ["save configuration"]
    return [_("# plataforma '{platform}' sem modelo de comando — interface {i}: {d}", platform=platform, i=i, d=d) for i in interfaces]


# ---------------------------------------------------------------------------- peers BGP
def _peer_note(p) -> str:
    vrf = "" if p.vrf == "default" else f" · VRF {p.vrf}"
    return f"# {p.address} · AS{p.remote_as} · {p.afi}{vrf} · {p.state}"


def bgp_commands(platform: str, peers: list, local_as: str | None) -> list[str]:
    d = PLACEHOLDER
    asn = local_as or "<AS-LOCAL>"
    by_vrf: dict[tuple[str, str], list] = defaultdict(list)
    for p in peers:
        by_vrf[(p.vrf, "ipv6" if ":" in p.address else "ipv4")].append(p)
    keys = sorted(by_vrf, key=lambda k: (k[0] != "default", k))
    if platform in ("huawei", "huawei_s"):
        out = ["system-view", f"bgp {asn}"]
        for vrf, fam in keys:
            ind = " "
            if vrf != "default":
                out.append(f" {fam}-family vpn-instance {vrf}")
                ind = "  "
            for p in by_vrf[(vrf, fam)]:
                out += [_peer_note(p), f"{ind}peer {p.address} description {d}"]
            if vrf != "default":
                out.append("  quit")
        return out + [" quit", _("# VRP8 (NE40/NE8000/CX600): rode 'commit' antes do 'return'"), "return", "save"]
    if platform in ("cisco_ios", "cisco_xe"):
        out = ["configure terminal", f"router bgp {asn}"]
        for vrf, fam in keys:
            ind = " "
            if vrf != "default":
                out.append(f" address-family {fam} vrf {vrf}")
                ind = "  "
            for p in by_vrf[(vrf, fam)]:
                out += [_peer_note(p), f"{ind}neighbor {p.address} description {d}"]
            if vrf != "default":
                out.append(" exit-address-family")
        return out + ["end", "write memory"]
    if platform == "juniper":
        out = [_("# troque <GRUPO> pelo grupo do peer: show configuration protocols bgp | display set | match <IP>"),
               "configure"]
        for vrf, fam in keys:
            base = "set protocols bgp" if vrf == "default" else f"set routing-instances {vrf} protocols bgp"
            for p in by_vrf[(vrf, fam)]:
                out += [_peer_note(p), f"{base} group <GRUPO> neighbor {p.address} description {_q(d)}"]
        return out + ["commit check", "commit", "exit"]
    return [_("{p} — plataforma '{platform}' sem modelo de comando", p=_peer_note(p), platform=platform) for p in peers]


# ---------------------------------------------------------------------------- arquivo
def build(module_name: str, run, enabled: bool = True, header: str = "") -> str | None:
    """Texto do arquivo, ou None quando não há nada sem descrição (ou o módulo não se aplica)."""
    if not enabled or module_name not in MODULES:
        return None
    blocks: list[str] = []
    total = 0
    for r in sorted(run.results, key=lambda r: r.device.name):
        if r.error or not r.data:
            continue
        dev = r.device
        if module_name == "bgp":
            items = r.data.get("nodesc", [])
            if not items:
                continue
            lines = bgp_commands(dev.platform, items, (r.data.get("meta") or {}).get("local_as"))
            what = _("{n} peer(s) BGP sem descrição", n=len(items))
        else:
            items = r.data.get("nodesc_ifs", [])
            if not items:
                continue
            lines = interface_commands(dev.platform, items)
            what = _("{n} interface(s) ativa(s) sem descrição", n=len(items))
        total += len(items)
        head = f"# {'=' * 76}\n# {dev.name} ({dev.host}) · {VENDOR.get(dev.platform, dev.platform)} · {what}\n# {'=' * 76}"
        blocks.append(head + "\n" + "\n".join(lines))
    if not blocks:
        return None
    kind = _("peers BGP") if module_name == "bgp" else _("interfaces ativas")
    lines_head = [
        *([f"# {header}"] if header else []),
        _("# Comandos sugeridos — {kind} sem descrição", kind=kind),
        _("# Execução: {started_at} · {total} item(ns) em {n} equipamento(s)", started_at=fmt_dt(run.started_at), total=total, n=len(blocks))
        + (_(" · DEMONSTRAÇÃO") if run.demo else ""),
        "#",
        _("# Rascunho para a janela de manutenção: troque {placeholder} pelo texto (destino, circuito, cliente, AS).", placeholder=PLACEHOLDER),
        _("# O noc-toolkit NÃO aplica nada. Linhas com '#' são comentários deste arquivo: não cole no equipamento."),
        _("# Confira cada bloco antes de aplicar e salve a configuração no final."),
        "",
    ]
    return "\n".join(lines_head) + "\n" + "\n\n".join(blocks) + "\n"


def write(module, run, settings: dict[str, Any], html_path: Path) -> Path | None:
    from .report import _secure_write
    from .settings import identity, module_settings

    cfg = module_settings(settings, module.name, getattr(module, "default_settings", {}) or {})
    text = build(module.name, run, bool(cfg.get("description_commands", True)), identity(settings)["header"])
    if text is None:
        return None
    path = file_for(html_path)
    _secure_write(path, text)
    return path
