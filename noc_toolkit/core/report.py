"""Geração de relatórios HTML (Jinja2) e exportação JSON."""
from __future__ import annotations

import dataclasses
import json
import os
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from .. import AUTHOR_URL, __author__, __version__
from . import fonts, i18n
from .settings import identity
from .models import RunResult
from .utils import format_duration


def _env() -> Environment:
    env = Environment(
        loader=PackageLoader("noc_toolkit", "templates"),
        autoescape=select_autoescape(["html"]),  # escapa toda saída de equipamento (evita XSS)
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["duration"] = format_duration
    env.filters["num"] = lambda v: "—" if v is None else f"{v:,}".replace(",", ".")
    env.globals["font_css"] = fonts.embedded_css
    env.globals.update(author=__author__, author_url=AUTHOR_URL)
    i18n.install_jinja(env)
    env.filters["dt"] = lambda d, kind="datetime_s": i18n.fmt_dt(d, kind)
    return env


def report_theme(settings: dict[str, Any]) -> str:
    """Tema padrão dos relatórios (general.report_theme: auto | light | dark); a escolha no navegador prevalece."""
    t = str((settings.get("general") or {}).get("report_theme", "auto")).lower()
    return t if t in ("auto", "light", "dark") else "auto"


def render_html(module, run: RunResult, settings: dict[str, Any], include_raw: bool = False,
                extra: dict[str, Any] | None = None) -> str:
    template = _env().get_template(module.template)
    return template.render(
        run=run,
        summary=module.summarize(run),
        header=identity(settings)["header"], org=identity(settings, with_logo=True),
        version=__version__,
        theme_default=report_theme(settings),
        include_raw=include_raw,
        **module.report_context(settings),
        **(extra or {}),
    )


def _secure_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(content)


def report_path(output_dir: Path, run: RunResult, ext: str) -> Path:
    stamp = run.started_at.strftime("%Y%m%d_%H%M%S")
    suffix = "_DEMO" if run.demo else ""
    return output_dir / f"{run.module}_health_{stamp}{suffix}.{ext}"


def write_html(html: str, path: Path) -> Path:
    _secure_write(path, html)
    return path


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.name
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if dataclasses.is_dataclass(obj):
        return dataclasses.asdict(obj)
    return str(obj)


def _enum_names(node: Any) -> Any:
    if isinstance(node, Enum):
        return node.name
    if isinstance(node, dict):
        return {k: _enum_names(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_enum_names(v) for v in node]
    return node


def write_json(run: RunResult, path: Path, include_raw: bool = False) -> Path:
    payload = _enum_names(dataclasses.asdict(run))
    payload["severity"] = run.severity.name
    payload["duration_seconds"] = run.duration
    if not include_raw:
        for r in payload["results"]:
            r.pop("raw_outputs", None)
    _secure_write(path, json.dumps(payload, default=_json_default, ensure_ascii=False, indent=2))
    return path
