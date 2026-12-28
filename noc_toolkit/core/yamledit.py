"""Edição do inventário preservando comentários (ruamel round-trip), com backup e gravação atômica.

Regra de merge das listas "esperadas" (expected_*):
  - item novo  -> adicionado ao final
  - item existente (mesma chave) -> só preenche campos que faltam; `status` e `discovery`
    são atualizados (exceto com `pin_status: true`); campos manuais nunca são sobrescritos
  - item no inventário que não foi encontrado -> mantido e reportado
"""
from __future__ import annotations

import io
import os
import shutil
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .filelock import locked
from .utils import normalize_ip


def yaml_rt():
    from ruamel.yaml import YAML

    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 200
    return y


@dataclass
class MergeReport:
    device: str
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    status_changed: list[str] = field(default_factory=list)
    pinned: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)


def _norm(v: Any) -> str:
    return normalize_ip(str(v)) if v is not None else ""


def _to_map(item: Any, key_fields: tuple[str, ...]):
    from ruamel.yaml.comments import CommentedMap

    if isinstance(item, dict):
        return item
    return CommentedMap({key_fields[0]: item})


def _flow(value: Any):
    from ruamel.yaml.comments import CommentedSeq

    if isinstance(value, (list, tuple)):
        seq = CommentedSeq(list(value))
        seq.fa.set_flow_style()
        return seq
    return value


def merge_list(device_node, section: str, list_key: str, entries: list[dict], key_fields: tuple[str, ...],
               report: MergeReport, label: str = "") -> None:
    """Mescla `entries` em device_node[section][list_key]."""
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    sec = device_node.get(section)
    if sec is None:
        sec = device_node[section] = CommentedMap()
    lst = sec.get(list_key)
    if lst is None:
        lst = sec[list_key] = CommentedSeq()

    def key_of(item) -> tuple[str, ...]:
        return tuple(_norm(item.get(k)) for k in key_fields)

    index: dict[tuple[str, ...], int] = {}
    for i, item in enumerate(list(lst)):
        if not isinstance(item, dict):
            lst[i] = item = _to_map(item, key_fields)
        index[key_of(item)] = i

    seen = set()
    for e in entries:
        k = key_of(e)
        seen.add(k)
        name = f"{label}{' '.join(str(e.get(f)) for f in key_fields if e.get(f) is not None)}"
        if k in index:
            item = lst[index[k]]
            for f, v in e.items():
                if f in ("status", "discovery"):
                    continue
                if item.get(f) in (None, "", []) and v not in (None, "", []):
                    item[f] = _flow(v)
            if item.get("pin_status"):
                report.pinned.append(name)
            elif e.get("status") and item.get("status") != e["status"]:
                report.status_changed.append(f"{name}: {item.get('status', '—')} → {e['status']}")
                item["status"] = e["status"]
            if e.get("discovery"):
                item["discovery"] = e["discovery"]
            report.updated.append(name)
        else:
            m = CommentedMap()
            for f, v in e.items():
                if v not in (None, "", []):
                    m[f] = _flow(v)
            lst.append(m)
            report.added.append(f"{name} [{e.get('status', 'enabled')}]")
    for k, i in index.items():
        if k not in seen:
            item = lst[i]
            report.not_found.append(f"{label}{' '.join(str(item.get(f)) for f in key_fields if item.get(f) is not None)}")


def edit_inventory(path: Path, mutate: Callable[[Any], Any], backup: bool = True,
                   dry_run: bool = False, in_place: bool = False,
                   pre_text: Callable[[str], str] | None = None) -> tuple[Any, Path | None, str]:
    """Carrega, aplica `mutate(data)`, grava (atômico + backup). Retorna (resultado do mutate, backup, texto).

    in_place=True regrava o próprio arquivo (mesmo inode): mantém dono, grupo e ACL — usado no settings.yaml,
    que o painel web lê pela ACL do www-data.

    A trava entre processos (core/filelock.py) cobre ler, alterar e gravar: painel, CLI e discovers não perdem a
    alteração um do outro. Com dry_run nada é gravado nem travado.
    """
    with nullcontext() if dry_run else locked(path):
        return _edit(path, mutate, backup, dry_run, in_place, pre_text)


def _edit(path: Path, mutate: Callable[[Any], Any], backup: bool, dry_run: bool, in_place: bool,
          pre_text: Callable[[str], str] | None) -> tuple[Any, Path | None, str]:
    y = yaml_rt()
    with path.open(encoding="utf-8") as fh:
        src = fh.read()
    data = y.load(pre_text(src) if pre_text else src)   # pre_text: ajuste no texto (ex.: comentar chaves)
    if data is None:
        from ruamel.yaml.comments import CommentedMap
        data = CommentedMap()
    result = mutate(data)
    buf = io.StringIO()
    y.dump(data, buf)
    text = buf.getvalue()
    if dry_run:
        return result, None, text
    backup_path = None
    if backup:
        backup_path = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
        shutil.copy2(path, backup_path)
    if in_place:
        with path.open("r+", encoding="utf-8") as fh:
            fh.write(text)
            fh.truncate()
        return result, backup_path, text
    mode = path.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".devices-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return result, backup_path, text


def dump_snippet(nodes: list[Any]) -> str:
    buf = io.StringIO()
    yaml_rt().dump(nodes, buf)
    return buf.getvalue()
