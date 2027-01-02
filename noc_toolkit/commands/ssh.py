"""Host keys e equipamentos que ainda usam SSH com SHA-1."""
from __future__ import annotations

import sys
from pathlib import Path

from ..core.i18n import gettext as _
from ..core.inventory import filter_devices, load_inventory
from ..core.settings import load_settings
from .common import EXIT_CRITICAL, EXIT_ERROR, EXIT_OK, EXIT_WARNING, _paths


def cmd_ssh_sha1(args) -> int:
    """ssh-sha1 — verificação sem login de quem ainda precisa de SSH com SHA-1."""
    import getpass

    from ..core import audit
    from ..core import sshlegacy
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    log_dir = Path(str(settings["general"].get("log_dir", "logs"))).expanduser()
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    if not devices:
        print(_("Nenhum equipamento selecionado."))
        return EXIT_OK
    print(_("Verificando {n} equipamento(s) (só a troca de chaves SSH, sem login)...", n=len(devices)))
    res = sshlegacy.scan(devices, settings, workers=args.workers, timeout=args.timeout)
    glob = bool((settings.get("ssh") or {}).get("legacy_algorithms", True))
    by = {d.name: d for d in devices}
    missing = []
    for name in res["sha1"]:
        dev = by[name].vars.get("legacy_ssh")
        exc = _("legacy_ssh: true") if dev else (_("SEM EXCEÇÃO") if not glob or dev is False else _("sem exceção (vale o global)"))
        if not dev:
            missing.append(name)
        print(f"  SHA-1  {name} ({by[name].host}): {'; '.join(res['results'][name]['legacy'])} [{exc}]")
    for name in res["erro"]:
        print(_("  ERRO   {v} ({host}): {error}", v=name, host=by[name].host, error=res['results'][name]['error']))
    print(_("Resumo: {n} precisam de SHA-1, {n2} com algoritmos atuais, {n3} sem resposta.", n=len(res['sha1']), n2=len(res['atual']), n3=len(res['erro'])))
    audit.write(log_dir, getpass.getuser(), "cli", "ssh-sha1-verificacao", f"{len(devices)} equipamento(s)",
                sha1=len(res["sha1"]), sem_excecao=len(missing), erro=len(res["erro"]))
    if missing:
        print(_("Sem a exceção legacy_ssh: {missing}. Antes de ssh.legacy_algorithms: false, libere neles (painel: Equipamentos → SSH com SHA-1).", missing=', '.join(missing)))
        return EXIT_CRITICAL
    return EXIT_OK


def cmd_hostkeys(args) -> int:
    """hostkeys scan|list|accept — known_hosts dos equipamentos, com alerta de troca."""
    import getpass

    from ..core import audit
    from ..core import hostkeys as hk
    settings_path, inventory_path = _paths(args)
    settings = load_settings(settings_path)
    g, ssh = settings["general"], settings["ssh"]
    state_dir = Path(str(g.get("state_dir", "state"))).expanduser()
    log_dir = Path(str(g.get("log_dir", "logs"))).expanduser()
    who = getpass.getuser()
    if args.action == "list":
        rows = hk.alerts(state_dir)
        if not rows:
            print(_("Nenhuma troca de host key pendente."))
            return EXIT_OK
        for r in rows:
            print(_("{device} ({key}) — visto em {t} ({source})", device=r['device'], key=r['key'], t=r['seen'].replace('T', ' '), source=r.get('source', '')))
            for o in r.get("old") or []:
                print(_("    gravada: {type} {sha256}", type=o['type'], sha256=o['sha256']))
            print(_("    NOVA:    {type} {sha256}  {md5}", type=r['new']['type'], sha256=r['new']['sha256'], md5=r['new']['md5']))
        print(_("Confira a fingerprint nova no próprio equipamento (display/show ssh server key...) e troque com: noc-toolkit hostkeys accept -d NOME"))
        return EXIT_CRITICAL
    devices = filter_devices(load_inventory(inventory_path), args.device, args.site, args.role, args.tag,
                             args.platform, args.credential)
    if args.action == "accept":
        if not args.device or len(devices) != 1:
            print(_("ERRO: accept precisa de um equipamento: -d NOME"), file=sys.stderr)
            return EXIT_ERROR
        d = devices[0]
        cur = {r["device"]: r for r in hk.alerts(state_dir)}.get(d.name)
        if not cur:
            print(_("{d}: não há troca de host key pendente.", d=d.name))
            return EXIT_OK
        fp = cur["new"]["sha256"]
        if args.fingerprint:
            if args.fingerprint.strip() not in (fp, cur["new"]["md5"]):
                print(_("ERRO: a fingerprint informada não é a do alerta ({fp})", fp=fp), file=sys.stderr)
                return EXIT_ERROR
        else:
            print(_("{d}: trocar a host key gravada pela NOVA {type} {fp} ({md5})?", d=d.name, type=cur['new']['type'], fp=fp, md5=cur['new']['md5']))
            if not sys.stdin.isatty() or input(_("Confira no equipamento e digite TROCAR: ")).strip() != "TROCAR":
                print(_("Cancelado."))
                return EXIT_ERROR
        try:
            res = hk.replace(d, ssh, state_dir, cur["new"]["b64"], timeout=args.timeout, settings=settings)
        except hk.HostKeyError as exc:
            audit.write(log_dir, who, "cli", "hostkey-troca-recusada", d.name, motivo=str(exc)[:200])
            print(_("ERRO: {exc}", exc=exc), file=sys.stderr)
            return EXIT_ERROR
        audit.write(log_dir, who, "cli", "hostkey-trocada", d.name, host=res["name"], nova=res["new"]["sha256"],
                    antiga=",".join(o["sha256"] for o in res["old"]))
        print(_("{d}: host key trocada ({removed} entrada(s) antiga(s) removida(s); cópia known_hosts.bak-*) → {file}", d=d.name, removed=res['removed'], file=res['file']))
        return EXIT_OK
    if not devices:
        print(_("Nenhum equipamento selecionado."))
        return EXIT_OK
    print(_("Conferindo a host key de {n} equipamento(s) (sem login)...", n=len(devices)))
    res = hk.verify(devices, ssh, state_dir, add=not args.no_add, workers=args.workers, timeout=args.timeout,
                    source="hostkeys scan", settings=settings)
    count: dict[str, int] = {}
    for r in res:
        count[r["status"]] = count.get(r["status"], 0) + 1
        via = (f"  (via jump host {r['via']}: " + {"confere": _("o jump host conhece a mesma chave"),
                                                   "desconhecida": _("o jump host não conhecia")}.get(r.get("jump", ""), "")
               + ")") if r.get("via") else ""
        if r["status"] == "added":
            print(_("  + {device:<24} gravada   {type} {sha256}{via}", device=r['device'], type=r['new']['type'], sha256=r['new']['sha256'], via=via))
        elif r["status"] == "new":
            print(_("  ? {device:<24} sem host key gravada: {type} {sha256}", device=r['device'], type=r['new']['type'], sha256=r['new']['sha256']))
        elif r["status"] == "changed":
            print(_("  ! {device:<24} HOST KEY TROCADA — nova {type} {sha256} (gravada: {old})", device=r['device'], type=r['new']['type'], sha256=r['new']['sha256'], old=', '.join(o['sha256'] for o in r['old'])))
        elif r["status"] == "fail":
            print(_("  x {device:<24} sem resposta: {error}", device=r['device'], error=r['error']))
    added = [r["device"] for r in res if r["status"] == "added"]
    changed = [r for r in res if r["status"] == "changed"]
    if added:
        audit.write(log_dir, who, "cli", "hostkeys-gravadas", ",".join(added)[:500], total=len(added))
    for r in changed:
        if r.get("fresh"):
            audit.write(log_dir, who, "cli", "hostkey-alerta", r["device"], nova=r["new"]["sha256"])
    print(_("Resumo: {ok} conferem, {added} gravadas, {new} sem gravar, {n} TROCADAS, {fail} sem resposta.", ok=count.get('ok', 0), added=count.get('added', 0), new=count.get('new', 0), n=len(changed), fail=count.get('fail', 0)))
    if changed:
        print(_("Troque só depois de conferir no equipamento: painel > Host keys, ou noc-toolkit hostkeys accept -d NOME"))
        return EXIT_CRITICAL
    return EXIT_WARNING if count.get("fail") else EXIT_OK


def _auto_hostkeys(args, names: list[str] | None, reason: str) -> None:
    """Depois de importar/restaurar: grava as host keys que faltam e alerta as trocadas (ssh.auto_hostkeys)."""
    import argparse as _ap
    settings_path, _unused = _paths(args)
    if not load_settings(settings_path)["ssh"].get("auto_hostkeys", True):
        return
    print(_("\nHost keys SSH ({reason}) — desligue com ssh.auto_hostkeys: false ou --no-hostkeys:", reason=reason))
    ns = _ap.Namespace(**{**vars(args), "action": "scan", "device": names, "site": None, "role": None, "tag": None,
                          "platform": None, "credential": None, "no_add": False, "workers": 10, "timeout": 8,
                          "fingerprint": None})
    try:
        cmd_hostkeys(ns)
    except Exception as exc:  # noqa: BLE001 — a importação/restauração já foi feita; só avisa
        print(_("AVISO: verificação de host keys não concluída: {exc} — rode 'noc-toolkit hostkeys scan'", exc=exc),
              file=sys.stderr)
