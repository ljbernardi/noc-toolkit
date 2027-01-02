"""Equipamentos e tags: lista, cadastro, alteração em lote e importação."""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from typing import Any

from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for

from ...core.inventory import PLATFORMS, SERIES_ALIASES, InventoryError, normalize_tag
from ...core import i18n
from ...core.i18n import gettext as _
from ...core.yamledit import edit_inventory
from ..common import DEVICE_NAME_RE, FIELD_RE, HOST_RE
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core import jumphost as _jump
    from ...core import settings_schema as _ss

    @srv.share
    def inv_meta() -> dict[str, Any]:
        from ...core.overrides import CATALOG, LEVEL_LABEL
        raw = srv.raw_inventory()
        groups = sorted((raw.get("groups") or {}).keys())
        creds = sorted((srv.settings().get("credentials") or {}).keys())
        plats = list(PLATFORMS) + [p for p in SERIES_ALIASES if p not in PLATFORMS]
        tags = {str(t).lower() for x in (raw.get("devices") or []) if isinstance(x, dict)
                for t in ([x["tags"]] if isinstance(x.get("tags"), str) else (x.get("tags") or []))}
        for gv in (raw.get("groups") or {}).values():
            if isinstance(gv, dict):
                tags.update(str(t).lower() for t in ([gv["tags"]] if isinstance(gv.get("tags"), str)
                                                     else (gv.get("tags") or [])))
        counts: dict[str, int] = {}
        for d in srv.devices_safe()[0]:                       # tags efetivas: as do equipamento e as do grupo
            for t in {x.lower() for x in d.tags}:
                counts[t] = counts.get(t, 0) + 1
        tags = sorted({t for t in tags if t} | set(counts))
        squash: dict[str, list[str]] = {}                 # regiao-sul, regiao_sul e regiaosul: a mesma tag?
        for t in tags:
            squash.setdefault(re.sub(r"[^a-z0-9]", "", t), []).append(t)
        similar = {t: [o for o in squash[re.sub(r"[^a-z0-9]", "", t)] if o != t] for t in tags}
        return {"groups": groups, "credentials": creds, "platforms": plats, "catalog": i18n.lazy_dict(CATALOG),
                "levels": i18n.lazy_dict(LEVEL_LABEL), "tags": tags, "tag_counts": counts,
                "tag_similar": {t: v for t, v in similar.items() if v},
                "jump_hosts": sorted((srv.settings().get("jump_hosts") or {}).keys())}

    @app.get("/equipamentos")
    def hosts():
        devs, inv_err = srv.devices_safe()
        q = request.args.get("q", "").strip().lower()
        tag = request.args.get("tag", "").strip().lower()
        want = {t.strip() for t in re.split(r"[,;]+", tag) if t.strip()}       # várias tags: qualquer uma (OU)
        adm = srv.is_admin()            # perfil de credencial e jump host: só quem tem acesso total (busca e colunas)
        rows = [d for d in devs if (not q or q in " ".join([d.name, d.host, d.platform, d.site, d.role,
                                                              *((d.credential, d.jump_host) if adm else ()),
                                                              *d.tags]).lower())
                and (not want or want & {t.lower() for t in d.tags})]
        raw = {str(x.get("name")): x for x in (srv.raw_inventory().get("devices") or []) if isinstance(x, dict)}
        rows, P = srv.paginate(rows, _("equipamento(s)"))
        return render_template("hosts.html", rows=rows, P=P, total=len(devs), q=q, tag=tag, inv_err=inv_err, raw=raw,
                               meta=inv_meta(), inv_path=srv.inventory_path)

    def _device_form() -> dict[str, Any]:
        f = request.form
        name = f.get("name", "").strip()
        host = f.get("host", "").strip()
        if not DEVICE_NAME_RE.match(name):
            raise ValueError(_("nome: letras, números, ponto, -, _ ou : (até 64)"))
        if not HOST_RE.match(host):
            raise ValueError(_("host: IP ou nome DNS válido"))
        plat = f.get("platform", "").strip()
        if plat not in PLATFORMS and plat not in SERIES_ALIASES:
            raise ValueError(_("plataforma inválida"))
        port = f.get("port", "").strip() or "22"
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError(_("porta inválida"))
        out: dict[str, Any] = {"name": name, "host": host, "platform": plat, "port": int(port)}
        for k in ("group", "site", "role", "credential", "series", "jump_host"):
            v = f.get(k, "").strip()
            if v and not FIELD_RE.match(v):
                raise ValueError(_("{k}: caracteres inválidos", k=k))
            out[k] = v
        if out["jump_host"] and out["jump_host"] not in ("direto",) \
                and out["jump_host"] not in (srv.settings().get("jump_hosts") or {}):
            raise ValueError(_("jump host '{jump_host}' não existe (Configurações → Jump hosts)", jump_host=out['jump_host']))
        ov: dict[str, str] = {}
        from ...core.overrides import LEVELS
        for k, lv in zip(f.getlist("ov_key"), f.getlist("ov_level")):
            k = k.strip()
            if not k or not lv:
                continue
            if not re.fullmatch(r"[\w .:/@\-]{1,64}", k) or lv not in LEVELS:
                raise ValueError(_("ajuste de criticidade inválido: {k}", k=k))
            ov[k] = lv
        out["overrides"] = ov
        tags = []
        for t in re.split(r"[,;]+", f.get("tags", "")):
            n = normalize_tag(t)
            if n and n not in tags:
                tags.append(n)
        out["tags"] = tags
        return out

    def _apply_device(node, form: dict[str, Any], defaults_port: int = 22) -> None:
        from ruamel.yaml.comments import CommentedSeq
        node["name"] = form["name"]
        node["host"] = form["host"]
        node["platform"] = form["platform"]
        if form["port"] != defaults_port or "port" in node:
            node["port"] = form["port"]
        for k in ("group", "site", "role", "credential", "series", "jump_host"):
            if form.get(k):
                node[k] = form[k]
            elif k in node:
                del node[k]
        if form["tags"]:
            seq = CommentedSeq(form["tags"])
            seq.fa.set_flow_style()
            node["tags"] = seq
        elif "tags" in node:
            del node["tags"]
        if form.get("overrides"):
            from ruamel.yaml.comments import CommentedMap
            node["severity_overrides"] = CommentedMap(sorted(form["overrides"].items()))
        elif "severity_overrides" in node:
            del node["severity_overrides"]

    @app.route("/equipamentos/novo", methods=["GET", "POST"])
    @app.route("/equipamentos/<name>/editar", methods=["GET", "POST"])
    def host_form(name: str | None = None):
        raw = {str(x.get("name")): x for x in (srv.raw_inventory().get("devices") or []) if isinstance(x, dict)}
        if name is not None and name not in raw:
            abort(404)
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            try:
                form = _device_form()
            except ValueError as exc:
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return render_template("host_form.html", name=name, d=request.form, meta=inv_meta(),
                                       ov=dict(zip(request.form.getlist("ov_key"), request.form.getlist("ov_level")))), 400

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap, CommentedSeq
                if data.get("devices") is None:
                    data["devices"] = CommentedSeq()
                if form["group"] and form["group"] not in (data.get("groups") or {}):
                    raise InventoryError(_("grupo '{group}' não existe no inventário", group=form['group']))
                devs = data["devices"]
                names = {str(d.get("name")).lower(): d for d in devs if isinstance(d, dict)}
                if form["name"].lower() in names and (name is None or form["name"].lower() != name.lower()):
                    raise InventoryError(_("já existe um equipamento '{form}'", form=form['name']))
                dport = int((data.get("defaults") or {}).get("port", 22) or 22)
                if name is None:
                    node = CommentedMap()
                    devs.append(node)
                else:
                    node = names[name.lower()]
                _apply_device(node, form, dport)
                return form["name"]

            try:
                srv.inv_edit(mutate)
            except (InventoryError, ValueError) as exc:
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return render_template("host_form.html", name=name, d=request.form, meta=inv_meta(),
                                       ov=dict(zip(request.form.getlist("ov_key"), request.form.getlist("ov_level")))), 400
            srv.audit("equipamento-" + ("novo" if name is None else "editado"), form["name"])
            flash(_("Equipamento {form} gravado.", form=form['name']), "ok")
            return redirect(url_for("hosts", q=form["name"]))
        d = dict(raw.get(name, {})) if name else {"port": 22}
        if isinstance(d.get("tags"), list):
            d["tags"] = ", ".join(map(str, d["tags"]))
        ov = d.get("severity_overrides") if isinstance(d.get("severity_overrides"), dict) else {}
        lim = sum(len(d[m]) for m in _ss.DEVICE_MODULES if isinstance(d.get(m), dict)) if name else 0
        return render_template("host_form.html", name=name, d=d, meta=inv_meta(), ov=dict(ov), lim_count=lim)

    @app.post("/equipamentos/lote")
    @srv.admin_required
    def hosts_bulk():
        sel = [s for s in request.form.getlist("sel") if s]
        action = request.form.get("action", "")
        value = request.form.get("value", "").strip()
        if not sel:
            flash(_("Selecione pelo menos um equipamento."), "error")
            return redirect(url_for("hosts"))
        tagset: list[str] = []
        if action in ("add_tag", "remove_tag"):
            for t in re.split(r"[,;]+", value):
                n_ = normalize_tag(t)
                if n_ and n_ not in tagset:
                    tagset.append(n_)
            if not tagset:
                flash(_("Informe a tag."), "error")
                return redirect(url_for("hosts"))
        if action == "set_credential" and value not in (srv.settings().get("credentials") or {}):
            flash(_("Perfil de credencial inexistente."), "error")
            return redirect(url_for("hosts"))
        if action == "set_jump":
            value = request.form.get("jump_value", "").strip()
            if value and value != "direto" and value not in (srv.settings().get("jump_hosts") or {}):
                flash(_("Jump host inexistente."), "error")
                return redirect(url_for("hosts"))
        wanted = {s.lower() for s in sel}

        def mutate(data):
            from ruamel.yaml.comments import CommentedSeq
            devs = data.get("devices") or []
            n = 0
            for d in list(devs):
                if not isinstance(d, dict) or str(d.get("name", "")).lower() not in wanted:
                    continue
                n += 1
                if action == "delete":
                    devs.remove(d)
                elif action == "set_credential":
                    d["credential"] = value
                elif action == "set_jump":
                    if value:                  # "direto" grava explicitamente (anula o de defaults/grupo)
                        d["jump_host"] = value
                    elif "jump_host" in d:
                        del d["jump_host"]
                else:
                    cur = [str(t) for t in (d.get("tags") or [])] if not isinstance(d.get("tags"), str) \
                        else [d["tags"]]
                    if action == "add_tag":
                        cur += [t for t in tagset if t not in [c.lower() for c in cur]]
                    else:
                        cur = [c for c in cur if c.lower() not in tagset]
                    if cur:
                        seq = CommentedSeq(cur)
                        seq.fa.set_flow_style()
                        d["tags"] = seq
                    elif "tags" in d:
                        del d["tags"]
            return n

        if action not in ("add_tag", "remove_tag", "set_credential", "set_jump", "delete"):
            abort(400)
        try:
            n = srv.inv_edit(mutate)
        except (InventoryError, ValueError) as exc:
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("hosts"))
        srv.audit("equipamentos-lote", ",".join(sel)[:500], acao=action, valor=value)
        tl = ", ".join(tagset)
        labels = {"add_tag": _("tag(s) {tl} adicionada(s)", tl=tl), "remove_tag": _("tag(s) {tl} removida(s)", tl=tl),
                  "set_credential": _("credencial {value} aplicada", value=value), "delete": _("apagados"),
                  "set_jump": (_("jump host {value} vinculado", value=value) if value and value != "direto" else
                               _("acesso direto (sem jump host)") if value else _("jump host removido (vale o do grupo/padrão)"))}
        flash(_("{n} equipamento(s): {action}. (tags herdadas do grupo continuam valendo)", n=n, action=labels[action]), "ok")
        return redirect(url_for("hosts"))

    @app.post("/equipamentos/<name>/apagar")
    @srv.admin_required
    def host_delete(name: str):
        def mutate(data):
            devs = data.get("devices") or []
            for d in list(devs):
                if isinstance(d, dict) and str(d.get("name")) == name:
                    devs.remove(d)
                    return True
            return False
        if srv.inv_edit(mutate):
            srv.audit("equipamento-apagado", name)
            flash(_("Equipamento {v} apagado (há backup do devices.yaml).", v=name), "ok")
        return redirect(url_for("hosts"))

    @app.get("/equipamentos/modelo/<kind>")
    def hosts_template(kind: str):
        """Modelos de importação (TXT e CSV) para baixar."""
        src = {"txt": srv.root / "inventory" / "devices.example.txt", "csv": srv.root / "inventory" / "devices.example.csv"}
        if kind not in src:
            abort(404)
        f = src[kind]
        if not f.is_file():
            f = Path(__file__).resolve().parents[3] / "inventory" / f.name
        if not f.is_file():
            abort(404, _("modelo não encontrado na instalação (inventory/devices.example.*)"))
        return send_file(f, mimetype="text/csv" if kind == "csv" else "text/plain", as_attachment=True,
                         download_name=f"modelo-equipamentos.{kind}", max_age=0)

    @app.route("/equipamentos/importar", methods=["GET", "POST"])
    def hosts_import():
        if request.method == "POST":
            if not srv.is_admin():
                abort(403)
            from ...core.inventory_import import (COLUMN_LABELS, ImportFileError, apply_entries, apply_tag_map,
                                                 decode_upload, new_tags, parse_tag_map, parse_txt, suggest_columns)
            imp_dir = srv.state_dir / "web_import"
            imp_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(imp_dir, 0o700)
            up = request.files.get("file")
            token = request.form.get("token", "")
            if up and up.filename:
                data = up.read()
                try:
                    text = decode_upload(data, up.filename)
                except ImportFileError as exc:
                    flash(_("Arquivo não aceito: {exc}.", exc=exc), "error")
                    return redirect(url_for("hosts_import"))
                token = secrets.token_hex(16)
                fd = os.open(imp_dir / f"{token}.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                fname = up.filename
            elif re.fullmatch(r"[0-9a-f]{32}", token) and (imp_dir / f"{token}.txt").is_file():
                text = (imp_dir / f"{token}.txt").read_text(encoding="utf-8")
                fname = request.form.get("fname", "")[:200]
            else:
                flash(_("Escolha o arquivo TXT, CSV ou XLSX."), "error")
                return redirect(url_for("hosts_import"))
            sug = suggest_columns(text)
            jump_names = sorted((srv.settings().get("jump_hosts") or {}).keys())
            jump_bad = _jump.chain_errors(srv.settings())
            def_jump = request.form.get("jump_default", "").strip().lower()
            if def_jump and def_jump != "direto" and def_jump not in jump_names:
                flash(_("Jump host '{def_jump}' não existe — importação sem jump host padrão.", def_jump=def_jump), "error")
                def_jump = ""
            cols = request.form.getlist("col")
            mapped = bool(cols) and len(cols) == sug["ncols"]
            has_header = request.form.get("has_header") == "1" if mapped else sug["header"]
            try:
                res = parse_txt(text, columns=cols if mapped else None, skip_header=has_header if mapped else None,
                                jump_hosts=jump_names, default_jump=def_jump, jump_problems=jump_bad)
            except ImportFileError as exc:
                if mapped:
                    flash(f"{exc}.", "error")
                    res = parse_txt(text, jump_hosts=jump_names, default_jump=def_jump, jump_problems=jump_bad)
                    mapped = False
                else:
                    flash(_("Arquivo não aceito: {exc}.", exc=exc), "error")
                    return redirect(url_for("hosts_import"))
            except Exception as exc:  # noqa: BLE001
                flash(_("Arquivo não aceito: {exc}.", exc=exc), "error")
                return redirect(url_for("hosts_import"))
            order = cols if mapped else (res.order if res.header else sug["order"])
            try:
                import yaml as _yaml
                from ...core.inventory_import import inventory_tags
                existing = inventory_tags(_yaml.safe_load(srv.inventory_path.read_text(encoding="utf-8")) or {}) \
                    if srv.inventory_path.exists() else set()
            except Exception:  # noqa: BLE001
                existing = set()
            try:
                tagmap = parse_tag_map(request.form.getlist("tagmap"))
            except ImportFileError as exc:
                flash(f"{exc}.", "error")
                tagmap = {}
            bad = [f"{a} → {b}" for a, b in tagmap.items() if b not in existing]
            if bad:                                   # só troca por tag que já existe no inventário
                flash(_("Troca ignorada (a tag de destino não existe no inventário): {bad}.", bad=', '.join(bad)), "error")
                tagmap = {a: b for a, b in tagmap.items() if b in existing}
            tag_used = apply_tag_map(res.entries, tagmap)
            only_new = request.form.get("only_new") == "1"
            replace = request.form.get("replace_tags") == "1"
            preview = request.form.get("apply") != "1"
            if preview:
                rep, _unused, _unused = edit_inventory(srv.inventory_path, lambda d: apply_entries(d, res.entries, only_new, replace),
                                           dry_run=True) if srv.inventory_path.exists() else (None, None, None)
                return render_template("import.html", tagmap=tagmap, tag_used=tag_used, res=res, rep=rep, only_new=only_new, replace=replace,
                                       jump_names=jump_names, def_jump=def_jump,
                                       preview=True, token=token, fname=fname, sug=sug,
                                       order=(order + [""] * sug["ncols"])[:sug["ncols"]], labels=COLUMN_LABELS,
                                       has_header=has_header, mapped=mapped,
                                       newtags=new_tags(res.entries, existing))
            try:
                rep = srv.inv_edit(lambda d: apply_entries(d, res.entries, only_new, replace))
            except (InventoryError, ValueError) as exc:
                flash(_("Não importado: {exc}.", exc=exc), "error")
                return redirect(url_for("hosts_import"))
            (imp_dir / f"{token}.txt").unlink(missing_ok=True)
            srv.audit("importacao", fname, added=len(rep.added), updated=len(rep.updated),
                  colunas=",".join(COLUMN_LABELS.get(c, c) for c in order) if mapped else "detectadas",
                  **({"jump_host": def_jump} if def_jump else {}),
                  **({"tags_trocadas": ", ".join(f"{a}->{b}" for a, b in tagmap.items())} if tagmap else {}))
            flash(_("Importado: {n} novo(s), {n2} atualizado(s), {n3} sem mudança.", n=len(rep.added), n2=len(rep.updated), n3=len(rep.unchanged)), "ok")
            names = [*rep.added, *[n for n, _unused in rep.updated]]
            jid = srv.start_hostkeys(names, _("importação")) if names else None
            if jid:
                flash(_("Buscando as host keys SSH dos equipamentos importados (grava as novas e alerta se alguma mudou) — acompanhe em Coletas."), "ok")
                return redirect(url_for("run_view", jid=jid))
            return redirect(url_for("hosts"))
        return render_template("import.html", preview=False,
                               jump_names=sorted((srv.settings().get("jump_hosts") or {}).keys()), def_jump="")

    # ------------------------------------------------------------------ tags
    @app.get("/tags")
    def tags():
        devs, inv_err = srv.devices_safe()
        count: dict[str, int] = {}
        for d in devs:
            for t in d.tags:
                count[t.lower()] = count.get(t.lower(), 0) + 1
        similar: dict[str, list[str]] = {}
        for t in count:
            similar.setdefault(normalize_tag(t), []).append(t)
        dupes = {k: v for k, v in similar.items() if len(v) > 1}
        return render_template("tags.html", count=sorted(count.items()), dupes=dupes, inv_err=inv_err,
                               untagged=sum(1 for d in devs if not d.tags))

    @app.post("/tags/<action>")
    @srv.admin_required
    def tags_action(action: str):
        from ...core.inventory_import import fix_tags, rename_tag
        old = request.form.get("old", "").strip()
        new = request.form.get("new", "").strip()
        if action == "renomear":
            if not old or not normalize_tag(new):
                flash(_("Informe a tag atual e a nova."), "error")
                return redirect(url_for("tags"))
            ch = srv.inv_edit(lambda d: rename_tag(d, old, normalize_tag(new)))
        elif action == "remover":
            if not old:
                abort(400)
            ch = srv.inv_edit(lambda d: rename_tag(d, old, None))
        elif action == "corrigir":
            ch = srv.inv_edit(lambda d: fix_tags(d, normalize=True))
        else:
            abort(404)
        srv.audit("tags-" + action, old, new=new)
        flash(_("{n} lugar(es) alterado(s) no inventário.", n=len(ch)), "ok")
        return redirect(url_for("tags"))
