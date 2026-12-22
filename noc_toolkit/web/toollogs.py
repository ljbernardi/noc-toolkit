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
from typing import Callable, Iterable
from ..core.i18n import N_, gettext as _

SOURCES = {"toolkit": ("noc-toolkit.log", N_("Coletas e comandos (noc-toolkit.log)")),
           "cron": ("schedule.log", N_("Saída das agendas (schedule.log)"))}
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:,\d+)? (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+([\w.\-]+): (.*)$")
# cabeçalho de cada módulo de uma agenda: data no formato do idioma da execução (pt_BR 31/12/2026, en 2026-12-31)
_CRON_HDR = re.compile(r"^=== (.+?) — (\d\d/\d\d/\d{4} \d\d:\d\d:\d\d|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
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


def read(log_dir: Path, source: str = "toolkit", max_bytes: int | None = MAX_BYTES) -> list[Entry]:
    """Registros do mais novo para o mais antigo (max_bytes=None lê os arquivos inteiros)."""
    out: list[Entry] = []
    budget = max_bytes if max_bytes is not None else 1 << 62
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
                    for fmt in ("%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                        try:
                            cur_ts = datetime.strptime(h.group(2), fmt)
                            break
                        except ValueError:
                            continue
                low = ln.lower()
                lvl = "ERROR" if any(w in low for w in ("erro", "error", "pulada", "skipped", "traceback")) else \
                    "WARNING" if ("aviso" in low or "warning" in low) else "INFO"
                entries.append(Entry(cur_ts, lvl, "cron", ln, path.name))
        out.extend(reversed(entries))
    return out


def to_text(entries: Iterable[Entry]) -> str:
    """Registros no formato original do log (mais antigo primeiro), traceback incluído."""
    lines = []
    for e in reversed(list(entries)):
        if e.logger == "cron":
            lines.append(e.text)
        else:
            ts = e.ts.strftime("%Y-%m-%d %H:%M:%S") if e.ts else "-"
            lines.append(f"{ts} {e.level:<7} {e.logger}: {e.text}")
        lines.extend(e.extra)
    return "\n".join(lines) + ("\n" if lines else "")


def to_csv(entries: Iterable[Entry], translate: Callable[[str], str] | None = None) -> str:
    """CSV (; e BOM, abre direto no Excel): quando, nível, origem, mensagem, arquivo. Mais antigo primeiro.

    Títulos e data no idioma atual; a mensagem sai como foi gravada e, com ``translate`` (outro idioma), uma coluna a
    mais traz a mensagem traduzida."""
    import csv
    import io

    from ..core import i18n
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf, delimiter=";")
    head = [_("Quando"), _("Nível"), _("Origem"), _("Mensagem"), _("Arquivo")]
    w.writerow(head + ([_("Mensagem traduzida")] if translate else []))
    for e in reversed(list(entries)):
        row = [i18n.fmt_dt(e.ts, "datetime_s", empty="") if e.ts else "", e.level, e.logger, _csv_safe(e.full), e.file]
        if translate:
            tt = e.full if e.logger == "cron" else "\n".join([translate(e.text), *e.extra])
            row.append(_csv_safe(tt))
        w.writerow(row)
    return buf.getvalue()


def _csv_safe(v: str) -> str:
    """Evita fórmula no Excel/LibreOffice (célula começando com = + - @)."""
    from ..core.utils import csv_cell
    return csv_cell(v)


def zip_files(log_dir: Path, source: str) -> tuple[bytes, list[str]]:
    """Todos os arquivos da fonte (atual e rotações) num .zip, como estão no disco."""
    import io
    import zipfile
    buf = io.BytesIO()
    names = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in _files(log_dir, source):
            try:
                z.write(p, p.name)
                names.append(p.name)
            except OSError:
                continue
    return buf.getvalue(), names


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
    return Markup("".join(out))  # cada pedaço passou por escape(); só as tags <mark> são nossas  # nosec B704


def _words(q: str) -> list[str]:
    return [w for w in re.split(r"\s+", (q or "").strip().lower()) if w]


def filter_entries(entries: Iterable[Entry], words: str = "", hosts: Iterable[str] = (), ips: Iterable[str] = (),
                   tag_targets: Iterable[str] | None = None, min_level: str = "",
                   translate: Callable[[str], str] | None = None) -> list[Entry]:
    """Todas as palavras-chave; qualquer um dos hosts; qualquer um dos IPs; tag = qualquer equipamento/IP da tag.

    Com ``translate`` (painel em outro idioma), as palavras-chave valem também para a mensagem traduzida."""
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
            if translate is None or e.logger == "cron":
                continue
            low2 = "\n".join([translate(e.text), *e.extra]).lower()
            if not all(w in low or w in low2 for w in ws):
                continue
        if hs and not any(has_token(low, h) for h in hs):
            continue
        if ip_list and not any(has_token(e.full, i) for i in ip_list):
            continue
        if tg is not None and not any(has_token(low, t) for t in tg):
            continue
        out.append(e)
    return out
