"""Fontes da interface (noc_toolkit/fonts, licença OFL): servidas pelo painel e embutidas nos relatórios."""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "fonts"
FACES = (("Barlow Semi Condensed", 400, "barlow-semi-condensed-400"),
         ("Barlow Semi Condensed", 600, "barlow-semi-condensed-600"),
         ("IBM Plex Mono", 400, "ibm-plex-mono-400"))
FILES = tuple(f for _family, _weight, f in FACES)


def read(name: str) -> bytes | None:
    """Conteúdo de uma das fontes da lista; None = nome desconhecido ou arquivo ausente."""
    if name not in FILES:
        return None
    try:
        return (DIR / f"{name}.woff2").read_bytes()
    except OSError:
        return None


@lru_cache(maxsize=1)
def embedded_css() -> str:
    """@font-face com as fontes em data: URI, para o relatório abrir do disco com a mesma letra do painel."""
    out = []
    for family, weight, name in FACES:
        data = read(name)
        if data:
            out.append(f"@font-face{{font-family:'{family}';font-weight:{weight};font-display:swap;"
                       f"src:url(data:font/woff2;base64,{base64.b64encode(data).decode('ascii')}) format('woff2')}}")
    return "".join(out)
