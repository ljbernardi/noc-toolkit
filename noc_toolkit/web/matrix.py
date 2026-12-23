"""Tela Rede: uma linha por equipamento, uma coluna por protocolo ou assunto.

De cada módulo entra a leitura mais recente de cada equipamento. Uma coleta de um equipamento só (``-d``) gera um
relatório só dele, então a busca segue pelos relatórios anteriores até achar uma coleta sem filtro.
"""
from __future__ import annotations

import html as _html
import re
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from ..core.i18n import N_, gettext as _
from ..core.marks import issue_key
from .totals import CELLS, _text, norm

MAX_REPORTS = 40                       # por módulo, quando só há coletas filtradas

# coluna: (título, módulo que a coleta)
COLUMNS: "OrderedDict[str, tuple[str, str]]" = OrderedDict([
    ("bgp", ("BGP", "bgp")), ("igp", ("IGP", "ospf-mpls")), ("ldp", ("LDP", "ospf-mpls")),
    ("te", ("TE/SR", "ospf-mpls")), ("l2vpn", ("L2VPN", "ospf-mpls")), ("gpon", ("GPON", "gpon")),
    ("bng", ("BNG", "bng")), ("cgnat", ("CGNAT", "cgnat")), ("system", (N_("Sistema"), "system")),
    ("environment", (N_("Ambiente"), "environment"))])
GROUPS = (("core", N_("Roteadores e switches")), ("gpon", "GPON"), ("bng", "BNG"), ("cgnat", "CGNAT"))
MODULES = tuple(dict.fromkeys(m for _title, m in COLUMNS.values()))

_ROW = re.compile(r'<tr class="sev-(critical|warning)"([^>]*)>(.*?)</tr>', re.S)
_KEY = re.compile(r'data-k="([0-9a-f]{20})"')
_DEVICE = re.compile(r'<details class="device" id="device-([^"]*)"[^>]*>\s*<summary>(.*?)</summary>'
                     r'\s*<div class="body">\s*(<div class="err">)?', re.S)
_BGP = re.compile(r"(\d+)/(\d+)")
_MPLS = {"igp": re.compile(r"\bIGP (\d+)/(\d+)"), "ldp": re.compile(r"\bLDP (\d+)/(\d+)"),
         "te": re.compile(r"\bTE (\d+)/(\d+)"), "l2vpn": re.compile(r"\bPW (\d+)/(\d+)")}

_cache: dict[tuple[str, float], tuple[list[dict[str, str]], dict[str, dict[str, Any]]]] = {}


def column(module: str, subject: str) -> str:
    """Coluna de uma ocorrência; o relatório de IGP e MPLS se divide em quatro pelo começo do objeto."""
    if module != "ospf-mpls":
        return module
    s = subject.upper()
    if s.startswith("LDP"):
        return "ldp"
    if re.match(r"(TE|SR|SR-MPLS|SR-TE)\b", s):
        return "te"
    if re.match(r"(L2VPN|EVPN|VPWS|VPLS|VSI|PW|VC|L2|E-LINE|XCONNECT|BRIDGE|CCC|MC-LAG)\b", s):
        return "l2vpn"
    return "igp"


def _fractions(module: str, summary: str) -> dict[str, tuple[int, int]]:
    """Sessões ativas sobre o total, do resumo de cada equipamento no relatório."""
    right = _text(summary.rsplit('<span class="right">', 1)[-1])
    found = {}
    if module == "bgp":
        found["bgp"] = _BGP.match(right)
    elif module == "ospf-mpls":
        found = {c: rx.search(right) for c, rx in _MPLS.items()}
    return {c: (int(m.group(1)), int(m.group(2))) for c, m in found.items() if m and int(m.group(2))}


def parse(path: Path, mtime: float, module: str) -> tuple[list[dict[str, str]], dict[str, dict[str, Any]]]:
    """(ocorrências, equipamentos) de um relatório; o resultado fica em memória pela data de modificação."""
    key = (str(path), mtime)
    if key in _cache:
        return _cache[key]
    try:
        doc = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], {}
    rows = []
    for m in _ROW.finditer(doc):
        c = CELLS.match(m.group(3))
        if not c:
            continue
        dev, subj, msg = _html.unescape(c.group(1)), _text(c.group(2)), _text(c.group(3))
        k = _KEY.search(m.group(2))
        rows.append({"severity": m.group(1), "device": dev, "subject": subj, "message": msg,
                     "key": k.group(1) if k else issue_key(module, dev, subj, msg)})
    devs = {_html.unescape(m.group(1)): {"error": bool(m.group(3)), "frac": _fractions(module, m.group(2))}
            for m in _DEVICE.finditer(doc)}
    for r in rows:
        devs.setdefault(r["device"], {"error": False, "frac": {}})
    if len(_cache) > 2000:
        _cache.clear()
    _cache[key] = (rows, devs)
    return rows, devs


def _latest(reports: Iterable[dict[str, Any]], rdir: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """(módulo, equipamento) -> leitura mais recente. ``reports`` vem do mais novo para o mais antigo."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    seen: dict[str, int] = {}
    closed: set[str] = set()
    for r in reports:
        mod = r["module"]
        if mod not in MODULES or mod in closed:
            continue
        try:
            mtime = (rdir / r["name"]).stat().st_mtime
        except OSError:
            continue
        rows, devs = parse(rdir / r["name"], mtime, mod)
        by_dev: dict[str, list[dict[str, str]]] = {}
        for row in rows:
            by_dev.setdefault(row["device"], []).append(row)
        for dev, info in devs.items():
            out.setdefault((mod, dev), {**info, "rows": by_dev.get(dev, []), "report": r["name"], "ts": r["ts"],
                                        "mtime": mtime, "lang": r.get("lang", "")})
        seen[mod] = seen.get(mod, 0) + 1
        if not r.get("filters") or seen[mod] >= MAX_REPORTS:
            closed.add(mod)
    return out


def build(reports: list[dict[str, Any]], rdir: Path, sites: dict[str, str] | None = None,
          marks: dict[str, dict[str, Any]] | None = None, now: datetime | None = None,
          tags: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """Grupos de equipamentos com as células, e a contagem de problemas sem repetir o mesmo entre módulos.

    ``sites``: equipamento -> site do inventário. Fora dele, o equipamento só aparece em demonstração.
    ``tags``: equipamento -> tags do inventário (já com as do grupo e dos padrões), para o filtro da tela.
    """
    sites, marks, tags, now = sites or {}, marks or {}, tags or {}, now or datetime.now()
    reports = [r for r in reports if r["module"] in MODULES]
    real = [r for r in reports if not r.get("demo")]
    demo = not real
    latest = _latest(real or reports, rdir)
    if sites and not demo:
        latest = {k: v for k, v in latest.items() if k[1] in sites}
    devices: dict[str, dict[str, Any]] = {}
    uniq: dict[tuple[str, str, str], str] = {}
    for (mod, dev), read in latest.items():
        d = devices.setdefault(dev, {"name": dev, "site": sites.get(dev, ""), "tags": [t.lower() for t in tags.get(dev, [])],
                                     "cells": {}, "critical": 0, "warning": 0, "mods": set(), "read": set()})
        d["mods"].add(mod)
        if not read["error"]:
            d["read"].add(mod)
        gen = datetime.fromtimestamp(read["mtime"]).isoformat(timespec="seconds")
        cols = [c for c, (_title, m) in COLUMNS.items() if m == mod]
        for c in cols:
            if read["error"] or c in read["frac"] or len(cols) == 1:
                d["cells"][c] = {"col": c, "module": mod, "error": read["error"], "frac": read["frac"].get(c),
                                 "problems": [], "report": read["report"], "ts": read["ts"], "lang": read["lang"],
                                 "stale": (now - read["ts"]).total_seconds() > 86400}
        for row in read["rows"]:
            col = cols[0] if read["error"] else column(mod, row["subject"])
            cell = d["cells"].setdefault(col, {"col": col, "module": mod, "error": False, "frac": None, "problems": [],
                                               "report": read["report"], "ts": read["ts"], "lang": read["lang"],
                                               "stale": (now - read["ts"]).total_seconds() > 86400})
            m = marks.get(row["key"])
            pending = bool(m and m.get("active") and str(m.get("at", "")) > gen)
            targets = [d["cells"][c] for c in cols] if read["error"] else [cell]
            for t in targets:
                t["problems"].append({**row, "mark": m if pending else None})
            k = (dev, norm(row["subject"]), norm(row["message"]))
            if k not in uniq:
                d[row["severity"]] += 1
            if uniq.get(k) != "critical":
                uniq[k] = row["severity"]
    for d in devices.values():
        d["error"] = not d["read"]                     # nenhum módulo conseguiu ler
        for c in d["cells"].values():
            c["problems"].sort(key=lambda p: (p["mark"] is not None, p["severity"] != "critical"))
            sev = {p["severity"] for p in c["problems"]}
            c["sev"] = "critical" if "critical" in sev else "warning" if sev else "ok"
            c["treated"] = bool(sev) and all(p["mark"] for p in c["problems"])
        d["group"] = next((g for g, need in (("core", {"bgp", "ospf-mpls"}), ("gpon", {"gpon"}), ("bng", {"bng"}),
                                             ("cgnat", {"cgnat"})) if need & d["mods"]), "core")
    groups = []
    for g, title in GROUPS:
        rows = sorted((d for d in devices.values() if d["group"] == g), key=lambda d: (d["site"].lower(), d["name"].lower()))
        if rows:
            cols = [c for c in COLUMNS if any(c in d["cells"] for d in rows)]
            for d in rows:
                d["spans"] = _spans(d, cols)
            groups.append({"id": g, "title": _(title), "cols": [(c, _(COLUMNS[c][0])) for c in cols], "rows": rows,
                           "sites": any(d["site"] for d in rows)})
    sev = list(uniq.values())
    bad = [d for d in devices.values() if d["critical"] or d["warning"]]
    return {"groups": groups, "devices": len(devices), "with_problem": len(bad), "critical": sev.count("critical"),
            "warning": sev.count("warning"), "errors": sorted(d["name"] for d in devices.values() if d["error"]),
            "last": max((v["ts"] for v in latest.values()), default=None), "demo": demo}


def _spans(dev: dict[str, Any], cols: list[str]) -> list[tuple[int, dict[str, Any] | None]]:
    """Células da linha; colunas seguidas sem leitura viram uma só."""
    out: list[tuple[int, dict[str, Any] | None]] = []
    for c in cols:
        cell = dev["cells"].get(c)
        if cell and cell["error"] and out and out[-1][1] and out[-1][1]["error"]:
            out[-1] = (out[-1][0] + 1, out[-1][1])
        else:
            out.append((1, cell))
    return out


def find(m: dict[str, Any], device: str, col: str = "") -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(equipamento, célula) pedidos; sem coluna, a pior célula do equipamento."""
    for g in m["groups"]:
        for d in g["rows"]:
            if d["name"] == device and d["cells"]:
                if col in d["cells"]:
                    return d, d["cells"][col]
                return d, max(d["cells"].values(), key=_weight)
    return None


def _weight(cell: dict[str, Any]) -> tuple[int, int, int]:
    return (not cell["treated"], sum(p["severity"] == "critical" for p in cell["problems"]), len(cell["problems"]))


def worst(m: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """O que abrir primeiro: a pior célula do equipamento com mais problemas críticos."""
    rows = [d for g in m["groups"] for d in g["rows"] if d["cells"]]
    if not rows:
        return None
    d = max(rows, key=lambda x: (x["critical"], x["warning"]))
    return find(m, d["name"])
