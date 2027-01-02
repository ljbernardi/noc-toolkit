"""Tela Relatórios: filtros, problemas em CSV e PDF, arquivo mensal e entrega dos relatórios."""
from __future__ import annotations

import html as _html
import json
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, send_file, session, url_for

from ...core import i18n, retranslate
from ...core.i18n import N_, gettext as _
from ...core.settings import COLOR_THEMES, theme_css, identity
from ...core.utils import csv_row
from ..auth import UserError
from ..safeurl import local_path, same_origin
from ..report_csp import allowed as allowed_scripts, script_hash
from ..common import MARK_MODULES, REPORT_CSP, REPORT_CSP_PANEL, REPORT_MODULES, REPORT_NAME, _report_module
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core import archive as _archive

    REPORT_FILTER_KEYS = ("q", "t", "tag", "op", "h", "modulo", "periodo", "de", "ate")
    PERIODS_REP = {"24h": (N_("Últimas 24 h"), timedelta(hours=24)), "7d": (N_("Últimos 7 dias"), timedelta(days=7)),
                   "30d": (N_("Últimos 30 dias"), timedelta(days=30))}

    def module_order() -> list[str]:
        """Ordem de prioridade dos módulos (web.module_priority): decide onde o problema repetido fica listado."""
        default = [m for m in REPORT_MODULES if m != "executivo"]
        raw = (srv.settings().get("web") or {}).get("module_priority") or []
        if not isinstance(raw, list):
            raw = []
        first = [str(m).strip().lower() for m in raw if str(m).strip().lower() in default]
        first = list(dict.fromkeys(first))
        return first + [m for m in default if m not in first]

    def _date(v: str) -> datetime | None:
        try:
            return datetime.strptime(v, "%Y-%m-%d")
        except (TypeError, ValueError):
            return None

    def _reports_ctx() -> dict[str, Any]:
        """Filtros da tela Relatórios (texto, tags OU/E, equipamentos, módulos, período) e o que eles mostram."""
        from ..totals import consolidate, parse_report, tag_match
        q = request.args.get("q", "").strip().lower()
        def multi(*names: str) -> list[str]:
            vals = [v for n in names for v in request.args.getlist(n)]
            return sorted({x.strip() for v in vals for x in re.split(r"[,;]+", v) if x.strip()})
        mods_sel = multi("modulo")
        tags_sel = sorted({t.lower().lstrip("#") for t in multi("t", "tag")})
        hosts_sel = multi("h")
        op = "and" if request.args.get("op") == "and" else "or"
        periodo = request.args.get("periodo", "")
        de, ate = _date(request.args.get("de", "")), _date(request.args.get("ate", ""))
        now = datetime.now()
        since = until = None
        if periodo in PERIODS_REP:
            since = now - PERIODS_REP[periodo][1]
        elif periodo == "datas" or (de or ate):
            periodo = "datas"
            since = de
            until = ate + timedelta(days=1) if ate else None
            if since and until and since >= until:
                since, until = until - timedelta(days=1), since + timedelta(days=1)
        else:
            periodo = ""
        allrows = srv.list_reports()
        devs, _unused = srv.devices_safe()
        dev_tags = {d.name: [t.lower() for t in d.tags] for d in devs}
        rdir = srv.reports_dir()
        exact = q.startswith("#") and len(q) > 1

        def report_devs(r: dict[str, Any]) -> set[str]:
            p = rdir / r["name"]
            try:
                return parse_report(p, p.stat().st_mtime)[1]
            except OSError:
                return set()

        def hit(r: dict[str, Any]) -> bool:
            if since and r["ts"] < since or until and r["ts"] >= until:
                return False
            if mods_sel and r["module"] not in mods_sel:
                return False
            if hosts_sel or tags_sel:
                rdevs = report_devs(r)
                if hosts_sel and not rdevs & set(hosts_sel):
                    return False
                if tags_sel:
                    cand = rdevs & set(hosts_sel) if hosts_sel else rdevs
                    by_dev = any(tag_match(dev_tags.get(d, []), tags_sel, op) for d in cand)
                    if not by_dev and not tag_match(r["tags"], tags_sel, op):
                        return False
            if exact:
                return q[1:] in r["tags"]
            return not q or q in " ".join([r["name"], r["title"], r["summary"], r["orig"], *r["tags"]]).lower()
        rows = [r for r in allrows if hit(r)]
        mods = sorted({r["module"] for r in allrows} | set(mods_sel),
                      key=lambda m: (list(REPORT_MODULES).index(m) if m in REPORT_MODULES else 99, m))
        tags = sorted({t for r in allrows for t in r["tags"]} | set(srv.inv_meta()["tags"]))
        hosts = sorted({d.name for d in devs} | set(hosts_sel), key=str.lower)
        # problemas da última leitura de cada módulo filtrado, sem repetir o mesmo problema do mesmo host
        src = [r for r in rows if r["module"] != "executivo"]
        src = [r for r in src if not r["demo"]] or src
        reps = []
        for r in src:
            p = rdir / r["name"]
            try:
                reps.append({**r, "path": p, "mtime": p.stat().st_mtime})
            except OSError:
                continue
        order = module_order()
        probs = consolidate(reps, dev_tags, tags_sel, op, hosts_sel, order)
        query = [(k, v) for k in REPORT_FILTER_KEYS for v in request.args.getlist(k) if v.strip()]
        if periodo != "datas":
            query = [(k, v) for k, v in query if k not in ("de", "ate")]
        if periodo == "":
            query = [(k, v) for k, v in query if k != "periodo"]
        from urllib.parse import urlencode
        per_txt = (_(PERIODS_REP[periodo][0]) if periodo in PERIODS_REP else
                   _("de {start} até {end}", start=i18n.fmt_dt(de, "date") if de else "…",
                     end=i18n.fmt_dt(ate, "date") if ate else _("hoje"))
                   if periodo == "datas" else "")
        return dict(qs_pairs=query, rows=rows, total=len(rows), q=q, mods=mods, mods_sel=mods_sel, tags=tags, tags_sel=tags_sel,
                    hosts=hosts, hosts_sel=hosts_sel, op=op, probs=probs, periodo=periodo,
                    de=request.args.get("de", "") if periodo == "datas" else "",
                    ate=request.args.get("ate", "") if periodo == "datas" else "", per_txt=per_txt,
                    filtered=bool(q or mods_sel or tags_sel or hosts_sel or periodo), order=order,
                    qs=urlencode(query), tag_counts=srv.inv_meta()["tag_counts"],
                    mod_labels={m: _(REPORT_MODULES.get(m, m)) for m in set(mods) | set(order)})

    @app.get("/relatorios")
    def reports():
        """Lista de relatórios com filtros de seleção múltipla: tags (OU/E), equipamentos (OU), módulos (OU), período."""
        ctx = _reports_ctx()
        ctx["rows"], ctx["LP"] = srv.paginate(ctx["rows"], _("relatório(s)"))
        saved = ((g.user.get("prefs") or {}).get("filters") or {})
        months = _archive.months(srv.reports_dir())
        return render_template("reports.html", saved=sorted(saved.items(), key=lambda kv: kv[0].lower()),
                               PERIODS_REP={k: (_(v[0]), v[1]) for k, v in PERIODS_REP.items()}, archive_months=months, can_all=_can_view_all(),
                               archive_days=int((srv.settings().get("general") or {}).get("archive_after_days") or 0),
                               **ctx)

    @app.post("/relatorios/filtros")
    def report_filter_save():
        from urllib.parse import parse_qsl, urlencode
        label = request.form.get("label", "")
        if request.form.get("delete") == "1":
            if srv.users.delete_filter(g.user["name"], label):
                flash(_("Filtro \"{label}\" apagado.", label=label), "ok")
            return redirect(url_for("reports"))
        pairs = [(k, v) for k, v in parse_qsl(request.form.get("qs", ""), keep_blank_values=False)
                 if k in REPORT_FILTER_KEYS][:200]
        try:
            srv.users.save_filter(g.user["name"], label, urlencode(pairs))
        except UserError as exc:
            flash(_("Filtro não salvo: {exc}.", exc=exc), "error")
            return redirect(url_for("reports") + ("?" + urlencode(pairs) if pairs else ""))
        flash(_("Filtro \"{label}\" salvo.", label=' '.join(label.split())[:40]), "ok")
        return redirect(url_for("reports") + ("?" + urlencode(pairs) if pairs else ""))

    def _problems_flat(ctx: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for S in ctx["probs"]["sections"]:
            for p in S["rows"]:
                if p["ref"] is None:
                    out.append({**p, "module_label": ctx["mod_labels"].get(p["module"], p["module"]),
                                "also_labels": [ctx["mod_labels"].get(m, m) for m in p["also"]], "ts": S["ts"]})
        return out

    def _filter_summary(ctx: dict[str, Any]) -> list[str]:
        out = []
        if ctx["q"]:
            out.append(_("texto: {q}", q=ctx['q']))
        if ctx["tags_sel"]:
            out.append(_("tags: {tags}", tags=f" {_('E') if ctx['op'] == 'and' else _('OU')} ".join("#" + t for t in ctx["tags_sel"])))
        if ctx["hosts_sel"]:
            out.append(_("equipamentos: {hosts}", hosts=f" {_('OU')} ".join(ctx["hosts_sel"])))
        if ctx["mods_sel"]:
            out.append(_("módulos: {mods}", mods=f" {_('OU')} ".join(ctx["mod_labels"].get(m, m) for m in ctx["mods_sel"])))
        if ctx["per_txt"]:
            out.append(_("período: {per}", per=ctx['per_txt']))
        return out or [_("sem filtro (todos os relatórios)")]

    @app.get("/relatorios/problemas.csv")
    def report_problems_csv():
        import csv
        import io
        ctx = _reports_ctx()
        items = _problems_flat(ctx)
        buf = io.StringIO()
        buf.write("\ufeff")
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow([_("Severidade"), _("Módulo"), _("Equipamento"), _("Objeto"), _("Descrição"), _("Também em"),
                    _("Data da leitura"), _("Relatório")])
        for p in items:
            w.writerow(csv_row([_("CRÍTICO") if p["severity"] == "critical" else _("ALERTA"), p["module_label"],
                                p["device"], srv.retr(p["subject"], p["lang"]), srv.retr(p["message"], p["lang"]), ", ".join(p["also_labels"]),
                                i18n.fmt_dt(p["ts"]), p["report"]]))
        srv.audit("exportar-problemas", f"{len(items)} problema(s)", formato="csv", filtro="; ".join(_filter_summary(ctx)))
        name = f"problemas_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/relatorios/problemas.pdf")
    def report_problems_pdf():
        from ...core.pdf import PdfError, html_to_pdf, safe_pdf_name
        from ...core.report import report_theme
        ctx = _reports_ctx()
        title = request.args.get("titulo", "").strip()
        try:
            title = safe_pdf_name(title) if title else ""
        except PdfError as exc:
            flash(_("PDF não gerado: {exc}", exc=exc), "error")
            return redirect(url_for("reports") + ("?" + ctx["qs"] if ctx["qs"] else "") + "#problemas")
        s = srv.settings()
        org = identity(s, with_logo=True)
        from ... import __version__
        html = render_template("problems_export.html", P=ctx["probs"], mod_labels=ctx["mod_labels"],
                               filtros=_filter_summary(ctx), org=org, now=datetime.now(), who=g.user["name"],
                               version=__version__, title=title, theme_default=report_theme(s))
        with tempfile.TemporaryDirectory(prefix="noc-problemas-") as td:
            try:
                pdf = html_to_pdf(html, Path(td) / "problemas.pdf", s, title=title or None)
                data = pdf.read_bytes()
            except PdfError as exc:
                flash(_("PDF não gerado: {exc}", exc=exc), "error")
                return redirect(url_for("reports") + ("?" + ctx["qs"] if ctx["qs"] else "") + "#problemas")
        srv.audit("exportar-problemas", f"{ctx['probs']['total']} problema(s)", formato="pdf", titulo=title,
              filtro="; ".join(_filter_summary(ctx)))
        from urllib.parse import quote
        name = (title or f"problemas_{datetime.now().strftime('%Y%m%d_%H%M')}") + ".pdf"
        ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
        return Response(data, mimetype="application/pdf",
                        headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; "
                                                        f"filename*=UTF-8''{quote(name)}"})

    def _can_view_all() -> bool:
        return srv.is_admin() or all(srv.can_view(m) for m in REPORT_MODULES)

    @app.get("/relatorios/arquivo/<month>.tar.gz")
    def report_archive_file(month: str):
        """Baixa o .tar.gz de um mês do arquivo (tem relatórios de todos os módulos: só quem vê todos)."""
        if not _archive.MONTH_RE.match(month):
            abort(404)
        if not _can_view_all():
            abort(403, _("o arquivo mensal tem relatórios de todos os módulos"))
        p = _archive.archive_dir(srv.reports_dir()) / f"{month}.tar.gz"
        if not p.is_file():
            abort(404)
        srv.audit("baixar-arquivo-mensal", month)
        return send_file(p, mimetype="application/gzip", as_attachment=True,
                         download_name=f"relatorios-{month}.tar.gz")

    @app.get("/relatorios/<name>")
    def report_file(name: str):
        if not REPORT_NAME.match(name) or name.startswith("."):
            abort(404)
        if not srv.can_view(_report_module(name)):
            abort(403, _("seu grupo não tem acesso a este módulo"))
        p = srv.reports_dir() / name
        if not p.is_file():
            abort(404)
        ext = name.rsplit(".", 1)[1]
        mime = {"html": "text/html", "json": "application/json", "pdf": "application/pdf",
                "txt": "text/plain"}[ext]
        mod = _report_module(name)
        if ext == "html" and request.args.get("baixar") != "1" and \
                (mod in MARK_MODULES or srv._report_lang(name) not in ("", i18n.get())):
            # relatório aberto no painel: no idioma do usuário e com o botão "Tratar" (o arquivo em disco não muda)
            doc = retranslate.document(p.read_text(encoding="utf-8", errors="replace"),
                                       script_ok=lambda s: script_hash(s) in allowed_scripts())
            if mod not in MARK_MODULES:
                resp = Response(doc, mimetype="text/html")
                resp.headers["Content-Security-Policy"] = REPORT_CSP
                return resp
            tag = (f'<script src="{_html.escape(srv.js_url("marks_js"))}" data-base="{url_for("marks_page")}" '
                   f'data-list="{url_for("marks_page")}" data-report="{_html.escape(name)}" '
                   f'data-csrf="{_html.escape(session.get("csrf", ""))}" '
                   f'data-can="{1 if (srv.is_admin() or srv.can_exec(mod)) else 0}" '
                   f'data-comments="{_html.escape(json.dumps(srv.mark_comments(), ensure_ascii=False))}"></script>')
            # a meta CSP do arquivo (feita para abrir do disco) bloquearia o script: no painel vale o cabeçalho
            doc = re.sub(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">', "", doc, count=1)
            ut = (g.user.get("prefs") or {}).get("color_theme", "")
            if ut in COLOR_THEMES:            # tema escolhido pelo usuário vale também no relatório aberto pelo painel
                doc = re.sub(r'<style id="theme-org">.*?</style>', "", doc, count=1, flags=re.S)
                css = theme_css(ut, "report")
                j = doc.find("</head>")
                if css and j >= 0:
                    doc = doc[:j] + f'<style id="theme-user">{css}</style>' + doc[j:]
            i = doc.rfind("</body>")
            doc = doc[:i] + tag + doc[i:] if i >= 0 else doc + tag
            resp = Response(doc, mimetype="text/html")
            resp.headers["Content-Security-Policy"] = REPORT_CSP_PANEL
            return resp
        resp = send_file(p, mimetype=mime, as_attachment=request.args.get("baixar") == "1", download_name=name,
                         max_age=0)
        if ext == "html":
            resp.headers["Content-Security-Policy"] = REPORT_CSP
        if ext in ("txt", "json"):
            resp.headers["Content-Type"] = f"{mime}; charset=utf-8"
        return resp

    @app.post("/relatorios/<name>/pdf")
    def report_pdf(name: str):
        """Gera (ou regera) o PDF de um relatório HTML — qualquer perfil: não acessa equipamento nem configuração."""
        from ...core.pdf import PdfError, html_to_pdf, safe_pdf_name
        if not REPORT_NAME.match(name) or not name.endswith(".html") or name.startswith("."):
            abort(404)
        if not srv.can_view(_report_module(name)):
            abort(403, _("seu grupo não tem acesso a este módulo"))
        src = srv.reports_dir() / name
        if not src.is_file():
            abort(404)
        title = request.form.get("title", "").strip()
        try:
            title = safe_pdf_name(title) if title else ""
            pdf = html_to_pdf(src.read_text(encoding="utf-8"), src.with_suffix(".pdf"), srv.settings(),
                              only_problems=request.form.get("only_problems") == "1", title=title or None)
        except PdfError as exc:
            flash(_("PDF não gerado: {exc}", exc=exc), "error")
            return redirect(same_origin(request.referrer, request.host_url, url_for("reports")))
        srv.audit("pdf", name, titulo=title, so_problemas=request.form.get("only_problems") == "1")
        if request.form.get("open", "1") == "1":       # o formulário abre em nova aba: vai direto ao PDF
            return redirect(url_for("report_file", name=pdf.name))
        flash(_("PDF gerado: {pdf}.", pdf=pdf.name), "ok")
        return redirect(local_path(request.form.get("back", ""), url_for("reports")))
