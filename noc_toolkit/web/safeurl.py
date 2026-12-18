"""Destino de redirecionamento vindo do usuário (next=, back=, Referer): só caminhos deste painel.

Não basta "começa com / e não com //": os navegadores tratam "\\" como "/" e ignoram tab e quebra de linha na URL,
então "/\\evil.com" e "/<tab>/evil.com" viram "//evil.com" (outro site). Aqui só passa um caminho local sem barra
invertida, sem caracteres de controle ou espaço e sem esquema nem host.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

# controle (inclui tab, CR, LF), espaço, DEL, os de 8 bits e os separadores Unicode que o navegador remove ou troca
_BAD = re.compile(r"[\x00-\x20\x7f-\x9f\\\u2028\u2029\u00a0\ufeff]")
MAX_LEN = 2048


def local_path(value: object, default: str) -> str:
    """`value` se for um caminho deste site ("/algo"); senão `default`."""
    v = value if isinstance(value, str) else ""
    if not v or len(v) > MAX_LEN or not v.startswith("/") or v.startswith("//") or _BAD.search(v):
        return default
    try:
        parts = urlsplit(v)
    except ValueError:
        return default
    if parts.scheme or parts.netloc or not parts.path.startswith("/") or parts.path.startswith("//"):
        return default
    return v


def same_origin(referrer: object, host_url: str, default: str) -> str:
    """Caminho do Referer quando ele aponta para este painel (mesmo esquema e host); senão `default`."""
    r = referrer if isinstance(referrer, str) else ""
    try:
        ref, me = urlsplit(r), urlsplit(host_url)
    except ValueError:
        return default
    if not r or ref.scheme != me.scheme or ref.netloc.lower() != me.netloc.lower():
        return default
    path = ref.path or "/"
    return local_path(path + (f"?{ref.query}" if ref.query else ""), default)
