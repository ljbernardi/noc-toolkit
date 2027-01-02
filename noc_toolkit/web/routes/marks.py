"""Tratativas: marcar um problema como resolvido, ignorado ou com outra criticidade."""
from __future__ import annotations

import html as _html
import json
import re
from datetime import datetime
from typing import Any

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ..common import MARK_COMMENTS, MARK_MODULES, MODULE_LABELS, REPORT_NAME, _report_module
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core.marks import ACTIONS as MARK_ACTIONS, STATUS_LABEL as MARK_STATUS, MarkStore, issue_key

    marks_store = MarkStore(srv.state_dir / "tratativas.json", group=srv.gen.get("state_group"))
    srv.marks_store = marks_store

    @srv.share
    def _report_lang(name: str) -> str:
        p = srv.reports_dir() / name
        try:
            return srv._read_meta(p, p.stat().st_mtime)["lang"] if REPORT_NAME.match(name) else ""
        except OSError:                       # relatório já apagado: vale o general.language
            return ""

    @srv.share
    def _mark_view(m: dict[str, Any]) -> dict[str, Any]:
        out = {k: m.get(k, "") for k in ("key", "module", "device", "subject", "message", "severity_orig", "action",
                                         "level", "by", "comment", "active", "status", "note", "report",
                                         "checked_report")}
        lang = _report_lang(out["report"])
        out["subject"], out["message"] = srv.retr(out["subject"], lang), srv.retr(out["message"], lang)

        def fmt(ts: Any) -> str:
            try:
                return i18n.fmt_dt(datetime.fromisoformat(str(ts)))
            except ValueError:
                return ""
        out["at_iso"] = m.get("at", "")
        out["at_fmt"] = fmt(m.get("at", ""))
        out["history"] = [{**{k: h.get(k, "") for k in ("action", "level", "status", "by", "note", "comment")},
                           "at_fmt": fmt(h.get("at", ""))} for h in (m.get("history") or []) if isinstance(h, dict)]
        return out

    @srv.share
    def mark_comments() -> list[str]:
        """Comentários prontos da janela "Tratar" (web.marks_comments no settings.yaml; [] desliga)."""
        raw = (srv.settings().get("web") or {}).get("marks_comments", MARK_COMMENTS)
        if not isinstance(raw, list):
            return [_(c) for c in MARK_COMMENTS]
        return [" ".join(str(c).split())[:80] for c in raw if str(c).strip()][:12]

    @srv.share
    def _wants_json() -> bool:
        return request.headers.get("X-Requested-With") == "fetch" or \
            "application/json" in request.headers.get("Accept", "")

    def _mark_reply(ok: bool, error: str = "", mark: dict[str, Any] | None = None, code: int = 200):
        if _wants_json():
            return Response(json.dumps({"ok": ok, "error": error, "mark": mark}, ensure_ascii=False),
                            status=code if not ok else 200, mimetype="application/json")
        flash(error if not ok else _("Tratativa registrada."), "error" if not ok else "ok")
        return redirect(url_for("marks_page"))

    @app.get("/static/tratativas.js")
    def marks_js():
        return srv._js_response("marks_js")

    @app.get("/tratativas")
    def marks_page():
        show = request.args.get("ver", "ativas")
        rows = [_mark_view(m) for m in marks_store.load().values() if srv.can_view(m.get("module", ""))]
        if show == "ativas":
            rows = [r for r in rows if r["active"] or r["status"] == "nao_validado"]
        rows.sort(key=lambda r: r["at_iso"], reverse=True)
        rows.sort(key=lambda r: (0 if r["status"] == "nao_validado" else 1 if r["active"] else 2))
        rows, P = srv.paginate(rows, _("tratativa(s)"))
        return render_template("marks.html", rows=rows, P=P, show=show, ACTIONS=i18n.lazy_dict(MARK_ACTIONS), MSTATUS=i18n.lazy_dict(MARK_STATUS),
                               LV={"critical": _("CRÍTICO"), "warning": _("ALERTA"), "info": "INFO"},
                               MODLAB=i18n.lazy_dict(MODULE_LABELS), can_mark=lambda m: srv.is_admin() or srv.can_exec(m))

    @app.get("/tratativas/estado")
    def marks_state():
        name = request.args.get("r", "")
        if not REPORT_NAME.match(name) or _report_module(name) not in MARK_MODULES:
            abort(404)
        mod = _report_module(name)
        if not srv.can_view(mod):
            abort(403)
        try:
            gen_at = datetime.fromtimestamp((srv.reports_dir() / name).stat().st_mtime).isoformat(timespec="seconds")
        except OSError:
            gen_at = ""
        marks = {k: _mark_view(m) for k, m in marks_store.load().items() if m.get("module") == mod}
        return Response(json.dumps({"generated": gen_at, "marks": marks}, ensure_ascii=False),
                        mimetype="application/json")

    @app.post("/tratativas/marcar")
    def marks_set():
        name = request.form.get("report", "")
        if not REPORT_NAME.match(name) or _report_module(name) not in MARK_MODULES:
            return _mark_reply(False, _("relatório inválido"), code=400)
        mod = _report_module(name)
        if not (srv.is_admin() or srv.can_exec(mod)):
            return _mark_reply(False, _("seu perfil não pode tratar problemas deste módulo"), code=403)
        path = srv.reports_dir() / name
        try:
            doc = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return _mark_reply(False, _("relatório não encontrado"), code=404)
        f = {k: " ".join(request.form.get(k, "").split())[:500] for k in ("device", "subject", "message")}
        if not f["device"] or f'data-jump="{_html.escape(f["device"], quote=True)}"' not in doc:
            return _mark_reply(False, _("equipamento não encontrado no relatório"), code=400)
        k = request.form.get("k", "")
        if not (re.fullmatch(r"[0-9a-f]{20}", k) and f'data-k="{k}"' in doc):
            k = issue_key(mod, f["device"], f["subject"], f["message"])
        try:
            m = marks_store.set(key=k, module=mod, report=name, by=g.user["name"],
                                severity=request.form.get("severity", ""), action=request.form.get("action", ""),
                                level=request.form.get("level", ""), comment=request.form.get("comment", ""), **f)
        except ValueError as exc:
            return _mark_reply(False, str(exc), code=400)
        except OSError as exc:
            return _mark_reply(False, _("não foi possível gravar state/tratativas.json: {exc}", exc=exc.strerror or exc), code=500)
        srv.audit("tratativa", f'{f["device"]} · {f["subject"]}', modulo=mod, acao=m["action"], nivel=m["level"],
              relatorio=name, comentario=m["comment"])
        return _mark_reply(True, mark=_mark_view(m))

    @app.post("/tratativas/remover")
    def marks_remove():
        k = request.form.get("k", "")
        cur = marks_store.load().get(k) if re.fullmatch(r"[0-9a-f]{20}", k) else None
        if not cur:
            return _mark_reply(False, _("marcação não encontrada"), code=404)
        if not (srv.is_admin() or srv.can_exec(cur.get("module", ""))):
            return _mark_reply(False, _("seu perfil não pode tratar problemas deste módulo"), code=403)
        m = marks_store.remove(k, g.user["name"])
        srv.audit("tratativa-removida", f'{cur.get("device")} · {cur.get("subject")}', modulo=cur.get("module"),
              acao=cur.get("action"))
        return _mark_reply(True, mark=_mark_view(m) if m else None)
