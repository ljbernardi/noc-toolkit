"""Totais do servidor: todos os problemas (crítico/alerta) de todos os relatórios gerados, sem repetir o mesmo.

Cada relatório de módulo tem a tabela "Ocorrências" (linhas com severidade, equipamento, objeto e descrição). Um
problema é identificado por módulo + equipamento + objeto + descrição com os números trocados por "#" — "CPU 87%" e
"CPU 91%" no mesmo equipamento são o mesmo problema visto duas vezes, não dois. De cada problema guardamos a pior
severidade, a primeira e a última vez que apareceu, em quantos relatórios e se ainda está aberto: aparece no
relatório mais recente desse módulo que verificou o equipamento.

Funciona com os relatórios antigos (lê o HTML que já existe); o resultado de cada arquivo fica em memória pela data
de modificação, então só o relatório novo é lido de novo.
"""
from __future__ import annotations

import html as _html
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

ROW = re.compile(
    r'<tr class="sev-(critical|warning)"[^>]*>\s*<td[^>]*>.*?</td>\s*'
    r'<td[^>]*>\s*<a href="#device-[^"]*" data-jump="([^"]*)">.*?</a>\s*</td>\s*'
    r'<td class="mono[^"]*">(.*?)</td>\s*<td>(.*?)</td>\s*</tr>', re.S)
ANCHOR = re.compile(r'<details class="device" id="device-([^"]*)"')
NUM = re.compile(r"\d+(?:[.,:]\d+)*")
SEV_RANK = {"warning": 1, "critical": 2}

_cache: dict[tuple[str, float], tuple[list[tuple[str, str, str, str]], set[str]]] = {}
_disk: Path | None = None          # cache em disco (state/cache/relatorios): sobrevive ao reinício do serviço
CACHE_VERSION = 1


def configure(cache_dir: Path | None) -> None:
    """Liga o cache em disco: um JSON pequeno por relatório, com o resultado da leitura e o mtime do HTML."""
    global _disk
    _disk = Path(cache_dir) if cache_dir else None


def _disk_path(path: Path) -> Path | None:
    return _disk / (path.name + ".json") if _disk else None


def _disk_get(path: Path, mtime: float):
    dp = _disk_path(path)
    if not dp:
        return None
    try:
        d = json.loads(dp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if d.get("v") != CACHE_VERSION or d.get("mtime") != mtime:
        return None
    return [tuple(r) for r in d.get("rows", [])], set(d.get("devs", []))


def _disk_put(path: Path, mtime: float, rows, devs) -> None:
    dp = _disk_path(path)
    if not dp:
        return
    try:
        dp.parent.mkdir(parents=True, exist_ok=True)
        tmp = dp.with_name(f".{dp.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"v": CACHE_VERSION, "mtime": mtime, "rows": rows, "devs": sorted(devs)},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, dp)
    except OSError:
        pass


def prune(existing: Iterable[str]) -> int:
    """Apaga do cache em disco os relatórios que não existem mais (removidos pela limpeza)."""
    if not _disk or not _disk.is_dir():
        return 0
    keep = {n + ".json" for n in existing}
    n = 0
    for f in _disk.glob("*.json"):
        if f.name not in keep:
            try:
                f.unlink()
                n += 1
            except OSError:
                pass
    return n


def _text(s: str) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", "", s)).split())


def norm(message: str) -> str:
    """Descrição sem os números (porcentagens, contadores, horas): a "identidade" do problema."""
    return NUM.sub("#", message.lower()).strip()


def parse_report(path: Path, mtime: float) -> tuple[list[tuple[str, str, str, str]], set[str]]:
    """(ocorrências [(severidade, equipamento, objeto, descrição)], equipamentos verificados) de um relatório."""
    key = (str(path), mtime)
    if key in _cache:
        return _cache[key]
    hit = _disk_get(path, mtime)
    if hit is None:
        try:
            doc = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return [], set()
        rows = [(m.group(1), _html.unescape(m.group(2)), _text(m.group(3)), _text(m.group(4)))
                for m in ROW.finditer(doc)]
        devs = {_html.unescape(m.group(1)) for m in ANCHOR.finditer(doc)} | {r[1] for r in rows}
        _disk_put(path, mtime, rows, devs)
    else:
        rows, devs = hit
    if len(_cache) > 20000:
        _cache.clear()
    _cache[key] = (rows, devs)
    return rows, devs


def tag_match(dev_tags: Iterable[str], wanted: list[str], op: str) -> bool:
    if not wanted:
        return True
    have = {t.lower() for t in dev_tags}
    return all(t in have for t in wanted) if op == "and" else any(t in have for t in wanted)


def aggregate(reports: list[dict[str, Any]], dev_tags: dict[str, list[str]], tags: list[str] | None = None,
              op: str = "or", status: str = "", since: datetime | None = None,
              today: date | None = None) -> dict[str, Any]:
    """reports: [{"path", "mtime", "module", "ts", "name"}] (relatórios de módulo, sem demonstração).

    status: "abertos" | "resolvidos" | "" (todos). since: só relatórios a partir dessa data (período).
    Também devolve "evolution": problemas abertos por dia (aberto = está no último relatório do módulo que
    verificou o equipamento até o fim daquele dia).
    """
    tags = [t.lower() for t in (tags or []) if t]
    op = "and" if op == "and" else "or"
    probs: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    checked: dict[tuple[str, str], datetime] = {}          # (módulo, equipamento) → última verificação
    used = 0
    first_ts = last_ts = None
    current: dict[tuple[str, str], dict[tuple[str, str, str, str], str]] = {}   # (módulo, equip.) → problemas
    evo: list[dict[str, Any]] = []
    day: date | None = None

    snaps: dict[date, dict[tuple[str, str, str, str], str]] = {}

    def snap(d: date) -> None:
        sev: dict[tuple[str, str, str, str], str] = {}
        for probs_ in current.values():
            sev.update(probs_)
        by_m: dict[str, int] = {}
        for k in sev:
            by_m[k[0]] = by_m.get(k[0], 0) + 1
        evo.append({"d": d, "open": len(sev), "critical": sum(1 for v in sev.values() if v == "critical"),
                    "by_module": by_m})
        snaps[d] = sev

    def advance(to: date) -> None:
        nonlocal day
        if day is None:
            day = to
            return
        while day < to:
            snap(day)
            day += timedelta(days=1)

    if since is not None:
        reports = [r for r in reports if r["ts"] >= since]
    for r in sorted(reports, key=lambda x: x["ts"]):
        rows, devs = parse_report(r["path"], r["mtime"])
        devs_in = {d for d in devs if tag_match(dev_tags.get(d, []), tags, op)}
        if not devs_in:
            continue
        advance(r["ts"].date())
        used += 1
        first_ts = first_ts or r["ts"]
        last_ts = r["ts"]
        for d in devs_in:
            checked[(r["module"], d)] = r["ts"]
            current[(r["module"], d)] = {}
        seen_here: set[tuple[str, str, str, str]] = set()
        for sev, dev, subj, msg in rows:
            if dev not in devs_in:
                continue
            k = (r["module"], dev, subj, norm(msg))
            if k in seen_here:
                continue
            seen_here.add(k)
            cur = current[(r["module"], dev)]
            if SEV_RANK[sev] > SEV_RANK.get(cur.get(k, ""), 0):
                cur[k] = sev
            p = probs.get(k)
            if p is None:
                probs[k] = {"module": r["module"], "device": dev, "subject": subj, "message": msg, "severity": sev,
                            "first": r["ts"], "last": r["ts"], "count": 1, "report": r["name"]}
            else:
                p["count"] += 1
                p["last"], p["message"], p["report"] = r["ts"], msg, r["name"]
                if SEV_RANK[sev] > SEV_RANK[p["severity"]]:
                    p["severity"] = sev
    if day is not None:
        end = max(today or date.today(), day)
        while day <= end:
            snap(day)
            day += timedelta(days=1)
    items = list(probs.values())
    for p in items:
        p["open"] = checked.get((p["module"], p["device"])) == p["last"]
        p["tags"] = sorted(dev_tags.get(p["device"], []))
    n_all, n_open_all = len(items), sum(1 for p in items if p["open"])
    if status == "abertos":
        items = [p for p in items if p["open"]]
    elif status == "resolvidos":
        items = [p for p in items if not p["open"]]
    items.sort(key=lambda p: (not p["open"], -SEV_RANK[p["severity"]], -p["count"], p["device"]))
    by_mod: dict[str, dict[str, int]] = {}
    by_dev: dict[str, dict[str, int]] = {}
    for p in items:
        for bucket, k in ((by_mod, p["module"]), (by_dev, p["device"])):
            b = bucket.setdefault(k, {"critical": 0, "warning": 0, "open": 0, "total": 0})
            b[p["severity"]] += 1
            b["total"] += 1
            b["open"] += 1 if p["open"] else 0
    # de onde veio a alta (ou a queda): 1º x último dia do período, por equipamento e por tipo de problema
    growth: dict[str, list[dict[str, Any]]] = {"devices": [], "types": []}
    if len(evo) >= 2:
        a, b = snaps.get(evo[0]["d"], {}), snaps.get(evo[-1]["d"], {})
        for label, keyf in (("devices", lambda k: (k[1],)), ("types", lambda k: (k[0], k[3]))):
            ca: dict[tuple, int] = {}
            cb: dict[tuple, int] = {}
            for k in a:
                ca[keyf(k)] = ca.get(keyf(k), 0) + 1
            for k in b:
                cb[keyf(k)] = cb.get(keyf(k), 0) + 1
            delta = sorted(((cb.get(x, 0) - ca.get(x, 0), x) for x in set(ca) | set(cb)), key=lambda t: (-t[0], t[1]))
            growth[label] = [{"key": x, "delta": dlt, "before": ca.get(x, 0), "after": cb.get(x, 0)}
                             for dlt, x in delta[:5] if dlt > 0]
        sample = {(k[0], k[3]): k for k in b}
        for g_ in growth["types"]:
            k = sample.get(g_["key"])
            g_["example"] = probs[k]["message"] if k in probs else g_["key"][1]
    # problemas mais repetidos: mesmo tipo (módulo + descrição sem números) em vários equipamentos, só abertos
    rep_: dict[tuple[str, str], dict[str, Any]] = {}
    for p in items:
        if not p["open"]:
            continue
        r_ = rep_.setdefault((p["module"], norm(p["message"])),
                             {"module": p["module"], "example": p["message"], "subject": p["subject"], "count": 0,
                              "devices": set(), "critical": 0})
        r_["count"] += 1
        r_["devices"].add(p["device"])
        r_["critical"] += 1 if p["severity"] == "critical" else 0
    repeated = sorted(rep_.values(), key=lambda r_: (-r_["count"], r_["module"]))[:15]
    for r_ in repeated:
        r_["n_devices"] = len(r_["devices"])
        r_["devices"] = sorted(r_["devices"])[:6]
    return {
        "growth": growth, "repeated": repeated,
        "problems": items, "total": len(items),
        "critical": sum(1 for p in items if p["severity"] == "critical"),
        "warning": sum(1 for p in items if p["severity"] == "warning"),
        "open": sum(1 for p in items if p["open"]),
        "devices": len(by_dev), "reports": used, "first": first_ts, "last": last_ts,
        "by_module": dict(sorted(by_mod.items(), key=lambda kv: -kv[1]["total"])),
        "by_device": sorted(by_dev.items(), key=lambda kv: (-kv[1]["critical"], -kv[1]["total"]))[:15],
        "tags": tags, "op": op, "status": status, "all_total": n_all, "all_open": n_open_all,
        "evolution": evo,
    }


def consolidate(reports: list[dict[str, Any]], dev_tags: dict[str, list[str]], tags: list[str] | None = None,
                op: str = "or", hosts: list[str] | None = None, order: list[str] | None = None) -> dict[str, Any]:
    """Problemas do relatório mais recente de cada módulo, sem repetir o mesmo problema do mesmo equipamento.

    Um equipamento inalcançável aparece no System e no Environment com a mesma descrição: fica listado só no
    primeiro módulo (na ordem ``order``); nos outros entra uma referência ao primeiro. "O mesmo" = equipamento +
    objeto + descrição sem os números. Hosts selecionados = OU; tags = OU/E conforme ``op``.
    """
    tags = [t.lower() for t in (tags or []) if t]
    hosts_set = set(hosts or [])
    op = "and" if op == "and" else "or"
    rank = {m: i for i, m in enumerate(order or [])}
    latest: dict[str, dict[str, Any]] = {}
    for r in reports:
        cur = latest.get(r["module"])
        if cur is None or (r["ts"], r["name"]) > (cur["ts"], cur["name"]):
            latest[r["module"]] = r
    first: dict[tuple[str, str, str], dict[str, Any]] = {}
    sections = []
    n = 0
    for mod in sorted(latest, key=lambda m: (rank.get(m, len(rank)), m)):
        r = latest[mod]
        rows, _ = parse_report(r["path"], r["mtime"])
        items, seen = [], set()
        for sev, dev, subj, msg in rows:
            if hosts_set and dev not in hosts_set:
                continue
            if not tag_match(dev_tags.get(dev, []), tags, op):
                continue
            k = (dev, norm(subj), norm(msg))
            if k in seen:
                continue
            seen.add(k)
            ref = first.get(k)
            if ref is None:
                n += 1
                it = {"id": f"p{n}", "module": mod, "device": dev, "subject": subj, "message": msg, "severity": sev,
                      "report": r["name"], "ref": None, "also": []}
                first[k] = it
            else:
                it = {"module": mod, "device": dev, "subject": subj, "message": msg, "severity": sev,
                      "report": r["name"], "ref": ref}
                ref["also"].append(mod)
            items.append(it)
        items.sort(key=lambda p: (p["ref"] is not None, -SEV_RANK[p["severity"]], p["device"]))
        sections.append({"module": mod, "report": r["name"], "ts": r["ts"], "rows": items,
                         "new": sum(1 for p in items if p["ref"] is None),
                         "refs": sum(1 for p in items if p["ref"] is not None)})
    uniq = list(first.values())
    return {"sections": [s for s in sections if s["rows"]], "modules": len(sections), "total": len(uniq),
            "critical": sum(1 for p in uniq if p["severity"] == "critical"),
            "warning": sum(1 for p in uniq if p["severity"] == "warning"),
            "refs": sum(s["refs"] for s in sections), "devices": len({p["device"] for p in uniq})}


_agg_cache: dict[tuple, dict[str, Any]] = {}


def aggregate_cached(reports: list[dict[str, Any]], dev_tags: dict[str, list[str]], tags: list[str] | None = None,
                     op: str = "or", status: str = "", since: datetime | None = None) -> dict[str, Any]:
    """aggregate() com o resultado guardado enquanto relatórios, inventário (tags) e filtros não mudam.

    A chave inclui o dia de hoje (a evolução vai até hoje). Cópia rasa: quem chama pode trocar chaves do topo.
    """
    key = (tuple(sorted((r["name"], r["mtime"]) for r in reports)),
           tuple(sorted((d, tuple(t)) for d, t in dev_tags.items())), tuple(tags or []), op, status,
           since.isoformat() if since else "", date.today().isoformat())
    hit = _agg_cache.get(key)
    if hit is None:
        hit = aggregate(reports, dev_tags, tags, op, status, since)
        if len(_agg_cache) >= 12:
            _agg_cache.pop(next(iter(_agg_cache)))
        _agg_cache[key] = hit
    return dict(hit)
