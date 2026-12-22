"""Funções utilitárias."""
from __future__ import annotations

import ipaddress
from typing import Any
import re
from .i18n import msg as _

_UNITS = {"y": 31_536_000, "w": 604_800, "d": 86_400, "h": 3_600, "m": 60, "s": 1}
_CLOCK4 = re.compile(r"(\d+):(\d{1,2}):(\d{1,2}):(\d{1,2})\s*$")   # dd:hh:mm:ss (Extreme EXOS)
_CLOCK = re.compile(r"(\d+):(\d{1,2})(?::(\d{1,2}))?\s*$")
_TOKEN = re.compile(r"(\d+)\s*([ywdhms])")


def parse_duration(value: str | None) -> int | None:
    """Converte uptime de vários fabricantes para segundos.

    Exemplos aceitos: '00:05:12', '0120h15m' (Huawei), '1d02h', '2w3d', '1y2w' (Cisco),
    '1w2d 3:04:05', '5:12' (Juniper), '00:11:04:05' e '0d:14h:51m:53s' (Extreme EXOS).
    Retorna None para 'never' ou valores ilegíveis.
    """
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text or text in {"never", "-", "n/a"}:
        return None
    total = 0
    matched = False
    clock4 = _CLOCK4.search(text)
    if clock4:
        d, h, m, s = (int(x) for x in clock4.groups())
        return d * 86_400 + h * 3_600 + m * 60 + s
    clock = _CLOCK.search(text)
    if clock:
        a, b, c = clock.groups()
        total += int(a) * 3600 + int(b) * 60 + int(c) if c is not None else int(a) * 60 + int(b)
        text = text[: clock.start()]
        matched = True
    for num, unit in _TOKEN.findall(text):
        total += int(num) * _UNITS[unit]
        matched = True
    if not matched and text.strip().isdigit():
        return int(text.strip())
    return total if matched else None


def format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    seconds = int(seconds)
    days, rem = divmod(seconds, 86_400)
    hours, rem = divmod(rem, 3_600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours:02d}h{minutes:02d}m"
    if hours:
        return f"{hours}h{minutes:02d}m"
    return f"{minutes}m{secs:02d}s"


def normalize_ip(address: str) -> str:
    try:
        return ipaddress.ip_address(address.strip()).compressed.lower()
    except ValueError:
        return address.strip().lower()


def looks_like_ip(token: str) -> bool:
    try:
        ipaddress.ip_address(token)
        return True
    except ValueError:
        return False


def slugify(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_")


UNPARSED_MAX_LINES = 150
UNPARSED_MAX_CHARS = 12000


def unparsed_excerpt(output: str) -> str:
    """Trecho da saída bruta de um comando não reconhecido, para anexar ao relatório sem `--include-raw`.
    Limita linhas e caracteres para não inflar o HTML."""
    lines = output.strip("\n").splitlines()
    cut = len(lines) > UNPARSED_MAX_LINES
    text = "\n".join(lines[:UNPARSED_MAX_LINES])
    if len(text) > UNPARSED_MAX_CHARS:
        text, cut = text[:UNPARSED_MAX_CHARS], True
    return text + (_("\n... (cortado; {n} linhas no total — use --include-raw para a saída completa)", n=len(lines))
                   if cut else "")


def yaml_load(text_or_stream: Any) -> Any:
    """yaml.safe_load com o carregador em C (libyaml) quando existe — até 10× mais rápido em inventários grandes."""
    import yaml
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(text_or_stream, Loader=loader)  # noqa: S506  # SafeLoader/CSafeLoader  # nosec B506


_NUM = re.compile(r"^[-+]?\d+(?:[.,]\d+)?$")


def csv_cell(v: Any) -> Any:
    """Célula de CSV que o Excel/LibreOffice nunca interpreta como fórmula: texto começando com = + - @ tab ou CR
    ganha um apóstrofo na frente (números como -12,5 ficam como estão). Texto de equipamento (descrição de peer,
    de interface) chega às exportações e não pode virar =HYPERLINK(...) na planilha de quem abrir."""
    if not isinstance(v, str) or v in ("-", "+"):
        return v
    if v[:1] in ("=", "+", "-", "@", "\t", "\r") and not _NUM.match(v):
        return "'" + v
    return v


def csv_row(values: Any) -> list[Any]:
    return [csv_cell(v) for v in values]
