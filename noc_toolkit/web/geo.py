"""Bloqueio por país do firewall da aplicação: só os países de ``web.firewall.geo.allow_countries`` abrem o painel.

As redes de cada país vêm das listas agregadas do ipdeny.com (padrão; trocável em ``geo.source_v4``/``source_v6``)
ou de um arquivo (``noc-toolkit web-firewall geo-update --from-file BR redes.txt``), e ficam em
``state/geoip/allow.json``. Esse arquivo é lido pelo painel (bloqueio de cada pedido) e pelo sincronizador do
nftables (bloqueio no servidor).

Segurança contra se trancar fora: sem o arquivo de redes, nada é bloqueado (aviso na tela); redes privadas,
loopback e a lista branca sempre passam; uma lista baixada pequena demais é recusada (o arquivo anterior fica).
"""
from __future__ import annotations

import bisect
import ipaddress
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable

SOURCE_V4 = "https://www.ipdeny.com/ipblocks/data/aggregated/{cc}-aggregated.zone"
SOURCE_V6 = "https://www.ipdeny.com/ipv6/ipaddresses/aggregated/{cc}-aggregated.zone"
MIN_NETS = 20                       # menos que isso numa lista baixada = download quebrado
ALWAYS4 = ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16")
ALWAYS6 = ("::1/128", "fc00::/7", "fe80::/10")
FILE = "allow.json"


class GeoError(ValueError):
    pass


def countries(value: Any) -> list[str]:
    """['BR', 'pt'] → ['BR', 'PT'] (ISO 3166 de 2 letras); erro para o que não for."""
    if value in (None, "", []):
        return []
    items = value if isinstance(value, list) else re.split(r"[\s,;]+", str(value))
    out = []
    for c in items:
        c = str(c).strip().upper()
        if not c:
            continue
        if not re.fullmatch(r"[A-Z]{2}", c):
            raise GeoError(f"país '{c}' inválido (use o código de 2 letras: BR, PT, US...)")
        if c not in out:
            out.append(c)
    return out


def parse_nets(text: str) -> tuple[list[str], list[str], int]:
    """Texto com uma rede por linha (comentários # e linhas vazias ignorados) → (v4, v6, linhas inválidas)."""
    v4: list[str] = []
    v6: list[str] = []
    bad = 0
    for ln in text.splitlines():
        ln = ln.split("#", 1)[0].strip()
        if not ln:
            continue
        try:
            net = ipaddress.ip_network(ln, strict=False)
        except ValueError:
            bad += 1
            continue
        (v4 if net.version == 4 else v6).append(str(net))
    return v4, v6, bad


def _fetch(url: str, timeout: float) -> str:
    from urllib.request import Request, urlopen
    if not url.startswith("https://"):
        raise GeoError(f"{url}: só https")
    with urlopen(Request(url, headers={"User-Agent": "noc-toolkit"}), timeout=timeout) as r:   # noqa: S310
        data = r.read(20 * 1024 * 1024)
    return data.decode("utf-8", "replace")


def update(geo_dir: Path, ccs: list[str], source_v4: str = SOURCE_V4, source_v6: str = SOURCE_V6,
           files: dict[str, str] | None = None, timeout: float = 30, fetch=None) -> dict[str, Any]:
    """Baixa (ou lê de ``files`` {país: texto}) as redes dos países e grava allow.json de uma vez.
    Qualquer país que falhar → erro e nada muda (o arquivo anterior continua valendo)."""
    if not ccs:
        raise GeoError("nenhum país em web.firewall.geo.allow_countries")
    fetch = fetch or _fetch
    per: dict[str, dict[str, Any]] = {}
    all4: list[str] = []
    all6: list[str] = []
    for cc in ccs:
        if files and cc in files:
            v4, v6, bad = parse_nets(files[cc])
            src = "arquivo"
        else:
            v4, v6, bad = [], [], 0
            try:
                a4, a6, b4 = parse_nets(fetch(source_v4.format(cc=cc.lower(), CC=cc), timeout))
                v4, bad = a4 + a6, b4
            except Exception as exc:  # noqa: BLE001
                raise GeoError(f"{cc}: não consegui baixar a lista IPv4 ({exc})") from exc
            try:
                a4, a6, b6 = parse_nets(fetch(source_v6.format(cc=cc.lower(), CC=cc), timeout))
                v6, bad = a6 + a4, bad + b6
            except Exception as exc:  # noqa: BLE001
                raise GeoError(f"{cc}: não consegui baixar a lista IPv6 ({exc})") from exc
            v4, v6 = [n for n in v4 if ":" not in n], [n for n in v6 if ":" in n]
            src = source_v4.split("/")[2]
        if len(v4) + len(v6) < MIN_NETS and not (files and cc in files):
            raise GeoError(f"{cc}: lista com só {len(v4) + len(v6)} rede(s) — parece quebrada; nada mudou")
        if not v4 and not v6:
            raise GeoError(f"{cc}: nenhuma rede válida")
        per[cc] = {"v4": len(v4), "v6": len(v6), "invalid": bad, "source": src}
        all4 += v4
        all6 += v6
    data = {"countries": ccs, "updated": time.time(), "per_country": per,
            "v4": sorted(set(all4), key=lambda n: ipaddress.ip_network(n)),
            "v6": sorted(set(all6), key=lambda n: ipaddress.ip_network(n))}
    geo_dir.mkdir(parents=True, exist_ok=True)
    dest = geo_dir / FILE
    tmp = geo_dir / f".{FILE}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, dest)
    return {k: v for k, v in data.items() if k not in ("v4", "v6")} | {"total_v4": len(data["v4"]),
                                                                         "total_v6": len(data["v6"])}


def _ranges(nets: Iterable[str]) -> tuple[list[int], list[int]]:
    rs = []
    for n in nets:
        try:
            net = ipaddress.ip_network(n, strict=False)
        except ValueError:
            continue
        rs.append((int(net.network_address), int(net.broadcast_address)))
    rs.sort()
    merged: list[list[int]] = []
    for a, b in rs:
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [m[0] for m in merged], [m[1] for m in merged]


class GeoAllow:
    """Consulta rápida (busca binária) das redes permitidas; recarrega quando o allow.json muda."""

    def __init__(self, geo_dir: Path):
        self.path = Path(geo_dir) / FILE
        self._mt: int | None = None
        self.meta: dict[str, Any] = {}
        self._r4: tuple[list[int], list[int]] = ([], [])
        self._r6: tuple[list[int], list[int]] = ([], [])
        self._always = [ipaddress.ip_network(n) for n in ALWAYS4 + ALWAYS6]

    def _load(self) -> bool:
        try:
            mt = self.path.stat().st_mtime_ns
        except OSError:
            self._mt, self.meta = None, {}
            return False
        if mt != self._mt:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.meta = {}
                return False
            self._r4, self._r6 = _ranges(data.get("v4") or []), _ranges(data.get("v6") or [])
            self.meta = {k: v for k, v in data.items() if k not in ("v4", "v6")}
            self.meta["total_v4"], self.meta["total_v6"] = len(data.get("v4") or []), len(data.get("v6") or [])
            self._mt = mt
        return bool(self.meta)

    def loaded(self) -> dict[str, Any]:
        return dict(self.meta) if self._load() else {}

    def allowed(self, ip: str) -> bool | None:
        """True/False; None = sem lista carregada (não bloqueia)."""
        if not self._load():
            return None
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return True
        if any(addr in n for n in self._always if n.version == addr.version):
            return True
        starts, ends = self._r4 if addr.version == 4 else self._r6
        i = bisect.bisect_right(starts, int(addr)) - 1
        return i >= 0 and int(addr) <= ends[i]
