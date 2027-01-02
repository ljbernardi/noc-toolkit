"""Configurações do sistema, limites por equipamento, desempenho e identificação da empresa."""
from __future__ import annotations

import html as _html
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, flash, redirect, render_template, request, url_for

from ...core.i18n import gettext as _
from ...core.settings import (COLOR_THEMES, color_theme, theme_css, FAVICON_MAX_BYTES, FAVICON_TYPES, LOGO_MAX_BYTES,
                              LOGO_TYPES, identity_mutator, load_settings, logo_check, logo_path)
from ...core.atomicwrite import rewrite
from ...core.filelock import locked
from ...core.utils import yaml_load
from ..common import MARK_MODULES, REPORT_CSP
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from .. import totals as _totals
    from ...core import settings_schema as _ss

    @srv.share
    def tv_color_theme(s: dict[str, Any]) -> str:
        v = str((s.get("general") or {}).get("tv_color_theme") or "").strip().lower()
        return v if v in COLOR_THEMES else ""

    @app.get("/identificacao/previa")
    @srv.admin_required
    def identity_preview():
        """O relatório mais recente com o tema escolhido — só a resposta muda; nada é gravado."""
        tema = request.args.get("tema", "padrao")
        if tema not in COLOR_THEMES:
            abort(404)
        reps = [r for r in srv.list_reports() if r["module"] in MARK_MODULES]
        reps = [r for r in reps if not r["demo"]] or reps
        if not reps:
            return render_template("error.html", code=404,
                                   msg=_("Nenhum relatório ainda: rode uma coleta (ou uma demonstração) para ver a prévia do tema.")), 404
        try:
            doc = (srv.reports_dir() / reps[0]["name"]).read_text(encoding="utf-8", errors="replace")
        except OSError:
            abort(404)
        doc = re.sub(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">', "", doc, count=1)
        doc = re.sub(r'<style id="theme-(?:org|user)">.*?</style>', "", doc, flags=re.S)
        css = theme_css(tema, "report")
        j = doc.find("</head>")
        if css and j >= 0:
            doc = doc[:j] + f'<style id="theme-preview">{css}</style>' + doc[j:]
        bar = ('<div style="position:sticky;top:0;z-index:99;background:#ffb700;color:#15181a;padding:8px 28px;'
               'font-size:15px">'
               + _("Prévia do tema <b>{label}</b> em {reps} — nada foi gravado. Use o botão de tema do relatório para ver "
                   "claro e escuro.", label=_html.escape(_(COLOR_THEMES[tema]["label"])),
                   reps=_html.escape(reps[0]["name"])) + "</div>")
        k = doc.find(">", doc.find("<body")) + 1 if "<body" in doc else 0
        doc = doc[:k] + bar + doc[k:]
        resp = Response(doc, mimetype="text/html")
        resp.headers["Content-Security-Policy"] = REPORT_CSP
        return resp

    # ------------------------------------------------------------------ identificação
    # ------------------------------------------------------------------ Configurações do sistema (settings.yaml)
    _schema_cache: dict[str, Any] = {}

    def _schema() -> list[Any]:
        ex = srv.root / "config" / "settings.example.yaml"
        try:
            mt = ex.stat().st_mtime
        except OSError:
            mt = 0.0
        if _schema_cache.get("mt") != mt:
            _schema_cache.update(mt=mt, fields=_ss.build(ex))
        return _schema_cache["fields"]

    def _raw_settings() -> dict[str, Any]:
        try:
            return srv._cached("raw_settings", srv.settings_path,
                           lambda: yaml_load(srv.settings_path.read_text(encoding="utf-8")) or {})
        except OSError:
            return {}

    @app.route("/configuracoes/sistema", methods=["GET", "POST"])
    @srv.admin_required
    def system_settings_page():
        """Configurações → Sistema: as opções do config/settings.yaml (em branco = vale o padrão)."""
        fields = _schema()
        secs = _ss.sections(fields)
        raw = _raw_settings()
        mods = _ss.module_defaults()
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            sid = request.form.get("section", "")
            sec = next((x for x in secs if x["id"] == sid), None)
            if sec is None:
                abort(400)
            sets: dict[tuple[str, ...], Any] = {}
            unsets: list[tuple[str, ...]] = []
            try:
                for f in sec["fields"]:
                    has_new, new = _ss.parse_input(f, request.form.get(f.name, ""))
                    has_old, old = _ss.get_path(raw, f.path)
                    if has_new and (not has_old or old != new):
                        sets[f.path] = new
                    elif not has_new and has_old and old not in (None, [], ""):
                        unsets.append(f.path)        # vazio no arquivo ([] / nada) já equivale ao campo em branco
            except ValueError as exc:
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
            if not sets and not unsets:
                flash(_("Nada mudou."), "ok")
                return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
            if request.form.get("confirm") != "1":
                # prévia: o que muda (antigo → novo / padrão) antes de gravar
                changes = []
                byp = {f.path: f for f in sec["fields"]}
                for pth in [*sets, *unsets]:
                    f = byp[pth]
                    _h, old = _ss.get_path(raw, pth)
                    hd, dv = _ss.code_default(pth, mods)
                    new = (_ss.show(f, sets[pth]) if pth in sets else
                           _("padrão ({dv})", dv=_ss.show(f, dv)) if hd else _("padrão"))
                    changes.append({"name": ".".join(pth), "old": _ss.show(f, old), "new": new,
                                    "unset": pth not in sets, "restart": pth in _ss.RESTART})
                keep = [(f.name, request.form.get(f.name, "")) for f in sec["fields"]]
                return _system_settings_view(open_id=sid, preview={"sid": sid, "label": sec["label"],
                                                                    "changes": changes, "keep": keep})

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap
                for path, val in sets.items():
                    node = data
                    for k in path[:-1]:
                        if not isinstance(node.get(k), dict):
                            node[k] = CommentedMap()
                        node = node[k]
                    new = _ss_flow(val)
                    old = node.get(path[-1])
                    if hasattr(old, "ca") and hasattr(new, "ca"):     # mantém o comentário da linha
                        new._yaml_comment = old.ca
                    node[path[-1]] = new
            try:
                srv.settings_edit(mutate, pre_text=(lambda t: _ss.comment_out(t, unsets)) if unsets else None,
                              origin=f"Sistema → {sec['label']}")
            except Exception as exc:  # noqa: BLE001 — validação do settings.yaml: nada é gravado
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
            changed = [".".join(p) for p in [*sets, *unsets]]
            srv.audit("configuracoes-sistema", sec["label"],
                  alterado="; ".join(f"{'.'.join(p)}={str(v)[:60]}" for p, v in sets.items())[:900],
                  padrao=", ".join(".".join(p) for p in unsets)[:600])
            msg = _("Gravado ({n} opção(ões)).", n=len(changed))
            if unsets:
                msg += _(" {n} em branco: comentada(s) no arquivo, vale o padrão.", n=len(unsets))
            if any(p in _ss.RESTART for p in [*sets, *unsets]):
                msg += _(" Algumas só valem depois de reiniciar: sudo systemctl restart noc-toolkit-web.")
            flash(msg, "ok")
            return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
        return _system_settings_view(open_id=request.args.get("s", ""))

    _BAK_RE = re.compile(r"^settings\.yaml\.bak-(\d{8})_(\d{6})$")

    def _settings_backups(limit: int = 30) -> list[dict[str, Any]]:
        try:
            meta = json.loads(srv._bak_meta_path().read_text(encoding="utf-8")) if srv._bak_meta_path().exists() else {}
        except (OSError, ValueError):
            meta = {}
        out = []
        for p in srv.settings_path.parent.glob(srv.settings_path.name + ".bak-*"):
            m = _BAK_RE.match(p.name.replace(srv.settings_path.name, "settings.yaml", 1))
            if not m or not p.is_file():
                continue
            try:
                ts = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
                size = p.stat().st_size
            except (ValueError, OSError):
                continue
            out.append({"name": p.name, "ts": ts, "size": size, **(meta.get(p.name) or {})})
        out.sort(key=lambda x: x["ts"], reverse=True)
        return out[:limit]

    def _bak_file(name: str) -> Path:
        if not _BAK_RE.match(name.replace(srv.settings_path.name, "settings.yaml", 1)) or "/" in name:
            abort(404)
        p = srv.settings_path.parent / name
        if not p.is_file():
            abort(404)
        return p

    @app.get("/configuracoes/sistema/versao/<name>")
    @srv.admin_required
    def system_settings_version(name: str):
        """Diferenças entre uma cópia .bak e o settings.yaml atual."""
        import difflib
        p = _bak_file(name)
        old = p.read_text(encoding="utf-8", errors="replace").splitlines()
        cur = srv.settings_path.read_text(encoding="utf-8", errors="replace").splitlines()
        diff = list(difflib.unified_diff(old, cur, fromfile=name, tofile=srv.settings_path.name, lineterm="", n=2))
        info = next((b for b in _settings_backups(400) if b["name"] == name), {"name": name})
        return render_template("settings_version.html", info=info, diff=diff)

    @app.post("/configuracoes/sistema/restaurar")
    @srv.admin_required
    def system_settings_restore():
        name = request.form.get("name", "")
        p = _bak_file(name)
        try:
            load_settings(p)                      # cópia inválida não volta
        except Exception as exc:  # noqa: BLE001
            flash(_("Não restaurado: a cópia {v} não é uma configuração válida ({exc}).", v=name, exc=exc), "error")
            return redirect(url_for("system_settings_page") + "#versoes")
        text = p.read_text(encoding="utf-8")
        import shutil
        with locked(srv.settings_path):
            bak = srv.settings_path.with_name(f"{srv.settings_path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
            if bak.exists():
                time.sleep(1.05)
                bak = srv.settings_path.with_name(f"{srv.settings_path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
            shutil.copy2(srv.settings_path, bak)          # o atual também vira versão: a restauração tem volta
            rewrite(srv.settings_path, text)              # mantém dono, grupo e ACL
        srv._backup_meta(bak, f"antes de restaurar {name}")
        srv.audit("configuracoes-restaurar", name, copia_do_atual=bak.name)
        flash(_("settings.yaml restaurado da versão de {v}/{v2} {v3}:{v4}. A configuração anterior ficou em {bak}. Algumas opções só valem depois de reiniciar o serviço.", v=name[-15:-7][6:8], v2=name[-15:-7][4:6], v3=name[-6:-4], v4=name[-4:-2], bak=bak.name), "ok")
        return redirect(url_for("system_settings_page") + "#versoes")

    def _system_settings_view(open_id: str = "", preview: dict[str, Any] | None = None):
        fields = _schema()
        secs = _ss.sections(fields)
        raw = _raw_settings()
        mods = _ss.module_defaults()
        if preview:                                         # a seção da prévia mostra os valores digitados
            typed = dict(preview["keep"])
        view = []
        for sec in secs:
            rows = []
            for f in sec["fields"]:
                has, cur = _ss.get_path(raw, f.path)
                hd, dv = _ss.code_default(f.path, mods)
                dtxt = _ss.fmt(f, dv) if hd and dv is not None else ""
                etxt = _ss.fmt(f, f.example) if f.example is not None else ""
                if f.kind == "list":
                    dtxt, etxt = dtxt.replace("\n", ", "), etxt.replace("\n", ", ")
                if f.kind in ("bool", "choice"):
                    dtxt = {"true": _("sim"), "false": _("não")}.get(dtxt, dtxt)
                ph = (_("padrão: {dtxt}", dtxt=dtxt) if dtxt else _("padrão: vazio") if hd else
                      _("exemplo: {etxt}", etxt=etxt) if etxt else _("vazio"))
                value = _ss.fmt(f, cur) if has else ""
                if preview and sec["id"] == preview["sid"]:
                    value = typed.get(f.name, "")
                rows.append({"f": f, "value": value,
                             "set": has and cur not in (None, [], ""), "ph": ph,
                             "restart": f.path in _ss.RESTART})
            view.append({**sec, "rows": rows, "n_set": sum(1 for r in rows if r["set"])})
        return render_template("system_settings.html", secs=view, open_id=open_id, preview=preview,
                               own_pages=_ss.OWN_PAGES, settings_file=str(srv.settings_path),
                               backups=_settings_backups() if srv.is_admin() else [])

    def _ss_flow(val: Any) -> Any:
        """Listas curtas de números/palavras em uma linha ([a, b]); as outras em bloco."""
        if isinstance(val, list):
            from ruamel.yaml.comments import CommentedSeq
            seq = CommentedSeq(val)
            if all(isinstance(x, (int, float)) or (isinstance(x, str) and re.fullmatch(r"[\w.-]+", x))
                   for x in val) and len(val) <= 12:
                seq.fa.set_flow_style()
            return seq
        return val

    @app.route("/equipamentos/<name>/limites", methods=["GET", "POST"])
    def host_limits(name: str):
        """Limites dos módulos só para este equipamento (devices.yaml → <módulo>: {chave: valor})."""
        raw_devs = {str(x.get("name")): x for x in (srv.raw_inventory().get("devices") or []) if isinstance(x, dict)}
        if name not in raw_devs:
            abort(404)
        node = raw_devs[name]
        fields = _schema()
        s = srv.settings()
        mods = _ss.module_defaults()
        module = request.values.get("m", "") or next(
            (m for m in _ss.DEVICE_MODULES if isinstance(node.get(m), dict) and node.get(m)), "system")
        if module not in _ss.DEVICE_MODULES:
            abort(404)
        mfields = _ss.device_fields(fields, module)
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            sets: dict[str, Any] = {}
            unsets: list[str] = []
            try:
                for f in mfields:
                    has_new, new = _ss.parse_input(f, request.form.get(f.name, ""))
                    cur = (node.get(module) or {}) if isinstance(node.get(module), dict) else {}
                    if has_new and cur.get(f.key) != new:
                        sets[f.key] = new
                    elif not has_new and f.key in cur:
                        unsets.append(f.key)
            except ValueError as exc:
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("host_limits", name=name, m=module))
            if not sets and not unsets:
                flash(_("Nada mudou."), "ok")
                return redirect(url_for("host_limits", name=name, m=module))

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap
                for d in data.get("devices") or []:
                    if str(d.get("name")) != name:
                        continue
                    if not isinstance(d.get(module), dict):
                        d[module] = CommentedMap()
                    for k, v in sets.items():
                        d[module][k] = _ss_flow(v)
                    for k in unsets:
                        d[module].pop(k, None)
                    if not d[module]:
                        del d[module]
                    return
                raise ValueError(_("equipamento não encontrado"))
            try:
                srv.inv_edit(mutate)
            except Exception as exc:  # noqa: BLE001
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("host_limits", name=name, m=module))
            srv.audit("equipamento-limites", name, modulo=module,
                  alterado="; ".join(f"{k}={str(v)[:60]}" for k, v in sets.items())[:900],
                  global_=", ".join(unsets)[:600])
            flash(_("{v}: {n} limite(s) próprio(s) gravado(s)", v=name, n=len(sets))
                  + (_(", {n} voltaram ao valor global", n=len(unsets)) if unsets else "") + ".", "ok")
            return redirect(url_for("host_limits", name=name, m=module))
        cur = node.get(module) if isinstance(node.get(module), dict) else {}
        gl = ((s.get("modules") or {}).get(module) or {})
        rows = []
        for f in mfields:
            hd, dv = _ss.code_default(f.path, mods)
            gv = gl[f.key] if f.key in gl else dv if hd else None
            src = "settings.yaml" if f.key in gl else _("padrão") if hd else ""
            rows.append({"f": f, "value": _ss.fmt(f, cur[f.key]) if f.key in cur else "", "set": f.key in cur,
                         "ph": f"global: {_ss.show(f, gv)}" + (f" ({src})" if src else "")})
        counts = {m: len(node[m]) if isinstance(node.get(m), dict) else 0 for m in _ss.DEVICE_MODULES}
        group = str(node.get("group") or "")
        return render_template("host_limits.html", name=name, module=module, rows=rows, counts=counts,
                               modules=_ss.DEVICE_MODULES, group=group)

    @app.route("/desempenho", methods=["GET", "POST"])
    @srv.admin_required
    def performance_page():
        """Configurações → Desempenho: coletas simultâneas, threads do painel e processos dos Totais."""
        s = srv.settings()
        g, w = s.get("general") or {}, s.get("web") or {}
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            act = request.form.get("action", "gravar")
            if act == "ler":
                reps = srv._totals_reports()
                if request.form.get("limpar") == "1":
                    n = _totals.clear_cache()
                    srv.audit("totais-cache-limpo", f"{n} arquivo(s)")
                _totals.warm_start(reps, _totals.effective_workers(w.get("totals_workers")))
                flash(_("Leitura dos relatórios iniciada em segundo plano — acompanhe abaixo."), "ok")
                return redirect(url_for("performance_page"))
            vals: dict[str, int] = {}
            for key, lo, hi, label in (("workers", 1, 200, _("Coletas: conexões SSH simultâneas")),
                                       ("threads", 2, 64, _("Painel: threads")),
                                       ("totals_workers", 0, 64, _("Totais: processos"))):
                raw = request.form.get(key, "").strip()
                if not raw.isdigit() or not lo <= int(raw) <= hi:
                    flash(_("{label}: use um número de {lo} a {hi}.", label=label, lo=lo, hi=hi), "error")
                    return redirect(url_for("performance_page"))
                vals[key] = int(raw)

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap
                for sec in ("general", "web"):
                    if data.get(sec) is None:
                        data[sec] = CommentedMap()
                data["general"]["workers"] = vals["workers"]
                data["web"]["threads"] = vals["threads"]
                data["web"]["totals_workers"] = vals["totals_workers"]
            try:
                srv.settings_edit(mutate)
            except Exception as exc:  # noqa: BLE001
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("performance_page"))
            changed = {k: v for k, v in vals.items()
                       if v != {"workers": g.get("workers", 10), "threads": w.get("threads", 8),
                                "totals_workers": w.get("totals_workers", 0)}[k]}
            srv.audit("desempenho", "configuração gravada", **{k: str(v) for k, v in vals.items()})
            msg = _("Gravado.")
            if "threads" in changed:
                msg += _(" As threads do painel valem depois de reiniciar o serviço (sudo systemctl restart noc-toolkit-web).")
            flash(msg, "ok")
            return redirect(url_for("performance_page"))
        reps = srv._totals_reports()
        warm = _totals.warm_status()
        pend = len(_totals.pending(reps)) if not warm["running"] else None
        return render_template("performance.html", workers=g.get("workers", 10), threads=w.get("threads", 8),
                               totals_workers=w.get("totals_workers", 0), cpus=_totals.cpu_count(),
                               eff=_totals.effective_workers(w.get("totals_workers")), warm=warm,
                               total_reports=len(reps), pending=pend,
                               running_threads=app.config.get("NOC_THREADS"))

    @app.route("/identificacao", methods=["GET", "POST"])
    @srv.admin_required
    def identity_page():
        s = srv.settings()
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            want: dict[str, str | None] = {}
            org = request.form.get("organization", "").strip()
            dept = request.form.get("department", "").strip()
            for k, v in (("organization", org), ("department", dept)):
                if len(v) > 120 or any(c in v for c in "\r\n"):
                    flash(_("{k}: até 120 caracteres, sem quebra de linha.", k=k), "error")
                    return redirect(url_for("identity_page"))
                want[k] = v or None
            theme = request.form.get("color_theme", "")
            if theme:
                if theme not in COLOR_THEMES:
                    flash(_("Tema de cores inválido."), "error")
                    return redirect(url_for("identity_page"))
                cur_t = str((s.get("general") or {}).get("color_theme") or "padrao").lower()
                if theme != cur_t:
                    want["color_theme"] = None if theme == "padrao" else theme
                    want["brand_color"] = None             # o tema substitui a cor avulsa antiga
            if "tv_color_theme" in request.form:
                tvt = request.form.get("tv_color_theme", "")
                if tvt and tvt not in COLOR_THEMES:
                    flash(_("Tema do modo TV inválido."), "error")
                    return redirect(url_for("identity_page"))
                if tvt != str((s.get("general") or {}).get("tv_color_theme") or ""):
                    want["tv_color_theme"] = tvt or None
            for key, label, types, limit in (("logo", _("Logotipo"), LOGO_TYPES, LOGO_MAX_BYTES),
                                             ("logo_dark", _("Logotipo do modo escuro"), LOGO_TYPES, LOGO_MAX_BYTES),
                                             ("favicon", _("Ícone da aba"), FAVICON_TYPES, FAVICON_MAX_BYTES)):
                up = request.files.get(key)
                if up and up.filename:
                    ext = Path(up.filename).suffix.lower()
                    data = up.read()
                    if ext not in types:
                        flash(_("{label}: use {types}.", label=label, types=', '.join(t[1:].upper() for t in types)), "error")
                        return redirect(url_for("identity_page"))
                    if len(data) > limit:
                        flash(_("{label}: até {limit} KB.", label=label, limit=limit // 1024), "error")
                        return redirect(url_for("identity_page"))
                    for old in srv.settings_path.parent.glob(f"{key}.*"):     # troca de formato: não deixa sobra
                        if old.suffix.lower() in types and old.suffix.lower() != ext:
                            old.unlink(missing_ok=True)
                    dest = srv.settings_path.parent / f"{key}{ext}"
                    tmp = dest.with_name(f".{key}-upload{ext}")
                    tmp.write_bytes(data)
                    os.chmod(tmp, 0o644)
                    os.replace(tmp, dest)
                    want[key] = str(dest.relative_to(srv.root)) if dest.is_relative_to(srv.root) else str(dest)
                elif request.form.get(f"remove_{key}") == "1":
                    want[key] = None
            ch = srv.settings_edit(identity_mutator(want))
            srv.audit("identificacao", org, department=dept, logo="logo" in want, favicon="favicon" in want,
                  logo_escuro="logo_dark" in want,
                  tema=want.get("color_theme", "padrao") if "color_theme" in want else "")
            flash(_("Identificação gravada (vale para os próximos relatórios).") if ch else _("Nada a alterar."), "ok")
            return redirect(url_for("identity_page"))
        lp, fp, dp = logo_path(s), logo_path(s, "favicon"), logo_path(s, "logo_dark")
        dwarn = (logo_check(dp, "logo_dark") if dp.is_file() else _("{dp} não existe", dp=dp)) if dp else None
        warn = (logo_check(lp) if lp.is_file() else _("{lp} não existe", lp=lp)) if lp else None
        fwarn = (logo_check(fp, "favicon") if fp.is_file() else _("{fp} não existe", fp=fp)) if fp else None
        g_ = s.get("general") or {}
        return render_template("identity.html", org=g_.get("organization") or "",
                               dept=g_.get("department") or g_.get("report_header") or "", logo=lp, warn=warn,
                               favicon=fp, fwarn=fwarn, twarn=color_theme(s)[1], THEMES=COLOR_THEMES,
                               logo_dark=dp, dwarn=dwarn, THEME_CSS={k: theme_css(k, "panel") for k in COLOR_THEMES},
                               org_theme=color_theme(s)[0], tv_colors=tv_color_theme(s))
