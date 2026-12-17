"""Agendamento por marcação: config/schedule.yaml → schedule list / run / crontab."""
from pathlib import Path

import pytest
import yaml

from noc_toolkit.cli import main
from noc_toolkit.core.schedule import ScheduleError, crontab, parse_jobs
from noc_toolkit.modules import REGISTRY

ROOT = Path(__file__).resolve().parent.parent


def test_example_file_is_valid():
    jobs = parse_jobs(yaml.safe_load((ROOT / "config" / "schedule.example.yaml").read_text(encoding="utf-8")),
                      REGISTRY)
    by = {j.name: j for j in jobs}
    assert by["sul-manha"].cron == ["0 6 * * 1,2,3,4,5", "0 18 * * 1,2,3,4,5"]
    assert by["sul-manha"].argv("system") == ["system", "-t", "regiao-sul"]
    assert by["senha-legada"].argv("system") == ["system", "-c", "legado", "--pdf-only-problems"]
    assert by["norte-madrugada"].options == ["--json"] and not by["bordas-sul"].enabled


@pytest.mark.parametrize("job,msg", [
    ({"modules": ["system"], "at": ["06:00"]}, "'name' obrigatório"),
    ({"name": "a", "modules": ["xpto"], "at": ["06:00"]}, "inválido: xpto"),
    ({"name": "a", "modules": ["system"]}, "informe 'at'"),
    ({"name": "a", "modules": ["system"], "at": ["25:00"]}, "horário '25:00' inválido"),
    ({"name": "a", "modules": ["system"], "at": ["06:00"], "days": ["sex-seg"]}, "invertido"),
    ({"name": "a", "modules": ["system"], "at": ["06:00"], "days": ["feriado"]}, "dia 'feriado'"),
    ({"name": "a", "modules": ["system"], "cron": "* * *"}, "cron '* * *' inválido"),
    ({"name": "a", "modules": ["system"], "at": ["06:00"], "tags": ["x; rm -rf /"]}, "valor inválido em 'tags'"),
    ({"name": "a", "modules": ["system"], "at": ["06:00"], "args": ["--x"]}, "campo(s) desconhecido(s): args"),
    ({"name": "a", "modules": ["system"], "at": ["06:00"], "workers": 0}, "'workers'"),
    ({"name": "a", "modules": ["system"], "days": ["seg"]}, "'days' precisa de 'at'"),
])
def test_validation(job, msg):
    with pytest.raises(ScheduleError, match=None) as e:
        parse_jobs({"jobs": [job]}, REGISTRY)
    assert msg in str(e.value), str(e.value)


def test_duplicate_and_empty():
    with pytest.raises(ScheduleError, match="repetido"):
        parse_jobs({"jobs": [{"name": "a", "modules": ["system"], "at": "06:00"}] * 2}, REGISTRY)
    with pytest.raises(ScheduleError, match="nenhuma tarefa"):
        parse_jobs({}, REGISTRY)


def test_crontab_lines_flock_and_quoting():
    jobs = parse_jobs({"jobs": [
        {"name": "sul", "modules": ["system"], "tags": ["regiao-sul"], "at": ["06:05"], "days": ["seg", "qua-sex"]},
        {"name": "off", "modules": ["bgp"], "cron": "0 1 * * *", "enabled": False},
    ]}, REGISTRY)
    out = crontab(jobs, Path("/opt/noc toolkit"), "/opt/noc toolkit/.venv/bin/noc-toolkit",
                  Path("/opt/noc toolkit/config/schedule.yaml"))
    line = next(ln for ln in out.splitlines() if not ln.startswith("#"))
    assert line.startswith("5 6 * * 1,3,4,5 cd '/opt/noc toolkit' && mkdir -p '/opt/noc toolkit/state/locks' && "
                           "flock -n '/opt/noc toolkit/state/locks'/agenda-sul.lock ")
    assert "schedule run --file '/opt/noc toolkit/config/schedule.yaml' sul >> logs/schedule.log 2>&1" in line
    assert "# (desativada) off" in out and "0 1 * * *" not in out


def _env(tmp_path):
    s = tmp_path / "s.yaml"
    s.write_text("credentials:\n  default: {username: u}\n  legado: {username: u}\n")
    inv = tmp_path / "i.yaml"
    inv.write_text("devices:\n"
                   "  - {name: SUL-1, host: 192.0.2.1, platform: huawei_s, tags: [regiao-sul]}\n"
                   "  - {name: SUL-2, host: 192.0.2.2, platform: huawei_ne, tags: [regiao-sul], credential: legado}\n"
                   "  - {name: NORTE-1, host: 192.0.2.3, platform: huawei_s, tags: [regiao-norte]}\n")
    sc = tmp_path / "sc.yaml"
    sc.write_text("jobs:\n"
                  "  - {name: sul, modules: [system, environment], tags: [regiao-sul], at: ['06:00']}\n"
                  "  - {name: legado, modules: [system], credential: [legado], cron: '0 2 * * *'}\n"
                  "  - {name: off, modules: [bgp], tags: [regiao-norte], at: ['01:00'], enabled: false}\n")
    return ["--settings", str(s), "--inventory", str(inv)], sc


def test_list_and_run_dry_run(tmp_path, capsys):
    g, sc = _env(tmp_path)
    assert main(g + ["schedule", "list", "--file", str(sc)]) == 0
    out = capsys.readouterr().out
    assert "-t regiao-sul (2 equipamento(s))" in out and "-c legado (1 equipamento(s))" in out and "DESATIVADA" in out

    assert main(g + ["schedule", "run", "sul", "--file", str(sc), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "=== sul · system · -t regiao-sul" in out and "=== sul · environment" in out
    assert out.count("SUL-1") >= 2 and "NORTE-1" not in out

    assert main(g + ["schedule", "run", "--all", "--file", str(sc), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "=== legado · system · -c legado" in out and "=== off" not in out        # desativada fica fora do --all
    assert "SUL-2" in out.split("=== legado")[1] and "SUL-1" not in out.split("=== legado")[1]


def test_run_errors(tmp_path, capsys):
    g, sc = _env(tmp_path)
    assert main(g + ["schedule", "run", "--file", str(sc)]) == 3
    assert main(g + ["schedule", "run", "nao-existe", "--file", str(sc)]) == 3
    assert "não existem: nao-existe" in capsys.readouterr().err
    assert main(g + ["schedule", "list", "--file", str(tmp_path / "x.yaml")]) == 3
    assert "schedule.example.yaml" in capsys.readouterr().err
