"""Execução paralela de um módulo sobre uma lista de equipamentos."""
from __future__ import annotations

import getpass
import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Callable

from . import mgmtplane, overrides, savedconfig
from .connection import classify_error, is_read_timeout, permission_denied, split_partition
from .credentials import Credential
from .models import Device, DeviceResult, Finding, RunResult, Severity
from .i18n import msg as _

log = logging.getLogger(__name__)
SessionFactory = Callable[[Device, Credential, dict[str, Any]], Any]
_print_lock = threading.Lock()
SLOW_CMD_S = 10.0          # comando acima disso aparece na linha de progresso


def _progress(done: int, total: int, dr: DeviceResult, quiet: bool) -> None:
    if quiet:
        return
    mark = {Severity.OK: "OK  ", Severity.INFO: "OK  ", Severity.WARNING: "WARN",
            Severity.CRITICAL: "CRIT"}[dr.severity]
    extra = f" — {dr.error}" if dr.error else ""
    if not dr.error and dr.timings:
        cmd, secs = max(dr.timings.items(), key=lambda kv: kv[1])
        if secs >= SLOW_CMD_S:
            extra = _(" — mais lento: '{cmd}' {secs:.1f}s", cmd=cmd, secs=secs)
    if not dr.error and dr.denied:
        extra += _(" — sem permissão em {n} comando(s)", n=len(dr.denied))
    with _print_lock:
        print(f"  [{done:>3}/{total}] {mark} {dr.device.name:<24} {dr.elapsed:5.1f}s{extra}", file=sys.stderr)


def _record_ssh(dr: DeviceResult, session: Any) -> None:
    """Guarda os algoritmos SSH negociados; falha aqui nunca atrapalha a coleta."""
    from .sshinfo import legacy_reasons

    jk = getattr(session, "jump_key", "")
    if jk and isinstance(jk, str):
        dr.ssh["jump_key"] = jk
    info = getattr(session, "ssh_info", None)
    if not callable(info):
        return
    try:
        dr.ssh = {**dict(info() or {}), **({"jump_key": jk} if jk and isinstance(jk, str) else {})}
    except Exception as exc:  # noqa: BLE001
        log.debug("%s: não consegui ler os algoritmos SSH: %s", dr.device.name, exc)
        return
    dr.ssh_legacy = legacy_reasons(dr.ssh)
    if dr.ssh_legacy:
        log.info("%s: SSH ainda depende de SHA-1 (%s)", dr.device.name, "; ".join(dr.ssh_legacy))


def _hostkey_alert(exc: BaseException, device: Device, settings: dict[str, Any]) -> None:
    """Host key diferente da gravada: alerta para o administrador revisar no painel (Host keys)."""
    import paramiko
    if not isinstance(exc, paramiko.BadHostKeyException):
        return
    from pathlib import Path

    from . import hostkeys
    try:
        hostkeys.record_mismatch(Path(str((settings.get("general") or {}).get("state_dir", "state"))).expanduser(),
                                 device, exc.key, exc.expected_key)
    except OSError as err:
        log.warning("%s: não consegui registrar o alerta de host key: %s", device.name, err)


def _denied_commands(outputs: dict[str, str]) -> dict[str, str]:
    """{comando: recusa} dos comandos negados por falta de permissão. Os de partição (A10) ficam com o módulo cgnat,
    que já avisa uma vez por partição."""
    found = {cmd: permission_denied(out) for cmd, out in outputs.items() if split_partition(cmd)[0] is None}
    return {cmd: line for cmd, line in found.items() if line}


def _denied_findings(dr: DeviceResult) -> None:
    """Um ALERTA por comando negado, no lugar do INFO genérico do módulo ("não suportado", "não retornou dados")."""
    for cmd, line in dr.denied.items():
        dr.findings = [f for f in dr.findings if not (f.severity == Severity.INFO and
                                                      (f.subject == cmd or f.message.startswith(f"'{cmd}'")))]
        if any(f.subject == cmd for f in dr.findings):       # o módulo já avisou
            continue
        dr.findings.append(Finding(Severity.WARNING, dr.device.name, cmd,
                                   _("Sem permissão: o login foi aceito, mas o equipamento negou este comando ({err}). "
                                     "Libere-o para o usuário do toolkit (TACACS/RADIUS ou nível de privilégio)",
                                     err=line)))


def run_device(module, device: Device, credential: Credential, settings: dict[str, Any],
               session_factory: SessionFactory) -> DeviceResult:
    t0 = time.monotonic()
    dr = DeviceResult(device=device, credential=getattr(credential, "profile", "") or "")
    stage = ""      # etapa em que a sessão estava, para a mensagem de erro dizer onde parou
    try:
        commands = module.commands_for(device, settings)
        with session_factory(device, credential, settings["ssh"]) as session:
            dr.reachable = True
            _record_ssh(dr, session)
            def run_cmd(cmd: str) -> None:
                t = time.monotonic()
                try:
                    dr.raw_outputs[cmd] = session.run(cmd)
                except Exception as exc:     # noqa: BLE001
                    secs = time.monotonic() - t
                    if type(exc).__name__ == "CommandRejected" and module.is_optional(cmd):
                        dr.skipped[cmd] = _("{error}. Este item não foi verificado e o resto da coleta seguiu",
                                            error=classify_error(exc, stage) + module.permission_hint(device, cmd))
                        log.warning("%s: %s", device.name, dr.skipped[cmd])
                        return
                    recover = getattr(session, "recover", None)
                    if not (is_read_timeout(exc) and module.is_optional(cmd) and callable(recover) and recover()):
                        raise
                    log.warning("%s: '%s' sem resposta; a coleta segue sem ele", device.name, cmd)
                    dr.skipped[cmd] = _("o equipamento não terminou de responder em {secs:.0f} s; este item não foi "
                                        "verificado e o resto da coleta seguiu", secs=secs)
                dr.timings[cmd] = round(time.monotonic() - t, 2)
                log.debug("%s: '%s' em %.1f s", device.name, cmd, dr.timings[cmd])

            for cmd in commands:
                stage = _("o comando '{cmd}'", cmd=cmd)
                run_cmd(cmd)
            for cmd in module.followup_commands(device, dict(dr.raw_outputs), settings):
                if cmd not in dr.raw_outputs:
                    stage = _("o comando '{cmd}'", cmd=cmd)
                    run_cmd(cmd)
            if savedconfig.applies(device, settings) and savedconfig.COMMAND not in dr.raw_outputs:
                # fora de raw_outputs: não vai para o leitor do módulo nem para o --include-raw (o diff mostra
                # linhas da configuração); só o resultado interpretado fica no relatório
                stage = _("o comando '{command}'", command=savedconfig.COMMAND)
                t = time.monotonic()
                try:                         # nunca derruba a coleta do módulo
                    cfg_out = session.run(savedconfig.COMMAND)
                except Exception as exc:     # noqa: BLE001
                    log.debug("%s: '%s' falhou: %s", device.name, savedconfig.COMMAND, exc)
                    cfg_out = f"Error: {exc}"
                dr.timings[savedconfig.COMMAND] = round(time.monotonic() - t, 2)
                dr.saved_config = savedconfig.parse(cfg_out)
            if mgmtplane.applies(device, settings, getattr(module, "name", "")):
                # plano de gerência: fora do raw_outputs (a configuração de SNMP tem as comunidades)
                mg_out: dict[str, str] = {}
                for cmd in mgmtplane.commands(device):
                    stage = _("o comando '{cmd}'", cmd=cmd)
                    t = time.monotonic()
                    try:
                        mg_out[cmd] = session.run(cmd)
                    except Exception as exc:  # noqa: BLE001 — comando não suportado não derruba a coleta
                        log.debug("%s: '%s' falhou: %s", device.name, cmd, exc)
                        mg_out[cmd] = f"Error: {exc}"
                    dr.timings[cmd] = round(time.monotonic() - t, 2)
                dr.mgmt = mgmtplane.parse(device, mg_out)
    except Exception as exc:  # noqa: BLE001 - qualquer falha vira resultado, nunca derruba a execução
        dr.error = classify_error(exc, stage)
        _hostkey_alert(exc, device, settings)
        log.warning("%s (%s): %s", device.name, device.host, dr.error)
        log.debug("detalhe", exc_info=True)
    else:
        dr.denied = _denied_commands(dr.raw_outputs)
    if not dr.error and dr.denied and len(dr.denied) == len(dr.raw_outputs):
        dr.error = _("Login aceito, mas sem permissão: o equipamento negou todos os comandos ({n}) — {err}. Libere-os para "
                     "o usuário do toolkit (TACACS/RADIUS ou nível de privilégio)", n=len(dr.denied),
                     err=next(iter(dr.denied.values())))
        log.warning("%s (%s): %s", device.name, device.host, dr.error)
    if not dr.error:
        try:
            dr.data = module.parse(device, dr.raw_outputs)
            dr.findings = module.evaluate(device, dr.data, settings)
            dr.findings += [Finding(Severity.WARNING, device.name, c, why) for c, why in dr.skipped.items()]
            _denied_findings(dr)
            f = savedconfig.finding(device, dr.saved_config) if dr.saved_config else None
            if f:
                dr.findings.append(f)
            dr.findings += mgmtplane.findings(device, dr.mgmt)
        except Exception as exc:  # noqa: BLE001
            dr.error = _("Erro ao interpretar a saída: {exc}", exc=exc)
            log.exception("Falha de parsing em %s", device.name)
    if dr.error:
        dr.findings.insert(0, Finding(Severity.CRITICAL, device.name, device.host, dr.error))
    overrides.apply(dr.findings, device.vars)
    dr.elapsed = time.monotonic() - t0
    return dr


def run_module(module, devices: list[Device], credentials: dict[str, Credential], settings: dict[str, Any],
               session_factory: SessionFactory, workers: int, filters: dict[str, Any] | None = None,
               demo: bool = False, quiet: bool = False) -> RunResult:
    run = RunResult(module=module.name, title=module.title, started_at=datetime.now(),
                    operator=getpass.getuser(), filters=filters or {}, demo=demo)
    total = len(devices)
    if not quiet:
        print(_("Executando '{title}' em {total} equipamento(s) com {workers} worker(s)...", title=module.title, total=total, workers=workers),
              file=sys.stderr)
    results: list[DeviceResult] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(run_device, module, d, credentials[d.credential], settings, session_factory): d
            for d in devices
        }
        for i, fut in enumerate(as_completed(futures), 1):
            dr = fut.result()
            results.append(dr)
            _progress(i, total, dr, quiet)
    if any(getattr(d, "jump_host", "") for d in devices):
        from . import jumphost
        jumphost.close_all()             # sessões com os jump hosts: só durante a coleta
    order = {d.name: i for i, d in enumerate(devices)}
    run.results = sorted(results, key=lambda r: order[r.device.name])
    run.finished_at = datetime.now()
    if not demo:
        try:                              # lista de falhas de autenticação (painel → Equipamentos)
            from .authfail import store as _af
            _af(settings).record([(r.device, r.credential, r.error or "") for r in run.results
                                  if r.reachable or r.error], module=module.name)
        except Exception as exc:  # noqa: BLE001 — a lista é auxiliar: nunca derruba a coleta
            log.warning("não consegui atualizar a lista de falhas de autenticação: %s", exc)
        try:                              # algoritmos SSH negociados (painel → Equipamentos → SSH com SHA-1)
            from .sshlegacy import store as _algos
            _algos(settings).record(run.results, module=module.name)
        except Exception as exc:  # noqa: BLE001
            log.warning("não consegui registrar os algoritmos SSH: %s", exc)
    return run
