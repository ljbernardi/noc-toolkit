"""Conferência da configuração, módulos disponíveis, keyring e identificação da empresa."""
from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

from ..core.i18n import gettext as _
from ..core.credentials import keyring_set
from ..core.inventory import filter_devices, load_inventory
from ..core.settings import ConfigError, load_settings
from ..modules import REGISTRY
from .common import EXIT_ERROR, EXIT_OK, _filter_text, _paths
from .inventory import _check_tags


def cmd_list_modules() -> int:
    for name, m in REGISTRY.items():
        print(f"{name:<12} {m.title} — {_(m.description)}")
    return EXIT_OK


KNOWN_HOSTS_LIST_MAX = 30     # check-config lista até isso; o resto vira "e mais N"


def _check_known_hosts(devices, ssh: dict, filters: str = "") -> None:
    """Equipamentos do inventário sem host key conhecida: falhariam com "Host key desconhecida" na coleta."""
    from ..core.sshinfo import host_lookup_key, missing_host_keys

    missing, used = missing_host_keys(devices, ssh)
    if not missing:
        print(_("[OK]  known_hosts: os {n} equipamentos do inventário têm host key conhecida", n=len(devices)))
        return
    files = ", ".join(str(f) for f in used) or _("nenhum arquivo encontrado")
    print(_("[AVISO] {n} de {n2} equipamentos sem host key no known_hosts ({files}) — a coleta neles falha com 'Host key desconhecida':", n=len(missing), n2=len(devices), files=files))
    for d in missing[:KNOWN_HOSTS_LIST_MAX]:
        via = (_("  (via jump host {jump_host}: aceita na coleta se o jump host já conhecer a chave)", jump_host=d.jump_host)
               if getattr(d, "jump_host", "") else "")
        print(f"        {d.name:<24} {host_lookup_key(d)}{via}")
    if len(missing) > KNOWN_HOSTS_LIST_MAX:
        print(_("        ... e mais {n}", n=len(missing) - KNOWN_HOSTS_LIST_MAX))
    print(_("        Adicione (confira as fingerprints): scripts/add_known_hosts.sh -i")
          + (f" {filters}" if filters else "") + _("   (gera a lista do inventário e adiciona)"))
    print(_("        (usa ssh-keyscan e, nos equipamentos que só aceitam SHA-1, o ssh com esses algoritmos)"))


def cmd_check_config(args) -> int:
    settings_path, inventory_path = _paths(args)
    ok = True
    settings = load_settings(settings_path)
    print(f"[OK]  settings: {settings['_source']}")
    from ..core.settings import identity
    ident = identity(settings)
    print(_("[OK]  identificação: {header}", header=ident['header']) + ("" if ident["organization"] else
          _(" (sem general.organization: noc-toolkit identity -i)")))
    from ..core.settings import logo_check, logo_path
    lp = logo_path(settings)
    if lp is not None:
        why = logo_check(lp) if lp.is_file() else _("general.logo: {lp} não existe", lp=lp)
        print(_("[AVISO] {why} — os relatórios saem sem logotipo", why=why) if why else _("[OK]  logotipo: {lp}", lp=lp))
    from ..core.settings import brand_colors as _bc, color_theme as _ct
    _c, _cw = _bc(settings)
    _th, _thw = _ct(settings)
    if _thw:
        print(_("[AVISO] {thw} — usando o tema padrão", thw=_thw))
    elif _th != "padrao":
        print(_("[OK]  tema de cores: {th}", th=_th))
    if _cw:
        print(_("[AVISO] {w}", w=_cw) if _c else _("[AVISO] {cw} — usando a cor padrão", cw=_cw))
    elif _c:
        print(_("[OK]  cor da empresa: {color}", color=_c['color']))
    from ..web.firewall import parse_policy, policy_text
    fpol, fwarns = parse_policy((settings.get("web") or {}).get("firewall"))
    for w in fwarns:
        print(_("[AVISO] {w}", w=w))
    if not fwarns:
        sb = fpol["server"]["method"]
        print(_("[OK]  firewall do painel: {fpol}", fpol=policy_text(fpol)) + ("" if sb == "none" else _("; servidor: {sb}", sb=sb)))
    fp = logo_path(settings, "favicon")
    if fp is not None:
        why = logo_check(fp, "favicon") if fp.is_file() else _("general.favicon: {fp} não existe", fp=fp)
        print(_("[AVISO] {why} — a aba usa o logotipo", why=why) if why else f"[OK]  favicon: {fp}")
    import paramiko
    if int(paramiko.__version__.split(".")[0]) >= 5:
        print(_("[AVISO] paramiko {paramiko}: sem os algoritmos SSH com SHA-1 que equipamentos antigos exigem (erro 'no acceptable kex algorithm') — rode 'pip install -e .' para voltar ao 4.x", paramiko=paramiko.__version__))
    else:
        print(_("[OK]  paramiko {paramiko} (aceita algoritmos SSH antigos com SHA-1)", paramiko=paramiko.__version__))
    devices = load_inventory(inventory_path)
    by_platform: dict[str, int] = {}
    for d in devices:
        by_platform[d.platform] = by_platform.get(d.platform, 0) + 1
    print(_("[OK]  inventário: {inventory_path} — {n} equipamentos ({by_platform})", inventory_path=inventory_path, n=len(devices), by_platform=', '.join(f'{k}: {v}' for k, v in sorted(by_platform.items()))))
    _check_tags(devices)
    per_profile = {p: sum(1 for d in devices if d.credential == p) for p in {d.credential for d in devices}}
    for profile in sorted(per_profile):
        cfg = settings["credentials"].get(profile)
        if cfg is None:
            import difflib
            near = difflib.get_close_matches(profile, list(settings["credentials"]), n=1, cutoff=0.6)
            print(_("[ERRO] perfil '{profile}' usado no inventário ({profile2} equipamento(s)) não existe em settings.yaml", profile=profile, profile2=per_profile[profile]) + (_(" — seria '{name}'?", name=near[0]) if near else ""))
            ok = False
            continue
        user_ok = bool(os.environ.get(cfg.get("username_env", "")) or cfg.get("username"))
        pass_ok = bool(os.environ.get(cfg.get("password_env", "")) or cfg.get("key_file"))
        status = "OK " if user_ok and pass_ok else _("AVISO")
        en = ""
        if cfg.get("enable_password_env"):
            en_ok = bool(os.environ.get(str(cfg["enable_password_env"])))
            en = (_(", senha de enable definida") if en_ok else
                  _(", senha de enable em branco ({enable_password_env} não definida)", enable_password_env=cfg['enable_password_env']))
            status = status if en_ok else _("AVISO")
        elif str(cfg.get("enable_password", "")).lower() == "login":
            en = _(", senha de enable = a do login")
        else:
            en = _(", senha de enable em branco")
        print(_("[{status}] perfil '{profile}' ({profile2} equipamento(s)): usuário {ausente}, senha/chave {usado}{en}", status=status, profile=profile, profile2=per_profile[profile], ausente=_('definido') if user_ok else _('ausente'), usado=_('definida') if pass_ok else _('ausente (keyring ou prompt será usado)'), en=en))
    for profile in sorted(set(settings["credentials"]) - set(per_profile)):
        print(_("[INFO] perfil '{profile}' definido em settings.yaml e não usado no inventário", profile=profile))
    from ..core import jumphost as _jh
    _jprobs = _jh.problems(settings, devices)
    for pr in _jprobs:
        print(_("[ERRO] {pr}", pr=pr))
    ok = ok and not _jprobs
    for jn, js in sorted(_jh.specs(settings).items()):
        n = sum(1 for d in devices if d.jump_host == jn)
        print(_("[OK]  jump host '{jn}': {host}:{port}, perfil {credential}, {n} equipamento(s)", jn=jn, host=js.host, port=js.port, credential=js.credential, n=n)
              + (_(", caminho {path}", path=_jh.chain_text(jn, settings)) if js.via else "")
              + ("" if js.learn_host_keys else _(", sem aprender chaves pelo jump host")))
    sel = filter_devices(devices, args.device, args.site, args.role, args.tag, args.platform, args.credential)
    flt = _filter_text(args)
    if flt:
        print(_("[OK]  filtros {flt}: {n} de {n2} equipamentos na verificação de host keys", flt=flt, n=len(sel), n2=len(devices)))
        if not sel:
            print(_("[AVISO] nenhum equipamento com esses filtros"))
    ssh = settings["ssh"]
    if ssh.get("strict_host_key_checking", True):
        kh = Path(ssh.get("known_hosts_file", "~/.ssh/known_hosts")).expanduser()
        print(_("[{aviso}] verificação de host key ativa — known_hosts: {kh}{existe}", aviso='OK ' if kh.exists() else _('AVISO'), kh=kh, existe='' if kh.exists() else _(' (não existe)')))
        if sel:
            # o script aceita -t e -c (os outros filtros ficam só aqui)
            script_flt = " ".join([f"-t {t}" for t in args.tag or []] + [f"-c {c}" for c in args.credential or []])
            _check_known_hosts(sel, ssh, script_flt)
    else:
        print(_("[AVISO] strict_host_key_checking desativado: vulnerável a MITM"))
    if getattr(args, "write_missing", None):
        from ..core.sshinfo import missing_host_keys, write_missing_list

        missing, _unused = missing_host_keys(sel, ssh)
        path = write_missing_list(missing, Path(args.write_missing), inventory_path,
                                  filters=flt)
        print(_("[OK]  {n} equipamentos sem host key gravados em {path}", n=len(missing), path=path)
              + (_(" — rode scripts/add_known_hosts.sh") if missing else ""))
    return EXIT_OK if ok else EXIT_ERROR


def cmd_keyring_set(args) -> int:
    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    cfg = settings["credentials"].get(args.profile)
    if cfg is None:
        raise ConfigError(_("Perfil '{profile}' não existe em settings.yaml", profile=args.profile))
    username = os.environ.get(cfg.get("username_env", ""), "") or cfg.get("username") or input(_("Usuário: ")).strip()
    p1 = getpass.getpass(_("Senha para {username} [{profile}]: ", username=username, profile=args.profile))
    p2 = getpass.getpass(_("Confirme a senha: "))
    if not p1 or p1 != p2:
        print(_("Senhas vazias ou diferentes."), file=sys.stderr)
        return EXIT_ERROR
    keyring_set(args.profile, username, p1)
    print(_("Senha gravada no keyring (serviço 'noc-toolkit', conta '{profile}:{username}').", profile=args.profile, username=username))
    return EXIT_OK


def cmd_identity(args) -> int:
    """identity: mostra ou grava provedor, setor e logotipo no settings.yaml."""
    from ..core.settings import LOGO_MAX_BYTES, identity, identity_mutator, install_dir, logo_check, logo_path
    from ..core.yamledit import edit_inventory

    settings_path, _unused = _paths(args)
    settings = load_settings(settings_path)
    cur = identity(settings)
    g = settings.get("general") or {}
    want: dict[str, str | None] = {}
    if args.interactive:
        if not sys.stdin.isatty():
            print(_("ERRO: --interactive precisa de terminal; use -o e -d"), file=sys.stderr)
            return EXIT_ERROR
        org = input(_("Provedor/empresa [{v}]: ", v=g.get('organization') or '')).strip()
        dept = input(_("Setor [{department}]: ", department=cur['department'])).strip()
        if org:
            want["organization"] = org
        if dept:
            want["department"] = dept
    for key in ("organization", "department"):
        v = getattr(args, key)
        if v is not None:
            if not v.strip() or len(v) > 120 or any(c in v for c in "\r\n"):
                print(_("ERRO: {key} vazio, com quebra de linha ou maior que 120 caracteres", key=key), file=sys.stderr)
                return EXIT_ERROR
            want[key] = v.strip()
    if args.logo:
        p = Path(args.logo).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full) if full.is_file() else _("general.logo: {full} não existe", full=full)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["logo"] = args.logo
    if args.no_logo:
        want["logo"] = None
    if args.logo_dark:
        p = Path(args.logo_dark).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full, "logo_dark") if full.is_file() else _("general.logo_dark: {full} não existe", full=full)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["logo_dark"] = args.logo_dark
    if args.no_logo_dark:
        want["logo_dark"] = None
    if args.favicon:
        p = Path(args.favicon).expanduser()
        full = p if p.is_absolute() else install_dir(settings) / p
        why = logo_check(full, "favicon") if full.is_file() else _("general.favicon: {full} não existe", full=full)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["favicon"] = args.favicon
    if args.no_favicon:
        want["favicon"] = None
    if args.color:
        from ..core.settings import brand_color_check
        c, why = brand_color_check(args.color)
        if why:
            print(_("ERRO: {why}", why=why), file=sys.stderr)
            return EXIT_ERROR
        want["brand_color"] = c
    if args.no_color:
        want["brand_color"] = None
    if args.theme:
        want["color_theme"] = None if args.theme == "padrao" else args.theme
        want["brand_color"] = None

    if not want:
        lp = logo_path(settings)
        print(_("Provedor:   {organization}", organization=cur['organization'] or _('(não preenchido — general.organization)')))
        print(_("Setor:      {department}", department=cur['department']))
        print(_("Cabeçalho:  {header}", header=cur['header']))
        if lp is None:
            print(_("Logotipo:   (nenhum — general.logo)"))
        else:
            why = logo_check(lp) if lp.is_file() else _("{lp} não existe", lp=lp)
            print(_("Logotipo:   {lp}", lp=lp) + (_("  [AVISO] {why}", why=why) if why else ""))
        dp = logo_path(settings, "logo_dark")
        if dp is None:
            print(_("Logo escuro: (o mesmo logotipo — general.logo_dark)"))
        else:
            why = logo_check(dp, "logo_dark") if dp.is_file() else _("{dp} não existe", dp=dp)
            print(_("Logo escuro: {dp}", dp=dp) + (_("  [AVISO] {why}", why=why) if why else ""))
        fp = logo_path(settings, "favicon")
        if fp is None:
            print(_("Favicon:    (o logotipo — general.favicon)"))
        else:
            why = logo_check(fp, "favicon") if fp.is_file() else _("{fp} não existe", fp=fp)
            print(_("Favicon:    {fp}", fp=fp) + (_("  [AVISO] {why}", why=why) if why else ""))
        from ..core.settings import brand_colors
        bc, bwhy = brand_colors(settings)
        print((_("Cor:        {color} (tema escuro: {color_dark})", color=bc['color'], color_dark=bc['color_dark']) if bc else
               _("Cor:        (padrão — general.brand_color)")) + (_("  [AVISO] {bwhy}", bwhy=bwhy) if bwhy else ""))
        from ..core.settings import COLOR_THEMES, color_theme
        th, twhy = color_theme(settings)
        print(_("Tema:       {th} — {label} ({hint})", th=th, label=_(COLOR_THEMES[th]['label']), hint=_(COLOR_THEMES[th]['hint']))
              + (_("  [AVISO] {why}", why=twhy) if twhy else ""))
        print(_("Arquivo:    {source}", source=settings['_source']))
        return EXIT_OK
    if not settings_path.is_file():
        print(_("ERRO: {settings_path} não existe — copie o exemplo: cp config/settings.example.yaml {settings_path}", settings_path=settings_path), file=sys.stderr)
        return EXIT_ERROR

    mutate = identity_mutator(want)

    changes, _unused, _unused = edit_inventory(settings_path, mutate, dry_run=True)
    if not changes:
        print(_("Nada a alterar."))
        return EXIT_OK
    for k, old, new in changes:
        print(_("  ~ general.{k:<13} {vazio}  →  {removido}", k=k, vazio=old if old not in (None, '') else '(vazio)', removido=new if new is not None else '(removido)'))
    if args.dry_run:
        print(_("(--dry-run: nada gravado)"))
        return EXIT_OK
    _unused, backup, _unused = edit_inventory(settings_path, mutate, backup=not args.no_backup)
    load_settings(settings_path)          # valida o resultado
    print(_("Gravado:   {settings_path}", settings_path=settings_path))
    if backup:
        print(_("Backup:    {backup}", backup=backup))
    print(_("Cabeçalho: {header} — vale para os próximos relatórios e para o painel (logotipo até {logo_max_bytes} KB).", header=identity(load_settings(settings_path))['header'], logo_max_bytes=LOGO_MAX_BYTES // 1024))
    return EXIT_OK
