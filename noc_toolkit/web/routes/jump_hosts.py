"""Jump hosts (gateway SSH): cadastro, teste e confiança na chave."""
from __future__ import annotations

from typing import Any

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for

from ...core.i18n import gettext as _
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core import jumphost as _jump


    def _jump_rows() -> list[dict[str, Any]]:
        s = srv.settings()
        devs, _unused = srv.devices_safe()
        rows = []
        for name, sp in sorted(_jump.specs(s).items()):
            rows.append({"name": name, "host": sp.host, "port": sp.port, "credential": sp.credential,
                         "learn": sp.learn_host_keys, "description": sp.description, "via": sp.via,
                         "path": _jump.chain_text(name, s), "path_ok": not _jump.chain_text(name, s).startswith("("),
                         "hops": len(_jump.chain_text(name, s).split(" → ")),
                         "feeds": _jump.users_of(name, s),
                         "used": sum(1 for d in devs if d.jump_host == name),
                         "auth": _("chave") if ((s.get("credentials") or {}).get(sp.credential) or {}).get("key_file")
                         else _("senha"), "cred_issue": srv._profile_issue(sp.credential, s),
                         "cred_ok": sp.credential in (s.get("credentials") or {})})
        return rows

    def _jump_form() -> dict[str, Any]:
        f = request.form
        name = f.get("name", "").strip().lower()
        host = f.get("host", "").strip()
        port = f.get("port", "22").strip() or "22"
        cred = f.get("credential", "").strip()
        if not _jump.NAME_RE.match(name):
            raise ValueError(_("nome: minúsculas, números, - ou _ (até 32)"))
        if not _jump.HOST_RE.match(host):
            raise ValueError(_("host: IP ou nome DNS válido"))
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError(_("porta inválida"))
        if cred not in (srv.settings().get("credentials") or {}):
            raise ValueError(_("escolha um perfil de credencial (Configurações → Credenciais)"))
        desc = " ".join(f.get("description", "").split())[:120]
        via = f.get("via", "").strip()
        if via:
            s = srv.settings()
            sp = _jump.specs(s)
            if via not in sp:
                raise ValueError(_("o jump host anterior '{via}' não existe", via=via))
            if via == name or via == f.get("old", ""):
                raise ValueError(_("o jump host não pode passar por ele mesmo"))
            # cadeia simulada com a alteração: laço ou mais de MAX_HOPS são recusados antes de gravar
            sim = {k: v for k, v in sp.items() if k != f.get("old", "")}
            sim[name] = _jump.JumpSpec(name, host, int(port), cred, via=via)
            for k, v in list(sim.items()):
                if v.via == f.get("old", "") and f.get("old", ""):
                    sim[k] = _jump.JumpSpec(v.name, v.host, v.port, v.credential, via=name)
            try:
                for k in sim:
                    _jump.chain(k, s, sim)
            except _jump.JumpHostError as exc:
                raise ValueError(str(exc)) from None
        return {"name": name, "host": host, "port": int(port), "credential": cred,
                "learn_host_keys": f.get("learn_host_keys") == "1", "description": desc, "via": via}

    @app.get("/jump-hosts")
    @srv.admin_required
    def jump_hosts():
        return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(), creds=sorted((srv.settings().get("credentials") or {})),
                               test=None, strict=(srv.settings().get("ssh") or {}).get("strict_host_key_checking", True))

    @app.post("/jump-hosts/gravar")
    @srv.admin_required
    def jump_save():
        old = request.form.get("old", "")
        try:
            jf = _jump_form()
        except ValueError as exc:
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("jump_hosts"))

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("jump_hosts") is None:
                data["jump_hosts"] = CommentedMap()
            jh = data["jump_hosts"]
            if jf["name"] in jh and jf["name"] != old:
                raise ValueError(_("já existe o jump host '{jf}'", jf=jf['name']))
            node = CommentedMap([("host", jf["host"]), ("port", jf["port"]), ("credential", jf["credential"]),
                                 ("learn_host_keys", jf["learn_host_keys"])])
            if jf["via"]:
                node["via"] = jf["via"]
            if jf["description"]:
                node["description"] = jf["description"]
            if old and old in jh and old != jf["name"]:
                del jh[old]
                for other in jh.values():                  # renomeado: quem passava por ele segue passando
                    if isinstance(other, dict) and other.get("via") == old:
                        other["via"] = jf["name"]
            jh[jf["name"]] = node
        if old and old != jf["name"]:
            devs, _unused = srv.devices_safe()
            if any(d.jump_host == old for d in devs):
                flash(_("O jump host {old} está em uso: troque nos equipamentos antes de renomear.", old=old), "error")
                return redirect(url_for("jump_hosts"))
        try:
            srv.settings_edit(mutate)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("jump_hosts"))
        srv.audit("jump-host-" + ("editado" if old else "novo"), jf["name"], host=f"{jf['host']}:{jf['port']}",
              credencial=jf["credential"], aprende_chaves=jf["learn_host_keys"], via=jf["via"] or "-")
        flash(_("Jump host {jf} gravado.", jf=jf['name']), "ok")
        return redirect(url_for("jump_hosts"))

    @app.post("/jump-hosts/<name>/apagar")
    @srv.admin_required
    def jump_delete(name: str):
        devs, _unused = srv.devices_safe()
        used = [d.name for d in devs if d.jump_host == name]
        if used:
            flash(_("O jump host {v} é usado por {n} equipamento(s); desvincule antes.", v=name, n=len(used)), "error")
            return redirect(url_for("jump_hosts"))
        feeds = _jump.users_of(name, srv.settings())
        if feeds:
            flash(_("Os jump hosts {feeds} passam por {v}; troque o 'via' deles antes.", feeds=', '.join(feeds), v=name), "error")
            return redirect(url_for("jump_hosts"))

        def mutate(data):
            if name not in (data.get("jump_hosts") or {}):
                raise ValueError(_("não existe"))
            del data["jump_hosts"][name]
        try:
            srv.settings_edit(mutate)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não apagado: {exc}.", exc=exc), "error")
            return redirect(url_for("jump_hosts"))
        srv.audit("jump-host-apagado", name)
        flash(_("Jump host {v} apagado.", v=name), "ok")
        return redirect(url_for("jump_hosts"))

    @app.post("/jump-hosts/<name>/testar")
    @srv.admin_required
    def jump_test(name: str):
        """Conecta no jump host: fingerprint, se ela já está no known_hosts, login e se dá para aprender chaves."""
        s = srv.settings()
        sp = _jump.specs(s).get(name)
        if sp is None:
            abort(404)
        ssh_cfg = s.get("ssh") or {}
        res: dict[str, Any] = {"name": name, "steps": []}
        if sp.via:
            res["steps"].append(("ok", _("Caminho: {s} (alcançado por {via}).", s=_jump.chain_text(name, s), via=sp.via)))
            _jump.close_all()
        try:
            key = _jump.hop_key(name, dict(s, _env=srv._dotenv()), timeout=float(ssh_cfg.get("conn_timeout", 15)))
            res["fp"], res["ktype"] = _jump.fingerprint(key), key.get_name()
            known = _jump._host_keys(ssh_cfg).lookup(_jump.hostspec(sp.host, sp.port))
            res["known"] = bool(known) and any(k.asbytes() == key.asbytes() for k in known.values())
            res["mismatch"] = bool(known) and not res["known"]
            res["steps"].append(("ok", _("Jump host respondeu: chave {get_name} {fp}", get_name=key.get_name(), fp=res['fp'])))
        except Exception as exc:  # noqa: BLE001
            _jump.close_all()
            res["steps"].append(("erro", _("Não consegui conectar em {host}:{port}", host=sp.host, port=sp.port)
                                         + (_(" (por {via})", via=sp.via) if sp.via else "") + f": {exc}"))
            return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(), creds=sorted((s.get("credentials") or {})),
                                   test=res, strict=ssh_cfg.get("strict_host_key_checking", True))
        if res["mismatch"]:
            res["steps"].append(("erro", _("A chave é DIFERENTE da gravada no known_hosts (troca de servidor ou ataque) — confira antes de qualquer coisa.")))
        elif not res["known"] and ssh_cfg.get("strict_host_key_checking", True):
            res["steps"].append(("alerta", _("Chave ainda não está no known_hosts: confira a fingerprint com quem administra o jump host e clique em Confiar.")))
        elif srv._profile_issue(sp.credential, s):
            res["steps"].append(("erro", _("Login não testado: {s}.", s=srv._profile_issue(sp.credential, s))))
        else:
            _jump.close_all()
            try:
                c = _jump.client(name, s, env=srv._dotenv())
                kf = ((s.get("credentials") or {}).get(sp.credential) or {}).get("key_file")
                res["steps"].append(("ok", _("Login com o perfil {credential} aceito", credential=sp.credential)
                                           + (_(" (chave SSH).") if kf else ".")))
                try:
                    _i, out, _e = c.exec_command("command -v ssh-keygen || echo SEM", timeout=10)
                    has = "SEM" not in out.read(4096).decode("utf-8", "replace")
                except Exception:  # noqa: BLE001 — sem exec (só encaminhamento ou só SFTP)
                    has = None
                if has:
                    res["steps"].append(("ok", _("ssh-keygen disponível: dá para aprender as chaves que o jump host já conhece.")))
                else:
                    try:
                        c.open_sftp().close()
                        sftp_ok = True
                    except Exception:  # noqa: BLE001
                        sftp_ok = False
                    why = _("Sem ssh-keygen no jump host") if has is False else _("O jump host não aceita comandos")
                    res["steps"].append(("ok", _("{why}: o toolkit lê o known_hosts dele por SFTP (fallback) para aprender as chaves.", why=why)) if sftp_ok else
                                        ("alerta", _("{why} e não tem SFTP: as chaves dos equipamentos precisam estar no known_hosts deste servidor (Host keys → Buscar). Instale o openssh-client no jump host para o aprendizado funcionar.", why=why)))
            except Exception as exc:  # noqa: BLE001
                res["steps"].append(("erro", str(exc)))
            finally:
                _jump.close_all()
        srv.audit("jump-host-teste", name, resultado=res["steps"][-1][0])
        return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(), creds=sorted((s.get("credentials") or {})),
                               test=res, strict=ssh_cfg.get("strict_host_key_checking", True))

    @app.post("/jump-hosts/<name>/testar-caminho")
    @srv.admin_required
    def jump_test_chain(name: str):
        """Testa a cadeia inteira até o jump host (rede, host key e login em cada salto) e mostra onde parou."""
        s = srv.settings()
        if name not in _jump.specs(s):
            abort(404)
        ssh_cfg = s.get("ssh") or {}
        r = _jump.test_chain(name, s, env=srv._dotenv(), timeout=float(ssh_cfg.get("conn_timeout", 15)))
        res: dict[str, Any] = {"name": name, "steps": [], "chain": r}
        if r.get("error"):
            res["steps"].append(("erro", _("Caminho inválido: {error}", error=r['error'])))
        elif r["ok"]:
            res["steps"].append(("ok", _("Caminho completo: {path} ({n} saltos).", path=' → '.join(r['path']), n=len(r['path']))))
        else:
            h = r["hops"][-1]
            res["steps"].append(("erro", _("Parou no salto {n} de {n2} ({h}), etapa {etapa}: {msg}.", n=h['n'], n2=len(r['path']), h=h['name'], etapa=_(h['etapa']), msg=h['msg'])))
        srv.audit("jump-host-teste-caminho", name, caminho=" > ".join(r.get("path") or []),
              resultado="ok" if r["ok"] else f"parou em {r.get('stopped') or name}")
        return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(),
                               creds=sorted((s.get("credentials") or {})), test=res,
                               strict=ssh_cfg.get("strict_host_key_checking", True))

    @app.post("/jump-hosts/<name>/confiar")
    @srv.admin_required
    def jump_trust(name: str):
        s = srv.settings()
        sp = _jump.specs(s).get(name)
        if sp is None:
            abort(404)
        ssh_cfg = s.get("ssh") or {}
        want = request.form.get("fp", "")
        try:
            key = _jump.hop_key(name, dict(s, _env=srv._dotenv()), timeout=float(ssh_cfg.get("conn_timeout", 15)))
        except Exception as exc:  # noqa: BLE001
            flash(_("Não consegui conectar em {host}:{port}: {exc}", host=sp.host, port=sp.port, exc=exc), "error")
            return redirect(url_for("jump_hosts"))
        finally:
            _jump.close_all()
        fp = _jump.fingerprint(key)
        if fp != want:
            flash(_("A chave mudou entre o teste e a confirmação — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("jump_hosts"))
        known = _jump._host_keys(ssh_cfg).lookup(_jump.hostspec(sp.host, sp.port))
        if known:
            flash(_("Já existe outra chave gravada para este jump host no known_hosts — remova a antiga (Host keys) antes de confiar numa nova."), "error")
            return redirect(url_for("jump_hosts"))
        path = _jump.save_known_host(ssh_cfg, sp.host, sp.port, key, note=f"jump host {name} confirmado no painel "
                                     f"por {g.user['name']} ({fp})")
        srv.audit("jump-host-confiar", name, chave=f"{key.get_name()} {fp}", arquivo=str(path))
        flash(_("Chave {fp} do jump host {v} gravada em {path}.", fp=fp, v=name, path=path), "ok")
        return redirect(url_for("jump_hosts"))
