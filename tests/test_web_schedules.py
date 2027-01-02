"""Painel web — coletas pelo painel, agendas e crontab."""
import os
import time
from pathlib import Path

import pytest

pytest.importorskip("flask")

from noc_toolkit.web.cronblock import BEGIN, END, replace_block  # noqa: E402
from webfake import READ_PW, ROOT, inst, login, post  # noqa: E402,F401


def test_schedule_create_install_and_delete(inst):
    root, app = inst
    c = login(app)
    r = c.post("/agendas/nova", data={"csrf": c.csrf, "name": "sul-manha", "modules": ["system", "environment"],
                                     "tags": "regiao-sul", "mode": "at", "at": "06:00, 18:00", "days": "seg-sex",
                                     "enabled": "1"})
    assert r.status_code == 302
    sched = (root / "config" / "schedule.yaml").read_text()
    assert "name: sul-manha" in sched and "modules: [system, environment]" in sched
    # inválido não grava
    r = c.post("/agendas/nova", data={"csrf": c.csrf, "name": "ruim", "modules": ["bgp"], "mode": "cron",
                                     "cron": "99 * * *", "enabled": "1"})
    assert "ruim" not in (root / "config" / "schedule.yaml").read_text()
    (root / "crontab.txt").write_text("MAILTO=x\n5 * * * * /bin/true\n")
    post(c, "/agendas/instalar")
    ct = (root / "crontab.txt").read_text()
    assert ct.startswith("MAILTO=x\n5 * * * * /bin/true\n") and BEGIN in ct and END in ct
    assert "0 6 * * 1,2,3,4,5 cd " in ct and "schedule run --file" in ct and "sul-manha" in ct
    assert "crontab em dia" in c.get("/agendas").get_data(as_text=True)
    post(c, "/agendas/sul-manha/apagar")
    post(c, "/agendas/instalar")
    ct = (root / "crontab.txt").read_text()
    assert BEGIN not in ct and "/bin/true" in ct


def test_cron_block_replace():
    base = "A=1\n* * * * * x\n"
    t1 = replace_block(base, "1 1 * * * cd /x && job")
    assert t1 == f"A=1\n* * * * * x\n\n{BEGIN}\n1 1 * * * cd /x && job\n{END}\n"
    assert replace_block(t1, "2 2 * * * cd /x && novo").count(BEGIN) == 1
    assert "1 1 * * *" not in replace_block(t1, "2 2 * * * cd /x && n")
    assert replace_block(t1, None) == base


def test_run_job(inst):
    root, app = inst
    c = login(app)
    r = post(c, "/coletas", module="executive-report", days="7")
    assert r.status_code == 302
    jid = r.headers["Location"].rsplit("/", 1)[1]
    jobs = app.extensions["noc"]["jobs"]
    for _ in range(100):
        meta, log = jobs.get(jid)
        if meta["status"] != "rodando":
            break
        time.sleep(0.2)
    assert meta["status"] in ("ok", "alerta", "crítico", "erro") and meta["user"] == "admin"
    page = c.get(f"/coletas/{jid}").get_data(as_text=True)
    assert "noc-toolkit executive-report --days 7" in page
    r = post(c, "/coletas", module="system", tag="regiao sul")      # espaço no filtro: recusado
    assert r.status_code == 302 and jid in c.get("/coletas").get_data(as_text=True)
    assert post(c, "/coletas", module="rm -rf").status_code == 400


def test_schedule_runs_logged(inst, tmp_path):
    root, app = inst
    from noc_toolkit.core.schedlog import SchedLog
    from datetime import datetime, timedelta
    log = SchedLog(root / "state" / "schedule_runs.jsonl")
    rid = log.start("diaria-core", ["system", "bgp"], "tags=core")
    log.end(rid, "diaria-core", [{"module": "system", "rc": 2, "report": "system_health_20261214_080000.html",
                                 "seconds": 12.5}, {"module": "bgp", "rc": 0, "report": "", "seconds": 3}],
            datetime.now() - timedelta(seconds=16))
    log.start("noturna", ["gpon"], "todos")                                  # sem fim: rodando
    import json
    old = {"id": "x1", "event": "start", "job": "velha", "modules": ["bgp"], "filters": "",
           "at": (datetime.now() - timedelta(hours=8)).isoformat(timespec="seconds"), "origin": "painel:ana"}
    with log.path.open("a") as fh:
        fh.write(json.dumps(old) + "\n")
    runs = {r["job"]: r for r in log.runs()}
    assert runs["diaria-core"]["status"] == "crítico" and runs["noturna"]["status"] == "rodando"
    assert runs["velha"]["status"] == "interrompida"
    c = login(app)
    page = c.get("/agendas").get_data(as_text=True)
    assert "Execuções das agendas" in page and "diaria-core" in page and "INTERROMPIDA" in page
    assert "painel — ana" in page and "CRÍTICO" in page
    tbl = c.get("/agendas?resultado=crítico").get_data(as_text=True).split("<th>Início</th>")[1]
    assert "diaria-core" in tbl and "<b>noturna</b>" not in tbl
    (root / "logs").mkdir(exist_ok=True)
    (root / "logs" / "schedule.log").write_text("=== diaria-core · system\nnoc-toolkit system --tag core\n")
    assert "noc-toolkit system --tag core" in c.get("/agendas/log").get_data(as_text=True)
    assert login(app, "leitor", READ_PW).get("/agendas/log").status_code == 403


def test_schedule_run_cli_writes_log(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    from noc_toolkit.core.schedlog import SchedLog
    ROOT = Path(__file__).resolve().parents[1]
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "schedule.yaml").write_text("jobs:\n  - name: teste\n    modules: [system]\n    at: ['03:00']\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path), "NOC_TOOLKIT_ORIGIN": "painel:ana"}
    subprocess.run([sys.executable, "-m", "noc_toolkit", "schedule", "run", "--file", "config/schedule.yaml",
                    "teste"], cwd=tmp_path, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    runs = SchedLog(tmp_path / "state" / "schedule_runs.jsonl").runs()
    assert runs and runs[0]["job"] == "teste" and runs[0]["origin"] == "painel:ana" and runs[0]["end"]
    assert runs[0]["results"][0]["module"] == "system"


def test_cron_and_missed_schedules():
    from datetime import datetime, timedelta
    from noc_toolkit.core.schedlog import Cron, missed
    from noc_toolkit.core.schedule import Job
    mon = datetime(2026, 12, 14, 10, 0)                                    # segunda-feira
    assert Cron("10 3 * * 1-5").last_before(mon) == datetime(2026, 12, 14, 3, 10)
    assert Cron("0 6,18 * * mon-fri").last_before(datetime(2026, 12, 13, 12)) == datetime(2026, 12, 11, 18, 0)
    assert Cron("*/30 * * * *").last_before(datetime(2026, 12, 14, 10, 17)) == datetime(2026, 12, 14, 10, 0)
    assert Cron("0 0 1 * 0").match(datetime(2026, 12, 1)) and Cron("0 0 1 * 0").match(datetime(2026, 12, 6))
    jobs = [Job("a", ["system"], cron=["10 3 * * *"]), Job("b", ["bgp"], cron=["0 8 * * *"]),
            Job("c", ["bgp"], cron=["0 9 * * *"], enabled=False), Job("d", ["bgp"], cron=["50 9 * * *"])]
    runs = [{"job": "b", "start_dt": datetime(2026, 12, 14, 8, 0, 20), "status": "ok"},
            {"job": "a", "start_dt": datetime(2026, 12, 13, 3, 10), "status": "ok"},
            {"job": "d", "start_dt": datetime(2026, 12, 13, 9, 50), "status": "ok"}]
    m = missed(jobs, runs, mon, since=datetime(2026, 12, 1))
    assert [x["job"] for x in m] == ["a"] and m[0]["expected"] == datetime(2026, 12, 14, 3, 10)
    assert m[0]["last"]["start_dt"].day == 13                    # "d" de hoje (09:50) ainda está na tolerância
    assert missed(jobs, runs, mon, since=datetime(2026, 12, 14, 5)) == []   # antes de começar a registrar


def test_schedule_missed_alert_and_duration_chart(inst):
    root, app = inst
    from datetime import datetime, timedelta
    from noc_toolkit.core.schedlog import SchedLog
    (root / "config" / "schedule.yaml").write_text(
        "jobs:\n  - name: madrugada\n    modules: [system]\n    cron: ['*/5 * * * *']\n"
        "  - name: diaria\n    modules: [bgp]\n    at: ['00:00']\n")
    log = SchedLog(root / "state" / "schedule_runs.jsonl")
    log.path.parent.mkdir(exist_ok=True)
    log.path.with_name(log.path.name + ".since").write_text((datetime.now() - timedelta(days=3)).isoformat())
    for d in (3, 2, 1):
        start = datetime.now() - timedelta(days=d)
        rid = log.start("diaria", ["bgp"], "")
        log.end(rid, "diaria", [{"module": "bgp", "rc": 0, "report": "", "seconds": 60 * d}], start)
    c = login(app)
    home = c.get("/").get_data(as_text=True)
    assert "agenda(s) não rodaram no horário previsto" in home and "<b>madrugada</b>" in home
    assert "não estão instaladas no cron" in home or "Não consegui ler o crontab" in home
    assert "não rodaram" not in login(app, "leitor", READ_PW).get("/").get_data(as_text=True)
    page = c.get("/agendas").get_data(as_text=True)
    assert "Duração das execuções" in page and "diaria" in page and "média" in page and "<polyline" in page
    assert "Duração das execuções" not in c.get("/agendas?agenda=madrugada").get_data(as_text=True)
