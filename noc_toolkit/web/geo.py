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
from ..core.i18n import gettext as _

LOOKUP_SOURCE = "https://download.db-ip.com/free/dbip-country-lite-{ym}.csv.gz"   # CC BY 4.0: "IP Geolocation by DB-IP"
LOOKUP_FILE = "countries.bin"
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
            raise GeoError(_("país '{c}' inválido (use o código de 2 letras: BR, PT, US...)", c=c))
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
        raise GeoError(_("{url}: só https", url=url))
    with urlopen(Request(url, headers={"User-Agent": "noc-toolkit"}), timeout=timeout) as r:   # noqa: S310  # URL conferida: só https://  # nosec B310
        data = r.read(20 * 1024 * 1024)
    return data.decode("utf-8", "replace")


def update(geo_dir: Path, ccs: list[str], source_v4: str = SOURCE_V4, source_v6: str = SOURCE_V6,
           files: dict[str, str] | None = None, timeout: float = 30, fetch=None) -> dict[str, Any]:
    """Baixa (ou lê de ``files`` {país: texto}) as redes dos países e grava allow.json de uma vez.
    Qualquer país que falhar → erro e nada muda (o arquivo anterior continua valendo)."""
    if not ccs:
        raise GeoError(_("nenhum país em web.firewall.geo.allow_countries"))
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
                raise GeoError(_("{cc}: não consegui baixar a lista IPv4 ({exc})", cc=cc, exc=exc)) from exc
            try:
                a4, a6, b6 = parse_nets(fetch(source_v6.format(cc=cc.lower(), CC=cc), timeout))
                v6, bad = a6 + a4, bad + b6
            except Exception as exc:  # noqa: BLE001
                raise GeoError(_("{cc}: não consegui baixar a lista IPv6 ({exc})", cc=cc, exc=exc)) from exc
            v4, v6 = [n for n in v4 if ":" not in n], [n for n in v6 if ":" in n]
            src = source_v4.split("/")[2]
        if len(v4) + len(v6) < MIN_NETS and not (files and cc in files):
            raise GeoError(_("{cc}: lista com só {n} rede(s) — parece quebrada; nada mudou", cc=cc, n=len(v4) + len(v6)))
        if not v4 and not v6:
            raise GeoError(_("{cc}: nenhuma rede válida", cc=cc))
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


# ---------------------------------------------------------------------------------------------- país de cada IP
def _fetch_bytes(url: str, timeout: float) -> bytes:
    from urllib.request import Request, urlopen
    if not url.startswith("https://"):
        raise GeoError(_("{url}: só https", url=url))
    with urlopen(Request(url, headers={"User-Agent": "noc-toolkit"}), timeout=timeout) as r:   # noqa: S310  # URL conferida: só https://  # nosec B310
        return r.read(80 * 1024 * 1024)


def build_lookup(csv_bytes: bytes, dest: Path, source: str) -> dict[str, Any]:
    """CSV 'início,fim,país' (DB-IP lite, gzip ou não) → arquivo binário compacto e ordenado (busca binária)."""
    import csv
    import gzip
    import io
    import struct
    if csv_bytes[:2] == b"\x1f\x8b":
        csv_bytes = gzip.decompress(csv_bytes)
    r4: list[tuple[int, int, bytes]] = []
    r6: list[tuple[bytes, bytes, bytes]] = []
    bad = 0
    for row in csv.reader(io.StringIO(csv_bytes.decode("utf-8", "replace"))):
        if len(row) < 3:
            continue
        cc = row[2].strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", cc):
            bad += 1
            continue
        try:
            a, b = ipaddress.ip_address(row[0].strip()), ipaddress.ip_address(row[1].strip())
        except ValueError:
            bad += 1
            continue
        if a.version != b.version or int(b) < int(a):
            bad += 1
            continue
        if a.version == 4:
            r4.append((int(a), int(b), cc.encode()))
        else:
            r6.append((a.packed, b.packed, cc.encode()))
    if len(r4) + len(r6) < 1000:
        raise GeoError(_("base de países com só {n} faixa(s) — parece quebrada; nada mudou", n=len(r4) + len(r6)))
    r4.sort()
    r6.sort()
    meta = {"updated": time.time(), "source": source, "v4": len(r4), "v6": len(r6), "invalid": bad}
    head = json.dumps(meta).encode()
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(b"NOCGEO1\n" + struct.pack(">I", len(head)) + head)
        fh.write(struct.pack(">II", len(r4), len(r6)))
        for a, b, cc in r4:
            fh.write(struct.pack(">II2s", a, b, cc))
        for a, b, cc in r6:
            fh.write(a + b + cc)
    os.replace(tmp, dest)
    return meta


def update_lookup(geo_dir: Path, source: str = LOOKUP_SOURCE, data: bytes | None = None, timeout: float = 60,
                  fetch=None, force: bool = False) -> dict[str, Any] | None:
    """Baixa a base de países (mensal) se a local não for deste mês; None = já estava em dia."""
    from datetime import date, timedelta
    geo_dir.mkdir(parents=True, exist_ok=True)
    dest = geo_dir / LOOKUP_FILE
    if data is not None:
        return build_lookup(data, dest, "arquivo")
    cur = CountryLookup(geo_dir).meta()
    today = date.today()
    if cur and not force and date.fromtimestamp(cur["updated"]).strftime("%Y-%m") == today.strftime("%Y-%m"):
        return None
    fetch = fetch or _fetch_bytes
    errors = []
    for d in (today, today.replace(day=1) - timedelta(days=1)):       # no começo do mês o arquivo novo pode faltar
        url = source.format(ym=d.strftime("%Y-%m"))
        try:
            return build_lookup(fetch(url, timeout), dest, url.split("/")[2])
        except GeoError:
            raise
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {exc}")
    raise GeoError(_("não consegui baixar a base de países (") + "; ".join(errors) + ")")


class CountryLookup:
    """País (código ISO de 2 letras) de qualquer IP, pela base local; carrega uma vez e recarrega se mudar."""

    def __init__(self, geo_dir: Path):
        self.path = Path(geo_dir) / LOOKUP_FILE
        self._mt: int | None = None
        self._meta: dict[str, Any] = {}

    def _load(self) -> bool:
        import array
        import struct
        try:
            mt = self.path.stat().st_mtime_ns
        except OSError:
            self._mt, self._meta = None, {}
            return False
        if mt == self._mt:
            return bool(self._meta)
        try:
            raw = self.path.read_bytes()
            if not raw.startswith(b"NOCGEO1\n"):
                raise ValueError("formato")
            hl = struct.unpack(">I", raw[8:12])[0]
            meta = json.loads(raw[12:12 + hl])
            pos = 12 + hl
            n4, n6 = struct.unpack(">II", raw[pos:pos + 8])
            pos += 8
            s4, e4, c4 = array.array("I"), array.array("I"), []
            for a, b, cc in struct.iter_unpack(">II2s", raw[pos:pos + 10 * n4]):
                s4.append(a)
                e4.append(b)
                c4.append(cc.decode())
            pos += 10 * n4
            s6, e6, c6 = [], [], []
            for i in range(n6):
                o = pos + 34 * i
                s6.append(raw[o:o + 16])
                e6.append(raw[o + 16:o + 32])
                c6.append(raw[o + 32:o + 34].decode())
        except (OSError, ValueError, struct.error):
            self._meta = {}
            return False
        self._d = (s4, e4, c4, s6, e6, c6)
        self._meta, self._mt = meta, mt
        return True

    def meta(self) -> dict[str, Any]:
        return dict(self._meta) if self._load() else {}

    def country(self, ip: str) -> str | None:
        if not self._load():
            return None
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return None
        if addr.is_private or addr.is_loopback or addr.is_link_local:
            return "LAN"
        s4, e4, c4, s6, e6, c6 = self._d
        if addr.version == 4:
            i = bisect.bisect_right(s4, int(addr)) - 1
            return c4[i] if i >= 0 and int(addr) <= e4[i] else None
        k = addr.packed
        i = bisect.bisect_right(s6, k) - 1
        return c6[i] if i >= 0 and k <= e6[i] else None


_SHARED: dict[str, CountryLookup] = {}


def country_of(geo_dir: Path, ip: str) -> str | None:
    """Atalho com o carregamento compartilhado no processo (a tela e o comando chamam várias vezes)."""
    k = str(geo_dir)
    if k not in _SHARED:
        _SHARED[k] = CountryLookup(geo_dir)
    return _SHARED[k].country(ip)


# ---------------------------------------------------------------------------------------------- histórico das atualizações
RUNS_FILE = "updates.json"
AUTO_STALE = 8 * 86400          # o agendamento é semanal: mais de 8 dias sem rodar = parado


def run_origin() -> str:
    """De onde veio o geo-update: o systemd (timer) define INVOCATION_ID para o serviço."""
    return "agendamento" if os.environ.get("INVOCATION_ID") else "linha de comando"


def record_run(geo_dir: Path, origin: str, ok: bool, details: list[str], keep: int = 30) -> None:
    """Guarda o resultado de cada atualização (tela do Firewall: última automática, se falhou)."""
    path = Path(geo_dir) / RUNS_FILE
    try:
        runs = json.loads(path.read_text(encoding="utf-8"))
        runs = runs if isinstance(runs, list) else []
    except (OSError, ValueError):
        runs = []
    runs.append({"ts": time.time(), "origin": origin, "ok": bool(ok), "details": [d[:300] for d in details][:10]})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{RUNS_FILE}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(runs[-keep:], fh, ensure_ascii=False)
    os.replace(tmp, path)


def runs_status(geo_dir: Path, now: float | None = None) -> dict[str, Any]:
    """Última atualização (qualquer origem), última do agendamento e a situação do agendamento."""
    now = now or time.time()
    try:
        runs = json.loads((Path(geo_dir) / RUNS_FILE).read_text(encoding="utf-8"))
        runs = [r for r in runs if isinstance(r, dict) and "ts" in r] if isinstance(runs, list) else []
    except (OSError, ValueError):
        runs = []
    auto = [r for r in runs if r.get("origin") == "agendamento"]
    last_auto = auto[-1] if auto else None
    if not last_auto:
        state, text = "none", (_("o agendamento semanal ainda não rodou — instale com sudo scripts/install_server_ban.sh geo"))
    elif now - last_auto["ts"] > AUTO_STALE:
        state, text = "stale", (_("o agendamento não roda há mais de 8 dias — confira systemctl list-timers noc-toolkit-geo-update.timer"))
    elif not last_auto["ok"]:
        state, text = "error", _("a última atualização automática falhou")
    else:
        state, text = "ok", _("o agendamento semanal está rodando")
    return {"state": state, "text": text, "last": runs[-1] if runs else None, "last_auto": last_auto,
            "recent": list(reversed(runs[-5:]))}
