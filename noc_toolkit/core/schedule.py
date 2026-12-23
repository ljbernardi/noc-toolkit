"""Agendamento por marcação: config/schedule.yaml (tags/credencial/site → módulos → horário).

Cada tarefa diz QUAIS equipamentos (os mesmos filtros dos módulos: tags, credential, site, role, platform,
device), QUAIS módulos e QUANDO (``at`` + ``days``, ou ``cron``). O ``noc-toolkit schedule crontab`` gera as
linhas do cron; cada linha chama ``noc-toolkit schedule run <tarefa>``, que roda os módulos em sequência com os
filtros da tarefa. Só leitura nos equipamentos, como os módulos.

    jobs:
      - name: sul-manha
        modules: [system, environment]
        tags: [regiao-sul]
        at: ["06:00", "18:00"]
        days: [seg-sex]
      - name: senha-legada-noite
        modules: [bgp]
        credential: [legado]
        cron: "30 2 * * *"
        json: true
        lang: en            # opcional: idioma dos relatórios desta tarefa (padrão: general.language)
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml

from .utils import yaml_load
from .i18n import gettext as _

FILTER_FIELDS = {          # campo do schedule.yaml → opção da CLI
    "device": "-d", "site": "-s", "role": "-r", "tags": "-t", "platform": "-p", "credential": "-c",
}
OPTION_FIELDS = {"json": "--json", "pdf": "--pdf", "pdf_only_problems": "--pdf-only-problems",
                 "include_raw": "--include-raw"}
KNOWN = {"name", "modules", "at", "days", "cron", "workers", "enabled", "description", "lang",
         *FILTER_FIELDS, *OPTION_FIELDS}
DAYS = {"dom": 0, "seg": 1, "ter": 2, "qua": 3, "qui": 4, "sex": 5, "sab": 6, "sáb": 6,
        "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_CRON = re.compile(r"^[\d*/,\-]+(\s+[\d*/,\-]+){4}$")
# caracteres de controle (inclui \r, \x0b, \x0c, \x85 e os separadores de linha Unicode): num texto que vai para o
# crontab, qualquer um deles quebraria a linha de comentário e viraria uma linha de comando do cron
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def one_line(text: Any, limit: int = 120) -> str:
    """Texto livre (descrição, rótulo) seguro para uma linha só: sem caracteres de controle, espaços colapsados."""
    return " ".join(_CTRL.sub(" ", str(text or "")).split())[:limit]


class ScheduleError(Exception):
    pass


@dataclass
class Job:
    name: str
    modules: list[str]
    filters: dict[str, list[str]] = field(default_factory=dict)
    options: list[str] = field(default_factory=list)
    cron: list[str] = field(default_factory=list)     # expressões de 5 campos
    enabled: bool = True
    description: str = ""

    def argv(self, module: str) -> list[str]:
        out = [module]
        for key, flag in FILTER_FIELDS.items():
            for v in self.filters.get(key, []):
                out += [flag, v]
        return out + self.options

    @property
    def filter_text(self) -> str:
        return " ".join(f"{FILTER_FIELDS[k]} {v}" for k, vals in self.filters.items() for v in vals) or _("(todos)")


def _list(v: Any) -> list[str]:
    if v is None:
        return []
    return [str(x).strip() for x in (v if isinstance(v, (list, tuple)) else [v]) if str(x).strip()]


def _days(items: list[str], where: str) -> str:
    if not items or any(i.lower() in ("todos", "all", "*") for i in items):
        return "*"
    nums: list[int] = []
    for item in items:
        parts = item.lower().split("-")
        if len(parts) == 2 and parts[0] in DAYS and parts[1] in DAYS:
            a, b = DAYS[parts[0]], DAYS[parts[1]]
            if a > b:
                raise ScheduleError(_("{where}: intervalo de dias '{item}' invertido (use seg-sex, não sex-seg)", where=where, item=item))
            nums += range(a, b + 1)
        elif item.lower() in DAYS:
            nums.append(DAYS[item.lower()])
        else:
            raise ScheduleError(_("{where}: dia '{item}' inválido (seg, ter, qua, qui, sex, sab, dom ou seg-sex)", where=where, item=item))
    return ",".join(str(n) for n in sorted(set(nums)))


def parse_jobs(data: Any, modules: Iterable[str]) -> list[Job]:
    modules = list(modules)
    raw_jobs = (data or {}).get("jobs") if isinstance(data, dict) else None
    if not isinstance(raw_jobs, list) or not raw_jobs:
        raise ScheduleError(_("nenhuma tarefa em 'jobs:'"))
    jobs: list[Job] = []
    seen: set[str] = set()
    for i, raw in enumerate(raw_jobs):
        where = f"jobs[{i}]"
        if not isinstance(raw, dict):
            raise ScheduleError(_("{where}: entrada inválida", where=where))
        name = str(raw.get("name", "")).strip()
        if not _NAME.match(name):
            raise ScheduleError(_("{where}: 'name' obrigatório (letras, números, '-', '_', '.')", where=where))
        where = _("tarefa '{name}'", name=name)
        if name.lower() in seen:
            raise ScheduleError(_("{where}: nome repetido", where=where))
        seen.add(name.lower())
        unknown = set(raw) - KNOWN
        if unknown:
            raise ScheduleError(_("{where}: campo(s) desconhecido(s): {fields}", where=where, fields=', '.join(sorted(unknown))))
        mods = _list(raw.get("modules"))
        bad = [m for m in mods if m not in modules]
        if not mods or bad:
            raise ScheduleError(_("{where}: 'modules' obrigatório; válidos: {modules}", where=where, modules=', '.join(modules))
                                + (_(" (inválido: {bad})", bad=', '.join(bad)) if bad else ""))
        filters = {}
        for key in FILTER_FIELDS:
            vals = _list(raw.get(key))
            badv = [v for v in vals if not _VALUE.match(v)]
            if badv:
                raise ScheduleError(_("{where}: valor inválido em '{key}': {badv}", where=where, key=key, badv=', '.join(badv)))
            if vals:
                filters[key] = vals
        options = [flag for key, flag in OPTION_FIELDS.items() if raw.get(key) is True]
        if raw.get("workers") is not None:
            w = raw["workers"]
            if not isinstance(w, int) or not 1 <= w <= 200:
                raise ScheduleError(_("{where}: 'workers' deve ser um número de 1 a 200", where=where))
            options += ["-w", str(w)]
        if raw.get("lang"):
            from . import i18n
            code = i18n.normalize(str(raw["lang"]))
            if not code:
                raise ScheduleError(_("{where}: 'lang' inválido ({lang_}); disponíveis: {available}", where=where, lang_=raw['lang'], available=', '.join(i18n.available())))
            options += ["--lang", code]
        cron = []
        if raw.get("cron"):
            for expr in _list(raw.get("cron")):
                if not _CRON.match(expr):
                    raise ScheduleError(_("{where}: cron '{expr}' inválido (5 campos: minuto hora dia mês dia-da-semana)", where=where, expr=expr))
                cron.append(" ".join(expr.split()))
        times = _list(raw.get("at"))
        if times:
            dow = _days(_list(raw.get("days")), where)
            for t in times:
                m = _HHMM.match(t)
                if not m:
                    raise ScheduleError(_("{where}: horário '{t}' inválido (HH:MM)", where=where, t=t))
                cron.append(f"{int(m[2])} {int(m[1])} * * {dow}")
        elif raw.get("days"):
            raise ScheduleError(_("{where}: 'days' precisa de 'at'", where=where))
        if not cron:
            raise ScheduleError(_("{where}: informe 'at' (HH:MM) ou 'cron'", where=where))
        jobs.append(Job(name, mods, filters, options, cron, raw.get("enabled", True) is not False,
                        one_line(raw.get("description", ""))))
    return jobs


def load_schedule(path: Path, modules: Iterable[str]) -> list[Job]:
    if not path.is_file():
        raise ScheduleError(_("arquivo de agendamento não encontrado: {path} (copie config/schedule.example.yaml)", path=path))
    try:
        data = yaml_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ScheduleError(_("{path}: YAML inválido: {exc}", path=path, exc=exc)) from exc
    try:
        return parse_jobs(data, modules)
    except ScheduleError as exc:
        raise ScheduleError(f"{path}: {exc}") from exc


def crontab(jobs: list[Job], root: Path, exe: str, schedule_file: Path, log: str = "logs/schedule.log",
            global_args: list[str] | None = None, lock_dir: Path | None = None) -> str:
    """Linhas do cron, uma por horário. ``flock -n`` impede a mesma tarefa de rodar em dobro."""
    g = " ".join(shlex.quote(a) for a in (global_args or []))
    # locks numa pasta do toolkit (state/locks), não no /tmp: lá outro usuário do servidor poderia criar o arquivo
    # antes e segurar o lock (a agenda nunca rodaria)
    ld = shlex.quote(str(lock_dir or (Path(root) / "state" / "locks")))
    lines = [f"# NOC Automation Toolkit — gerado por 'noc-toolkit schedule crontab' a partir de {schedule_file}",
             _("# Regere depois de mudar o schedule.yaml. Horários no fuso do servidor.")]
    for j in jobs:
        if not j.enabled:
            lines.append("# (desativada) " + one_line(j.name, 64))
            continue
        lines.append("# " + one_line(f"{j.name}: {', '.join(j.modules)} — {j.filter_text}"
                                     + (f" — {j.description}" if j.description else ""), 400))
        cmd = (f"cd {shlex.quote(str(root))} && mkdir -p {ld} && flock -n {ld}/agenda-{j.name}.lock "
               f"{shlex.quote(exe)}{' ' + g if g else ''} schedule run --file {shlex.quote(str(schedule_file))} "
               f"{j.name} >> {log} 2>&1")
        for expr in j.cron:
            lines.append(f"{expr} {cmd}")
    return "\n".join(lines) + "\n"
