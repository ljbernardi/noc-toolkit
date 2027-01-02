"""Verificações de SSH em segundo plano: falhas de autenticação e equipamentos que ainda usam SHA-1."""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from ..common import DEVICE_NAME_RE
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core.authfail import AuthFailures


    @srv.share
    def _authfails() -> AuthFailures:
        return AuthFailures(srv.state_dir, (srv.settings().get("general") or {}).get("state_group"))

    # "Testar todos" roda fora da requisição: um login de cada vez passa fácil do limite do nginx (120 s).
    # Um por vez de propósito: cada teste fecha as sessões com os jump hosts ao terminar.
    _af_lock = threading.Lock()
    _af_scan: dict[str, Any] = {"running": False, "done": 0, "total": 0, "last": None}

    _sha1_lock = threading.Lock()
    _sha1_scan: dict[str, Any] = {"running": False, "done": 0, "total": 0, "last": None}

    def _ssh_rows() -> dict[str, Any]:
        from ...core.sshlegacy import SshAlgos
        data = SshAlgos(srv.state_dir).load()
        devs, _unused = srv.devices_safe()
        raw = {str(x.get("name")): x for x in (srv.raw_inventory().get("devices") or []) if isinstance(x, dict)}
        glob = bool((srv.settings().get("ssh") or {}).get("legacy_algorithms", True))
        rows, modern = [], 0
        for d in devs:
            e = data.get(d.name)
            if not e:
                continue
            eff = d.vars.get("legacy_ssh")
            if e.get("legacy"):
                rows.append({"name": d.name, **e, "legacy_dev": raw.get(d.name, {}).get("legacy_ssh"),
                             "legacy_eff": glob if eff is None else bool(eff), "from_group": eff is not None and
                             "legacy_ssh" not in raw.get(d.name, {})})
            else:
                modern += 1
        rows.sort(key=lambda r: (r.get("legacy_dev") is True, r["name"]))
        return {"rows": rows, "modern": modern, "seen": len([d for d in devs if d.name in data]),
                "total": len(devs), "glob": glob, "missing": [r["name"] for r in rows if not r.get("legacy_dev")
                                                               and not r.get("from_group")]}

    @app.route("/equipamentos/ssh-sha1", methods=["GET", "POST"])
    @srv.admin_required
    def ssh_sha1_page():
        """Equipamentos que ainda negociam SSH com SHA-1, para liberar o legado só neles (legacy_ssh: true)."""
        if request.method == "POST":
            action = request.form.get("action", "")
            names = [n for n in request.form.getlist("name") if DEVICE_NAME_RE.match(n)][:2000]
            if action in ("liberar", "remover"):
                if not names:
                    flash(_("Marque ao menos um equipamento."), "error")
                    return redirect(url_for("ssh_sha1_page"))
                want = set(names)

                def mutate(data):
                    n = 0
                    for d in data.get("devices") or []:
                        if str(d.get("name")) in want:
                            if action == "liberar":
                                d["legacy_ssh"] = True
                            elif "legacy_ssh" in d:
                                del d["legacy_ssh"]
                            n += 1
                    return n
                srv.inv_edit(mutate)
                srv.audit("ssh-sha1-" + action, f"{len(names)} equipamento(s)", equipamentos=",".join(names)[:500])
                flash((_("SHA-1 liberado (legacy_ssh: true) em ") if action == "liberar" else
                       _("Exceção legacy_ssh removida de ")) + _("{n} equipamento(s).", n=len(names)), "ok")
                return redirect(url_for("ssh_sha1_page"))
            if action == "verificar":
                devs, _unused = srv.devices_safe()
                if not devs:
                    flash(_("Nenhum equipamento no inventário."), "error")
                    return redirect(url_for("ssh_sha1_page"))
                if not _sha1_lock.acquire(blocking=False):
                    flash(_("Já há uma verificação rodando."), "error")
                    return redirect(url_for("ssh_sha1_page"))
                s, who, ip = srv.settings(), g.user["name"], request.remote_addr or ""
                workers = int((s.get("general") or {}).get("workers") or 10)
                _sha1_scan.update(running=True, done=0, total=len(devs),
                                  started=datetime.now().isoformat(timespec="seconds"))

                def prog(n: int, total: int) -> None:
                    _sha1_scan["done"] = n

                def job() -> None:
                    from ...core import audit as _audit
                    from ...core import sshlegacy
                    try:
                        res = sshlegacy.scan(devs, s, workers=workers, progress=prog, state_dir=srv.state_dir)
                        _sha1_scan["last"] = {"when": datetime.now().isoformat(timespec="seconds"),
                                              "sha1": len(res["sha1"]), "atual": len(res["atual"]),
                                              "erro": {n: res["results"][n]["error"] for n in res["erro"]}}
                        _audit.write(srv.log_dir, who, ip, "ssh-sha1-verificacao", f"{len(devs)} equipamento(s)",
                                     sha1=len(res["sha1"]), atual=len(res["atual"]), erro=len(res["erro"]))
                    except Exception as exc:  # noqa: BLE001 — aparece na página
                        _sha1_scan["last"] = {"when": datetime.now().isoformat(timespec="seconds"),
                                              "falha": str(exc)[:300]}
                    finally:
                        _sha1_scan["running"] = False
                        _sha1_lock.release()
                th = threading.Thread(target=job, name="noc-ssh-sha1", daemon=True)
                th.start()
                th.join(timeout=8.0)
                if th.is_alive():
                    flash(_("Verificação iniciada em {n} equipamento(s) (só a troca de chaves SSH, sem login). A página atualiza sozinha até terminar.", n=len(devs)), "ok")
                return redirect(url_for("ssh_sha1_page"))
            if action in ("desligar-global", "ligar-global"):
                st = _ssh_rows()
                if action == "desligar-global" and st["missing"] and request.form.get("forcar") != "1":
                    flash(_("{n} equipamento(s) ainda negociam SHA-1 sem a exceção legacy_ssh: {missing}{v}. Libere neles primeiro (senão deixam de conectar) ou confirme marcando 'desligar mesmo assim'.", n=len(st['missing']), missing=', '.join(st['missing'][:10]), v='…' if len(st['missing']) > 10 else ''), "error")
                    return redirect(url_for("ssh_sha1_page"))
                val = action == "ligar-global"

                def mutate_s(data):
                    from ruamel.yaml.comments import CommentedMap
                    if data.get("ssh") is None:
                        data["ssh"] = CommentedMap()
                    data["ssh"]["legacy_algorithms"] = val
                srv.settings_edit(mutate_s, origin="Equipamentos → SSH com SHA-1")
                srv.audit("ssh-sha1-global", "ligado" if val else "desligado")
                flash(_("SHA-1 ") + (_("liberado para todos os equipamentos (ssh.legacy_algorithms: true).") if val else
                                  _("desligado; continua só nos equipamentos com legacy_ssh: true.")), "ok")
                return redirect(url_for("ssh_sha1_page"))
            abort(400)
        st = _ssh_rows()
        page, P = srv.paginate(st["rows"], _("equipamento(s)"))
        return render_template("ssh_sha1.html", rows=page, P=P, **{k: v for k, v in st.items() if k != "rows"},
                               nlegacy=len(st["rows"]), scan=dict(_sha1_scan))

    @app.get("/equipamentos/falhas-autenticacao")
    def auth_failures_page():
        """Equipamentos em que o login SSH falhou (um por equipamento; sai da lista quando o login passa).

        Só leitura (GET não grava): quem saiu do inventário só some da tela; o arquivo é limpo pelo "Testar"
        (acesso total). Perfil de credencial e jump host aparecem só para quem tem acesso total."""
        st = _authfails()
        items = st.load()
        devs, _unused = srv.devices_safe()
        by = {d.name: d for d in devs}
        if devs:                                # saiu do inventário: fora da tela
            items = {k: v for k, v in items.items() if k in by}
        adm = srv.is_admin()
        rows = []
        for name, e in sorted(items.items(), key=lambda kv: kv[1].get("last", ""), reverse=True):
            d = by.get(name)
            row = {"name": name, **e, "credential_now": d.credential if d else e.get("credential", ""),
                   "jump_now": d.jump_host if d else e.get("jump_host", "")}
            if not adm:
                for k in ("credential", "credential_now", "jump_host", "jump_now"):
                    row[k] = ""
            rows.append(row)
        page, P = srv.paginate(rows, _("equipamento(s)"))
        return render_template("auth_failures.html", rows=page, P=P, total=len(rows), scan=dict(_af_scan))

    def _af_test(name: str, st: AuthFailures, s: dict[str, Any], who: str, ip: str) -> dict[str, Any] | None:
        """Testa um equipamento da lista. Não usa a requisição (g, request): também roda em segundo plano."""
        from ...core import audit as _audit
        devs, _unused = srv.devices_safe()
        dev = next((d for d in devs if d.name == name), None)
        if dev is None:
            st.remove(name)
            return None
        res = srv._login_test(dev, dev.credential or "default", s)
        now = datetime.now().isoformat(timespec="seconds")
        if res["ok"]:
            st.remove(name)
        else:
            with st.edit() as cur:
                if name in cur:
                    cur[name]["test"] = {"when": now, "by": who, "message": res["steps"][-1][1][:300]}
        _audit.write(srv.log_dir, who, ip, "falha-autenticacao-teste", name, perfil=dev.credential or "default",
                     resultado="ok" if res["ok"] else "falha",
                     motivo="" if res["ok"] else res["steps"][-1][1][:200])
        return res

    @app.post("/equipamentos/falhas-autenticacao/testar")
    @srv.admin_required
    def auth_failures_test():
        s = srv.settings()
        st = _authfails()
        devs, _unused = srv.devices_safe()
        if devs:                                # limpa quem saiu do inventário (a tela só esconde)
            gone = [n for n in st.load() if n not in {d.name for d in devs}]
            if gone:
                with st.edit() as cur:
                    for n in gone:
                        cur.pop(n, None)
        every = request.form.get("all") == "1"
        listed = st.load()
        names = [n for n in (list(listed) if every else [request.form.get("name", "")]) if n in listed]
        if not names:
            flash(_("Equipamento não está na lista."), "error")
            return redirect(url_for("auth_failures_page"))
        if not _af_lock.acquire(blocking=False):
            flash(_("Já há um teste de autenticação rodando. Aguarde terminar."), "error")
            return redirect(url_for("auth_failures_page"))
        who, ip, lang = g.user["name"], request.remote_addr or "", i18n.get()
        if not every:
            n = names[0]
            try:
                res = _af_test(n, st, s, who, ip)
            finally:
                _af_lock.release()
            if res and res["ok"]:
                flash(_("{n}: login aceito com o perfil {profile} ({method}) — saiu da lista.", n=n, profile=res['profile'], method=res.get('method', '')),
                      "ok")
            elif res:
                flash(_("{n}: continua falhando — {steps}", n=n, steps=res['steps'][-1][1]), "error")
            return redirect(url_for("auth_failures_page"))

        def job() -> None:
            ok: list[str] = []
            fail: list[str] = []
            last: dict[str, Any] = {"by": who, "ok": ok, "fail": fail}
            try:
                i18n.set_lang(lang)             # thread nova: sem isto as mensagens sairiam no idioma do sistema
                for i, n in enumerate(names):
                    if n in st.load():          # uma coleta pode ter tirado da lista enquanto os outros eram testados
                        res = _af_test(n, st, s, who, ip)
                        if res is not None:
                            (ok if res["ok"] else fail).append(n)
                    _af_scan["done"] = i + 1
            except Exception as exc:  # noqa: BLE001 — aparece na página
                last["falha"] = str(exc)[:300]
            finally:
                last["when"] = datetime.now().isoformat(timespec="seconds")
                _af_scan.update(running=False, last=last)
                _af_lock.release()
        _af_scan.update(running=True, done=0, total=len(names))
        th = threading.Thread(target=job, name="noc-falhas-auth", daemon=True)
        try:
            th.start()
        except RuntimeError:                    # sem thread disponível: não deixa a tela presa em "em andamento"
            _af_scan["running"] = False
            _af_lock.release()
            raise
        th.join(timeout=8.0)                    # lista curta: o resultado já sai na volta; senão, segue em 2º plano
        return redirect(url_for("auth_failures_page"))
