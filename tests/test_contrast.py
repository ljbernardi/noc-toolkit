"""Contraste WCAG 2.2 AA (4,5:1) das cores de severidade e dos links, no painel, nos relatórios e no painel PHP."""
import re
from pathlib import Path

import pytest

from noc_toolkit.core.settings import _VARS, COLOR_THEMES, _hex_rgb, _lum

ROOT = Path(__file__).resolve().parents[1]
FILES = {"panel": ROOT / "noc_toolkit/web/templates/base.html", "report": ROOT / "noc_toolkit/templates/base.html",
         "php": ROOT / "web/panel_style.php"}
SEVERITIES = {"panel": ("ok", "info", "warn", "crit"), "report": ("ok", "info", "warning", "critical"),
              "php": ("ok", "info", "warning", "critical")}


def _ratio(a: str, b: str) -> float:
    hi, lo = sorted((_lum(_hex_rgb(a)), _lum(_hex_rgb(b))), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _palettes(target: str) -> dict[str, dict[str, str]]:
    """Variáveis do tema Padrão: a primeira definição de --bg é a clara, a segunda é a escura."""
    src = FILES[target].read_text(encoding="utf-8")
    light, dark = (m.start() for m in list(re.finditer(r"--bg:#", src))[:2])
    out = {}
    for mode, start in (("light", light), ("dark", dark)):
        block = re.split(r"[}{]|'", src[start:], maxsplit=1)[0]
        out[mode] = {**out.get("light", {}), **{k: v if len(v) == 7 else "#" + "".join(c * 2 for c in v[1:])
                     for k, v in re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]+)", block)}}
    return out


def _themes(target: str) -> list[str]:
    return ["padrao"] if target == "php" else list(COLOR_THEMES)       # o painel PHP só tem o Padrão


@pytest.mark.parametrize("target,theme", [(t, n) for t in FILES for n in _themes(t)])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_contraste_severidade_e_links(target, theme, mode):
    v = _palettes(target)[mode]
    names = _VARS.get(target, {})
    v.update({names[k]: c for k, c in COLOR_THEMES[theme][mode].items() if k in names})
    pairs = [(f"--{s}", f"--{s}-bg") for s in SEVERITIES[target]] + [("--accent", "--bg"), ("--muted", "--bg")]
    low = {p: round(_ratio(v[p[0]], v[p[1]]), 2) for p in pairs if _ratio(v[p[0]], v[p[1]]) < 4.5}
    assert not low, f"{target}/{theme}/{mode}: {low}"


FILLS = {"panel": (("--on-crit", "--crit-fill"), ("--on-warn", "--warn-fill")),
         "report": (("--on-critical", "--critical-fill"), ("--on-warning", "--warning-fill")),
         "php": (("--on-critical", "--critical-fill"), ("--on-warning", "--warning-fill"))}


@pytest.mark.parametrize("target,theme", [(t, n) for t in FILES for n in _themes(t)])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_contraste_das_celulas_cheias_botoes_e_barra(target, theme, mode):
    """Célula e etiqueta de severidade com fundo cheio, botão primário, texto normal e barra do topo."""
    v = _palettes(target)[mode]
    names = _VARS.get(target, {})
    v.update({names[k]: c for k, c in COLOR_THEMES[theme][mode].items() if k in names})
    fg, card = ("--fg", "--card") if target == "panel" else ("--text", "--panel")
    pairs = [*FILLS[target], ("--on-accent", "--accent"), (fg, "--bg"), (fg, card), ("--muted", card),
             ("--on-bar", "--bar"), ("--bar-muted", "--bar")]
    low = {p: round(_ratio(v[p[0]], v[p[1]]), 2) for p in pairs if _ratio(v[p[0]], v[p[1]]) < 4.5}
    assert not low, f"{target}/{theme}/{mode}: {low}"


def test_verde_e_laranja_iguais_nas_tres_superficies():
    p = {t: _palettes(t)["light"] for t in FILES}
    assert p["panel"]["--ok"] == p["report"]["--ok"] == p["php"]["--ok"]
    assert p["panel"]["--warn"] == p["report"]["--warning"] == p["php"]["--warning"]
    assert COLOR_THEMES["padrao"]["swatch"][2] == p["panel"]["--accent"]


@pytest.mark.parametrize("target,theme", [(t, n) for t in FILES for n in _themes(t)])
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_borda_de_campo(target, theme, mode):
    """WCAG 2.2, 1.4.11: a borda do campo tem 3:1 com o fundo da página e com o quadro."""
    v = _palettes(target)[mode]
    names = _VARS.get(target, {})
    v.update({names[k]: c for k, c in COLOR_THEMES[theme][mode].items() if k in names})
    card = v["--card" if target == "panel" else "--panel"]
    assert _ratio(v["--field"], v["--bg"]) >= 3 and _ratio(v["--field"], card) >= 3
