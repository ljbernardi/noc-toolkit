"""Campos editáveis do config/settings.yaml no painel (Configurações → Configurações do sistema).

O esquema vem do próprio ``config/settings.example.yaml`` (chaves ativas e comentadas, com o comentário de cada uma
como ajuda) e dos padrões do código (``settings.DEFAULTS`` e ``default_settings`` de cada módulo). Assim, opção
nova documentada no exemplo aparece no painel sem mexer aqui.

Ficam de fora o que tem tela própria ou estrutura complexa: credenciais, jump hosts, firewall do painel, comandos e
features por plataforma, identidade visual (logo, cores) e mapas (ex.: ``pool_groups``).

Campo deixado **em branco** no painel: a chave sai do arquivo e vale o padrão — a linha fica **comentada** no
settings.yaml (``# chave: valor antigo``), para não perder o que estava lá.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .settings import DEFAULTS
from .i18n import N_, gettext as _

# caminhos (prefixos) que não entram no editor genérico
SKIP_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("credentials",), ("jump_hosts",), ("web", "firewall"),
)
SKIP_KEYS = {"commands", "features"}
SKIP_FIELDS = {("general", k) for k in ("organization", "department", "report_header", "logo", "logo_dark", "favicon",
                                        "color_theme", "tv_color_theme", "brand_color")}
OWN_PAGES = {N_("Identificação"): "identity_page", N_("Credenciais"): "credentials", "Jump hosts": "jump_hosts",
             N_("Firewall da aplicação"): "firewall_page", N_("Desempenho"): "performance_page"}

CHOICES: dict[tuple[str, ...], list[Any]] = {
    ("general", "log_level"): ["DEBUG", "INFO", "WARNING", "ERROR"],
    ("general", "language"): ["pt_BR", "en"],
    ("general", "report_theme"): ["auto", "light", "dark"],
    ("ssh", "keyboard_interactive"): [True, "first", False],
    ("modules", "system", "log_reference"): ["now", "latest"],
    ("modules", "environment", "absent_severity"): ["warning", "critical", "info"],
    ("modules", "environment", "no_light_severity"): ["warning", "critical", "info"],
    ("modules", "bng", "cgnat_card"): ["spc3", "msmpc"],
}
SECTION_LABELS = {"general": N_("Geral"), "ssh": "SSH", "web": N_("Painel web")}
_KEY = re.compile(r"^([a-z_][a-z0-9_-]*):(?:\s+(.*?))?\s*$")


@dataclass
class Field:
    path: tuple[str, ...]          # ex.: ("modules", "bgp", "max_out_queue")
    kind: str                      # bool | int | float | number? | str | list | choice
    example: Any = None
    help: str = ""
    item_kind: str = "str"         # para listas: int | float | str
    choices: list[Any] = field(default_factory=list)
    nullable: bool = False

    @property
    def key(self) -> str:
        return self.path[-1]

    @property
    def section(self) -> tuple[str, ...]:
        return self.path[:-1]

    @property
    def name(self) -> str:
        return ".".join(self.path)


def _split_comment(rest: str) -> tuple[str, str]:
    """valor e comentário de fim de linha (fora de aspas)."""
    q = None
    for i, ch in enumerate(rest):
        if ch in "\"'":
            q = None if q == ch else (q or ch)
        elif ch == "#" and q is None and (i == 0 or rest[i - 1] in " \t"):
            return rest[:i].rstrip(), rest[i + 1:].strip()
    return rest.rstrip(), ""


def _parse_line(line: str) -> tuple[int, str, bool] | None:
    """(indentação lógica, conteúdo, comentado) de uma linha de chave/item; None para prosa/vazia."""
    raw = line.rstrip("\n")
    stripped = raw.lstrip(" ")
    lead = len(raw) - len(stripped)
    if not stripped:
        return None
    if stripped.startswith("#"):
        if lead > 8:                       # comentário alinhado à direita: continuação da ajuda
            return None
        body = stripped[1:]
        sp = len(body) - len(body.lstrip(" "))
        content = body.lstrip(" ")
        if not (_KEY.match(_split_comment(content)[0]) or content.startswith("- ")):
            return None
        return lead + max(sp - 1, 0), content, True
    return lead, stripped, False


def _kind_of(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    if value is None:
        return "none"
    return "str"


def _skip(path: tuple[str, ...]) -> bool:
    return any(path[:len(p)] == p for p in SKIP_PREFIXES) or bool(set(path) & SKIP_KEYS) or \
        tuple(path[:2]) in SKIP_FIELDS


def parse_example(text: str) -> list[Field]:
    lines = text.splitlines()
    out: list[Field] = []
    stack: list[tuple[int, str]] = []
    last: Field | None = None
    last_indent = -1
    pending_list: Field | None = None
    for idx, line in enumerate(lines):
        stripped = line.strip()
        # continuação de ajuda (comentário alinhado à direita)
        if stripped.startswith("#") and len(line) - len(line.lstrip(" ")) > 8 and last is not None:
            extra = stripped.lstrip("#").strip()
            if extra and not _KEY.match(extra.split("  ")[0]):
                last.help = (last.help + " " + extra).strip()
            continue
        parsed = _parse_line(line)
        if parsed is None:
            continue
        indent, content, _commented = parsed
        if content.startswith("- "):
            if pending_list is not None and indent > last_indent:
                try:
                    item = yaml.safe_load(content[2:].split("  #")[0])
                except yaml.YAMLError:
                    item = content[2:]
                pending_list.example = [*(pending_list.example or []), item]
                pending_list.kind = "list"
                pending_list.item_kind = _kind_of(item) if _kind_of(item) in ("int", "float") else "str"
                pending_list.nullable = False
            continue
        value_raw, comment = _split_comment(content)
        m = _KEY.match(value_raw)
        if not m:
            continue
        key, val = m.group(1), (m.group(2) or "")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = (*[k for _unused, k in stack], key)
        pending_list = None
        if not val:
            # cabeçalho de seção (filhos mais indentados em seguida) ou valor vazio
            nxt = next((p for p in (_parse_line(x) for x in lines[idx + 1:]) if p is not None), None)
            if nxt is not None and nxt[0] > indent and not nxt[1].startswith("- "):
                stack.append((indent, key))
                last = None
                continue
            if _skip(path) or len(path) < 2:
                last = None
                continue
            f = Field(path, "none", None, comment, nullable=True)
            out.append(f)
            last, last_indent, pending_list = f, indent, f
            continue
        if _skip(path) or len(path) < 2:
            last = None
            continue
        try:
            v = yaml.safe_load(val)
        except yaml.YAMLError:
            v = val
        kind = _kind_of(v)
        if kind == "dict":
            last = None
            continue
        f = Field(path, kind, v, comment)
        if kind == "list":
            ks = {_kind_of(x) for x in v}
            f.item_kind = ks.pop() if len(ks) == 1 and ks <= {"int", "float"} else "str"
        out.append(f)
        last, last_indent = f, indent
    # dedup (chave comentada e ativa no mesmo lugar): fica a primeira
    seen: set[tuple[str, ...]] = set()
    uniq = []
    for f in out:
        if f.path not in seen:
            seen.add(f.path)
            uniq.append(f)
    return uniq


def code_default(path: tuple[str, ...], module_defaults: dict[str, dict[str, Any]]) -> tuple[bool, Any]:
    """(tem padrão no código, valor)."""
    if path[0] == "modules" and len(path) == 3:
        d = module_defaults.get(path[1]) or {}
        return (path[2] in d, d.get(path[2]))
    node: Any = DEFAULTS
    for k in path:
        if not isinstance(node, dict) or k not in node:
            return False, None
        node = node[k]
    return True, node


def module_defaults() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    try:
        from ..modules import REGISTRY
        for name, mod in REGISTRY.items():
            out[name] = dict(getattr(mod, "default_settings", {}) or {})
    except Exception:  # noqa: BLE001
        pass
    return out


def _extra_from_defaults(fields: list[Field], mods: dict[str, dict[str, Any]]) -> list[Field]:
    """Opções que existem no código mas não estão no exemplo (entram sem texto de ajuda)."""
    have = {f.path for f in fields}
    extra: list[Field] = []

    def add(path: tuple[str, ...], v: Any) -> None:
        k = _kind_of(v)
        if path in have or _skip(path) or k == "dict":
            return
        f = Field(path, "float" if k == "none" else k, v, "", nullable=k == "none")
        if k == "list":
            ks = {_kind_of(x) for x in v}
            f.item_kind = ks.pop() if len(ks) == 1 and ks <= {"int", "float"} else "str"
        extra.append(f)
    for sec in ("general", "ssh", "web"):
        for k, v in (DEFAULTS.get(sec) or {}).items():
            add((sec, k), v)
    for m, d in mods.items():
        for k, v in d.items():
            add(("modules", m, k), v)
    return extra


def build(example_path: Path) -> list[Field]:
    try:
        text = example_path.read_text(encoding="utf-8")
    except OSError:
        text = ""                                    # sem o exemplo: só as opções com padrão no código
    fields = parse_example(text)
    mods = module_defaults()
    extra = _extra_from_defaults(fields, mods)
    if extra:                                       # cada extra entra no fim da sua seção
        for f in extra:
            idx = max((i for i, x in enumerate(fields) if x.section == f.section), default=len(fields) - 1)
            fields.insert(idx + 1, f)
    for f in fields:
        has, dv = code_default(f.path, mods)
        if f.kind == "none":                         # vazio no exemplo: o tipo vem do padrão do código
            k = _kind_of(dv) if has else "str"
            f.kind = "float" if k == "none" else k
            f.nullable = True
        if f.kind == "list" and has and isinstance(dv, list) and dv and f.item_kind == "str":
            ks = {_kind_of(x) for x in dv}
            if len(ks) == 1 and ks <= {"int", "float"}:
                f.item_kind = ks.pop()
        ch = CHOICES.get(f.path)
        if ch:
            f.kind, f.choices = "choice", ch
        else:
            m = re.search(r"\b([a-z][a-z0-9_-]*(?:\s*\|\s*[a-z][a-z0-9_-]*){1,5})\b", f.help)
            if m and f.kind == "str":
                opts = [o.strip() for o in m.group(1).split("|")]
                if f.example in opts:
                    f.kind, f.choices = "choice", opts
    return fields


def sections(fields: list[Field]) -> list[dict[str, Any]]:
    order: list[tuple[str, ...]] = []
    for f in fields:
        if f.section not in order:
            order.append(f.section)
    out = []
    for sec in order:
        if sec[0] == "modules":
            label = _("Módulo {name}", name=sec[1])
        else:
            label = _(SECTION_LABELS.get(sec[0], sec[0])) + ("" if len(sec) == 1 else " · " + " · ".join(sec[1:]))
        out.append({"id": "-".join(sec), "path": sec, "label": label, "fields": [f for f in fields if f.section == sec]})
    return out


def get_path(data: Any, path: tuple[str, ...]) -> tuple[bool, Any]:
    node = data
    for k in path:
        if not isinstance(node, dict) or k not in node:
            return False, None
        node = node[k]
    return True, node


def fmt(f: Field, value: Any) -> str:
    """Valor para o campo do formulário."""
    if value is None:
        return ""
    if f.kind == "list":
        return "\n".join(str(x) for x in (value or []))
    if f.kind == "bool":
        return "true" if value else "false"
    if f.kind == "choice":
        return {True: "true", False: "false"}.get(value, str(value)) if isinstance(value, bool) else str(value)
    return str(value)


def parse_input(f: Field, raw: str) -> tuple[bool, Any]:
    """(definido, valor) a partir do formulário; vazio = (False, None). ValueError com mensagem em português."""
    raw = (raw or "").strip()
    if raw == "":
        return False, None
    if f.kind == "bool":
        if raw not in ("true", "false"):
            raise ValueError(_("{f}: escolha sim ou não", f=f.name))
        return True, raw == "true"
    if f.kind == "choice":
        for c in f.choices:
            if fmt(f, c) == raw:
                return True, c
        raise ValueError(_("{f}: opção inválida", f=f.name))
    if f.kind == "int":
        try:
            return True, int(raw)
        except ValueError:
            raise ValueError(_("{f}: use um número inteiro", f=f.name)) from None
    if f.kind == "float":
        try:
            v = float(raw.replace(",", "."))
        except ValueError:
            raise ValueError(_("{f}: use um número (ex.: -20.5)", f=f.name)) from None
        return True, int(v) if v.is_integer() and "." not in raw and "e" not in raw.lower() else v
    if f.kind == "list":
        items = [x.strip() for x in raw.replace("\r", "").split("\n") if x.strip()]
        if f.item_kind in ("int", "float"):
            try:
                items = [int(x) if f.item_kind == "int" else float(x) for x in items]
            except ValueError:
                raise ValueError(_("{f}: um número por linha", f=f.name)) from None
        else:
            for x in items:
                if f.key.startswith("ignore") or f.key.endswith(("_ignore", "_include", "_exclude", "pools",
                                                                    "domains", "mounts")):
                    try:
                        re.compile(x)
                    except re.error as exc:
                        raise ValueError(_("{f}: regex inválida '{x}': {exc}", f=f.name, x=x, exc=exc)) from None
        return True, items
    if len(raw) > 500 or "\n" in raw:
        raise ValueError(_("{f}: texto de uma linha (até 500 caracteres)", f=f.name))
    if raw.lower() in ("password", "secret") or f.key in ("password", "secret", "passphrase"):
        raise ValueError(_("{f}: senhas não ficam no settings.yaml", f=f.name))
    return True, raw


# ------------------------------------------------------------------ comentar chaves (vazio no painel)
def comment_out(text: str, paths: list[tuple[str, ...]], note: str | None = None) -> str:
    """Comenta as linhas das chaves (e de uma lista em bloco logo abaixo). Outras linhas não mudam."""
    if note is None:
        note = _("vazio no painel: vale o padrão")
    want = {tuple(p) for p in paths}
    if not want:
        return text
    lines = text.split("\n")
    stack: list[tuple[int, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.lstrip(" ")
        if not s or s.startswith("#") or s.startswith("- "):
            i += 1
            continue
        indent = len(line) - len(s)
        m = _KEY.match(_split_comment(s)[0])
        if not m:
            i += 1
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = (*[k for _unused, k in stack], m.group(1))
        if path in want:
            pad = " " * indent
            val, com = _split_comment(s)
            lines[i] = f"{pad}# {val}  # {note}" + (f" — {com}" if com else "")
            j = i + 1
            while j < len(lines):                      # lista em bloco / valores mais indentados
                t = lines[j]
                ts = t.lstrip(" ")
                if ts and not ts.startswith("#") and (len(t) - len(ts) > indent or
                                                       (ts.startswith("- ") and len(t) - len(ts) >= indent)):
                    lines[j] = f"{pad}#{' ' * (len(t) - len(ts) - indent + 1)}{ts}"
                    j += 1
                    continue
                break
            i = j
            continue
        if not m.group(2) or not (m.group(2) or "").strip():
            stack.append((indent, m.group(1)))
        i += 1
    return "\n".join(lines)


# chaves que só valem depois de reiniciar o painel
RESTART = {("web", "threads"), ("general", "output_dir"), ("general", "state_dir"), ("general", "log_dir"),
           ("web", "behind_proxy"), ("web", "proxy_hops"), ("web", "trusted_proxies")}


# módulos que aceitam limites por equipamento (o módulo mescla device.vars[<módulo>] sobre a configuração global)
DEVICE_MODULES = ("system", "environment", "gpon", "bng", "cgnat")
# por equipamento não faz sentido (lista de verificações, comandos) ou já tem tela própria
DEVICE_SKIP = {"checks", "commands", "features"}


def device_fields(fields: list[Field], module: str) -> list[Field]:
    return [f for f in fields if f.path[:2] == ("modules", module) and f.key not in DEVICE_SKIP]


def show(f: Field, value: Any) -> str:
    """Valor legível (prévia, listas na mesma linha)."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return _("sim") if value else _("não")
    if isinstance(value, list):
        return ", ".join(str(x) for x in value) or _("(lista vazia)")
    return str(value)
