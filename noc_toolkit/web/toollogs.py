"""Leitura dos logs de execução da ferramenta para o painel (Auditoria → Logs de execução).

Fontes: ``logs/noc-toolkit.log`` (e as rotações .1 … .5) — formato "AAAA-MM-DD HH:MM:SS,mmm NÍVEL logger: mensagem",
linhas seguintes sem data (traceback) entram no registro anterior — e ``logs/schedule.log`` (saída do cron das agendas).
Só lê o fim de cada arquivo (limite de bytes), do mais novo para o mais antigo. Senhas já saem mascaradas no log.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable

SOURCES = {"toolkit": ("noc-toolkit.log", "Coletas e comandos (noc-toolkit.log)"),
           "cron": ("schedule.log", "Saída das agendas (schedule.log)")}
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:,\d+)? (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+([\w.\-]+): (.*)$")
_CRON_HDR = re.compile(r"^=== (.+?) — (\d\d/\d\d/\d{4} \d\d:\d\d:\d\d)")
MAX_BYTES = 8_000_000           # por fonte (somando as rotações)


@dataclass
class Entry:
    ts: datetime | None
    level: str
    logger: str
    text: str
    file: str
    extra: list[str] = field(default_factory=list)

    @property
    def full(self) -> str:
        return "\n".join([self.text, *self.extra])


def _files(log_dir: Path, source: str) -> list[Path]:
    name = SOURCES[source][0]
    out = [log_dir / name] + [log_dir / f"{name}.{i}" for i in range(1, 10)]
    return [p for p in out if p.is_file()]


def _tail(path: Path, budget: int) -> tuple[list[str], int]:
    size = path.stat().st_size
    take = min(size, budget)
    with path.open("rb") as fh:
        fh.seek(size - take)
        data = fh.read(take)
    lines = data.decode("utf-8", errors="replace").splitlines()
    if take < size and lines:
        lines = lines[1:]                     # primeira linha cortada no meio
    return lines, take


def read(log_dir: Path, source: str = "toolkit") -> list[Entry]:
    """Registros do mais novo para o mais antigo."""
    out: list[Entry] = []
    budget = MAX_BYTES
    for path in _files(log_dir, source):
        if budget <= 0:
            break
        try:
            lines, used = _tail(path, budget)
        except OSError:
            continue
        budget -= used
        entries: list[Entry] = []
        cur_ts: datetime | None = None
        for ln in lines:
            if source == "toolkit":
                m = _LINE.match(ln)
                if m:
                    try:
                        ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        ts = None
                    entries.append(Entry(ts, m.group(2), m.group(3), m.group(4), path.name))
                elif entries and ln.strip():
                    entries[-1].extra.append(ln)
            else:
                if not ln.strip():
                    continue
                h = _CRON_HDR.match(ln)
                if h:
                    try:
                        cur_ts = datetime.strptime(h.group(2), "%d/%m/%Y %H:%M:%S")
                    except ValueError:
                        pass
                low = ln.lower()
                lvl = "ERROR" if ("erro" in low or "pulada" in low or "traceback" in low) else \
                    "WARNING" if ("aviso" in low or "warning" in low) else "INFO"
                entries.append(Entry(cur_ts, lvl, "cron", ln, path.name))
        out.extend(reversed(entries))
    return out


def highlight(text: str, words: Iterable[str]):
    """Escapa o texto e marca as palavras (sem diferenciar maiúsculas) com <mark>."""
    from markupsafe import Markup, escape
    ws = sorted({w for w in words if w and len(w) > 1}, key=len, reverse=True)
    if not ws:
        return escape(text)
    rx = re.compile("|".join(re.escape(w) for w in ws), re.I)
    out, pos = [], 0
    for m in rx.finditer(text):
        out.append(str(escape(text[pos:m.start()])))
        out.append("<mark>" + str(escape(m.group(0))) + "</mark>")
        pos = m.end()
    out.append(str(escape(text[pos:])))
    return Markup("".join(out))


def _words(q: str) -> list[str]:
    return [w for w in re.split(r"\s+", (q or "").strip().lower()) if w]


def filter_entries(entries: Iterable[Entry], words: str = "", hosts: Iterable[str] = (), ips: Iterable[str] = (),
                   tag_targets: Iterable[str] | None = None, min_level: str = "") -> list[Entry]:
    """Todas as palavras-chave; qualquer um dos hosts; qualquer um dos IPs; tag = qualquer equipamento/IP da tag."""
    ws = _words(words)
    hs = [h.strip().lower() for h in hosts if h.strip()]
    ip_list = [i.strip() for i in ips if i.strip()]
    tg = [t.lower() for t in tag_targets] if tag_targets is not None else None
    lvl = LEVELS.index(min_level) if min_level in LEVELS else 0

    def has_token(text: str, token: str) -> bool:
        return re.search(r"(?<![\w.\-])" + re.escape(token) + r"(?![\w\-]|\.\d)", text) is not None

    out = []
    for e in entries:
        if LEVELS.index(e.level) < lvl if e.level in LEVELS else False:
            continue
        low = e.full.lower()
        if ws and not all(w in low for w in ws):
            continue
        if hs and not any(has_token(low, h) for h in hs):
            continue
        if ip_list and not any(has_token(e.full, i) for i in ip_list):
            continue
        if tg is not None and not any(has_token(low, t) for t in tg):
            continue
        out.append(e)
    return out
