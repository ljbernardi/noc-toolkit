"""Backup, restauração e troca da criptografia dos backups."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from ..core.i18n import gettext as _
from ..core.settings import load_settings
from .common import EXIT_ERROR, EXIT_OK, _paths
from .ssh import _auto_hostkeys


def cmd_backup(args) -> int:
    """backup / restore: dados da aplicação, com registro na auditoria."""
    import getpass

    from .. import __version__
    from ..core import audit
    from ..core import backup as bk
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    g = settings["general"]
    root = Path.cwd()

    def rel(v):
        q = Path(str(v)).expanduser()
        return q if q.is_absolute() else root / q
    state_dir, log_dir, reports = rel(g.get("state_dir", "state")), rel(g.get("log_dir", "logs")), \
        rel(g.get("output_dir", "reports"))
    who = getpass.getuser()
    from ..core.hostkeys import target_file
    kh = target_file(settings["ssh"])
    from ..core.backup_crypt import PASSWORD_ENV as ENC_ENV
    # o backup não carrega o .env inteiro (não precisa das senhas dos equipamentos): só as variáveis NOC_BACKUP_*
    # (servidor externo, S3, criptografia), que o cron precisa para enviar, testar e decifrar
    benv = dict(os.environ)
    try:
        from dotenv import dotenv_values
        envf = root / ".env"
        if envf.is_file():
            benv.update({k: v for k, v in dotenv_values(envf).items() if k.startswith("NOC_BACKUP_") and v
                         and k not in os.environ})
    except (ImportError, OSError):
        pass

    def enc_password() -> str | None:
        pw = benv.get(ENC_ENV)
        if not pw and sys.stdin.isatty():
            pw = getpass.getpass(_("Senha de criptografia do backup: "))
        return pw or None

    if args.command == "backup" and getattr(args, "verify", None) is not None:
        from datetime import datetime

        from ..core import backup_verify
        name = "" if args.verify == "__ultimo__" else args.verify
        res = backup_verify.run(state_dir, settings, benv, who, origin="cron", name=name,
                                source="local" if args.local else "",
                                audit=lambda a, t, **kw: audit.write(log_dir, who, "cron", a, t, **kw))
        stamp = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        if res["ok"]:
            sm = res["summary"]
            print(_("[{stamp}] teste de restauração OK: {file} ({source}", stamp=stamp, file=res['file'], source=_(res['source']))
                  + (_(", decifrado") if res.get("decrypted") else "") + _("): {files} arquivo(s) conferidos, backup de {created}", files=sm['files'], created=sm.get('created')) + (_("; alarme encerrado") if res["alarm_change"] == "encerrado" else ""))
            return EXIT_OK
        print(_(_("[{stamp}] teste de restauração FALHOU ({source}{v}): {error}"), stamp=stamp, source=_(res["source"]), v=': ' + res["file"] if res.get("file") else '', error=res.get("error")) + (_("; alarme aberto no painel") if res["alarm_change"] == "aberto" else ""),
              file=sys.stderr)
        return EXIT_ERROR
    if args.command == "backup" and getattr(args, "action", None) == "re-encrypt":
        return _backup_reencrypt(args, settings, state_dir, benv, enc_password,
                                 lambda a, t, **kw: audit.write(log_dir, who, "cli", a, t, **kw))
    if args.command == "backup" and getattr(args, "decrypt", ""):
        from ..core.backup_crypt import CryptError, decrypt_file, is_encrypted, plain_name
        src = Path(args.decrypt)
        if not src.is_file() or not is_encrypted(src):
            print(_("ERRO: {src} não existe ou não é um backup cifrado pelo noc-toolkit", src=src), file=sys.stderr)
            return EXIT_ERROR
        dest = src.with_name(plain_name(src.name))
        if dest == src or dest.exists():
            dest = src.with_name(plain_name(src.name).removesuffix(".tar.gz") + "_decifrado.tar.gz")
        pw = enc_password()
        if not pw:
            print(_("ERRO: informe a senha (variável {enc_env} ou terminal)", enc_env=ENC_ENV), file=sys.stderr)
            return EXIT_ERROR
        try:
            decrypt_file(src, dest, pw)
        except CryptError as exc:
            print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        print(_("Decifrado: {dest} — restaure com: noc-toolkit restore {dest}", dest=dest))
        return EXIT_OK
    if args.command == "backup" and getattr(args, "send", ""):
        from ..core import backup_remote
        src = Path(args.send)
        if not src.is_file():
            src = bk.backup_dir(state_dir) / args.send
        if not src.is_file():
            print(_("ERRO: backup {send} não encontrado", send=args.send), file=sys.stderr)
            return EXIT_ERROR
        rcfg = backup_remote.config(settings)
        try:
            res = backup_remote.send(src, rcfg, benv, settings.get("ssh") or {})
        except backup_remote.RemoteError as exc:
            audit.write(log_dir, who, "cli", "backup-envio-externo-falhou", src.name, erro=str(exc)[:300])
            print(_("ERRO: envio para {rcfg}: {exc}", rcfg=backup_remote.describe(rcfg), exc=exc), file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "backup-enviado-externo", src.name, destino=res.location,
                    apagados=len(res.pruned))
        print(_("Enviado: {location}", location=res.location) + (_("; apagados no destino: {pruned}", pruned=', '.join(res.pruned)) if res.pruned else "")
              + (f" ({res.prune_note})" if res.prune_note else ""))
        return EXIT_OK
    if args.command == "backup" and getattr(args, "auto", False):
        from ..core import backup_auto
        from datetime import datetime
        st = backup_auto.run(root, state_dir, log_dir, reports, settings, benv, who,
                             version=__version__, known_hosts=kh, origin="cron",
                             audit=lambda a, t, **kw: audit.write(log_dir, who, "cron", a, t, **kw))
        stamp = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        if st.get("file"):
            print(_("[{stamp}] backup automático: {file} ({size:.1f} MB)", stamp=stamp, file=st['file'], size=st['size'] / 1048576)
                  + (_("; apagados (retenção): {pruned_local}", pruned_local=', '.join(st['pruned_local'])) if st["pruned_local"] else ""))
        r = st.get("remote")
        if r:
            print(_("[{stamp}] envio para {target}: ", stamp=stamp, target=r['target']) + (_("OK {location}", location=r.get('location')) if r["ok"] else
                                                               _("ERRO {error}", error=r.get('error'))))
        if st.get("error"):
            print(_("[{stamp}] ERRO: {error}", stamp=stamp, error=st['error']), file=sys.stderr)
        return EXIT_OK if st.get("ok") else EXIT_ERROR
    if args.command == "backup":
        try:
            dest = bk.create(root, state_dir, log_dir, reports, who, with_reports=args.with_reports, known_hosts=kh,
                             label=args.label, version=__version__,
                             encrypt_password=bk.local_password(settings, benv))
        except (OSError, bk.BackupError) as exc:
            audit.write(log_dir, who, "cli", "backup-falhou", "", erro=str(exc)[:200])
            print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "backup-gerado", dest.name, tamanho=dest.stat().st_size,
                    relatorios=args.with_reports, cifrado=dest.name.endswith(".enc"))
        print(_("Backup: {resolve} ({st_size:.1f} MB) — contém senhas, guarde com cuidado", resolve=dest.resolve(), st_size=dest.stat().st_size / 1048576))
        return EXIT_OK
    src = orig = Path(args.file)
    pw_used: str | None = None
    try:
        from ..core.backup_crypt import is_encrypted
        if is_encrypted(src):
            pw_used = enc_password()
            src = bk.decrypt_for_restore(src, state_dir, pw_used)
        man = bk.inspect(src)
    except bk.BackupError as exc:
        if src != orig:
            src.unlink(missing_ok=True)
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    try:
        return _cli_restore(args, bk, src, man, root, state_dir, log_dir, reports, who, kh, settings, benv, pw_used)
    finally:
        if src != orig:                    # cópia decifrada temporária: não fica em claro no disco
            src.unlink(missing_ok=True)


def _backup_reencrypt(args, settings: dict, state_dir: Path, benv: dict, enc_password, audit_fn) -> int:
    """backup re-encrypt: .enc antigos (scrypt mais fraco) regravados com os parâmetros atuais."""
    import tempfile

    from ..core import backup as bk
    from ..core import backup_remote as brem
    from ..core.backup_crypt import CURRENT_PARAMS, CryptError, outdated, params_of, reencrypt_file
    cur = "N=2^%d r=%d p=%d" % CURRENT_PARAMS
    bdir = bk.backup_dir(state_dir)
    if args.files:
        local = [Path(f) if ("/" in f or Path(f).is_file()) else bdir / f for f in args.files]
    else:
        local = sorted(bdir.glob("*.enc")) if bdir.is_dir() else []
    todo, skipped, bad = [], [], []
    for p in local:
        try:
            (todo if args.force or outdated(p) else skipped).append(p)
        except (OSError, CryptError) as exc:
            bad.append(f"{p.name}: {exc}")
    rcfg = brem.config(settings)
    remote_todo: list[str] = []
    if args.remote:
        if not rcfg.get("enabled"):
            print(_("ERRO: --remote sem servidor externo ligado (backup.remote.enabled)"), file=sys.stderr)
            return EXIT_ERROR
        try:
            names = [b["name"] for b in brem.list_remote(rcfg, benv, settings.get("ssh") or {})
                     if b["name"].endswith(".enc") and (not args.files or b["name"] in args.files)]
        except brem.RemoteError as exc:
            print(_("ERRO: não consegui listar o servidor externo: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        remote_todo = names           # parâmetros só aparecem depois de baixar: --dry-run lista todos
    print(_("Parâmetros atuais do scrypt: {cur}", cur=cur))
    for p in todo:
        try:
            print(_("  regravar {p} (hoje N=2^%d r=%d p=%d)", p=p.name) % params_of(p))
        except (OSError, CryptError):
            print(_("  regravar {p}", p=p.name))
    for p in skipped:
        print(_("  já atual {p}", p=p.name))
    for n in remote_todo:
        print(_("  servidor externo: {n} (baixa e confere)", n=n))
    for b in bad:
        print(_("  ERRO {b}", b=b), file=sys.stderr)
    if args.dry_run or not (todo or remote_todo):
        if not (todo or remote_todo):
            print(_("Nada para regravar."))
        return EXIT_ERROR if bad else EXIT_OK
    pw = enc_password()
    if not pw:
        from ..core.backup_crypt import PASSWORD_ENV
        print(_("ERRO: informe a senha (variável {password_env} ou terminal)", password_env=PASSWORD_ENV), file=sys.stderr)
        return EXIT_ERROR
    done = 0
    for p in todo:
        try:
            old = params_of(p)
            reencrypt_file(p, pw)
            done += 1
            print(f"OK {p.name}")
            audit_fn("backup-recifrado", p.name, de="N=2^%d r=%d p=%d" % old, para=cur)
        except (OSError, CryptError) as exc:
            bad.append(f"{p.name}: {exc}")
            print(_("ERRO {p}: {exc} (original intacto)", p=p.name, exc=exc), file=sys.stderr)
    for n in remote_todo:
        with tempfile.TemporaryDirectory(dir=bdir if bdir.is_dir() else None, prefix=".recifrar-") as td:
            try:
                got = brem.fetch(rcfg, benv, n, Path(td), settings.get("ssh") or {})
                if not args.force and not outdated(got):
                    print(_("já atual (servidor externo) {n}", n=n))
                    continue
                old = params_of(got)
                reencrypt_file(got, pw)
                brem.send(got, dict(rcfg, keep=0, encrypt=False), benv, settings.get("ssh") or {})
                done += 1
                print(_("OK (servidor externo) {n}", n=n))
                audit_fn("backup-recifrado", n, origem=brem.describe(rcfg), de="N=2^%d r=%d p=%d" % old, para=cur)
            except (OSError, CryptError, brem.RemoteError) as exc:
                bad.append(f"{n}: {exc}")
                print(_("ERRO (servidor externo) {n}: {exc} (o arquivo de lá não foi trocado)", n=n, exc=exc), file=sys.stderr)
    print(_("Regravados: {done}; com erro: {n}", done=done, n=len(bad)))
    return EXIT_ERROR if bad else EXIT_OK


def _cli_restore(args, bk, src, man, root, state_dir, log_dir, reports, who, kh, settings, benv, pw_used) -> int:
    from .. import __version__
    from ..core import audit
    print(_("Backup de {created} por {user} (v{version}): {n} arquivo(s)", created=man.get('created'), user=man.get('user'), version=man.get('version'), n=len(man['files'])))
    if args.check:
        print(_("OK: arquivo conferido (manifesto e caminhos)."))
        return EXIT_OK
    if not args.yes:
        if not sys.stdin.isatty() or input(_("Restaurar sobre a instalação atual? Digite RESTAURAR: ")).strip() != "RESTAURAR":
            print(_("Cancelado."))
            return EXIT_ERROR
    try:
        try:
            pre_pw = bk.local_password(settings, benv)
        except bk.BackupError:
            pre_pw = pw_used
            if not pre_pw:
                print(_("AVISO: backup.encrypt_local ligado e sem a senha de criptografia: a cópia do estado anterior fica em claro."), file=sys.stderr)
        pre = bk.create(root, state_dir, log_dir, reports, who, with_reports=bool(man.get("with_reports")),
                        known_hosts=kh, label="antes-da-restauracao", version=__version__,
                        encrypt_password=pre_pw)
        audit.write(log_dir, who, "cli", "backup-gerado", pre.name, motivo="automático antes da restauração")
        res = bk.restore(src, root, state_dir, reports, known_hosts=kh, php_config=args.with_php_config)
    except (OSError, bk.BackupError) as exc:
        audit.write(log_dir, who, "cli", "backup-restauracao-falhou", src.name, erro=str(exc)[:300])
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    audit.write(log_dir, who, "cli", "backup-restaurado", src.name, arquivos=len(res["restored"]),
                chave_sessao_trocada=res.get("session_key_rotated", False),
                gerado_em=man.get("created"), gerado_por=man.get("user"), copia_anterior=pre.name)
    print(_("Restaurado: {n} arquivo(s). Cópia do estado anterior: {pre}", n=len(res['restored']), pre=pre))
    if bk.PHP_CONFIG in res.get("skipped", []):
        print(_("{php_config} do backup não foi restaurado (código PHP): o atual ficou. Para trazê-lo, confira o arquivo e use --with-php-config.", php_config=bk.PHP_CONFIG))
    if res.get("known_hosts_added"):
        print(_("known_hosts: {known_hosts_added} host key(s) do backup acrescentada(s) em {kh} (as já conhecidas não foram trocadas)", known_hosts_added=res['known_hosts_added'], kh=kh))
    print(_("O log de auditoria não foi alterado. A chave das sessões do painel foi trocada (a do backup nunca é restaurada). Reinicie o painel: sudo systemctl restart noc-toolkit-web"))
    if not args.no_hostkeys:
        _auto_hostkeys(args, None, _("restauração"))
    return EXIT_OK
