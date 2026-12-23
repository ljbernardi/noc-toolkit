"""Tratativas: resolvido (validado / não validado), ignorar (suprimidos) e criticidade alterada (seta ▲/▼)."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from noc_toolkit.core.marks import MarkStore, issue_key
from noc_toolkit.core.models import Device, DeviceResult, Finding, RunResult, Severity

ROOT = Path(__file__).resolve().parents[1]


def _run(findings_by_dev, errors=()):
    run = RunResult(module="system", title="System", started_at=datetime(2026, 12, 14, 8))
    for dev, fs in findings_by_dev.items():
        dr = DeviceResult(device=Device(dev, "10.0.0.1", "huawei"), reachable=dev not in errors,
                          error="Timeout" if dev in errors else None)
        dr.findings = [Finding(sev, dev, subj, msg) for sev, subj, msg in fs]
        run.results.append(dr)
    return run


def _mark(store, dev, subj, msg, sev, action, level=""):
    return store.set(key=issue_key("system", dev, subj, msg), module="system", device=dev, subject=subj,
                     message=msg, severity=sev, action=action, level=level, by="lucas", report="r0.html",
                     comment="teste")


def test_issue_key_ignores_numbers_but_not_device():
    assert issue_key("system", "A", "CPU", "CPU 87%") == issue_key("system", "A", "CPU", "CPU 95%")
    assert issue_key("system", "A", "CPU", "CPU 87%") != issue_key("system", "B", "CPU", "CPU 87%")
    assert issue_key("system", "A", "CPU", "CPU 87%") != issue_key("bgp", "A", "CPU", "CPU 87%")


def test_apply_all_actions(tmp_path):
    st = MarkStore(tmp_path / "tratativas.json")
    _mark(st, "SW-A", "CPU", "CPU 91%", "warning", "severity", "critical")      # sobe
    _mark(st, "SW-A", "Disco", "disco 85%", "warning", "severity", "info")      # desce para INFO
    _mark(st, "SW-A", "HTTP", "HTTP habilitado", "critical", "ignore")
    _mark(st, "SW-A", "Fan", "ventilador com falha", "critical", "resolved")    # continua → não validado
    _mark(st, "SW-B", "Temp", "temperatura 70 °C", "warning", "resolved")       # sumiu → validado
    _mark(st, "SW-C", "Fonte", "fonte ausente", "warning", "resolved")          # inalcançável → pendente
    run = _run({"SW-A": [(Severity.WARNING, "CPU", "CPU 97%"), (Severity.WARNING, "Disco", "disco 86%"),
                         (Severity.CRITICAL, "HTTP", "HTTP habilitado"), (Severity.CRITICAL, "Fan", "ventilador com falha"),
                         (Severity.WARNING, "SW-A-outro", "outra coisa")],
                "SW-B": [], "SW-C": [(Severity.CRITICAL, "10.0.0.1", "Timeout")]}, errors=("SW-C",))
    stats = st.apply(run, "system_health_20261214_080000.html")
    a = {f.subject: f for f in run.results[0].findings}
    assert a["CPU"].severity == Severity.CRITICAL and a["CPU"].mark["dir"] == "up"
    assert "aumentada de ALERTA para CRÍTICO por lucas" in a["CPU"].mark["tip"]
    assert a["Disco"].severity == Severity.INFO and a["Disco"].mark["dir"] == "down" and a["Disco"].shown
    assert "reduzida" in a["Disco"].mark["tip"]
    assert "HTTP" not in a and [f.subject for f in run.suppressed] == ["HTTP"]
    assert a["Fan"].mark["action"] == "resolved" and a["Fan"].severity == Severity.CRITICAL
    assert run.results[0].severity == Severity.CRITICAL
    marks = {m["subject"]: m for m in st.load().values()}
    assert marks["Fan"]["status"] == "nao_validado" and not marks["Fan"]["active"]
    assert marks["Fan"]["note"] == "Solução não validada, verifique o relatório system_health_20261214_080000.html."
    assert marks["Temp"]["status"] == "validado" and marks["Fan"]["checked_report"].startswith("system_health")
    assert marks["Fonte"]["status"] == "pendente" and marks["Fonte"]["active"]
    assert stats == {"ignored": 1, "severity": 2, "validated": 1, "not_validated": 1}
    assert all(f.key for dr in run.results for f in dr.findings)
    # na execução seguinte o "não validado" não age mais: o problema fica como está
    run2 = _run({"SW-A": [(Severity.CRITICAL, "Fan", "ventilador com falha")]})
    st.apply(run2, "r2.html")
    assert run2.results[0].findings[0].mark is None
    # remover a marcação de "ignorar" volta a alertar
    st.remove(issue_key("system", "SW-A", "HTTP", "HTTP habilitado"), "ana")
    run3 = _run({"SW-A": [(Severity.CRITICAL, "HTTP", "HTTP habilitado")]})
    st.apply(run3, "r3.html")
    assert not run3.suppressed and run3.results[0].severity == Severity.CRITICAL


def test_store_validation_and_permissions(tmp_path):
    import pytest
    st = MarkStore(tmp_path / "s" / "tratativas.json")
    with pytest.raises(ValueError):
        _mark(st, "A", "x", "y", "warning", "severity", "warning")
    with pytest.raises(ValueError):
        _mark(st, "A", "x", "y", "warning", "apagar")
    _mark(st, "A", "x", "y", "warning", "ignore")
    assert oct((tmp_path / "s" / "tratativas.json").stat().st_mode & 0o777) == "0o660"
    assert json.loads((tmp_path / "s" / "tratativas.json").read_text())["version"] == 1


def test_cli_report_end_to_end(tmp_path):
    """Demo do system: marca três ocorrências, roda de novo e confere o HTML gerado."""
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    out = tmp_path / "r1"
    subprocess.run([sys.executable, "-m", "noc_toolkit", "system", "--demo", "-q", "--output-dir", str(out)],
                   cwd=tmp_path, env=env, capture_output=True)
    doc = next(out.glob("system_health_*.html")).read_text()
    rows = re.findall(r'<tr class="sev-(critical|warning)" data-k="([0-9a-f]{20})"><td>.*?</td>\s*<td class="nw">'
                      r'<a href="#device-([^"]+)"[^>]*>.*?</a></td>\s*<td class="mono">(.*?)</td><td>(.*?)</td>', doc, re.S)
    assert len(rows) >= 3
    st = MarkStore(tmp_path / "state" / "tratativas.json")
    for (sev, k, dev, subj, msg), action, lv in zip(rows, ("ignore", "severity", "resolved"), ("", "info", "")):
        if action == "severity" and sev == "warning":
            lv = "critical"
        st.set(key=k, module="system", device=dev, subject=subj, message=msg, severity=sev, action=action, level=lv,
               by="lucas", report="x.html")
    out2 = tmp_path / "r2"
    subprocess.run([sys.executable, "-m", "noc_toolkit", "system", "--demo", "-q", "--output-dir", str(out2)],
                   cwd=tmp_path, env=env, capture_output=True)
    doc2 = next(out2.glob("system_health_*.html")).read_text()
    assert "Problemas Suprimidos/Ignorados" in doc2 and f'class="sup" data-k="{rows[0][1]}"' in doc2
    assert f'data-k="{rows[0][1]}"><td>' not in doc2                     # saiu das ocorrências
    assert re.search(r'class="mk-arrow (up|down)"[^>]*data-tip="Criticidade (aumentada|reduzida) de', doc2)
    assert "solução não validada" in doc2
    m = {x["action"]: x for x in st.load().values()}
    assert m["resolved"]["status"] == "nao_validado"
    assert m["resolved"]["checked_report"] == next(out2.glob("system_health_*.html")).name


def test_report_cards_fit_largest_number(tmp_path):
    """Cards do relatório: coluna mínima = maior número (--cardw); sem JS o número quebra dentro do card."""
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    subprocess.run([sys.executable, "-m", "noc_toolkit", "cgnat", "--demo", "-q", "--output-dir", str(tmp_path)],
                   cwd=tmp_path, env=env, capture_output=True)
    doc = next(tmp_path.glob("cgnat_health_*.html")).read_text()
    assert "minmax(min(var(--cardw,160px),100%),1fr)" in doc and "setProperty('--cardw'" in doc
    assert ".card .v{font-size:32px;font-weight:600;line-height:1.1;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}" in doc
