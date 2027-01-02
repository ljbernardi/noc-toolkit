#!/usr/bin/env python3
"""Procura textos em português que não passam pela tradução: código Python (_(), N_(), gettext(), msg()), telas e
relatórios (_() e _s()), scripts do painel (_t('...')) e painel PHP (t('...')).

    python3 scripts/i18n_untranslated.py              # lista os textos novos (fora da lista de exceções)
    python3 scripts/i18n_untranslated.py --all        # lista todos, inclusive os da lista de exceções
    python3 scripts/i18n_untranslated.py --update     # regrava a lista de exceções com o que existe hoje

Saída 0 = nada novo; 1 = há texto novo sem tradução. O teste tests/test_i18n.py roda a mesma checagem no CI.

O que não conta (não é texto de tela): docstrings, chaves de dicionário, comparações (== / in), índices, o modelo
das chamadas do logger (traduzido pela seção "_log" do catálogo), os registros da auditoria (audit.write), expressões
regulares (re.*), comandos e saídas de equipamento, nomes de arquivo e linhas marcadas com o comentário ``# i18n: ok``.

O que é português: letra acentuada ou palavra do vocabulário do próprio catálogo (aparece nos textos-fonte e em
nenhuma tradução em inglês), então "Filtro:" e "selecionado(s)" também contam, mesmo sem acento.

A lista de exceções (scripts/i18n_untranslated.txt, uma linha "arquivo :: texto") guarda os textos em português que
ficam assim de propósito (chaves gravadas no histórico, rótulos de métricas, comentários gerados em YAML...).
Texto novo de interface deve ir por _(); exceção nova só com motivo, por --update e revisão do diff.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "noc_toolkit"
JS_FILES = ("app_js.py", "marks_js.py", "chat_js.py", "chat_table_js.py")                       # scripts do painel guardados em constantes *_JS
BASELINE = ROOT / "scripts" / "i18n_untranslated.txt"

PT = re.compile(r"[ãõçáéíóúâêôà]|\b(não|sem|com|para|equipamentos?|arquivos?|relatórios?|senhas?|usuários?|erro|falhou|"
                r"falha|nenhum|nenhuma|padrão|ativa|desligad[oa]|ligad[oa]|mantid[oa]s?|apagad[oa]s?|grava[dr]|"
                r"verifique|confira|informe|inválid[oa]|registros?|atualizad[oa]s?|todos|todas|nenhuma?s?)\b", re.I)
WORD = re.compile(r"[a-zà-ÿ]{3,}")


@lru_cache(maxsize=1)
def vocabulary() -> frozenset[str]:
    """Palavras que só existem no lado português do catálogo (en.json)."""
    cat = json.loads((PKG / "i18n" / "en.json").read_text(encoding="utf-8"))
    pt, en = set(), set()
    for k, v in [*cat.items(), *cat.get("_log", {}).items()]:
        if isinstance(v, str) and not k.startswith("_"):
            plain = [re.sub(r"<[^>]*>|\{[^{}]*\}", " ", x).lower() for x in (k, v)]
            pt.update(WORD.findall(plain[0]))
            en.update(WORD.findall(plain[1]))
    return frozenset(pt - en)


def is_portuguese(text: str) -> bool:
    return bool(PT.search(text)) or any(w in vocabulary() for w in WORD.findall(text.lower()))


WRAPPERS = {"_", "N_", "gettext", "msg", "translate", "_s", "mdt", "lazy_dict"}
SKIP_CALLS = {"compile", "search", "match", "fullmatch", "sub", "subn", "findall", "finditer", "split",  # re.*
              "get", "pop", "setdefault", "getenv", "startswith", "endswith", "replace", "strip", "rstrip", "lstrip",
              "strftime", "strptime", "count", "index", "find", "rfind", "glob", "rglob", "joinpath",
              "send_command", "send_command_timing"}
AUDIT_CALLS = {"audit", "_audit", "audit_write", "_fw_fail"}
LOG_LEVELS = {"debug", "info", "warning", "error", "exception", "critical"}
MARK = "# i18n: ok"


def _name(fn: ast.AST) -> str:
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def _is_logger(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return "log" in node.id.lower()
    if isinstance(node, ast.Attribute):
        return "log" in node.attr.lower()
    return isinstance(node, ast.Call) and _name(node.func) == "getLogger"


def scan_file(path: Path) -> list[tuple[int, str]]:
    src = path.read_text(encoding="utf-8")
    lines = src.splitlines()
    tree = ast.parse(src)
    skip: set[int] = set()

    def skip_all(node: ast.AST | None) -> None:
        if node is not None:
            for n in ast.walk(node):
                skip.add(id(n))

    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skip_all(first)
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            skip_all(n)                                   # strings soltas (comentários em bloco)
        elif isinstance(n, ast.Call):
            fn = _name(n.func)
            if fn in WRAPPERS:
                skip_all(n)
            elif fn in SKIP_CALLS:
                for arg in n.args:
                    skip_all(arg)
            elif fn in LOG_LEVELS and isinstance(n.func, ast.Attribute) and _is_logger(n.func.value):
                skip_all(n)
            elif (fn == "write" and isinstance(n.func, ast.Attribute) and _name(n.func.value) in ("audit", "_audit")) \
                    or fn in AUDIT_CALLS:
                skip_all(n)                               # auditoria: gravada em português, de propósito
            for kw in n.keywords:                          # metavar/dest/choices do argparse, nomes de campo
                if kw.arg in ("dest", "choices", "metavar", "encoding", "errors", "mode", "prefix", "suffix",
                              "origin"):
                    skip_all(kw.value)
        elif isinstance(n, ast.Dict):
            for k in n.keys:
                skip_all(k)
        elif isinstance(n, ast.Compare):
            for c in [n.left, *n.comparators]:
                if isinstance(c, (ast.Constant, ast.Tuple, ast.List, ast.Set, ast.JoinedStr)):
                    skip_all(c)
        elif isinstance(n, ast.Subscript):
            skip_all(n.slice)
        elif isinstance(n, ast.FormattedValue) and n.format_spec is not None:
            skip_all(n.format_spec)

    out: list[tuple[int, str]] = []
    seen: set[tuple[int, str]] = set()
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Constant) and isinstance(n.value, str)) or id(n) in skip:
            continue
        text = n.value
        if not is_portuguese(text) or not re.search(r"[A-Za-zÀ-ÿ]{2}", text):
            continue
        if text.startswith(("/", "http://", "https://")) or re.fullmatch(r"[\w.]*[-_+<>/][\w\-+<>/.:]*", text):
            continue                                      # rotas, ações da auditoria, chaves (kebab/snake)
        line = lines[n.lineno - 1] if n.lineno <= len(lines) else ""
        end = lines[(n.end_lineno or n.lineno) - 1] if (n.end_lineno or 0) <= len(lines) else ""
        if MARK in line or MARK in end:
            continue
        key = (n.lineno, text)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return sorted(out)


def _line(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def _blank(m: re.Match[str]) -> str:
    """Tira o trecho sem mudar a contagem de linhas."""
    return " " + "\n" * m.group().count("\n")


JS_STRING = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"")


def scan_js(js: str) -> list[tuple[int, str]]:
    """Textos entre aspas fora de _t('...') num script."""
    js = re.sub(r"/\*.*?\*/", _blank, js, flags=re.S)
    js = re.sub(r"(?m)(^|(?<=\s))//[^\n]*", " ", js)
    js = re.sub(r"_t\('(?:[^'\\\n]|\\.)*'\)", " ", js)
    out = []
    for m in JS_STRING.finditer(js):
        text = m.group(1) if m.group(1) is not None else m.group(2)
        if is_portuguese(text) and not re.search(r"^[.#\[]|input\[|\bvar\(--", text):   # seletores e CSS
            out.append((_line(js, m.start()), text))
    return out


ATTRS = re.compile(r"\b(title|placeholder|aria-label|alt|label|data-confirm|data-tip|data-all)=(\"[^\"]*\"|'[^']*')")


def scan_html(html: str) -> list[tuple[int, str]]:
    """Texto corrido e atributos visíveis (title, placeholder...) escritos direto no HTML."""
    out = []
    for m in ATTRS.finditer(html):
        text = m.group(2)[1:-1]
        if is_portuguese(text):
            out.append((_line(html, m.start()), text.strip()))
    html = re.sub(r"<[^>]*>", lambda m: "\0" + "\n" * m.group().count("\n"), html)
    for m in re.finditer(r"[^\0]+", html):
        if is_portuguese(m.group()):
            out.append((_line(html, m.start()), m.group().strip()))
    return out


def scan_template(path: Path) -> list[tuple[int, str]]:
    """Telas e relatórios (Jinja): HTML, scripts embutidos e textos dentro de {{ }} e {% %} fora de _() e _s()."""
    from jinja2 import Environment, nodes
    src = path.read_text(encoding="utf-8")
    tree = Environment().parse(src)
    skip: set[int] = set()
    for n in tree.find_all((nodes.Call, nodes.Compare, nodes.Getitem, nodes.Test, nodes.Dict)):
        if isinstance(n, nodes.Call):
            fn = getattr(n.node, "name", None) or getattr(n.node, "attr", "")
            args = [*n.args, *(k.value for k in n.kwargs)] if fn == "url_for" else \
                n.args if fn in {"_", "_s"} | SKIP_CALLS else []
        elif isinstance(n, nodes.Compare):
            args = [n.expr, *(o.expr for o in n.ops)]
        elif isinstance(n, nodes.Dict):
            args = [p.key for p in n.items]
        else:
            args = [n.arg] if isinstance(n, nodes.Getitem) else [n]
        for a in args:
            if isinstance(a, (nodes.Tuple, nodes.List, nodes.Test)):
                skip.update(id(c) for c in a.find_all(nodes.Const))
            skip.add(id(a))
    out = [(c.lineno, c.value) for c in tree.find_all(nodes.Const)
           if id(c) not in skip and isinstance(c.value, str) and is_portuguese(c.value)
           and not re.fullmatch(r"[#&?]?[\w.]*[-_/#=][\w\-/.=]*", c.value)]
    html = re.sub(r"\{#.*?#\}", _blank, src, flags=re.S)
    html = re.sub(r"\{%.*?%\}|\{\{.*?\}\}", _blank, html, flags=re.S)
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", html, re.S):
        out += [(_line(html, m.start(1)) + ln - 1, t) for ln, t in scan_js(m.group(1))]
    out += scan_html(re.sub(r"<(script|style)\b.*?</\1>", _blank, html, flags=re.S))
    return sorted(set(out))


def scan_php(path: Path) -> list[tuple[int, str]]:
    """Painel PHP: HTML fora de <?php ?>, textos entre aspas fora de t('...') e do bloco // i18n:begin … end."""
    src = path.read_text(encoding="utf-8")
    src = re.sub(r"// i18n:begin.*?// i18n:end", _blank, src, flags=re.S)
    out: list[tuple[int, str]] = []
    php = []
    html = src
    for m in re.finditer(r"<\?(?:php|=)(.*?)(?:\?>|\Z)", src, re.S):
        php.append((_line(src, m.start(1)), m.group(1)))
    html = re.sub(r"<\?(?:php|=).*?(?:\?>|\Z)", _blank, html, flags=re.S)
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", html, re.S):
        out += [(_line(html, m.start(1)) + ln - 1, t) for ln, t in scan_js(m.group(1))]
    out += scan_html(re.sub(r"<(script|style)\b.*?</\1>", _blank, html, flags=re.S))
    for first, code in php:
        code = re.sub(r"/\*.*?\*/", _blank, code, flags=re.S)
        code = re.sub(r"(?m)(^|(?<=\s))(//|#)[^\n]*", " ", code)
        code = re.sub(r"(?<![A-Za-z0-9_])t\('(?:[^'\\]|\\.)*'", _blank, code)
        for m in re.finditer(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"", code):
            text = m.group(1) if m.group(1) is not None else m.group(2)
            if is_portuguese(text) and not re.search(r"\bvar\(--", text):
                out.append((first + _line(code, m.start()) - 1, text))
    return sorted(set(out))


def _norm(text: str) -> str:
    return " ".join(text.split())[:160]


def scan() -> dict[str, list[tuple[int, str]]]:
    res = {}
    for f in sorted(PKG.rglob("*.py")):
        found = scan_file(f)
        if f.name in JS_FILES:
            found = [x for x in found if len(x[1]) < 2000]      # o script inteiro: conferido linha a linha abaixo
            for m in re.finditer(r'(?m)^([A-Z_]*JS) = r?"""(.*?)"""', src := f.read_text(encoding="utf-8"), re.S):
                found += [(_line(src, m.start(2)) + ln - 1, t) for ln, t in scan_js(m.group(2))]
        if found:
            res[str(f.relative_to(ROOT))] = sorted(found)
    for f in sorted([*(PKG / "web" / "templates").glob("*.html"), *(PKG / "templates").glob("*.html")]):
        if found := scan_template(f):
            res[str(f.relative_to(ROOT))] = found
    for f in (ROOT / "web" / "index.php", *sorted((ROOT / "web").glob("panel_*.php"))):
        if found := scan_php(f):
            res[str(f.relative_to(ROOT))] = found
    return res


def load_baseline() -> set[str]:
    if not BASELINE.exists():
        return set()
    return {ln for ln in BASELINE.read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")}


def new_items() -> list[str]:
    base = load_baseline()
    out = []
    for path, items in scan().items():
        for lineno, text in items:
            if f"{path} :: {_norm(text)}" not in base:
                out.append(f"{path}:{lineno}: {_norm(text)!r}")
    return out


def stale_items() -> list[str]:
    """Linhas da lista de exceções que não existem mais no código (o texto foi traduzido ou removido)."""
    now = {f"{p} :: {_norm(t)}" for p, items in scan().items() for _l, t in items}
    return sorted(load_baseline() - now)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args()
    if a.update:
        keys = sorted({f"{p} :: {_norm(t)}" for p, items in scan().items() for _l, t in items})
        BASELINE.write_text("# Textos em português que ficam fora da tradução de propósito (scripts/i18n_untranslated.py).\n"
                            "# Uma linha por texto: arquivo :: texto. Regrave com --update e revise o diff.\n"
                            + "\n".join(keys) + "\n", encoding="utf-8")
        print(f"{BASELINE.relative_to(ROOT)}: {len(keys)} exceção(ões)")
        return 0
    if a.all:
        for path, items in scan().items():
            for lineno, text in items:
                print(f"{path}:{lineno}: {_norm(text)!r}")
        return 0
    items = new_items()
    for it in items:
        print(it)
    stale = stale_items()
    for it in stale:
        print(f"sem uso na lista de exceções: {it}")
    if stale and not items:
        print("\nRode --update para tirar da lista as exceções que não existem mais.", file=sys.stderr)
        return 1
    if items:
        print(f"\n{len(items)} texto(s) em português fora de _(): envolva com _() / N_() ou, se for de propósito, "
              "marque a linha com '# i18n: ok' (ou rode --update e justifique no PR).", file=sys.stderr)
        return 1
    print("OK: nenhum texto novo em português fora da tradução.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
