"""Auditoria e logs de execução."""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from flask import Flask, Response, flash, redirect, render_template, request, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    @app.get("/auditoria")
    @srv.admin_required
    def audit_page():
        from ...core import audit as _audit
        if request.args.get("aba") == "logs":
            return _tool_logs_view()
        from ..audit_labels import label as audit_label
        rows, check = _audit.read(srv.log_dir)
        q = request.args.get("q", "").strip().lower()
        if q:   # a busca vale para o registro gravado e para o rótulo da ação no idioma de quem vê
            rows = [r for r in rows if q in json.dumps(r, ensure_ascii=False).lower()
                    or q in audit_label(r.get("action")).lower()]
        page, P = srv.paginate(list(reversed(rows)), _("registro(s)"))
        return render_template("audit.html", rows=page, P=P, check=check, q=q, audit_label=audit_label,
                               total=len(rows), path=srv.log_dir / _audit.FILE)

    def _tool_logs_query(max_bytes: int | None = None) -> dict[str, Any]:
        """Filtros da aba Logs de execução (mesma leitura para a tela e para a exportação)."""
        from .. import toollogs
        a = request.args
        src = a.get("fonte", "toolkit")
        if src not in toollogs.SOURCES:
            src = "toolkit"
        q = a.get("q", "").strip()[:200]
        hosts_sel = [h for h in a.getlist("h") if h][:50]
        tags_sel = [t for t in a.getlist("t") if t][:20]
        ip = a.get("ip", "").strip()[:200]
        ips = [x for x in re.split(r"[\s,;]+", ip) if x]
        lvl = a.get("nivel", "")
        if lvl not in toollogs.LEVELS:
            lvl = ""
        devs, _unused = srv.devices_safe()
        tag_targets = None
        if tags_sel:
            want = {t.lower() for t in tags_sel}
            hit = [d for d in devs if want & {t.lower() for t in d.tags}]
            tag_targets = sorted({d.name for d in hit} | {d.host for d in hit}) or ["\x00nada"]
        entries = toollogs.read(srv.log_dir, src) if max_bytes is None else toollogs.read(srv.log_dir, src, max_bytes)
        from ...core import logmsg
        tr = logmsg.translate if i18n.get() != i18n.SOURCE else None
        shown = toollogs.filter_entries(entries, q, hosts_sel, ips, tag_targets, lvl, translate=tr)
        return {"src": src, "q": q, "hosts_sel": hosts_sel, "tags_sel": tags_sel, "ip": ip, "ips": ips, "lvl": lvl,
                "devs": devs, "tag_targets": tag_targets, "entries": entries, "shown": shown,
                "filtered": bool(q or hosts_sel or tags_sel or ip or lvl)}

    def _tool_logs_view():
        """Auditoria → Logs de execução: noc-toolkit.log / schedule.log com filtros de tag, host, IP e palavras."""
        from .. import toollogs
        from ...core import logmsg as _logmsg
        Q = _tool_logs_query()
        page, P = srv.paginate(Q["shown"], _("registro(s)"))
        tag_counts: dict[str, int] = {}
        for d in Q["devs"]:
            for t in d.tags:
                tag_counts[t] = tag_counts.get(t, 0) + 1
        files = [(p.name, p.stat().st_size) for p in toollogs._files(srv.log_dir, Q["src"])]
        qs = request.query_string.decode("utf-8", "replace")
        return render_template("audit.html", aba="logs", logs=page, P=P, total=len(Q["entries"]),
                               matched=len(Q["shown"]), src=Q["src"], sources={k: (v[0], _(v[1])) for k, v in toollogs.SOURCES.items()}, q=Q["q"], ip=Q["ip"],
                               lvl=Q["lvl"], levels=toollogs.LEVELS, hosts=sorted(d.name for d in Q["devs"]),
                               hosts_sel=Q["hosts_sel"], tags=sorted(tag_counts, key=str.lower), tags_sel=Q["tags_sel"],
                               tag_counts=tag_counts, filtered=Q["filtered"], files=files, log_dir=srv.log_dir,
                               ntargets=len(Q["tag_targets"] or []), qs=qs, tr=_logmsg.translate,
                               files_total=sum(sz for _n, sz in files),
                               hl_text=lambda t, _w=[*Q["q"].split(), *Q["hosts_sel"], *Q["ips"]][:12]:
                               toollogs.highlight(t, _w))

    def _download(data: bytes | str, name: str, mimetype: str) -> Response:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return Response(data, mimetype=mimetype,
                        headers={"Content-Disposition": f'attachment; filename="{name}"',
                                 "Cache-Control": "no-store"})

    @app.get("/auditoria/logs/baixar")
    @srv.admin_required
    def tool_logs_download():
        """Baixa todos os arquivos de log da fonte (atual + rotações) num .zip, sem filtro."""
        from .. import toollogs
        src = request.args.get("fonte", "toolkit")
        if src not in toollogs.SOURCES:
            src = "toolkit"
        data, names = toollogs.zip_files(srv.log_dir, src)
        if not names:
            flash(_("Nenhum arquivo de log para baixar ainda."), "error")
            return redirect(url_for("audit_page", aba="logs", fonte=src))
        srv.audit("logs-baixar", ", ".join(names), fonte=src, bytes=len(data))
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        return _download(data, f"noc-toolkit-logs_{src}_{stamp}.zip", "application/zip")

    @app.get("/auditoria/logs/exportar")
    @srv.admin_required
    def tool_logs_export():
        """Exporta os registros que casam com os filtros da tela (arquivos inteiros, sem o limite da tela)."""
        from .. import toollogs
        Q = _tool_logs_query(max_bytes=None)
        fmt = "csv" if request.args.get("formato") == "csv" else "txt"
        from ...core import logmsg
        body = (toollogs.to_csv(Q["shown"], logmsg.translate if i18n.get() != i18n.SOURCE else None) if fmt == "csv"
                else toollogs.to_text(Q["shown"]))
        filtro = "; ".join(x for x in [f"palavras={Q['q']}" if Q["q"] else "",
                                       f"tags={','.join(Q['tags_sel'])}" if Q["tags_sel"] else "",
                                       f"hosts={','.join(Q['hosts_sel'])}" if Q["hosts_sel"] else "",
                                       f"ip={Q['ip']}" if Q["ip"] else "", f"nivel={Q['lvl']}" if Q["lvl"] else ""]
                           if x)
        srv.audit("logs-exportar", f"{len(Q['shown'])} registro(s)", fonte=Q["src"], formato=fmt, filtro=filtro or "nenhum")
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        name = f"noc-toolkit-logs_{Q['src']}_{'filtrado' if Q['filtered'] else 'completo'}_{stamp}.{fmt}"
        return _download(body, name, "text/csv; charset=utf-8" if fmt == "csv" else "text/plain; charset=utf-8")

    @app.get("/auditoria/baixar")
    @srv.admin_required
    def audit_download():
        """Auditoria do painel: o arquivo inteiro (JSON por linha, encadeado) ou o resultado da busca em CSV."""
        from ...core import audit as _audit
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        q = request.args.get("q", "").strip().lower()
        if request.args.get("formato") == "csv":
            import csv
            import io
            from ..toollogs import _csv_safe
            from ..audit_labels import label as audit_label
            rows, _check = _audit.read(srv.log_dir)
            if q:
                rows = [r for r in rows if q in json.dumps(r, ensure_ascii=False).lower()
                        or q in audit_label(r.get("action")).lower()]
            buf = io.StringIO()
            buf.write("\ufeff")
            w = csv.writer(buf, delimiter=";")
            # títulos e rótulo da ação no idioma de quem exporta; a chave da ação segue como foi gravada
            w.writerow([_("Quando"), _("Usuário"), _("IP"), _("Ação"), _("Descrição da ação"), _("Alvo"),
                        _("Detalhes")])
            for r in rows:
                det = " ".join(f"{k}={v}" for k, v in r.items() if k not in ("ts", "user", "ip", "action", "target",
                                                                              "prev", "hash"))
                w.writerow([_csv_safe(str(r.get(k) or "")) for k in ("ts", "user", "ip", "action")]
                           + [_csv_safe(audit_label(r.get("action"))), _csv_safe(str(r.get("target") or "")),
                              _csv_safe(det)])
            srv.audit("auditoria-exportar", f"{len(rows)} registro(s)", formato="csv", filtro=q or "nenhum")
            return _download(buf.getvalue(), f"auditoria_{'filtrada' if q else 'completa'}_{stamp}.csv",
                             "text/csv; charset=utf-8")
        path = srv.log_dir / _audit.FILE
        try:
            data = path.read_bytes()
        except OSError:
            flash(_("Log de auditoria ainda não existe."), "error")
            return redirect(url_for("audit_page"))
        srv.audit("auditoria-baixar", _audit.FILE, bytes=len(data))
        return _download(data, f"web-audit_{stamp}.log", "text/plain; charset=utf-8")
