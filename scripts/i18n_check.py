#!/usr/bin/env python3
"""Textos traduzíveis do sistema e o que falta em cada catálogo (noc_toolkit/i18n/*.json).

    python3 scripts/i18n_check.py                 # resumo por idioma
    python3 scripts/i18n_check.py --missing en    # lista os textos sem tradução em inglês
    python3 scripts/i18n_check.py --template xx   # gera noc_toolkit/i18n/xx.json com todos os textos (valores vazios)
    python3 scripts/i18n_check.py --strict        # código 1 se faltar tradução ou houver placeholder diferente

Fontes: chamadas _()/_s() nas telas e relatórios (noc_toolkit/web/templates, noc_toolkit/templates), _()/gettext() no código Python e _t('...') nos
scripts do painel, o painel PHP e a ajuda das opções (comentários do config/settings.example.yaml). O texto-fonte é o português; o catálogo mapeia o texto em português para a tradução.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PKG = ROOT / "noc_toolkit"
CAT = PKG / "i18n"


def from_templates() -> dict[str, str]:
    from jinja2 import Environment, nodes
    env = Environment(extensions=[])
    out: dict[str, str] = {}
    for f in sorted([*(PKG / "web" / "templates").glob("*.html"), *(PKG / "templates").glob("*.html")]):
        tree = env.parse(f.read_text(encoding="utf-8"))
        for call in tree.find_all(nodes.Call):
            if isinstance(call.node, nodes.Name) and call.node.name in ("_", "_s") and call.args \
                    and isinstance(call.args[0], nodes.Const) and isinstance(call.args[0].value, str):
                out.setdefault(call.args[0].value, f.relative_to(ROOT).as_posix())
    return out


def from_python() -> dict[str, str]:
    out: dict[str, str] = {}
    for f in sorted(PKG.rglob("*.py")):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("_", "gettext", "N_", "msg") \
                    and n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                out.setdefault(n.args[0].value, f"{f.relative_to(ROOT).as_posix()}:{n.lineno}")
    return out


def from_js() -> dict[str, str]:
    from noc_toolkit.core.i18n import js_msgids
    out: dict[str, str] = {}
    for f in (PKG / "web" / "app.py", PKG / "web" / "marks_js.py"):
        for m in js_msgids(f.read_text(encoding="utf-8")):
            out.setdefault(m, f.relative_to(ROOT).as_posix() + " (js)")
    return out


def from_php() -> dict[str, str]:
    """Painel PHP (modo A): t('...') e os textos das constantes entre // i18n:begin e // i18n:end."""
    out: dict[str, str] = {}
    f = ROOT / "web" / "index.php"
    if not f.is_file():
        return out
    src = f.read_text(encoding="utf-8")
    unq = lambda m: m.replace("\\'", "'").replace("\\\\", "\\")
    for m in re.finditer(r"(?<![A-Za-z0-9_])t\('((?:[^'\\]|\\.)*)'", src):
        out.setdefault(unq(m.group(1)), "web/index.php")
    blk = re.search(r"// i18n:begin(.*?)// i18n:end", src, re.S)
    if blk:
        body = re.sub(r"//[^\n]*", "", blk.group(1))
        for m in re.finditer(r"'((?:[^'\\]|\\.)*)'", body):
            if re.match(r"\s*=>", body[m.end():]):
                continue                          # chave do array
            v = unq(m.group(1))
            if re.search(r"[A-Za-zÀ-ÿ]{2,}", v) and not re.fullmatch(r"[a-z_\-]+|[A-Z]+|[0-9.]+", v):
                out.setdefault(v, "web/index.php (constantes)")
            elif v in ("dom", "seg", "ter", "qua", "qui", "sex", "sáb", "CRÍTICO", "ALERTA", "RELATÓRIO", "INFO"):
                out.setdefault(v, "web/index.php (constantes)")
    return out


def from_settings_help() -> dict[str, str]:
    """Ajuda das opções em Configurações → Sistema: os comentários do config/settings.example.yaml."""
    out: dict[str, str] = {}
    try:
        from noc_toolkit.core import settings_schema
        for f in settings_schema.build(ROOT / "config" / "settings.example.yaml"):
            if f.help:
                out.setdefault(f.help, "config/settings.example.yaml (" + ".".join(f.path) + ")")
    except Exception:  # noqa: BLE001 — sem o pacote importável: só as outras fontes
        pass
    return out


def all_msgids() -> dict[str, str]:
    out = from_templates()
    for src in (from_python(), from_js(), from_php(), from_settings_help()):
        for k, v in src.items():
            out.setdefault(k, v)
    return out


PH = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)[^{}]*\}")


def placeholders(s: str) -> set[str]:
    return set(PH.findall(s.replace("{{", "").replace("}}", "")))


def check(lang: str, ids: dict[str, str]) -> tuple[list[str], list[str], list[str]]:
    data = json.loads((CAT / f"{lang}.json").read_text(encoding="utf-8"))
    missing = [k for k in ids if not data.get(k)]
    unused = [k for k in data if not k.startswith("_") and k not in ids]
    bad = [k for k in ids if data.get(k) and placeholders(k) != placeholders(data[k])]
    return missing, unused, bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--missing", metavar="IDIOMA")
    ap.add_argument("--unused", metavar="IDIOMA")
    ap.add_argument("--template", metavar="IDIOMA")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    ids = all_msgids()
    if a.template:
        dest = CAT / f"{a.template}.json"
        if dest.exists():
            print(f"{dest} já existe", file=sys.stderr)
            return 1
        dest.write_text(json.dumps({"_meta": {"name": a.template}, **{k: "" for k in sorted(ids)}},
                                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{dest}: {len(ids)} textos para traduzir")
        return 0
    if a.missing or a.unused:
        lang = a.missing or a.unused
        miss, unused, bad = check(lang, ids)
        for k in (miss if a.missing else unused):
            print(json.dumps(k, ensure_ascii=False), "\t", ids.get(k, ""))
        return 0
    rc = 0
    print(f"{len(ids)} textos traduzíveis")
    for f in sorted(CAT.glob("*.json")):
        miss, unused, bad = check(f.stem, ids)
        print(f"{f.stem}: {len(ids) - len(miss)}/{len(ids)} traduzidos, {len(miss)} faltando, {len(unused)} sem uso,"
              f" {len(bad)} com placeholders diferentes")
        for k in bad[:20]:
            print("   placeholder:", json.dumps(k, ensure_ascii=False))
        if a.strict and (miss or bad):
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
