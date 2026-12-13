"""Firewall da aplicação: bloqueio progressivo de IP por falhas de login, bloqueio manual e lista branca.

Política (por IP, contando senha e código 2FA errados):
    5 falhas  → bloqueado 10 minutos
    +5 falhas → bloqueado 1 hora
    +5 falhas → bloqueado 1 dia (e assim por diante, 1 dia a cada 5 falhas)
Um dia sem falhas (contado do fim do último bloqueio) zera o estágio; login certo também zera. IP bloqueado recebe 403 em todo o painel.
Lista branca (IP ou rede) nunca é bloqueada — as falhas continuam contadas e auditadas.

Estado em ``state/web_firewall.json`` (600), compartilhado com o comando ``noc-toolkit web-firewall``.
"""
from __future__ import annotations

import fcntl
import ipaddress
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

FAILS_PER_STAGE = 5
STAGES = (10 * 60, 60 * 60, 24 * 60 * 60)          # 10 min, 1 h, 1 dia
DECAY = 24 * 60 * 60                                # um dia sem falhas zera o estágio
EVENTS_KEEP = 2000
MANUAL_CHOICES = {"10m": 600, "1h": 3600, "1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "perm": None}
STAGE_LABEL = {1: "10 min", 2: "1 h", 3: "1 dia"}


class FirewallError(ValueError):
    pass


def parse_net(text: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    """IP ou rede (CIDR). Recusa redes largas demais (> /16 IPv4, > /48 IPv6) para não travar meio mundo."""
    try:
        net = ipaddress.ip_network(str(text).strip(), strict=False)
    except ValueError as exc:
        raise FirewallError(f"'{text}' não é um IP nem uma rede válida (ex.: 203.0.113.7 ou 203.0.113.0/24)") from exc
    return net


def human(seconds: float) -> str:
    s = int(max(0, seconds))
    if s >= 86400:
        return f"{s // 86400} dia(s)" + (f" {s % 86400 // 3600} h" if s % 86400 >= 3600 else "")
    if s >= 3600:
        return f"{s // 3600} h" + (f" {s % 3600 // 60} min" if s % 3600 >= 60 else "")
    return f"{max(1, s // 60)} min"


class Firewall:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._tlock = threading.Lock()
        self._cache: tuple[float, dict[str, Any]] | None = None

    # ------------------------------------------------------------------ armazenamento
    def _empty(self) -> dict[str, Any]:
        return {"ips": {}, "manual": {}, "allow": {}, "events": []}

    def load(self) -> dict[str, Any]:
        try:
            mt = self.path.stat().st_mtime_ns
        except OSError:
            return self._empty()
        if self._cache and self._cache[0] == mt:
            return self._cache[1]
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        out = self._empty()
        out.update({k: v for k, v in (data if isinstance(data, dict) else {}).items() if k in out})
        self._cache = (mt, out)
        return out

    @contextmanager
    def _edit(self) -> Iterator[dict[str, Any]]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name("." + self.path.name + ".lock")
        with self._tlock:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                self._cache = None
                data = json.loads(json.dumps(self.load()))          # cópia
                yield data
                tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
                wfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(wfd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
                self._cache = None
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

    # ------------------------------------------------------------------ consultas
    @staticmethod
    def _in(ip: str, table: dict[str, Any]) -> str | None:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return None
        for key in table:
            try:
                if addr in ipaddress.ip_network(key, strict=False):
                    return key
            except ValueError:
                continue
        return None

    def whitelisted(self, ip: str, data: dict[str, Any] | None = None) -> str | None:
        return self._in(ip, (data or self.load())["allow"])

    def blocked(self, ip: str, now: float | None = None) -> dict[str, Any] | None:
        """{"until": ts|None, "kind": "auto"|"manual", ...} se o IP está bloqueado agora (e fora da lista branca)."""
        now = now or time.time()
        data = self.load()
        if self.whitelisted(ip, data):
            return None
        rec = data["ips"].get(ip)
        if rec and rec.get("until", 0) > now:
            return {"kind": "auto", "until": rec["until"], "stage": rec.get("stage", 1), "key": ip}
        key = self._in(ip, data["manual"])
        if key:
            m = data["manual"][key]
            if m.get("until") is None or m["until"] > now:
                return {"kind": "manual", "until": m.get("until"), "key": key, "note": m.get("note", "")}
        return None

    # ------------------------------------------------------------------ falhas
    def fail(self, ip: str, user: str = "", kind: str = "senha", now: float | None = None) -> dict[str, Any] | None:
        """Conta uma falha; devolve o bloqueio novo quando esta falha bloqueia o IP."""
        now = now or time.time()
        with self._edit() as data:
            data["events"] = (data["events"] + [{"ts": now, "ip": ip, "user": user[:64], "kind": kind}])[-EVENTS_KEEP:]
            rec = data["ips"].setdefault(ip, {"fails": 0, "stage": 0, "until": 0, "total": 0, "first": now})
            if now - max(rec.get("last", now), rec.get("until", 0)) > DECAY:     # um dia limpo depois do bloqueio
                rec.update(fails=0, stage=0)
            rec["fails"] = rec.get("fails", 0) + 1
            rec["total"] = rec.get("total", 0) + 1
            rec["last"], rec["user"] = now, user[:64]
            if self.whitelisted(ip, data) or rec["fails"] < FAILS_PER_STAGE:
                return None
            stage = min(rec.get("stage", 0), len(STAGES) - 1)
            rec.update(until=now + STAGES[stage], stage=min(rec.get("stage", 0) + 1, len(STAGES)), fails=0)
            return {"ip": ip, "until": rec["until"], "stage": rec["stage"], "seconds": STAGES[stage]}

    def ok(self, ip: str) -> None:
        if ip in self.load()["ips"]:
            with self._edit() as data:
                rec = data["ips"].get(ip)
                if rec:
                    rec.update(fails=0, stage=0, until=0)

    # ------------------------------------------------------------------ gerência
    def unblock(self, key: str) -> bool:
        with self._edit() as data:
            hit = False
            if key in data["ips"]:
                data["ips"][key].update(fails=0, stage=0, until=0)
                hit = True
            if key in data["manual"]:
                data["manual"].pop(key)
                hit = True
            return hit

    def block(self, text: str, seconds: int | None, by: str, note: str = "", protect: str = "") -> str:
        net = parse_net(text)
        if (net.version == 4 and net.prefixlen < 16) or (net.version == 6 and net.prefixlen < 48):
            raise FirewallError("rede larga demais para bloquear (mínimo /16 no IPv4 e /48 no IPv6)")
        if protect:
            try:
                mine = ipaddress.ip_address(protect)
            except ValueError:
                mine = None
            if mine is not None and mine in net:
                raise FirewallError(f"{net} inclui o seu próprio IP ({protect}) — você perderia o acesso")
        key = str(net) if net.num_addresses > 1 else str(net.network_address)
        with self._edit() as data:
            data["manual"][key] = {"until": time.time() + seconds if seconds else None, "by": by, "note": note[:200],
                                   "since": time.time()}
        return key

    def allow(self, text: str, by: str, note: str = "") -> str:
        net = parse_net(text)
        key = str(net) if net.num_addresses > 1 else str(net.network_address)
        with self._edit() as data:
            data["allow"][key] = {"by": by, "note": note[:200], "since": time.time()}
            for ip, rec in data["ips"].items():                     # libera quem já estava bloqueado
                if self._in(ip, {key: 1}):
                    rec.update(fails=0, stage=0, until=0)
        return key

    def disallow(self, key: str) -> bool:
        with self._edit() as data:
            return data["allow"].pop(key, None) is not None

    def summary(self, now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        data = self.load()
        blocks = []
        for ip, rec in data["ips"].items():
            if rec.get("until", 0) > now and not self.whitelisted(ip, data):
                blocks.append({"key": ip, "kind": "auto", "until": rec["until"], "stage": rec.get("stage", 1),
                               "user": rec.get("user", ""), "total": rec.get("total", 0), "left": rec["until"] - now})
        for key, m in data["manual"].items():
            if m.get("until") is None or m["until"] > now:
                blocks.append({"key": key, "kind": "manual", "until": m.get("until"), "by": m.get("by", ""),
                               "note": m.get("note", ""), "left": (m["until"] - now) if m.get("until") else None})
        day = [e for e in data["events"] if now - e["ts"] < 86400]
        per_ip: dict[str, dict[str, Any]] = {}
        for e in day:
            r = per_ip.setdefault(e["ip"], {"ip": e["ip"], "fails": 0, "users": set(), "last": 0})
            r["fails"] += 1
            r["users"].add(e.get("user") or "?")
            r["last"] = max(r["last"], e["ts"])
        recent = sorted(per_ip.values(), key=lambda r: (-r["fails"], -r["last"]))
        for r in recent:
            r["users"] = sorted(r["users"])
            rec = data["ips"].get(r["ip"], {})
            r["stage"], r["pending"] = rec.get("stage", 0), rec.get("fails", 0)
            r["blocked"] = rec.get("until", 0) > now
            r["white"] = bool(self.whitelisted(r["ip"], data))
        return {"blocks": sorted(blocks, key=lambda b: (b["kind"], b["key"])), "recent": recent,
                "fails_24h": len(day), "ips_24h": len(per_ip),
                "allow": [{"key": k, **v} for k, v in sorted(data["allow"].items())]}
