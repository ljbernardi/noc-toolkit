"""Backup, restauração, envio para servidor externo e teste de restauração."""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for

from ...core.i18n import gettext as _
from .. import cronblock, envfile
from ..safeurl import local_path
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    def _confirm_password() -> bool:
        return srv.reauth(request.form.get("password", ""))

    @app.route("/backup", methods=["GET", "POST"])
    @srv.admin_required
    def backup_page():
        from ... import __version__
        from ...core import backup as bk
        if request.method == "POST":
            action = request.form.get("action", "")
            if action == "gerar":
                try:
                    dest = bk.create(srv.root, srv.state_dir, srv.log_dir, srv.reports_dir(), g.user["name"], known_hosts=srv._kh(),
                                     with_reports=request.form.get("reports") == "1",
                                     label=request.form.get("label", ""), version=__version__,
                                     encrypt_password=bk.local_password(srv.settings(), srv._dotenv()))
                except (OSError, bk.BackupError) as exc:
                    srv.audit("backup-falhou", "", erro=str(exc)[:200])
                    flash(_("Backup não gerado: {exc}", exc=exc), "error")
                    return redirect(_bk_back())
                srv.audit("backup-gerado", dest.name, tamanho=dest.stat().st_size,
                      relatorios=request.form.get("reports") == "1", cifrado=dest.name.endswith(".enc"))
                flash(_("Backup gerado: {dest}.", dest=dest.name), "ok")
                return redirect(_bk_back())
            if not _confirm_password():
                srv.audit("backup-senha-incorreta", request.form.get("name", ""), acao=action)
                flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
                return redirect(_bk_back())
            if action == "apagar":
                name = request.form.get("name", "")
                f = bk.backup_dir(srv.state_dir) / name
                if not bk.LOCAL_NAME_RE.match(name) or not f.is_file():
                    abort(404)
                f.unlink()
                srv.audit("backup-apagado", name)
                flash(_("Backup {v} apagado.", v=name), "ok")
                return redirect(_bk_back())
            if action == "restaurar":
                if request.form.get("confirm", "").strip().upper() != "RESTAURAR":
                    flash(_("Digite RESTAURAR para confirmar."), "error")
                    return redirect(_bk_back())
                up = request.files.get("file")
                if up and up.filename:
                    src = bk.backup_dir(srv.state_dir) / ("noc-toolkit-backup_" + datetime.now().strftime("%Y%m%d_%H%M%S")
                                                      + "_enviado.tar.gz")
                    fd = os.open(src, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as fh:
                        up.save(fh)
                    srv.audit("backup-enviado", src.name, arquivo_original=up.filename[:200])
                else:
                    name = request.form.get("name", "")
                    src = bk.backup_dir(srv.state_dir) / name
                    if not bk.LOCAL_NAME_RE.match(name) or not src.is_file():
                        abort(404)
                return _restore_file(src, php_config=request.form.get("php_config") == "1")
            abort(400)
        return render_template("backup.html", rows=bk.list_backups(srv.state_dir), **_backup_ctx())

    @app.get("/backup/permitido")
    def backup_gate():
        """O nginx pergunta aqui (auth_request) antes de receber um envio grande em /backup: sem isto, qualquer um na rede
        encheria o disco do servidor com envios de até 1 GB. Respondido em _auth_inner."""
        abort(404)

    def _restore_file(src: Path, origin: str = "", keep_plain: bool = False, php_config: bool = False) -> Any:
        """Restaura `src` (decifra antes, se for .enc): backup do estado atual, restauração, auditoria e avisos."""
        from ... import __version__
        from ...core import backup as bk
        from ...core.backup_crypt import PASSWORD_ENV as ENC_ENV
        orig = src
        env = srv._dotenv()
        try:
            src = bk.decrypt_for_restore(src, srv.state_dir, request.form.get("enc_password") or env.get(ENC_ENV))
            man = bk.inspect(src)
            # cópia do estado atual: cifrada se backup.encrypt_local estiver ligado; sem a senha no .env, usa a
            # digitada para decifrar o backup; sem nenhuma, sai em claro (com aviso) para não travar a restauração
            try:
                pre_pw = bk.local_password(srv.settings(), env)
            except bk.BackupError:
                pre_pw = request.form.get("enc_password") or None
                if not pre_pw:
                    flash(_("backup.encrypt_local está ligado, mas falta a senha de criptografia no .env: a cópia do estado anterior ficou em claro."), "error")
            pre = bk.create(srv.root, srv.state_dir, srv.log_dir, srv.reports_dir(), g.user["name"], known_hosts=srv._kh(),
                            with_reports=bool(man.get("with_reports")), label="antes-da-restauracao",
                            version=__version__, encrypt_password=pre_pw)
            srv.audit("backup-gerado", pre.name, motivo="automático antes da restauração")
            res = bk.restore(src, srv.root, srv.state_dir, srv.reports_dir(), known_hosts=srv._kh(), php_config=php_config)
        except (OSError, bk.BackupError, ValueError) as exc:
            srv.audit("backup-restauracao-falhou", orig.name, erro=str(exc)[:300], origem=origin or "servidor")
            flash(_("Restauração não feita: {exc}", exc=exc), "error")
            return redirect(_bk_back())
        finally:
            if src != orig and not keep_plain:  # cópia decifrada temporária: não fica em claro no disco
                src.unlink(missing_ok=True)
        src = orig
        srv.audit("backup-restaurado", src.name, arquivos=len(res["restored"]),
              gerado_em=res["manifest"].get("created"), gerado_por=res["manifest"].get("user"),
              versao=res["manifest"].get("version"), copia_anterior=pre.name,
              known_hosts_acrescentadas=res.get("known_hosts_added", 0), origem=origin or "servidor",
              chave_sessao_trocada=res.get("session_key_rotated", False))
        flash(_("Backup {src} restaurado: {n} arquivo(s). Cópia do estado anterior: {pre}. O log de auditoria não foi alterado. Reinicie o serviço (sudo systemctl restart noc-toolkit-web) para recarregar os usuários; a chave das sessões foi trocada (a do backup nunca é restaurada), então todos entram de novo depois do reinício.", src=src.name, n=len(res['restored']), pre=pre.name), "ok")
        if bk.PHP_CONFIG in res.get("skipped", []):
            flash(_("{php_config} do backup não foi restaurado (é código PHP, executado pelo painel PHP): o atual ficou. Para trazê-lo, restaure de novo pelo servidor ou por arquivo marcando 'Restaurar também web/config.php'.", php_config=bk.PHP_CONFIG), "info")
        if srv.start_hostkeys(None, _("restauração de backup")):
            flash(_("Conferindo as host keys SSH de todos os equipamentos restaurados (grava as que faltam e alerta as trocadas) — veja em Host keys."), "ok")
        return redirect(_bk_back())

    @app.post("/backup/externo/restaurar")
    @srv.admin_required
    def backup_remote_restore():
        """Baixa um backup do servidor externo (decifra se for .enc) e restaura."""
        from ...core import backup as bk
        from ...core import backup_remote as brem
        name = request.form.get("name", "")
        if not brem.REMOTE_NAME_RE.match(name):
            abort(400)
        if not _confirm_password():
            srv.audit("backup-senha-incorreta", name, acao="restaurar-externo")
            flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
            return redirect(url_for("backup_page", aba="restaurar"))
        if request.form.get("confirm", "").strip().upper() != "RESTAURAR":
            flash(_("Digite RESTAURAR para confirmar."), "error")
            return redirect(url_for("backup_page", aba="restaurar"))
        s = srv.settings()
        rcfg = brem.config(s)
        local = bk.backup_dir(srv.state_dir) / name
        try:
            if not local.is_file():
                local = brem.fetch(rcfg, srv._dotenv(), name, bk.backup_dir(srv.state_dir), s.get("ssh") or {})
        except brem.RemoteError as exc:
            srv.audit("backup-externo-baixar-falhou", name, origem=brem.describe(rcfg), erro=str(exc)[:300])
            flash(_("Não consegui baixar {v} de {rcfg}: {exc}", v=name, rcfg=brem.describe(rcfg), exc=exc), "error")
            return redirect(url_for("backup_page", aba="restaurar"))
        srv.audit("backup-externo-baixado", name, origem=brem.describe(rcfg), tamanho=local.stat().st_size)
        from ...core.backup_crypt import PASSWORD_ENV as ENC_ENV
        why = bk.remote_plain_problem(name, local, srv._dotenv().get(ENC_ENV),
                                      plain_ok=request.form.get("plain_ok") == "1")
        if why:
            srv.audit("backup-externo-recusado", name, origem=brem.describe(rcfg), motivo=why[:300])
            flash(_("Restauração não feita: {why}", why=why), "error")
            if name.endswith(".enc"):
                local.unlink(missing_ok=True)      # arquivo trocado: não fica com nome de backup cifrado
            return redirect(url_for("backup_page", aba="restaurar"))
        # backup.encrypt_local ligado: fica o .enc baixado (cifrado) e a cópia decifrada sai; desligado: fica o
        # .tar.gz decifrado na lista e o .enc baixado sai
        enc_local = bool((s.get("backup") or {}).get("encrypt_local"))
        try:
            return _restore_file(local, origin=brem.describe(rcfg), keep_plain=not enc_local)
        finally:
            if local.name.endswith(".enc") and not enc_local:
                local.unlink(missing_ok=True)

    @app.post("/backup/verificacao")
    @srv.admin_required
    def backup_verify_save():
        from ...core import backup_auto as bauto
        from ...core import backup_verify as bver
        f = request.form
        t = f.get("time", "").strip()
        try:
            wd = int(f.get("weekday") or 0)
        except ValueError:
            wd = -1
        if not bauto.valid_time(t) or not 0 <= wd <= 6:
            flash(_("Horário (HH:MM) ou dia da semana inválido."), "error")
            return redirect(url_for("backup_page", aba="restaurar") + "#teste")
        vals = {"enabled": f.get("enabled") == "1", "frequency": "daily" if f.get("frequency") == "daily" else "weekly",
                "weekday": wd, "time": t}

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("verify") is None:
                data["backup"]["verify"] = CommentedMap()
            for k, v in vals.items():
                data["backup"]["verify"][k] = v
        srv.settings_edit(mutate, origin="Backup → teste de restauração")
        err = _backup_cron_install()
        when = bver.when_text(bver.config({"backup": {"verify": vals}}))
        srv.audit("backup-teste-restauracao-config", "ligado" if vals["enabled"] else "desligado", quando=when,
              crontab="ok" if not err else f"erro: {err[:150]}")
        flash((_("Teste periódico de restauração ") + (_("ligado: {when}.", when=when) if vals["enabled"] else _("desligado.")))
              + (_(" Crontab não atualizado: {err}", err=err) if err else _(" Crontab atualizado.")), "error" if err else "ok")
        return redirect(url_for("backup_page", aba="restaurar") + "#teste")

    @app.post("/backup/verificacao/testar")
    @srv.admin_required
    def backup_verify_now():
        from ...core import backup_remote as brem
        from ...core import backup_verify as bver
        source = request.form.get("source", "")
        name = request.form.get("name", "")
        if source not in ("", "remoto", "local") or (name and not brem.REMOTE_NAME_RE.match(name)):
            abort(400)
        if not _verify_running.acquire(blocking=False):
            flash(_("Já há um teste de restauração rodando."), "error")
            return redirect(url_for("backup_page", aba="restaurar") + "#teste")
        s, env, who, ip = srv.settings(), srv._dotenv(), g.user["name"], request.remote_addr or ""

        def job() -> None:
            from ...core import audit as _audit
            try:
                bver.run(srv.state_dir, s, env, who, origin="painel", name=name, source=source,
                         audit=lambda a, t, **kw: _audit.write(srv.log_dir, who, ip, a, t, **kw))
            finally:
                _verify_running.release()
        th = threading.Thread(target=job, name="noc-backup-teste", daemon=True)
        th.start()
        th.join(timeout=8.0)                    # teste rápido: o resultado já sai na volta; senão, segue em 2º plano
        if th.is_alive():
            flash(_("Teste de restauração iniciado (download, decifragem e conferência). Recarregue a página para ver o resultado."), "ok")
        else:
            last = bver.load(srv.state_dir).get("last") or {}
            if last.get("ok"):
                flash(_("Teste de restauração OK: {file} — {files} arquivo(s) conferidos pelo manifesto e SHA-256.", file=last.get('file'), files=last['summary']['files']) + (_(" Alarme encerrado.") if not bver.alarm(srv.state_dir) and
                                                     (bver.load(srv.state_dir).get("last_alarm") or {}).get("closed_at")
                                                     == last.get("finished") else ""), "ok")
            else:
                flash(_("Teste de restauração FALHOU: {error}", error=last.get('error')), "error")
        return redirect(url_for("backup_page", aba="restaurar") + "#teste")

    @app.post("/backup/verificacao/reconhecer")
    @srv.admin_required
    def backup_verify_ack():
        from ...core import backup_verify as bver
        a = bver.acknowledge(srv.state_dir, g.user["name"], request.form.get("note", ""))
        if a is None:
            flash(_("Nenhum alarme ativo para reconhecer."), "error")
        else:
            srv.audit("backup-alarme-reconhecido", a.get("last_fail", {}).get("file", ""), nota=a.get("ack_note", ""),
                  falhas=a.get("fails", 1))
            flash(_("Alarme reconhecido. Ele continua registrado até um teste de restauração passar (manual ou o periódico)."), "ok")
        return redirect(local_path(request.form.get("next", ""), url_for("index")))

    @app.post("/backup/externo/senha-cifra")
    @srv.admin_required
    def backup_encryption_password():
        from ...core.backup_crypt import PASSWORD_ENV as ENC_ENV, new_password
        if not _confirm_password():
            flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
            return redirect(url_for("backup_page") + "#externo")
        if request.form.get("action") == "gerar":
            pw = new_password()
        else:
            pw = request.form.get("enc_password", "")
            if len(pw) < 12 or pw != request.form.get("enc_confirm", ""):
                flash(_("A senha de criptografia precisa ter 12 caracteres ou mais e ser confirmada igual."), "error")
                return redirect(url_for("backup_page") + "#externo")
        had = bool(srv._dotenv().get(ENC_ENV))
        try:
            envfile.set_var(srv.env_path, ENC_ENV, pw)
        except ValueError as exc:
            flash(_("Senha não gravada: {exc}", exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        srv.audit("backup-cifra-senha", ENC_ENV, acao="gerada" if request.form.get("action") == "gerar" else "definida",
              substituiu=had)
        if request.form.get("action") == "gerar":
            # mostrada uma vez: fica só na memória do painel, com um código de uso único e validade curta; nada vai
            # no cookie (o cookie da sessão é assinado, não cifrado) nem na URL
            tok = secrets.token_urlsafe(24)
            with _onetime_lock:
                now = time.time()
                for k in [k for k, (_v, exp, _u) in _onetime.items() if exp < now]:
                    _onetime.pop(k, None)
                _onetime[tok] = (pw, now + 120, g.user["name"])
            session["bk_newpw_tok"] = tok
        flash(_("Senha de criptografia gravada no .env.") + (_(" Backups já cifrados com a senha anterior só abrem com ela: guarde as duas.") if had else ""), "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/cifrar-local")
    @srv.admin_required
    def backup_encrypt_local():
        """Liga/desliga backup.encrypt_local (os backups novos em state/backups saem cifrados com a senha do .env)."""
        from ...core.backup_crypt import PASSWORD_ENV as ENC_ENV
        on = request.form.get("on") == "1"
        if on and len(srv._dotenv().get(ENC_ENV) or "") < 12:
            flash(_("Grave antes a senha de criptografia (Servidor externo → Senha de criptografia dos backups): é a mesma para os backups locais."), "error")
            return redirect(url_for("backup_page") + "#cifra-local")

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            data["backup"]["encrypt_local"] = on
        srv.settings_edit(mutate, origin="Backup → Cifrar os backups locais")
        srv.audit("backup-cifra-local", "ligada" if on else "desligada")
        flash(_("Backups locais ") + (_("passam a ser gerados cifrados (.tar.gz.enc). Os antigos continuam como estão: apague os em claro que não precisar mais.") if on else
                                   _("voltam a ser gerados em claro (.tar.gz).")), "ok")
        return redirect(url_for("backup_page") + "#cifra-local")

    def _bk_back() -> str:
        aba = request.form.get("aba") or request.args.get("aba") or ""
        return url_for("backup_page", aba=aba) if aba in ("restaurar",) else url_for("backup_page")

    def _backup_ctx() -> dict[str, Any]:
        from ...core import backup_auto as bauto
        from ...core import backup_remote as brem
        from ...core.backup_crypt import PASSWORD_ENV as ENC_ENV
        s = srv.settings()
        acfg, rcfg = bauto.config(s), brem.config(s)
        env = srv._dotenv()
        installed, cron_err = None, ""
        try:
            installed = cronblock.current_block(cronblock.read_crontab(), cronblock.BACKUP)
        except (RuntimeError, OSError) as exc:
            cron_err = str(exc)
        expected = _backup_cron_text(s)
        return {"aba": request.args.get("aba", ""), "acfg": acfg, "rcfg": rcfg, "when": bauto.when_text(acfg),
                "weekdays": bauto.WEEKDAYS, "protocols": brem.PROTOCOLS, "status": bauto.load_status(srv.state_dir),
                "rproblems": brem.problems(rcfg, env) if rcfg["enabled"] or rcfg.get("host") or rcfg.get("bucket")
                else [], "rdesc": brem.describe(rcfg),
                "has_pw": bool(env.get(str(rcfg.get("password_env") or ""))),
                "has_s3": bool(env.get(str(rcfg.get("access_key_env") or "")))
                and bool(env.get(str(rcfg.get("secret_key_env") or ""))),
                "has_kp": bool(env.get("NOC_BACKUP_KEY_PASSPHRASE")),
                "cron_ok": (installed or None) == (expected or None), "cron_installed": installed,
                "cron_err": cron_err, "trust": session.get("bk_trust"), "cert": session.get("bk_cert"),
                "rtls_fp": brem.show_fingerprint(rcfg["tls_fingerprint"]) if len(rcfg["tls_fingerprint"]) == 64
                else str((((s.get("backup") or {}).get("remote") or {}).get("tls_fingerprint")) or ""),
                "rport": (((s.get("backup") or {}).get("remote") or {}).get("port") or ""),
                "has_enc": len(env.get(ENC_ENV) or "") >= 12,
                "enc_local": bool((s.get("backup") or {}).get("encrypt_local")),
                "rwarnings": brem.warnings(rcfg, env) if rcfg["enabled"] else [], "newpw": _take_onetime(session.pop("bk_newpw_tok", None)),
                "health": bauto.health(s, srv.state_dir), **_remote_listing(rcfg, env, s), **_verify_ctx(s)}

    _verify_running = threading.Lock()
    _onetime: dict[str, tuple[str, float, str]] = {}      # código → (segredo, validade, usuário): mostrar uma vez
    _onetime_lock = threading.Lock()

    def _take_onetime(tok: str | None) -> str | None:
        """Segredo guardado para ser mostrado uma única vez, só para o mesmo usuário e dentro da validade."""
        if not tok:
            return None
        with _onetime_lock:
            item = _onetime.pop(tok, None)
        if not item or item[1] < time.time() or item[2] != (g.get("user") or {}).get("name"):
            return None
        return item[0]

    def _verify_ctx(s: dict[str, Any]) -> dict[str, Any]:
        from ...core import backup_verify as bver
        vcfg = bver.config(s)
        data = bver.load(srv.state_dir)
        return {"vcfg": vcfg, "vwhen": bver.when_text(vcfg), "vlast": data.get("last"),
                "vhist": (data.get("history") or [])[:10], "vlast_alarm": data.get("last_alarm"),
                "vrunning": _verify_running.locked()}

    def _remember_cert(exc: Exception) -> None:
        """FTPS com certificado que não passou na cadeia de CAs: guarda para o botão 'Confiar neste certificado'."""
        from ...core import backup_remote as brem
        if isinstance(exc, brem.UnknownCert):
            session["bk_cert"] = {"host": exc.host, "port": exc.port, "fp": exc.fingerprint, "reason": exc.reason}

    def _remote_listing(rcfg: dict[str, Any], env: dict[str, str], s: dict[str, Any]) -> dict[str, Any]:
        """Lista do servidor externo na aba Restauração (só quando pedida: conecta no destino)."""
        from ...core import backup_remote as brem
        if request.args.get("aba") != "restaurar" or request.args.get("remoto") != "1":
            return {"remote_list": None, "remote_err": ""}
        try:
            items = brem.list_remote(rcfg, env, s.get("ssh") or {})
        except brem.UnknownHostKey as exc:
            session["bk_trust"] = {"host": exc.host, "port": exc.port, "type": exc.key.get_name(),
                                   "fp": exc.fingerprint}
            return {"remote_list": None, "remote_err": _("{exc} (na aba Backup, servidor externo)", exc=exc)}
        except brem.RemoteError as exc:
            _remember_cert(exc)
            return {"remote_list": None, "remote_err": str(exc)}
        return {"remote_list": items, "remote_err": ""}

    def _backup_cron_text(s: dict[str, Any]) -> str | None:
        import shutil
        import sys
        from ...core import backup_auto as bauto
        from ...core import backup_remote as brem
        acfg = bauto.config(s)
        rcfg = brem.config(s)
        if rcfg["enabled"]:
            acfg["_remote"] = brem.describe(rcfg)
        exe = str(Path(sys.executable).with_name("noc-toolkit"))
        if not Path(exe).exists():
            exe = shutil.which("noc-toolkit") or exe
        from ...core import backup_verify as bver
        parts = [bauto.cron_block(acfg, srv.root, exe, str(srv.log_dir / "backup.log"), srv.base_args, srv.state_dir / "locks"),
                 bver.cron_line(bver.config(s), srv.root, exe, str(srv.log_dir / "backup.log"), srv.base_args, srv.state_dir / "locks")]
        parts = [x for x in parts if x]
        return "\n".join(parts) if parts else None

    def _backup_cron_install() -> str:
        """Instala/remove a linha do backup automático no crontab (bloco próprio). "" = ok, senão o erro."""
        try:
            cronblock.install(_backup_cron_text(srv.settings()), cronblock.BACKUP, lock_dir=srv.state_dir / "locks")
            return ""
        except (RuntimeError, OSError) as exc:
            return str(exc)

    @app.post("/backup/automatico")
    @srv.admin_required
    def backup_auto_save():
        from ...core import backup_auto as bauto
        f = request.form
        t = f.get("time", "").strip()
        if not bauto.valid_time(t):
            flash(_("Horário inválido (use HH:MM, ex.: 02:30)."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        try:
            keep = int(f.get("keep") or 7)
            wd = int(f.get("weekday") or 0)
        except ValueError:
            flash(_("Retenção e dia da semana precisam ser números."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        if not 1 <= keep <= 365 or not 0 <= wd <= 6:
            flash(_("Retenção entre 1 e 365 backups."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        vals = {"enabled": f.get("enabled") == "1", "frequency": "weekly" if f.get("frequency") == "weekly" else "daily",
                "weekday": wd, "time": t, "keep": keep, "with_reports": f.get("with_reports") == "1"}

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("auto") is None:
                data["backup"]["auto"] = CommentedMap()
            for k, v in vals.items():
                data["backup"]["auto"][k] = v
        srv.settings_edit(mutate, origin="Backup → backup automático")
        err = _backup_cron_install()
        srv.audit("backup-automatico-config", "ligado" if vals["enabled"] else "desligado",
              quando=bauto.when_text(bauto.config({"backup": {"auto": vals}})), manter=keep,
              relatorios=vals["with_reports"], crontab="ok" if not err else f"erro: {err[:150]}")
        if err:
            flash(_("Configuração gravada, mas o crontab não foi atualizado: {err}", err=err), "error")
        else:
            flash(_("Backup automático ") + (_("ligado: {vals}, mantendo {keep} no servidor.", vals=bauto.when_text(bauto.config({'backup': {'auto': vals}})), keep=keep) if vals["enabled"] else _("desligado."))
                  + _(" Crontab atualizado."), "ok")
        return redirect(url_for("backup_page") + "#automatico")

    @app.post("/backup/externo")
    @srv.admin_required
    def backup_remote_save():
        from ...core import backup_remote as brem
        f = request.form
        proto = f.get("protocol", "sftp")
        if proto not in brem.PROTOCOLS:
            abort(400)
        host = f.get("host", "").strip()
        user = f.get("username", "").strip()
        path_ = f.get("path", "").strip()
        keyf = f.get("key_file", "").strip()
        bucket = f.get("bucket", "").strip()
        region = f.get("region", "").strip() or "us-east-1"
        endpoint = f.get("endpoint", "").strip()
        bad = []
        if host and not re.match(r"^[A-Za-z0-9.\-:\[\]]{1,253}$", host):
            bad.append(_("servidor inválido"))
        if user and (len(user) > 64 or any(c in user for c in " \r\n\t:")):
            bad.append(_("usuário inválido"))
        if any(c in path_ for c in "\r\n\x00") or ".." in path_.split("/") or len(path_) > 200:
            bad.append(_("pasta inválida"))
        if bucket and not re.match(r"^[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]$", bucket):
            bad.append(_("bucket inválido (minúsculas, números, ponto e hífen)"))
        if not re.match(r"^[a-z0-9-]{2,30}$", region):
            bad.append(_("região inválida (ex.: sa-east-1)"))
        if endpoint and not re.match(r"^https?://[A-Za-z0-9.\-:\[\]]+/?$", endpoint):
            bad.append(_("endpoint inválido (ex.: https://s3.exemplo.net)"))
        if proto == "s3" and endpoint.lower().startswith("http://") and f.get("allow_http") != "1":
            bad.append(_("endpoint por http:// bloqueado (sem TLS): use https://, ou marque 'Permitir endpoint http://' só em laboratório"))
        if keyf and not Path(keyf).is_absolute():
            bad.append(_("a chave SSH precisa de caminho absoluto"))
        ca_file = f.get("ca_file", "").strip()
        if ca_file and (not Path(ca_file).is_absolute() or any(c in ca_file for c in "\r\n\x00")):
            bad.append(_("o arquivo de CA precisa de caminho absoluto"))
        try:
            tls_fp = brem.norm_fingerprint(f.get("tls_fingerprint", ""))
        except ValueError as exc:
            tls_fp = ""
            bad.append(str(exc))
        try:
            port = int(f.get("port") or 0)
            keep = int(f.get("keep") or 0)
        except ValueError:
            port, keep = -1, -1
        if not 0 <= port <= 65535 or not 0 <= keep <= 365:
            bad.append(_("porta ou retenção inválida"))
        if bad:
            flash(_("Não gravado: ") + "; ".join(bad) + ".", "error")
            return redirect(url_for("backup_page") + "#externo")
        vals = {"enabled": f.get("enabled") == "1", "protocol": proto, "host": host, "port": port or None,
                "username": user, "path": path_, "key_file": keyf, "tls": f.get("tls") == "1",
                "tls_verify": f.get("tls_verify") == "1", "ca_file": ca_file,
                "tls_fingerprint": brem.show_fingerprint(tls_fp) if tls_fp else "",
                "passive": "1" in f.getlist("passive") or not f.getlist("passive"), "keep": keep,
                "encrypt": f.get("encrypt") == "1", "bucket": bucket, "region": region,
                "endpoint": endpoint, "allow_http": f.get("allow_http") == "1"}

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("remote") is None:
                data["backup"]["remote"] = CommentedMap()
            node = data["backup"]["remote"]
            for k, v in vals.items():
                if v in ("", None) and k not in ("enabled", "encrypt"):
                    if k in node:
                        del node[k]
                else:
                    node[k] = v
        srv.settings_edit(mutate, origin="Backup → servidor externo")
        changed = []
        for field, var in (("password", brem.PASSWORD_ENV), ("s3_access", brem.S3_ACCESS_ENV),
                           ("s3_secret", brem.S3_SECRET_ENV), ("key_passphrase", "NOC_BACKUP_KEY_PASSPHRASE")):
            v = f.get(field, "")
            if f.get(field + "_clear") == "1" or (field.startswith("s3_") and f.get("s3_clear") == "1"):
                envfile.set_var(srv.env_path, var, None)
                changed.append(f"{var} removida")
            elif v:
                try:
                    envfile.set_var(srv.env_path, var, v)
                except ValueError as exc:
                    flash(_("{var} não gravada: {exc}", var=var, exc=exc), "error")
                    continue
                changed.append(f"{var} gravada")
        err = _backup_cron_install()            # o comentário da linha do cron mostra o destino
        srv.audit("backup-externo-config", brem.describe(brem.config(srv.settings())),
              ligado=vals["enabled"], segredos=", ".join(changed) or "sem alteração")
        flash(_("Servidor externo gravado") + (_(" e ligado") if vals["enabled"] else _(" (desligado)"))
              + (_("; {changed} no .env", changed=', '.join(changed)) if changed else "") + "."
              + (_(" Crontab não atualizado: {err}", err=err) if err else ""), "error" if err else "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/externo/testar")
    @srv.admin_required
    def backup_remote_test():
        from ...core import backup_remote as brem
        s = srv.settings()
        rcfg = brem.config(s)
        try:
            msg = brem.test(rcfg, srv._dotenv(), s.get("ssh") or {}, tmp_dir=srv.state_dir)
        except brem.UnknownHostKey as exc:
            session["bk_trust"] = {"host": exc.host, "port": exc.port, "type": exc.key.get_name(),
                                   "fp": exc.fingerprint}
            srv.audit("backup-externo-teste", brem.describe(rcfg), resultado="host key desconhecida")
            flash(_("Teste: {exc}", exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        except brem.RemoteError as exc:
            _remember_cert(exc)
            srv.audit("backup-externo-teste", brem.describe(rcfg), resultado=f"erro: {str(exc)[:200]}")
            flash(_("Teste de envio para {rcfg} falhou: {exc}", rcfg=brem.describe(rcfg), exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        session.pop("bk_trust", None)
        session.pop("bk_cert", None)
        srv.audit("backup-externo-teste", brem.describe(rcfg), resultado="ok")
        flash(_("Teste: {msg}.", msg=msg), "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/externo/confiar")
    @srv.admin_required
    def backup_remote_trust():
        from ...core import jumphost as _jump
        pend = session.get("bk_trust") or {}
        s = srv.settings()
        ssh_cfg = s.get("ssh") or {}
        if not pend or request.form.get("fp") != pend.get("fp"):
            flash(_("Nada para confirmar — teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        try:
            key = _jump.server_key(pend["host"], int(pend["port"]), timeout=15.0, ssh_cfg=ssh_cfg)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não consegui conectar em {host}:{port}: {exc}", host=pend['host'], port=pend['port'], exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        fp = _jump.fingerprint(key)
        if fp != pend["fp"]:
            session.pop("bk_trust", None)
            flash(_("A chave mudou entre o teste e a confirmação — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        if _jump._host_keys(ssh_cfg).lookup(_jump.hostspec(pend["host"], int(pend["port"]))):
            flash(_("Já existe outra chave gravada para este servidor no known_hosts — remova a antiga antes."), "error")
            return redirect(url_for("backup_page") + "#externo")
        path = _jump.save_known_host(ssh_cfg, pend["host"], int(pend["port"]), key,
                                     note=f"servidor de backup confirmado no painel por {g.user['name']} ({fp})")
        session.pop("bk_trust", None)
        srv.audit("backup-externo-confiar", f"{pend['host']}:{pend['port']}", chave=f"{key.get_name()} {fp}",
              arquivo=str(path))
        flash(_("Chave {fp} do servidor de backup gravada em {path}. Teste o envio de novo.", fp=fp, path=path), "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/externo/confiar-certificado")
    @srv.admin_required
    def backup_remote_trust_cert():
        """Fixa a fingerprint do certificado FTPS mostrado no teste (servidor com certificado autoassinado)."""
        from ...core import backup_remote as brem
        pend = session.get("bk_cert") or {}
        if not pend or request.form.get("fp") != pend.get("fp"):
            flash(_("Nada para confirmar — teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        rcfg = brem.config(srv.settings())
        if rcfg["protocol"] != "ftp" or str(rcfg.get("host")) != pend["host"] or int(rcfg["port"]) != int(pend["port"]):
            session.pop("bk_cert", None)
            flash(_("O servidor externo mudou desde o teste — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        try:
            fp = brem.show_fingerprint(brem.probe_cert(pend["host"], int(pend["port"]), float(rcfg["timeout"])))
        except Exception as exc:  # noqa: BLE001
            flash(_("Não consegui conectar em {host}:{port}: {exc}", host=pend['host'], port=pend['port'], exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        if fp != pend["fp"]:
            session.pop("bk_cert", None)
            flash(_("O certificado mudou entre o teste e a confirmação — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("remote") is None:
                data["backup"]["remote"] = CommentedMap()
            data["backup"]["remote"]["tls_fingerprint"] = fp
        srv.settings_edit(mutate, origin="Backup → confiar no certificado FTPS")
        session.pop("bk_cert", None)
        srv.audit("backup-externo-confiar-certificado", f"{pend['host']}:{pend['port']}", certificado=fp)
        flash(_("Certificado {fp} fixado para {host}:{port} (backup.remote.tls_fingerprint). Teste o envio de novo.", fp=fp, host=pend['host'], port=pend['port']), "ok")
        return redirect(url_for("backup_page") + "#externo")

    _bk_running = threading.Lock()

    @app.post("/backup/automatico/rodar")
    @srv.admin_required
    def backup_auto_run_now():
        from ... import __version__
        from ...core import backup_auto as bauto
        if not _bk_running.acquire(blocking=False):
            flash(_("Já há um backup automático rodando."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        s, env, who = srv.settings(), srv._dotenv(), g.user["name"]
        ip = request.remote_addr or ""
        kh, rdir = srv._kh(), srv.reports_dir()

        def job() -> None:
            from ...core import audit as _audit
            try:
                bauto.run(srv.root, srv.state_dir, srv.log_dir, rdir, s, env, who, version=__version__, known_hosts=kh,
                          origin="painel", audit=lambda a, t, **kw: _audit.write(srv.log_dir, who, ip, a, t, **kw))
            finally:
                _bk_running.release()
        threading.Thread(target=job, name="noc-backup-auto", daemon=True).start()
        flash(_("Backup automático iniciado agora (gera, aplica a retenção e envia, se configurado). Recarregue a página em alguns segundos para ver o resultado."), "ok")
        return redirect(url_for("backup_page") + "#automatico")

    @app.post("/backup/enviar")
    @srv.admin_required
    def backup_send():
        from ...core import backup as bk
        from ...core import backup_remote as brem
        name = request.form.get("name", "")
        f = bk.backup_dir(srv.state_dir) / name
        if not bk.LOCAL_NAME_RE.match(name) or not f.is_file():
            abort(404)
        s = srv.settings()
        rcfg = brem.config(s)
        try:
            res = brem.send(f, rcfg, srv._dotenv(), s.get("ssh") or {})
        except brem.UnknownHostKey as exc:
            session["bk_trust"] = {"host": exc.host, "port": exc.port, "type": exc.key.get_name(),
                                   "fp": exc.fingerprint}
            flash(_("Não enviado: {exc}", exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        except brem.RemoteError as exc:
            _remember_cert(exc)
            srv.audit("backup-envio-externo-falhou", name, destino=brem.describe(rcfg), erro=str(exc)[:300])
            flash(_("Não enviado para {rcfg}: {exc}", rcfg=brem.describe(rcfg), exc=exc), "error")
            return redirect(url_for("backup_page"))
        srv.audit("backup-enviado-externo", name, destino=res.location, apagados=len(res.pruned))
        flash(_("Backup {v} enviado: {location}.", v=name, location=res.location) + (_(" Apagados no destino (retenção): {pruned}.", pruned=', '.join(res.pruned))
                                                           if res.pruned else "")
              + (f" {res.prune_note}." if res.prune_note else ""), "ok")
        return redirect(url_for("backup_page"))

    @app.post("/backup/baixar")
    @srv.admin_required
    def backup_download():
        from ...core import backup as bk
        name = request.form.get("name", "")
        f = bk.backup_dir(srv.state_dir) / name
        if not bk.LOCAL_NAME_RE.match(name) or not f.is_file():
            abort(404)
        if not _confirm_password():
            srv.audit("backup-senha-incorreta", name, acao="baixar")
            flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
            return redirect(url_for("backup_page"))
        srv.audit("backup-baixado", name)
        return send_file(f, mimetype="application/octet-stream" if name.endswith(".enc") else "application/gzip",
                         as_attachment=True, download_name=name, max_age=0)
