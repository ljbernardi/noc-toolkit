"""Perfis de credencial: senha, chave SSH e teste de login."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from flask import Flask, abort, flash, redirect, render_template, request, url_for

from ...core import i18n
from ...core.i18n import N_, gettext as _
from ...core.settings import DEFAULTS
from .. import envfile
from ..common import PROFILE_RE
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core import jumphost as _jump

    @app.get("/credenciais")
    @srv.admin_required
    def credentials(ctest: dict[str, Any] | None = None):
        s = srv.settings()
        devs, _unused = srv.devices_safe()
        have = envfile.defined(srv.env_path)
        rows = []
        for name, cfg in sorted((s.get("credentials") or {}).items()):
            cfg = cfg or {}
            pw_env = cfg.get("password_env", "")
            rows.append({"name": name, "username": cfg.get("username") or (f"${cfg['username_env']}"
                                                                          if cfg.get("username_env") else ""),
                         "user_env": cfg.get("username_env", ""), "user_ok": bool(cfg.get("username")) or
                         cfg.get("username_env", "") in have, "pw_env": pw_env, "pw_ok": pw_env in have,
                         "key": cfg.get("key_file", ""), "used": sum(1 for d in devs if d.credential == name),
                         "jumps": sorted(j for j, sp in _jump.specs(s).items() if sp.credential == name),
                         "kp_env": cfg.get("key_passphrase_env", ""),
                         "kp_ok": cfg.get("key_passphrase_env", "") in have, **_pubkey(cfg.get("key_file", "")),
                         "issue": _profile_issue(name, s)})
        return render_template("credentials.html", rows=rows, env_path=srv.env_path, keys_dir=_keys_dir(),
                               devnames=sorted(d.name for d in devs), ctest=ctest)

    @srv.share
    def _dotenv() -> dict[str, Any]:
        """Variáveis do .env só para uma ação do painel (testar jump host) — não entram no ambiente do processo."""
        try:
            from dotenv import dotenv_values
            return {k: v for k, v in dotenv_values(srv.env_path).items() if v} if srv.env_path.is_file() else {}
        except OSError:
            return {}

    def _keys_dir() -> Path:
        return srv.state_dir / "ssh_keys"

    def _pubkey(key_file: str) -> dict[str, Any]:
        """Chave pública (para o authorized_keys) e fingerprint de uma chave privada; nunca o conteúdo privado."""
        if not key_file:
            return {}
        kf = Path(key_file).expanduser()
        out: dict[str, Any] = {"key_exists": kf.is_file()}
        pub = kf.with_name(kf.name + ".pub")
        line = ""
        try:
            if pub.is_file() and pub.stat().st_size < 16384:
                line = pub.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
        except (OSError, IndexError):
            line = ""
        if not line and kf.is_file():
            try:
                import paramiko
                k = paramiko.PKey.from_path(str(kf))
                line = f"{k.get_name()} {k.get_base64()}"
            except Exception:  # noqa: BLE001 — cifrada com senha, formato desconhecido
                line = ""
        if line:
            parts = line.split()
            if len(parts) >= 2:
                import base64 as _b64
                import hashlib as _hl
                try:
                    out["fp"] = "SHA256:" + _b64.b64encode(_hl.sha256(_b64.b64decode(parts[1])).digest()) \
                        .decode().rstrip("=")
                except Exception:  # noqa: BLE001
                    pass
                out["pub"] = " ".join(parts[:2]) + " noc-toolkit"
        return out

    def _gen_key(name: str) -> Path:
        """Chave ed25519 nova para o perfil em state/ssh_keys/<perfil>_ed25519 (600) + .pub."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519
        kd = _keys_dir()
        kd.mkdir(parents=True, exist_ok=True)
        os.chmod(kd, 0o700)
        path = kd / f"{name}_ed25519"
        k = ed25519.Ed25519PrivateKey.generate()
        priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                               serialization.NoEncryption())
        pub = k.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise FileExistsError(str(path)) from None
        with os.fdopen(fd, "wb") as fh:
            fh.write(priv)
        pf = path.with_name(path.name + ".pub")
        pf.write_bytes(pub + f" noc-toolkit-{name}\n".encode())
        os.chmod(pf, 0o644)
        return path

    @srv.share
    def _profile_issue(profile: str, s: dict[str, Any] | None = None) -> str:
        """O que falta para o perfil logar sem terminal (como roda o painel, o cron e as coletas) — "" = pronto."""
        s = s or srv.settings()
        cfg = (s.get("credentials") or {}).get(profile)
        if cfg is None:
            return _("o perfil '{profile}' não existe (Configurações → Credenciais)", profile=profile)
        cfg = cfg or {}
        env = _dotenv()
        unreadable = srv.env_path.exists() and not os.access(srv.env_path, os.R_OK)
        where = (_("o painel não consegue ler {env_path} (dono/permissão: o arquivo precisa ser do usuário do serviço, chmod 600)", env_path=srv.env_path)) if unreadable else ""

        def has(var: Any) -> bool:
            return bool(var) and bool(env.get(str(var)) or os.environ.get(str(var)))
        if not cfg.get("username") and not has(cfg.get("username_env")):
            return where or (_("o perfil '{profile}' está sem usuário — Credenciais → {profile} → Gravar usuário", profile=profile))
        kf = cfg.get("key_file")
        if kf:
            k = Path(str(kf)).expanduser()
            if not k.is_file() or not os.access(k, os.R_OK):
                return _("a chave {k} do perfil '{profile}' não existe ou o serviço não consegue ler", k=k, profile=profile)
            if cfg.get("key_passphrase_env") and not has(cfg["key_passphrase_env"]):
                return where or _("a senha da chave do perfil '{profile}' ({key_passphrase_env}) não está no .env", profile=profile, key_passphrase_env=cfg['key_passphrase_env'])
            return ""
        if not has(cfg.get("password_env")):
            return where or (_("o perfil '{profile}' está sem senha — Credenciais → {profile} → senha / chave → Gravar senha (ou Gerar chave ed25519)", profile=profile))
        return ""

    @srv.share
    def _login_test(dev: Any, profile: str, s: dict[str, Any]) -> dict[str, Any]:
        """Abre e fecha uma sessão SSH no equipamento com o perfil (pelo jump host dele): só login, nada é alterado."""
        import time as _time

        from ...core.connection import SSHSession, classify_error
        from ...core.credentials import resolve_credential
        from ...core.sshinfo import host_lookup_key
        res: dict[str, Any] = {"profile": profile, "device": dev.name, "addr": host_lookup_key(dev),
                               "platform": dev.platform_label, "via": dev.jump_host, "steps": [], "ok": False}
        issue = _profile_issue(profile, s)
        jspec = _jump.specs(s).get(dev.jump_host) if dev.jump_host else None
        jissue = (_("o jump host '{jump_host}' não existe (Configurações → Jump hosts)", jump_host=dev.jump_host) if dev.jump_host and
                  jspec is None else _profile_issue(jspec.credential, s) if jspec else "")
        if issue:
            res["steps"].append(("erro", _("Login não testado: {issue}.", issue=issue)))
        elif jissue:
            res["steps"].append(("erro", _("Login não testado: jump host {jump_host}: {jissue}.", jump_host=dev.jump_host, jissue=jissue)))
        else:
            env = _dotenv()
            run_s = dict(s, _env=env, general={**(s.get("general") or {}), "state_dir": str(srv.state_dir)})
            t0 = _time.monotonic()
            try:
                cred = resolve_credential(profile, run_s, interactive=False, env=env)
                res["method"] = _("chave SSH") if cred.key_file else _("senha")
                if dev.jump_host:
                    res["steps"].append(("ok", _("Acesso pelo jump host {jump_host}.", jump_host=dev.jump_host)))
                with SSHSession(dev, cred, s["ssh"], settings=run_s) as sess:
                    res["elapsed"] = _time.monotonic() - t0
                    if sess.jump_key == "aprendida":
                        res["steps"].append(("ok", _("Host key do equipamento aceita: o jump host já a conhecia (gravada no known_hosts).")))
                    prompt = (getattr(sess.conn, "base_prompt", "") or "").strip()
                    res["steps"].append(("ok", _("Login aceito com o perfil {profile} ({method}) em {elapsed:.1f}s", profile=profile, method=res['method'], elapsed=res['elapsed']) + (_(" — prompt {prompt}", prompt=prompt) if prompt else "")
                                         + "."))
                    try:
                        info = sess.ssh_info() or {}
                    except Exception:  # noqa: BLE001
                        info = {}
                    res["ssh"] = {k: v for k, v in info.items() if k in ("kex", "host_key", "cipher", "server") and v}
                    res["ok"] = True
            except Exception as exc:  # noqa: BLE001
                res["elapsed"] = _time.monotonic() - t0
                msg = classify_error(exc)
                if i18n.has_text(msg, N_("Host key desconhecida")):
                    msg += _(" Busque a chave em Equipamentos → Host keys → Buscar as que faltam e teste de novo.")
                res["steps"].append(("erro", msg))
            finally:
                if dev.jump_host:
                    _jump.close_all()
        return res

    @app.post("/credenciais/<name>/testar")
    @srv.admin_required
    def credential_test(name: str):
        """Login de verdade com o perfil num equipamento escolhido (só abre a sessão: nada é alterado)."""
        import dataclasses
        s = srv.settings()
        _profile(name)
        devs, _unused = srv.devices_safe()
        dname = request.form.get("device", "").strip()
        dev = next((d for d in devs if d.name == dname), None) or \
            next((d for d in devs if d.name.lower() == dname.lower()), None)
        if dev is None:
            flash(_("Equipamento '{dname}' não está no inventário — escolha um da lista.", dname=dname), "error")
            return redirect(url_for("credentials") + f"#perfil-{name}")
        res = _login_test(dataclasses.replace(dev, credential=name), name, s)
        srv.audit("credencial-teste", name, equipamento=dev.name, resultado="ok" if res["ok"] else "falha",
              motivo="" if res["ok"] else res["steps"][-1][1][:200])
        return credentials(ctest=res)

    @app.post("/credenciais/<name>/chave")
    @srv.admin_required
    def credential_key(name: str):
        """Login por chave SSH no perfil: gerar ed25519, usar um arquivo do servidor ou tirar a chave."""
        cfg = _profile(name)
        action = request.form.get("action", "")
        kd = _keys_dir()
        if action == "gerar":
            if cfg.get("key_file"):
                flash(_("O perfil {v} já usa a chave {key_file}: remova antes de gerar outra.", v=name, key_file=cfg['key_file']), "error")
                return redirect(url_for("credentials"))
            try:
                key_path, kp = str(_gen_key(name)), None
            except FileExistsError as exc:
                flash(_("Já existe {exc}: apague o arquivo no servidor ou use-o em 'Usar chave do servidor'.", exc=exc), "error")
                return redirect(url_for("credentials"))
        elif action == "usar":
            key_path = request.form.get("key_file", "").strip()
            kp = request.form.get("passphrase", "")
            kf = Path(key_path).expanduser()
            if not key_path or not kf.is_absolute() or ".." in kf.parts:
                flash(_("Informe o caminho completo da chave privada no servidor (ex.: /opt/sistemas/noc-toolkit/state/ssh_keys/bastiao_ed25519)."), "error")
                return redirect(url_for("credentials"))
            if not kf.is_file():
                flash(_("Arquivo não encontrado (ou sem permissão para o serviço ler): {kf}.", kf=kf), "error")
                return redirect(url_for("credentials"))
            if kf.stat().st_mode & 0o077:
                flash(_("{kf} pode ser lida por outros usuários: rode chmod 600 {kf} (o SSH recusa chave aberta).", kf=kf),
                      "error")
                return redirect(url_for("credentials"))
            try:
                import paramiko
                paramiko.PKey.from_path(str(kf), passphrase=(kp.encode() if kp else None))
            except paramiko.PasswordRequiredException:
                flash(_("A chave é protegida por senha: informe a senha da chave."), "error")
                return redirect(url_for("credentials"))
            except Exception:  # noqa: BLE001 — não mostra nada do conteúdo
                flash(_("O arquivo não é uma chave privada SSH válida (ou a senha da chave está errada)."), "error")
                return redirect(url_for("credentials"))
            key_path = str(kf)
        elif action == "remover":
            old = str(cfg.get("key_file") or "")

            def mutate_rm(data):
                prof = _cred_node(data, name)
                for k in ("key_file", "key_passphrase_env"):
                    _cred_drop(prof, name, k)
            srv.settings_edit(mutate_rm)
            if cfg.get("key_passphrase_env"):
                envfile.set_var(srv.env_path, str(cfg["key_passphrase_env"]), None)
            removed = False
            if old and Path(old).resolve().parent == kd.resolve() and Path(old).name == f"{name}_ed25519":
                for f in (Path(old), Path(old + ".pub")):        # só a chave que o painel gerou para o perfil
                    f.unlink(missing_ok=True)
                removed = True
            srv.audit("credencial-chave-removida", name, arquivo=old, apagada=removed)
            flash(_("Chave SSH tirada do perfil {v}", v=name) + (_(" (e apagada do servidor).") if removed else
                                                          _("; o arquivo {old} foi mantido.", old=old)), "ok")
            return redirect(url_for("credentials"))
        else:
            abort(400)
        var = "NOC_" + re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_KEY_PASSPHRASE"

        def mutate(data):
            prof = _cred_node(data, name)
            prof["key_file"] = key_path
            if kp:
                prof["key_passphrase_env"] = var
            else:
                _cred_drop(prof, name, "key_passphrase_env")
        try:
            srv.settings_edit(mutate)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("credentials"))
        if kp:
            envfile.set_var(srv.env_path, var, kp)
        srv.audit("credencial-chave-" + ("gerada" if action == "gerar" else "definida"), name, arquivo=key_path,
              senha_da_chave=bool(kp))
        flash(_("Perfil {v} passa a entrar com a chave {key_path}", v=name, key_path=key_path) + (
            _(". Copie a chave pública abaixo para o ~/.ssh/authorized_keys do usuário no jump host/equipamento.")
            if action == "gerar" else "."), "ok")
        return redirect(url_for("credentials") + f"#perfil-{name}")

    def _cred_node(data: Any, name: str) -> Any:
        """Perfil `name` no settings.yaml para editar. Um perfil que só existe pelo padrão interno (ex.: "default"
        sem a seção credentials no arquivo) é criado no arquivo com os valores que estão valendo."""
        from ruamel.yaml.comments import CommentedMap
        if data.get("credentials") is None:
            data["credentials"] = CommentedMap()
        creds = data["credentials"]
        if creds.get(name) is None:
            base = (DEFAULTS.get("credentials") or {}).get(name) or {}
            creds[name] = CommentedMap((k, v) for k, v in base.items())
        return creds[name]

    def _cred_drop(prof: Any, name: str, key: str) -> None:
        """Tira `key` do perfil. Se o padrão interno tem essa chave (ex.: username_env do "default"), grava null:
        só apagar a linha faria o padrão voltar a valer na mesclagem."""
        if key in ((DEFAULTS.get("credentials") or {}).get(name) or {}):
            prof[key] = None
        elif key in prof:
            del prof[key]

    def _profile(name: str) -> dict[str, Any]:
        cfg = (srv.settings().get("credentials") or {}).get(name)
        if cfg is None:
            abort(404)
        return cfg or {}

    @app.post("/credenciais/novo")
    @srv.admin_required
    def credential_new():
        name = request.form.get("name", "").strip().lower()
        user = request.form.get("username", "").strip()
        pw = request.form.get("password", "")
        auth = request.form.get("auth", "senha")
        if auth not in ("senha", "chave", "depois"):
            abort(400)
        if auth == "senha" and (not pw or pw != request.form.get("confirm", pw)):
            flash(_("Informe a senha (e a mesma na confirmação) — ou escolha entrar por chave SSH."), "error")
            return redirect(url_for("credentials"))
        if auth != "senha":
            pw = ""
        if not PROFILE_RE.match(name):
            flash(_("Nome do perfil: letras minúsculas, números, - ou _ (até 32)."), "error")
            return redirect(url_for("credentials"))
        if not user or len(user) > 64 or any(c in user for c in " \r\n\t:"):
            flash(_("Usuário SSH inválido."), "error")
            return redirect(url_for("credentials"))
        var = "NOC_" + re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_PASSWORD"

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("credentials") is None:
                data["credentials"] = CommentedMap()
            if name in data["credentials"]:
                raise ValueError(_("o perfil '{v}' já existe", v=name))
            data["credentials"][name] = CommentedMap([("username", user), ("password_env", var)])
            return name
        try:
            srv.settings_edit(mutate)
        except (ValueError, Exception) as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("credentials"))
        if pw:
            try:
                envfile.set_var(srv.env_path, var, pw)
            except (OSError, ValueError) as exc:
                flash(_("Perfil {v} criado, mas a senha NÃO foi gravada no {env_path}: {exc}. Confira dono e permissão do arquivo (do usuário do serviço, chmod 600) e grave a senha de novo.", v=name, env_path=srv.env_path, exc=exc), "error")
                return redirect(url_for("credentials") + f"#perfil-{name}")
        key = None
        if auth == "chave":
            try:
                key = _gen_key(name)
            except FileExistsError as exc:
                key = Path(str(exc))           # sobrou de um perfil apagado com o mesmo nome: reaproveita
            except OSError as exc:
                flash(_("Perfil {v} criado, mas a chave não foi gerada: {exc}.", v=name, exc=exc), "error")
                return redirect(url_for("credentials") + f"#perfil-{name}")

            def mutate_key(data):
                prof = _cred_node(data, name)
                prof["key_file"] = str(key)
                _cred_drop(prof, name, "password_env")
            srv.settings_edit(mutate_key)
        srv.audit("credencial-nova", name, senha=bool(pw), chave=bool(key))
        issue = _profile_issue(name)
        if key is not None:
            flash(_("Perfil {v} criado com chave SSH. Copie a chave pública (abaixo, em \"chave pública\") para o ~/.ssh/authorized_keys do usuário {user} no jump host/equipamento.", v=name, user=user), "ok")
        elif issue:
            flash(_("Perfil {v} criado, mas ainda não dá para usar: {issue}.", v=name, issue=issue), "error")
        else:
            flash(_("Perfil {v} criado e pronto: senha gravada no .env (as coletas, o cron e o painel já usam).", v=name),
                  "ok")
        return redirect(url_for("credentials") + f"#perfil-{name}")

    @app.post("/credenciais/<name>/senha")
    @srv.admin_required
    def credential_password(name: str):
        cfg = _profile(name)
        var = cfg.get("password_env")
        pw = request.form.get("password", "")
        if not var:
            def mutate(data):
                _cred_node(data, name)["password_env"] = v
            v = "NOC_" + re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_PASSWORD"
            srv.settings_edit(mutate)
            var = v
        if request.form.get("clear") == "1":
            envfile.set_var(srv.env_path, var, None)
            srv.audit("credencial-senha-removida", name)
            flash(_("Senha do perfil {v} removida do .env.", v=name), "ok")
        elif not pw or pw != request.form.get("confirm", ""):
            flash(_("Senha vazia ou a confirmação não confere."), "error")
        else:
            try:
                envfile.set_var(srv.env_path, var, pw)
            except (ValueError, OSError) as exc:
                flash(_("Não gravado no {env_path}: {exc}. Confira dono e permissão (usuário do serviço, chmod 600).", env_path=srv.env_path, exc=exc),
                      "error")
                return redirect(url_for("credentials"))
            srv.audit("credencial-senha", name)
            flash(_("Senha do perfil {v} gravada no .env (vale para as próximas coletas).", v=name), "ok")
        return redirect(url_for("credentials"))

    @app.post("/credenciais/<name>/usuario")
    @srv.admin_required
    def credential_user(name: str):
        _profile(name)
        user = request.form.get("username", "").strip()
        if not user or len(user) > 64 or any(c in user for c in " \r\n\t:"):
            flash(_("Usuário SSH inválido."), "error")
            return redirect(url_for("credentials"))

        def mutate(data):
            p = _cred_node(data, name)
            p["username"] = user
            _cred_drop(p, name, "username_env")
        srv.settings_edit(mutate)
        srv.audit("credencial-usuario", name)
        flash(_("Usuário do perfil {v} alterado.", v=name), "ok")
        return redirect(url_for("credentials"))

    @app.post("/credenciais/<name>/apagar")
    @srv.admin_required
    def credential_delete(name: str):
        cfg = _profile(name)
        devs, _unused = srv.devices_safe()
        used = [d.name for d in devs if d.credential == name]
        if used:
            flash(_("O perfil {v} é usado por {n} equipamento(s); troque a credencial deles antes.", v=name, n=len(used)), "error")
            return redirect(url_for("credentials"))

        if name in (DEFAULTS.get("credentials") or {}):
            flash(_("O perfil {v} é o padrão interno do toolkit e não pode ser apagado (ele volta a valer sozinho). Para não usar, troque a credencial dos equipamentos; para mudar, edite usuário, senha ou chave.", v=name),
                  "error")
            return redirect(url_for("credentials"))

        def mutate(data):
            creds = data.get("credentials") or {}
            if name in creds:
                del creds[name]
        srv.settings_edit(mutate)
        if cfg.get("password_env"):
            envfile.set_var(srv.env_path, cfg["password_env"], None)
        srv.audit("credencial-apagada", name)
        flash(_("Perfil {v} apagado (e a senha removida do .env).", v=name), "ok")
        return redirect(url_for("credentials"))
