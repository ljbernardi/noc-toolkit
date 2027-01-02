"""Painel com login: servidor, usuários e firewall da aplicação."""
from __future__ import annotations

import sys
from pathlib import Path

from ..core import i18n
from ..core.i18n import gettext as _
from ..core.settings import load_settings
from .common import EXIT_ERROR, EXIT_OK, _paths


def _web_store(args):
    from ..web.auth import UserStore
    settings_path, _unused = _paths(args)
    st = Path(load_settings(settings_path)["general"].get("state_dir", "state")).expanduser()
    return UserStore((st if st.is_absolute() else Path.cwd() / st) / "web_users.json")


def cmd_web(args) -> int:
    """web: sobe o painel (waitress) — o diretório atual é a instalação."""
    try:
        from waitress import serve

        from ..web.app import create_app
    except ImportError as exc:
        print(_("ERRO: dependência do painel ausente ({exc}) — bash scripts/install_deps.sh -e .", exc=exc.name),
              file=sys.stderr)
        return EXIT_ERROR
    settings_path, inventory_path = _paths(args)
    gargs = []
    if args.settings:
        gargs += ["--settings", str(Path(args.settings).resolve())]
    if args.inventory:
        gargs += ["--inventory", str(Path(args.inventory).resolve())]
    app = create_app(Path.cwd(), settings_path, inventory_path, Path(args.schedule_file).resolve(), gargs)
    store = app.extensions["noc"]["users"]
    if not store.list():
        print(_("AVISO: nenhum usuário — crie o primeiro: noc-toolkit web-user add admin --role admin"), file=sys.stderr)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(_("AVISO: escutando em {host}: prefira 127.0.0.1 atrás do nginx (HTTPS e restrição de acesso)", host=args.host),
              file=sys.stderr)
    print(_("Painel web em http://{host}:{port}/ (Ctrl+C para parar)", host=args.host, port=args.port))
    threads = args.threads
    if threads is None:
        try:
            threads = int((load_settings(settings_path).get("web") or {}).get("threads") or 8)
        except Exception:  # noqa: BLE001
            threads = 8
    threads = max(2, min(64, threads))
    print(_("Threads do painel: {threads}", threads=threads))
    app.config["NOC_THREADS"] = threads
    # o waitress 3 apaga os X-Forwarded-* por padrão: sem isto o painel não sabe que o acesso ao nginx foi por HTTPS.
    # Quem decide se o cabeçalho é confiável é o web/clientip.py (só do loopback ou de web.trusted_proxies).
    serve(app, host=args.host, port=args.port, threads=threads, ident="noc-toolkit",
          clear_untrusted_proxy_headers=False)
    return EXIT_OK


def cmd_web_user(args) -> int:
    """web-user: usuários do painel."""
    import getpass

    from ..web.auth import ROLES, UserError
    store = _web_store(args)

    def ask() -> str:
        if args.password_stdin:
            return sys.stdin.readline().rstrip("\n")
        pw = getpass.getpass(_("Senha (mínimo 10 caracteres): "))
        if pw != getpass.getpass(_("Confirme: ")):
            raise UserError(_("a confirmação não confere"))
        return pw

    try:
        if args.action == "rotate-key":
            from ..core import audit
            from ..core.backup import SESSION_KEY, rotate_session_key
            had = rotate_session_key(store.path.parent)
            log_dir = Path(load_settings(_paths(args)[0])["general"].get("log_dir", "logs")).expanduser()
            audit.write(log_dir if log_dir.is_absolute() else Path.cwd() / log_dir, getpass.getuser(), "cli",
                        "chave-sessao-trocada", SESSION_KEY, havia=had)
            print((_("Chave das sessões apagada") if had else _("Não havia chave de sessão")) + _(" ({session_key}). Reinicie o painel (sudo systemctl restart noc-toolkit-web): ele gera outra e todos entram de novo.", session_key=store.path.parent / SESSION_KEY))
            return EXIT_OK
        if args.action == "list":
            rows = store.list()
            if not rows:
                print(_("Nenhum usuário. Crie o primeiro: noc-toolkit web-user add admin --role admin"))
            for u in rows:
                mfa = _("2FA ativo") if u["totp_enabled"] else _("2FA pendente") if u.get("mfa_required") else _("sem 2FA")
                print(_("{u:<20} {role:<13} {mfa:<13} último acesso: {t}", u=u['name'], role=ROLES[u['role']], mfa=mfa, t=(u.get('last_login') or '—').replace('T', ' ')))
            return EXIT_OK
        if not args.name:
            raise UserError(_("informe o nome do usuário"))
        if args.action == "add":
            store.add(args.name, ask(), args.role or "leitura")
            print(_("Usuário {args} criado ({leitura}).", args=args.name.lower(), leitura=ROLES[args.role or 'leitura']))
        elif args.action == "passwd":
            store.set_password(args.name, ask())
            print(_("Senha de {args} alterada (sessões abertas encerradas).", args=args.name))
        elif args.action == "role":
            if not args.role:
                raise UserError(_("informe --role admin ou --role leitura"))
            store.set_role(args.name, args.role)
            print(_("Perfil de {args}: {role}.", args=args.name, role=ROLES[args.role]))
        elif args.action in ("2fa-on", "2fa-off"):
            store.set_mfa_required(args.name, args.action == "2fa-on")
            print(_("2FA de {args} ", args=args.name) + (_("ativado: no próximo acesso ele cadastra o aplicativo autenticador.")
                                             if args.action == "2fa-on" else _("desativado: entra só com a senha."))
                  + _(" Sessões abertas encerradas."))
        elif args.action == "reset-2fa":
            store.totp_reset(args.name)
            print(_("2FA de {args} desligado: no próximo login ele cadastra o aplicativo de novo.", args=args.name))
        elif args.action == "del":
            store.delete(args.name)
            print(_("Usuário {args} apagado.", args=args.name))
    except UserError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def cmd_web_firewall(args) -> int:
    """web-firewall: bloqueios de IP e lista branca do painel (o mesmo estado da tela)."""
    import getpass
    from datetime import datetime as _dt

    from ..core import audit
    from ..web.firewall import (MANUAL_CHOICES, Firewall, FirewallError, human, note_label, nft_script,
                               parse_policy, policy_text, stage_label)
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    g = settings["general"]
    pol, warns = parse_policy((settings.get("web") or {}).get("firewall"))
    for w in warns:
        print(_("AVISO: {w}", w=w), file=sys.stderr)
    st = Path(str(g.get("state_dir", "state"))).expanduser()
    st = st if st.is_absolute() else Path.cwd() / st
    log_dir = Path(str(g.get("log_dir", "logs"))).expanduser()
    log_dir = log_dir if log_dir.is_absolute() else Path.cwd() / log_dir
    fw = Firewall(st / "web_firewall.json", pol, ban_log=log_dir / "web-firewall.log")
    who = getpass.getuser()
    if args.action == "geo-update":
        from ..web.geo import SOURCE_V4, SOURCE_V6, GeoError
        from ..web.geo import update as geo_update
        files = {}
        for spec in args.from_file:
            cc, _unused, fn = spec.partition("=")
            try:
                files[cc.strip().upper()] = Path(fn).expanduser().read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                print(_("ERRO: --from-file {spec}: {exc}", spec=spec, exc=exc), file=sys.stderr)
                return EXIT_ERROR
        from ..web.geo import LOOKUP_SOURCE, record_run, run_origin, update_lookup
        ccs = pol["geo"]["countries"] or list(files)
        rc = EXIT_OK
        notes: list[str] = []
        if ccs:
            try:
                res = geo_update(st / "geoip", ccs, pol["geo"]["source_v4"] or SOURCE_V4,
                                 pol["geo"]["source_v6"] or SOURCE_V6, files=files)
                audit.write(log_dir, who, "cli", "firewall-paises-atualizado", ",".join(res["countries"]),
                            ipv4=res["total_v4"], ipv6=res["total_v6"])
                for cc, d in res["per_country"].items():
                    print(_("  {cc}: {v4} redes IPv4, {v6} IPv6 ({source})", cc=cc, v4=d['v4'], v6=d['v6'], source=d['source']))
                notes.append(_("redes de {countries}: {total_v4} IPv4, {total_v6} IPv6", countries=', '.join(res['countries']), total_v4=res['total_v4'], total_v6=res['total_v6']))
                print(_("Redes permitidas gravadas em {json}", json=st / 'geoip' / 'allow.json')
                      + ("" if pol["geo"]["countries"] else
                         _(" — ligue com web.firewall.geo.allow_countries no settings.yaml")))
            except GeoError as exc:
                audit.write(log_dir, who, "cli", "firewall-paises-falhou", ",".join(ccs), erro=str(exc)[:200])
                print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
                notes.append(_("ERRO nas redes: {exc}", exc=exc))
                rc = EXIT_ERROR
        else:
            print(_("Bloqueio por país desligado (web.firewall.geo.allow_countries vazio): redes não baixadas."))
        if pol["geo"]["lookup"] or args.lookup_file:
            try:
                data = Path(args.lookup_file).expanduser().read_bytes() if args.lookup_file else None
                m = update_lookup(st / "geoip", pol["geo"]["lookup_source"] or LOOKUP_SOURCE, data=data,
                                  force=args.force)
                if m is None:
                    print(_("Base de países (país de cada IP) já é deste mês."))
                    notes.append(_("base de países já era deste mês"))
                else:
                    audit.write(log_dir, who, "cli", "firewall-base-paises", m["source"], ipv4=m["v4"], ipv6=m["v6"])
                    print(_("Base de países atualizada: {v4} faixas IPv4 e {v6} IPv6 ({source})", v4=m['v4'], v6=m['v6'], source=m['source']))
                    notes.append(_("base de países: {v4} faixas IPv4, {v6} IPv6", v4=m['v4'], v6=m['v6']))
            except (GeoError, OSError) as exc:
                print(_("ERRO: base de países: {exc}", exc=exc), file=sys.stderr)
                notes.append(_("ERRO na base de países: {exc}", exc=exc))
                rc = EXIT_ERROR
        try:
            record_run(st / "geoip", run_origin(), rc == EXIT_OK, notes or [_("nada a atualizar")])
        except OSError as exc:
            print(_("AVISO: não gravei o histórico ({exc})", exc=exc), file=sys.stderr)
        return rc
    if args.action == "nft-sync":
        bans = fw.server_bans()
        fw.sync_geo(pol)
        geo_nets = None
        if fw.load().get("geo", {}).get("server"):
            import json as _json

            from ..web.firewall import geo_sets
            try:
                gdata = _json.loads((st / "geoip" / "allow.json").read_text(encoding="utf-8"))
                geo_nets = geo_sets(gdata, fw.load()["allow"].keys()) if gdata.get("v4") or gdata.get("v6") else None
            except (OSError, ValueError):
                print(_("AVISO: bloqueio por país sem a lista de redes — rode geo-update"), file=sys.stderr)
        script = nft_script(bans, pol["server"]["ports"], geo=geo_nets)
        if args.print_only:
            print(script, end="")
            return EXIT_OK
        if pol["server"]["method"] != "nftables":
            print(_("web.firewall.server_ban.method não é 'nftables': nada a aplicar (use --print para ver)"))
            return EXIT_OK
        import shutil as _sh
        import subprocess as _sp
        nft = _sh.which("nft") or "/usr/sbin/nft"
        r = _sp.run([nft, "-f", "-"], input=script, text=True, capture_output=True, check=False)
        if r.returncode != 0:
            print(_("ERRO: nft: {stdout} (rode como root)", stdout=r.stderr.strip() or r.stdout.strip()), file=sys.stderr)
            return EXIT_ERROR
        print(_("nftables: tabela inet noc_toolkit com {n} endereço(s) bloqueado(s)", n=len(bans)))
        return EXIT_OK
    if args.action != "list" and not args.address:
        print(_("ERRO: {action} precisa do IP ou rede", action=args.action), file=sys.stderr)
        return EXIT_ERROR
    try:
        if args.action == "unblock":
            if not fw.unblock(args.address):
                print(_("{address}: não estava bloqueado (veja web-firewall list)", address=args.address))
                return EXIT_OK
            audit.write(log_dir, who, "cli", "firewall-desbloqueio", args.address)
            print(_("{address} desbloqueado.", address=args.address))
        elif args.action == "block":
            k = fw.block(args.address, MANUAL_CHOICES[args.duration], who, args.note)
            audit.write(log_dir, who, "cli", "firewall-bloqueio-manual", k, duracao=args.duration, nota=args.note)
            print(_("{k} bloqueado ({duration}).", k=k, duration=_('sem prazo') if args.duration == 'perm' else args.duration))
        elif args.action == "allow":
            k = fw.allow(args.address, who, args.note)
            audit.write(log_dir, who, "cli", "firewall-lista-branca-add", k, nota=args.note)
            print(_("{k} na lista branca.", k=k))
        elif args.action == "disallow":
            if fw.disallow(args.address):
                audit.write(log_dir, who, "cli", "firewall-lista-branca-remove", args.address)
                print(_("{address} saiu da lista branca.", address=args.address))
            else:
                print(_("{address} não está na lista branca.", address=args.address))
        else:
            s = fw.summary()
            print(_("Política: {pol}; zera após {reset_after} sem falhas", pol=policy_text(pol), reset_after=human(pol['reset_after'])))
            sm = pol["server"]
            print(_("Bloqueio no servidor: ") + (_("desligado") if sm["method"] == "none" else
                  _(_("{method} a partir de {min_block} — {n} endereço(s) agora"), method=sm["method"], min_block=human(sm["min_block"]), n=len(s["server"]))))
            from ..web.firewall import server_status
            from ..web.geo import GeoAllow
            gmeta = GeoAllow(st / "geoip").loaded()
            fw.sync_geo(pol)
            if sm["method"] != "none":
                print(_("  situação: {text_}", text_=server_status(fw, pol, gmeta)['text']))
            gc = pol["geo"]["countries"]
            print(_("Bloqueio por país: ") + (_("desligado") if not gc else
                  _("só {gc} — ", gc=', '.join(gc)) + (_("{total_v4} redes IPv4 e {total_v6} IPv6", total_v4=gmeta['total_v4'], total_v6=gmeta['total_v6'])
                                              if gmeta else _(_("SEM a lista de redes (ninguém bloqueado): rode geo-update")))))
            if gc or pol["geo"]["lookup"]:
                from ..web.geo import runs_status
                rs = runs_status(st / "geoip")
                la = rs["last_auto"]
                print(_("Atualização automática dos países: {text_}", text_=rs['text'])
                      + (_(" (última: {m}, {falhou})", m=i18n.fmt_dt(_dt.fromtimestamp(la['ts'])), falhou='ok' if la['ok'] else _('FALHOU')) if la else ""))
            print(_("Falhas de login nas últimas 24 h: {fails_24h} de {ips_24h} IP(s)", fails_24h=s['fails_24h'], ips_24h=s['ips_24h']))
            print(_("Bloqueios ativos ({n}):", n=len(s['blocks'])))
            for b in s["blocks"]:
                until = i18n.fmt_dt(_dt.fromtimestamp(b["until"])) if b["until"] else _("sem prazo")
                kind = _("automático ({stage})", stage=stage_label(pol, b['stage'])) if b["kind"] == "auto" else _("manual")
                kind += _(" +servidor") if b.get("server") else ""
                left = _(", falta {left}", left=human(b['left'])) if b.get("left") else ""
                print(_("  {key:<20} {kind:<22} até {until}{left}", key=b['key'], kind=kind, until=until, left=left))
            print(_("Lista branca ({n}):", n=len(s['allow'])))
            for a in s["allow"]:
                print(f"  {a['key']:<20} {note_label(a.get('note'))}")
    except FirewallError as exc:
        print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK
