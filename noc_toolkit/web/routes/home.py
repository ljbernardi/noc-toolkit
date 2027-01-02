"""Lista de relatórios, tela Rede (Início), modo TV, Totais e preferências do usuário."""
from __future__ import annotations

import html as _html
import os
import re
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for

from ...core import i18n, retranslate
from ...core.i18n import gettext as _
from ...core.settings import with_user_theme, identity
from ...core.utils import csv_row
from ..auth import UserError
from ..safeurl import local_path
from ..common import DESC_CARDS, FIELD_RE, MODULE_LABELS, REPORT_MODULES, SERIES_COLORS, TOTAL_PERIODS, _stamp, nice_step
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core import archive as _archive
    from .. import matrix as _matrix, totals as _totals

    _meta_cache: dict[tuple[str, float], dict[str, Any]] = {}

    @srv.share
    def _read_meta(p: Path, mtime: float) -> dict[str, Any]:
        key = (p.name, mtime)
        if key in _meta_cache:
            return _meta_cache[key]
        # até o primeiro <h2 (o status vem antes): logotipo e fontes embutidos empurram o status para depois dos 96 KB
        with p.open("rb") as fh:
            raw = b""
            while len(raw) < 2 * 1024 * 1024 and b"<h2" not in raw:
                part = fh.read(96 * 1024)
                if not part:
                    break
                raw += part
        head = raw.decode("utf-8", "replace")
        m = re.search(r'<div class="banner (critical|warning|ok)">\s*(.*?)\s*</div>', head, re.S)
        title = re.search(r"<h1>(.*?)</h1>", head, re.S)
        summary = _html.unescape(re.sub(r"<[^>]+>", "", m.group(2))) if m else ""
        # "Status geral: CRÍTICO — ..." / "Overall status: CRITICAL — ...": tira o rótulo em qualquer idioma
        summary = re.sub(r"^[^:—<]{2,40}:\s*[^\s—-]+\s*[—-]\s*", "", " ".join(summary.split()))
        filters: dict[str, list[str]] = {}
        fm = re.search(r'<meta name="noc-filters" content="([^"]*)">', head)
        if fm:
            for part in _html.unescape(fm.group(1)).split(";"):
                k, _unused, v = part.partition("=")
                if re.fullmatch(r"[a-z]+", k) and v:
                    filters[k] = [x.strip() for x in v.split(",") if x.strip()]
        counts: dict[str, int] = {}
        cm = re.search(r'<meta name="noc-counts" content="([^"]*)">', head)
        if cm:
            for part in cm.group(1).split(";"):
                km = re.fullmatch(r"([a-z0-9_]+)=(\d+)", part.strip())
                if km:
                    counts[km.group(1)] = int(km.group(2))
        tm = re.search(r'<meta name="noc-tags" content="([^"]*)">', head)
        dtags = [t.strip().lower() for t in _html.unescape(tm.group(1)).split(",") if t.strip()] if tm else []
        out = {"status": m.group(1) if m else "info", "summary": summary, "filters": filters, "counts": counts,
               "title": _html.unescape(re.sub(r"<[^>]+>", "", title.group(1))).strip() if title else p.name,
               "dtags": dtags, "lang": retranslate.doc_lang(head)}
        if len(_meta_cache) > 5000:
            _meta_cache.clear()
        _meta_cache[key] = out
        return out

    @srv.share
    def _parse_name(name: str, mtime: float) -> dict[str, Any]:
        info: dict[str, Any] = {"module": "outro", "ts": datetime.fromtimestamp(mtime), "demo": "_DEMO" in name,
                                "period": ""}
        m = re.match(r"^(.+?)_health_(\d{8})_(\d{6})(?:_DEMO)?\.html$", name)
        if m:
            info["module"] = m.group(1)
            info["ts"] = _stamp(m.group(2), m.group(3)) or info["ts"]
            return info
        m = re.match(r"^executivo_quedas_(\d{8})-(\d{8})_(\d{8})_(\d{6})(?:_DEMO)?\.html$", name)
        if m:
            info["module"] = "executivo"
            info["ts"] = _stamp(m.group(3), m.group(4)) or info["ts"]
            a_, b_ = m.group(1), m.group(2)
            info["period"] = f"{a_[6:8]}/{a_[4:6]} a {b_[6:8]}/{b_[4:6]}/{b_[0:4]}"
        return info

    @srv.share
    def list_reports(limit: int | None = None) -> list[dict[str, Any]]:
        d = srv.reports_dir()
        if not d.is_dir():
            return []
        rows = []
        for p in d.glob("*.html"):
            try:
                st = p.stat()
            except OSError:
                continue
            rows.append({"name": p.name, "size": st.st_size, **_parse_name(p.name, st.st_mtime), "_p": p,
                         "_mt": st.st_mtime})
        if getattr(g, "user", None):                    # grupos: só os módulos liberados para o usuário
            rows = [r for r in rows if srv.can_view(r["module"])]
        rows.sort(key=lambda r: (r["ts"], r["name"]), reverse=True)
        rows = rows[:limit] if limit else rows
        for r in rows:
            p = r.pop("_p")
            try:
                r.update(_read_meta(p, r.pop("_mt")))
            except OSError:
                r.update(status="info", summary="", filters={}, counts={}, title=p.name, dtags=[], lang="")
            r["orig"] = f"{r['title']} {r['summary']}"               # a busca acha pelo texto gravado e pelo traduzido
            r["title"], r["summary"] = srv.retr(r["title"], r["lang"]), srv.retr(r["summary"], r["lang"])
            r["mtime"] = r["ts"]
            r["tags"] = sorted({*r["dtags"], *[t.lower() for t in r["filters"].get("tag", [])]})
            r["pdf"] = p.with_suffix(".pdf").name if p.with_suffix(".pdf").exists() else None
            r["json"] = p.with_suffix(".json").name if p.with_suffix(".json").exists() else None
            txt = p.name[:-5] + ".descricoes.txt"
            r["txt"] = txt if (p.parent / txt).exists() else None
        return rows

    def _ago(ts: datetime, now: datetime) -> str:
        s = max(0, int((now - ts).total_seconds()))
        if s < 60:
            return _("agora")
        if s < 3600:
            return _("há {n} min", n=s // 60)
        if s < 86400:
            return _("há {h}h{m:02d}", h=s // 3600, m=(s % 3600) // 60)
        d = s // 86400
        return _("há {n} dia", n=d) if d == 1 else _("há {n} dias", n=d)

    # ------------------------------------------------------------------ totais do servidor (Início)
    TOTALS_SYNC_MAX = 40          # até tantos relatórios novos: lê na hora (em paralelo); acima: em segundo plano
    _totals.configure(srv.state_dir / "cache" / "relatorios")
    _prune_at = [0.0]
    _archive_at = [time.time() - 86400 + 300]          # primeira passada 5 min depois de subir o painel
    _archive_lock = threading.Lock()

    def _auto_archive(force: bool = False) -> threading.Thread | None:
        """Uma vez por dia: relatórios com mais de general.archive_after_days dias vão para o arquivo mensal."""
        if (not force and time.time() - _archive_at[0] < 86400) or not _archive_lock.acquire(blocking=False):
            return None
        _archive_at[0] = time.time()
        days = int((srv.settings().get("general") or {}).get("archive_after_days") or 0)
        rdir = srv.reports_dir()

        def run() -> None:
            try:
                res = _archive.archive(rdir, days)
                if res.files or res.errors:
                    logging.getLogger("noc_toolkit.web").info("arquivo mensal: %d arquivo(s) em %s%s", res.files, ", ".join(sorted(res.months)),
                             f"; erros: {'; '.join(res.errors)}" if res.errors else "")
                    from ...core import audit as _audit
                    _audit.write(srv.log_dir, "sistema", "127.0.0.1", "relatorios-arquivados", f"{res.files} arquivo(s)",
                                 meses=",".join(sorted(res.months)), erros=len(res.errors))
                if res.moved:
                    _totals.prune(x.name for x in rdir.glob("*.html"))
            except Exception as exc:  # noqa: BLE001
                logging.getLogger("noc_toolkit.web").warning("arquivo mensal falhou: %s", exc)
            finally:
                _archive_lock.release()
        if days > 0 and rdir.is_dir() and os.access(rdir, os.W_OK):
            th = threading.Thread(target=run, name="noc-arquivo", daemon=True)
            th.start()
            return th
        _archive_lock.release()
        return None

    app.extensions["noc"]["archive_now"] = lambda: _auto_archive(force=True)

    @app.before_request
    def _archive_tick():
        if request.endpoint not in ("static", "app_js", "font", None):
            _auto_archive()

    def _totals_params() -> dict[str, Any]:
        raw_tags = [request.args.get("tag", ""), *request.args.getlist("t")]
        tags = sorted({t.strip().lower() for x in raw_tags for t in re.split(r"[,;]+", x) if t.strip()})
        try:
            days = int(request.args.get("dias", "0"))
        except ValueError:
            days = 0
        sit = request.args.get("sit", "")
        return {"tags": tags, "op": "and" if request.args.get("op") == "and" else "or",
                "days": days if days in TOTAL_PERIODS else 0,
                "sit": sit if sit in ("abertos", "resolvidos") else "", "dev": request.args.get("dev", ""),
                "evo": "modulo" if request.args.get("evo") == "modulo" else ""}

    @srv.share
    def _totals_reports(rows: list[dict[str, Any]] | None = None,
                        real: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Relatórios que entram nos Totais: de módulo (sem o executivo); só os reais quando houver algum."""
        if rows is None:
            rows = list_reports()
            real = [r for r in rows if not r["demo"]]
        src = [r for r in (real or rows) if r["module"] != "executivo"]
        rdir = srv.reports_dir()
        reps = []
        for r in src:
            p = rdir / r["name"]
            try:
                reps.append({**r, "path": p, "mtime": p.stat().st_mtime})
            except OSError:
                continue
        # arquivo mensal (relatórios antigos): as ocorrências já vêm do resumo do mês
        arch = [e for e in _archive.totals_entries(rdir)
                if e["module"] != "executivo" and (not getattr(g, "user", None) or srv.can_view(e["module"]))]
        if real or any(not e["demo"] for e in arch):
            arch = [e for e in arch if not e["demo"]]
            if not real:                      # só os arquivados são reais: as demonstrações atuais saem
                reps = [r for r in reps if not r.get("demo")]
        seen = {r["name"] for r in reps}
        reps.extend(e for e in arch if e["name"] not in seen)
        return reps

    def _totals_data(rows: list[dict[str, Any]], real: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
        tp = _totals_params()
        rdir = srv.reports_dir()
        reps = _totals_reports(rows, real)
        if time.time() - _prune_at[0] > 3600:              # limpa do cache os relatórios apagados
            _prune_at[0] = time.time()
            try:
                _totals.prune(x.name for x in rdir.glob("*.html"))
            except OSError:
                pass
        devs, _unused = srv.devices_safe()
        since = datetime.combine(datetime.now().date() - timedelta(days=tp["days"] - 1), datetime.min.time()) \
            if tp["days"] else None
        workers = _totals.effective_workers((srv.settings().get("web") or {}).get("totals_workers"))
        pend = _totals.pending(reps)
        if _totals.warm_status()["running"] or len(pend) > TOTALS_SYNC_MAX:
            # muitos relatórios ainda não lidos (1ª abertura): lê em segundo plano e a tela mostra o progresso
            t = _totals.aggregate([], {})
            t["warming"] = _totals.warm_start(reps, workers)
            t["demo_only"] = False
            t["evolution"], t["chart"] = [], None
            return t, tp
        if pend:
            _totals.parse_many(pend, workers)
        t = _totals.aggregate_cached(reps, {d.name: [x.lower() for x in d.tags] for d in devs}, tp["tags"],
                                     tp["op"], status=tp["sit"], since=since)
        t["demo_only"] = not real and bool(rows)
        evo = t["evolution"][-(tp["days"] or 90):]
        t["evolution"] = evo
        if evo:
            top = max([e["open"] for e in evo] + [1])
            step = nice_step(top)
            top = -(-top // step) * step
            W, H, L, B, T = 1100, 220, 64, 30, 12
            slot = (W - L - 16) / max(len(evo) - 1, 1)
            def pt(i: int, v: int) -> tuple[float, float]:
                return round(L + slot * i, 1), round(H - B - (H - B - T) * v / top, 1)
            series = []
            if tp["evo"] == "modulo":            # uma linha por módulo (os 7 de maior volume)
                mods_ = sorted({m for e in evo for m in e["by_module"]},
                               key=lambda m: -max(e["by_module"].get(m, 0) for e in evo))[:7]
                for i_, m in enumerate(mods_):
                    vals = [e["by_module"].get(m, 0) for e in evo]
                    series.append({"module": m, "label": _(MODULE_LABELS.get(m, _(REPORT_MODULES.get(m, m)))),
                                   "color": SERIES_COLORS[i_ % len(SERIES_COLORS)], "last": vals[-1],
                                   "first": vals[0], "line": " ".join(f"{x},{y}" for x, y in
                                                                      (pt(i, v) for i, v in enumerate(vals)))})
            t["evo_chart"] = {"W": W, "H": H, "L": L, "B": B, "T": T, "top": top, "step": step, "series": series,
                              "open": " ".join(f"{x},{y}" for x, y in (pt(i, e["open"]) for i, e in enumerate(evo))),
                              "crit": " ".join(f"{x},{y}" for x, y in (pt(i, e["critical"]) for i, e in enumerate(evo))),
                              "pts": [{"x": pt(i, e["open"])[0], "y": pt(i, e["open"])[1], "yc": pt(i, e["critical"])[1],
                                       "e": e, "label": i % max(1, len(evo) // 10) == 0 or i == len(evo) - 1}
                                      for i, e in enumerate(evo)], "slot": slot}
            a, b = evo[0]["open"], evo[-1]["open"]
            t["trend"] = {"first": a, "last": b, "delta": b - a, "first_d": evo[0]["d"], "last_d": evo[-1]["d"]}
        return t, tp

    @app.get("/totais.csv")
    def totals_csv():
        import csv
        import io
        allrows = list_reports()
        real = [r for r in allrows if not r["demo"]]
        t, tp = _totals_data(allrows, real)
        if t.get("warming"):
            flash(_("Os totais ainda estão sendo calculados (leitura dos relatórios) — baixe o CSV em instantes."),
                  "error")
            return redirect(url_for("index", view="totais"))
        items = [p for p in t["problems"] if not tp["dev"] or p["device"] == tp["dev"]]
        buf = io.StringIO()
        buf.write("\ufeff")                                   # BOM: o Excel abre com acentos certos
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow([_("Situação"), _("Severidade"), _("Módulo"), _("Equipamento"), _("Tags"), _("Objeto"),
                    _("Descrição"), _("Vezes"), _("Primeira vez"), _("Última vez"), _("Relatório")])
        for p in items:
            w.writerow(csv_row([_("aberto") if p["open"] else _("resolvido"),
                                _("CRÍTICO") if p["severity"] == "critical" else _("ALERTA"),
                                _(REPORT_MODULES.get(p["module"], p["module"])), p["device"], " ".join(p["tags"]),
                                srv.retr(p["subject"], p["lang"]), srv.retr(p["message"], p["lang"]), p["count"], i18n.fmt_dt(p["first"]),
                                i18n.fmt_dt(p["last"]), p["report"]]))
        srv.audit("exportar-totais", f"{len(items)} problema(s)", tags=",".join(tp["tags"]), dias=tp["days"],
              situacao=tp["sit"])
        name = f"totais_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @srv.share
    def net_matrix(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Matriz da tela Rede, só com os módulos que o usuário pode ver (list_reports já filtra)."""
        devs, _unused = srv.devices_safe()
        return _matrix.build(list_reports(2000) if rows is None else rows, srv.reports_dir(),
                             {d.name: d.site or "" for d in devs}, srv.marks_store.load(),
                             tags={d.name: d.tags for d in devs})

    def net_context(net: dict[str, Any]) -> dict[str, Any]:
        """O que o painel lateral mostra: a célula pedida em ?eq=&col= ou a pior da rede."""
        pick = _matrix.find(net, request.args.get("eq", ""), request.args.get("col", "")) or _matrix.worst(net)
        if not pick:
            return {"net": net, "nd": None}
        dev, cell = pick
        names = {d.name for d in srv.devices_safe()[0]}
        mod = cell["module"]
        return {"net": net, "nd": dev, "nc": cell, "COLS": _matrix.COLUMNS, "nd_can": srv.is_admin() or srv.can_exec(mod),
                "nd_collect": srv.can_exec(mod) and dev["name"] in names and bool(FIELD_RE.match(dev["name"])),
                "nd_ago": _ago(cell["ts"], datetime.now()), "mark_presets": srv.mark_comments(),
                "MODULE_LABELS": i18n.lazy_dict(MODULE_LABELS),
                "nd_marks": {p["key"]: srv._mark_view(p["mark"]) for p in cell["problems"] if p["mark"]}}

    @app.get("/rede/detalhe")
    def net_detail():
        """Só o painel lateral, para trocar de célula sem recarregar a tela."""
        return render_template("_net_detail.html", **net_context(net_matrix()))

    @app.get("/")
    def index():
        tv = request.args.get("tv", "0") not in ("", "0")
        rows = list_reports(2000)
        now = datetime.now()
        real = [r for r in rows if not r["demo"]]
        last: dict[str, dict[str, Any]] = {}
        for r in rows:                                  # mais recente por módulo, preferindo os que não são demo
            k = r["module"]
            if k not in last or (last[k]["demo"] and not r["demo"]):
                last[k] = r
        order = list(REPORT_MODULES)
        last = dict(sorted(last.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))
        for r in last.values():
            r["ago"] = _ago(r["ts"], now)
            r["stale"] = (now - r["ts"]).total_seconds() > 86400 and r["module"] != "executivo"
        desc = []
        for key, (dmod, dtitle, dsev, dpill) in DESC_CARDS.items():
            dtitle, dpill = _(dtitle), _(dpill)
            r = last.get(dmod)
            if not r or key not in r["counts"]:
                continue
            n, c = r["counts"][key], r["counts"]
            if key == "bgp_nodesc":
                sub = (_("{n} peer(s) sem descrição — IPv4 {bgp_nodesc_v4} · IPv6 {bgp_nodesc_v6} · em {bgp_nodesc_devices} equipamento(s).", n=n, bgp_nodesc_v4=c.get('bgp_nodesc_v4', 0), bgp_nodesc_v6=c.get('bgp_nodesc_v6', 0), bgp_nodesc_devices=c.get('bgp_nodesc_devices', 0))) if n \
                    else _("todos os peers verificados têm descrição.")
            else:
                sub = (_("{n} interface(s) ativa(s) sem descrição em {if_nodesc_devices} equipamento(s).", n=n, if_nodesc_devices=c.get('if_nodesc_devices', 0))) \
                    if n else _("todas as interfaces ativas verificadas têm descrição.")
            desc.append({"key": key, "title": dtitle, "cls": dsev if n else "ok", "pill": dpill if n else "OK", "n": n,
                         "sub": sub, "r": r, "mod": dmod})
        # relatórios por dia (14 dias)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        days = []
        for i in range(13, -1, -1):
            d = today - timedelta(days=i)
            days.append({"d": d, "n": 0, "critical": 0, "warning": 0, "ok": 0, "info": 0})
        idx = {x["d"].date(): x for x in days}
        for r in rows:
            x = idx.get(r["ts"].date())
            if x:
                x["n"] += 1
                x[r["status"]] = x.get(r["status"], 0) + 1
        top = max([x["n"] for x in days] + [1])
        step = nice_step(top)
        top = -(-top // step) * step
        chart = {"W": 1100, "H": 200, "L": 36, "B": 34, "T": 10, "top": top, "step": step, "days": days}
        chart["slot"] = (chart["W"] - chart["L"] - 10) / len(days)
        chart["bw"] = min(chart["slot"] - 2, 46)
        if tv:
            try:
                refresh = max(30, min(3600, int(request.args.get("refresh", srv.web_cfg.get("tv_refresh", 120)))))
            except ValueError:
                refresh = 120
            tv_theme = "light" if request.args.get("theme") == "light" else "dark"
            extra_tv = {}
            tvt = srv.tv_color_theme(srv.settings())
            if tvt:
                try:
                    extra_tv["ident"] = with_user_theme(identity(srv.settings(), with_logo=True), tvt)
                except Exception:  # noqa: BLE001
                    pass
            return render_template("index_tv.html", **extra_tv, net=net_matrix(rows), rows=rows, real=real, last=last, desc=desc, now=now,
                                   recent=[dict(r, ago=_ago(r["ts"], now)) for r in (real or rows)[:10]],
                                   count24=sum(1 for r in rows if (now - r["ts"]).total_seconds() <= 86400),
                                   crit=sum(1 for r in last.values() if r["status"] == "critical"),
                                   warn=sum(1 for r in last.values() if r["status"] == "warning"),
                                   refresh=refresh, tv_theme=tv_theme, running=srv.jobs.running())
        view = "totais" if request.args.get("view") == "totais" else "ultima"
        if view == "totais":                 # os Totais usam todos os relatórios (a lista acima para em 2000)
            all_rows = list_reports()
            totals, tp = _totals_data(all_rows, [r for r in all_rows if not r["demo"]])
        else:
            totals, tp = None, _totals_params()
        tpage, TP = [], None
        if totals:
            items = [p for p in totals["problems"] if not tp["dev"] or p["device"] == tp["dev"]]
            tpage, TP = srv.paginate(items, _("problema(s)"))
        sched_alerts = srv.schedule_alerts() if srv.is_admin() else None
        from ...core import backup_auto as _bauto
        bk_health = _bauto.health(srv.settings(), srv.state_dir) if srv.is_admin() else None
        netctx = net_context(net_matrix(rows)) if view != "totais" else {}
        return render_template("index.html", **netctx, sched_alerts=sched_alerts, bk_health=bk_health, rows=rows, real=real, last=last, desc=desc,
                               chart=chart,
                               view=view, totals=totals, sel_tags=tp["tags"], op=tp["op"], tp=tp, meta=srv.inv_meta(),
                               PERIODS=TOTAL_PERIODS, tpage=tpage, TP=TP,
                               **({} if "MODULE_LABELS" in netctx else {"MODULE_LABELS": i18n.lazy_dict(MODULE_LABELS)}),
                               dev=request.args.get("dev", ""), REPORT_MODULES=i18n.lazy_dict(REPORT_MODULES),
                               count24=sum(1 for r in rows if (now - r["ts"]).total_seconds() <= 86400),
                               crit=sum(1 for r in last.values() if r["status"] == "critical"),
                               warn=sum(1 for r in last.values() if r["status"] == "warning"),
                               jobs=srv.visible_jobs(5), running=srv.jobs.running(),
                               fwsum=srv.fw_summary() if srv.is_admin() else None)

    @app.post("/preferencias/tema")
    def theme_pref():
        """Automático → Claro → Escuro → Automático (cada usuário o seu, guardado no servidor)."""
        cur = (g.user.get("prefs") or {}).get("theme", "auto")
        nxt = request.form.get("theme") or {"auto": "light", "light": "dark", "dark": "auto"}.get(cur, "auto")
        try:
            srv.users.set_pref(g.user["name"], "theme", nxt)
        except UserError:
            abort(400)
        return redirect(local_path(request.form.get("back", ""), url_for("index")))

    @app.post("/preferencias/idioma")
    def language_pref():
        """Idioma do painel só deste usuário ("" = o padrão do sistema, general.language)."""
        v = request.form.get("language", "")
        code = i18n.normalize(v) if v else ""
        if v and not code:
            abort(400)
        try:
            srv.users.set_pref(g.user["name"], "language", code)
        except UserError:
            abort(400)
        session.pop("lang", None)
        i18n.set_lang(code or i18n.default())
        srv.audit("idioma-usuario", code or "padrão")
        flash(_("Idioma atualizado."), "ok")
        return redirect(url_for("account"))

    @app.post("/preferencias/cores")
    def color_pref():
        """Tema de cores só deste usuário no painel e nos relatórios abertos por ele ("" = o da empresa)."""
        v = request.form.get("color_theme", "")
        try:
            srv.users.set_pref(g.user["name"], "color_theme", v)
        except UserError:
            abort(400)
        srv.audit("tema-usuario", v or "empresa")
        flash(_("Tema de cores atualizado (só para você).") if v else _("Voltou a usar o tema da empresa."), "ok")
        return redirect(url_for("account"))
