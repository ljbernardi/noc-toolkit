"""Utilitários compartilhados pelos parsers do módulo ospf-mpls."""
from __future__ import annotations

import re
from datetime import datetime

from defusedxml import ElementTree as SafeET

from ...core.utils import parse_duration
from ...core.i18n import msg as _


class ParseError(Exception):
    pass


# --------------------------------------------------------------------------- interfaces
_IF_LONG = [
    ("hundredgigabitethernet", "hu"), ("hundredgige", "hu"), ("fortygigabitethernet", "fo"), ("fortygige", "fo"),
    ("twentyfivegige", "twe"), ("tengigabitethernet", "te"), ("tengige", "te"), ("xgigabitethernet", "xge"),
    ("gigabitethernet", "ge"), ("fastethernet", "fa"), ("bundle-ether", "be"), ("port-channel", "po"),
    ("ethernet", "eth"), ("loopback", "lo"),
]
_IF_SHORT = {"gi": "ge", "hu": "hu", "te": "te", "fo": "fo", "fa": "fa", "be": "be", "po": "po", "eth": "eth",
             "xge": "xge", "ge": "ge", "tw": "twe"}


def norm_if(name: str) -> str:
    """Normaliza nomes de interface entre comandos/fabricantes.

    GigabitEthernet0/3/1, GE0/3/1, Gi0/3/1 -> ge0/3/1 · TenGigE0/0/0/0, Te0/0/0/0 -> te0/0/0/0
    Juniper (ae0.0, xe-0/0/1.0) e nomes como Eth-Trunk1 / VLANs EXOS ficam só em minúsculas.
    """
    s = re.sub(r"\s+", "", name or "").lower()
    for long, short in _IF_LONG:
        if s.startswith(long):
            return short + s[len(long):]
    m = re.match(r"^([a-z]+)(\d.*)$", s)
    if m and m.group(1) in _IF_SHORT:
        return _IF_SHORT[m.group(1)] + m.group(2)
    return s


_IFACE_TOKEN = re.compile(r"^[A-Za-z][A-Za-z\-]*\d[\w/.:\-]*$")
_SNPA = re.compile(r"^[0-9a-fA-F]{4}\.[0-9a-fA-F]{4}\.[0-9a-fA-F]{4}$")


def looks_like_iface(tok: str) -> bool:
    return bool(_IFACE_TOKEN.match(tok)) and not _SNPA.match(tok) and not re.match(r"^L\d+$", tok, re.I)


# --------------------------------------------------------------------------- tempo
DURATION_TOKEN = re.compile(r"^(\d+[ywdhms][\dywdhms:]*|\d+:\d+(:\d+){0,2})$", re.I)

_DATE_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%b %d %H:%M:%S %Y", "%Y-%m-%d %H:%M:%S %Z",
                 "%m/%d/%Y %H:%M:%S", "%d/%m/%Y %H:%M:%S")


def seconds_since(text: str, now: datetime | None = None) -> int | None:
    """'2026/11/20 10:01:02' (Huawei), 'Nov 20 10:01:02 2026' (Junos) -> segundos até agora.

    Depende do relógio do equipamento estar sincronizado (NTP).
    """
    raw = re.sub(r"\s+", " ", (text or "").strip())
    raw = re.sub(r"\s+(UTC|BRT|GMT|[+-]\d{2}:?\d{2})$", "", raw)
    if not raw or raw.lower() in {"-", "never", "none", "n/a"}:
        return None
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(raw, fmt)
            delta = ((now or datetime.now()) - dt).total_seconds()
            return int(delta) if delta >= 0 else None
        except ValueError:
            continue
    return parse_duration(raw)


# --------------------------------------------------------------------------- XML (Junos)
def xml_root(output: str):
    start, end = output.find("<rpc-reply"), output.rfind("</rpc-reply>")
    if start == -1 or end == -1:
        raise ParseError(_("saída Junos sem <rpc-reply> (o comando precisa de '| display xml')"))
    root = SafeET.fromstring(output[start:end + len("</rpc-reply>")])
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
        for k in list(el.attrib):
            if "}" in k:
                el.attrib[k.split("}", 1)[1]] = el.attrib.pop(k)
    return root


def xt(el, *tags: str) -> str:
    for tag in tags:
        c = el.find(tag)
        if c is not None and c.text:
            return c.text.strip()
    return ""


def xml_seconds(el, *tags: str, contains: tuple[str, ...] = ("up-time",)) -> tuple[str, int | None]:
    def conv(c):
        raw = (c.text or "").strip()
        sec = c.attrib.get("seconds")
        return raw, int(sec) if sec and sec.isdigit() else parse_duration(raw)

    for tag in tags:
        c = el.find(tag)
        if c is not None:
            return conv(c)
    for c in el:
        if isinstance(c.tag, str) and any(k in c.tag for k in contains):
            return conv(c)
    return "", None


def junos_error(output: str) -> str | None:
    """Erro devolvido em XML (ex.: protocolo não configurado)."""
    m = re.search(r"<xnm:error.*?<message>\s*(.*?)\s*</message>", output, re.S)
    return m.group(1) if m else None


# --------------------------------------------------------------------------- rede de segurança
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def looks_unparsed(output: str, parsed_count: int) -> bool:
    """True quando a saída tem dados (endereços IP) mas nada foi reconhecido.

    Evita o falso OK: um layout de saída inesperado vira ALERTA em vez de "tudo certo".
    """
    if parsed_count or "<rpc-reply" in output:
        return False
    data_lines = [ln for ln in output.splitlines() if _IPV4.search(ln)
                  and not re.search(r"router id|router-id|identifier|local as|lsr id|lsr-id", ln, re.I)]
    return len(data_lines) >= 1
