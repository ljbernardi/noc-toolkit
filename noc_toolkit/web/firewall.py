"""Firewall da aplicação: bloqueio progressivo de IP por falhas de login, bloqueio manual e lista branca.

Política padrão (por IP, contando senha e código 2FA errados; ajustável em ``web.firewall`` do settings.yaml):
    5 falhas  → bloqueado 10 minutos
    +5 falhas → bloqueado 1 hora
    +5 falhas → bloqueado 1 dia (e assim por diante, o último tempo a cada 5 falhas)
Um dia sem falhas (contado do fim do último bloqueio) zera o estágio; login certo também zera. IP bloqueado recebe
403 em todo o painel. Lista branca (IP ou rede) nunca é bloqueada — as falhas continuam contadas e auditadas.

Bloqueio no servidor (``web.firewall.server_ban``): bloqueios a partir de ``min_block`` (padrão 1 dia) também vão
para o firewall do sistema — linha ``BAN <ip>`` em ``logs/web-firewall.log`` para o fail2ban, ou o conjunto
``inet noc_toolkit`` do nftables (``noc-toolkit web-firewall nft-sync``, como root, num timer).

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
from typing import Any, Iterable, Iterator
from ..core.i18n import N_, gettext as _

FAILS_PER_STAGE = 5
STAGES = (10 * 60, 60 * 60, 24 * 60 * 60)          # 10 min, 1 h, 1 dia
DECAY = 24 * 60 * 60                                # um dia sem falhas zera o estágio
EVENTS_KEEP = 2000
MANUAL_CHOICES = {"10m": 600, "1h": 3600, "1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "perm": None}
SERVER_METHODS = ("none", "fail2ban", "nftables")
NFT_TABLE = "noc_toolkit"
STATUS_FILE = "/run/noc-toolkit/nft-sync.json"      # gravado pelo sincronizador (root), lido pelo painel


def sync_digest(ban_keys: Iterable[str], geo_updated: float | None, ports: list[int]) -> str:
    """Assinatura do que o nftables deveria ter: o painel e o sincronizador calculam igual (sincronizado?)."""
    import hashlib
    raw = json.dumps({"bans": sorted(ban_keys), "geo": round(geo_updated, 3) if geo_updated else None,
                      "ports": sorted(ports)}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


class FirewallError(ValueError):
    pass


def parse_duration(v: Any) -> int:
    """'10m', '1h', '1d', '30s', '2w' ou número de segundos → segundos."""
    if isinstance(v, bool):
        raise ValueError(v)
    if isinstance(v, (int, float)):
        if v <= 0:
            raise ValueError(v)
        return int(v)
    import re
    m = re.fullmatch(r"\s*(\d+)\s*(s|seg|m|min|h|d|w)?\s*", str(v).lower())
    if not m or int(m.group(1)) <= 0:
        raise ValueError(v)
    mult = {"s": 1, "seg": 1, None: 1, "m": 60, "min": 60, "h": 3600, "d": 86400, "w": 7 * 86400}[m.group(2)]
    return int(m.group(1)) * mult


def parse_policy(cfg: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    """web.firewall do settings.yaml → política validada (valores inválidos voltam ao padrão, com aviso)."""
    cfg = cfg if isinstance(cfg, dict) else {}
    warn: list[str] = []
    pol: dict[str, Any] = {"fails": FAILS_PER_STAGE, "stages": list(STAGES), "reset_after": DECAY,
                           "server": {"method": "none", "min_block": 86400, "manual": True, "ports": [80, 443],
                                      "status_file": STATUS_FILE},
                           "geo": {"countries": [], "server": True, "source_v4": None, "source_v6": None,
                                   "lookup": True, "lookup_source": None}}
    f = cfg.get("fails", FAILS_PER_STAGE)
    if isinstance(f, int) and not isinstance(f, bool) and 1 <= f <= 1000:
        pol["fails"] = f
    else:
        warn.append(_("web.firewall.fails: '{f}' inválido (1 a 1000) — usando {fails_per_stage}", f=f, fails_per_stage=FAILS_PER_STAGE))
    st = cfg.get("stages", None)
    if st is not None:
        try:
            vals = [parse_duration(x) for x in (st if isinstance(st, list) else [st])]
            if not vals:
                raise ValueError(st)
            pol["stages"] = vals
        except ValueError:
            warn.append(_("web.firewall.stages: '{st}' inválido (ex.: [10m, 1h, 1d]) — usando 10m, 1h, 1d", st=st))
    ra = cfg.get("reset_after", None)
    if ra is not None:
        try:
            pol["reset_after"] = parse_duration(ra)
        except ValueError:
            warn.append(_("web.firewall.reset_after: '{ra}' inválido (ex.: 1d) — usando 1d", ra=ra))
    sb = cfg.get("server_ban") or {}
    if not isinstance(sb, dict):
        warn.append(_("web.firewall.server_ban: esperado um mapa — desligado"))
        sb = {}
    m = str(sb.get("method", "none")).lower()
    if m in ("false", "off", "no"):
        m = "none"
    if m not in SERVER_METHODS:
        warn.append(_("web.firewall.server_ban.method: '{m}' inválido ({server_methods}) — desligado", m=m, server_methods=', '.join(SERVER_METHODS)))
        m = "none"
    pol["server"]["method"] = m
    if "min_block" in sb:
        try:
            pol["server"]["min_block"] = parse_duration(sb["min_block"])
        except ValueError:
            warn.append(_("web.firewall.server_ban.min_block: '{min_block}' inválido — usando 1d", min_block=sb['min_block']))
    pol["server"]["manual"] = bool(sb.get("manual", True))
    ports = sb.get("ports", [80, 443])
    if isinstance(ports, list) and ports and all(isinstance(x, int) and 1 <= x <= 65535 for x in ports):
        pol["server"]["ports"] = ports
    else:
        warn.append(_("web.firewall.server_ban.ports: '{ports}' inválido — usando [80, 443]", ports=ports))
    if sb.get("status_file"):
        pol["server"]["status_file"] = str(sb["status_file"])
    geo = cfg.get("geo") or {}
    if not isinstance(geo, dict):
        warn.append(_("web.firewall.geo: esperado um mapa — bloqueio por país desligado"))
        geo = {}
    from .geo import GeoError, countries
    try:
        pol["geo"]["countries"] = countries(geo.get("allow_countries"))
    except GeoError as exc:
        warn.append(_("web.firewall.geo.allow_countries: {exc} — bloqueio por país desligado", exc=exc))
    pol["geo"]["server"] = bool(geo.get("server", True))
    pol["geo"]["lookup"] = bool(geo.get("lookup", True))
    ls = geo.get("lookup_source")
    if ls and (not str(ls).startswith("https://") or "{ym}" not in str(ls)):
        warn.append(_("web.firewall.geo.lookup_source: precisa ser https:// com {ym} (ano-mês) — usando o padrão"))
    elif ls:
        pol["geo"]["lookup_source"] = str(ls)
    for k in ("source_v4", "source_v6"):
        v = geo.get(k)
        if v and (not str(v).startswith("https://") or "{cc}" not in str(v) and "{CC}" not in str(v)):
            warn.append(_("web.firewall.geo.{k}: precisa ser https:// com {{cc}} no lugar do país — usando o padrão", k=k))
        elif v:
            pol["geo"][k] = str(v)
    return pol, warn


def stage_label(pol: dict[str, Any], stage: int) -> str:
    st = pol["stages"]
    return human(st[min(max(stage, 1), len(st)) - 1])


def policy_text(pol: dict[str, Any]) -> str:
    n, st = pol["fails"], pol["stages"]
    parts = [_("{n} falhas → {st}", n=n, st=human(st[0]))] + [_("mais {n} → {x}", n=n, x=human(x)) for x in st[1:]]
    return ", ".join(parts) + _(" (e {st} a cada {n} falhas depois)", st=human(st[-1]), n=n)


def parse_net(text: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    """IP ou rede (CIDR). Recusa redes largas demais (> /16 IPv4, > /48 IPv6) para não travar meio mundo."""
    try:
        net = ipaddress.ip_network(str(text).strip(), strict=False)
    except ValueError as exc:
        raise FirewallError(_("'{text_}' não é um IP nem uma rede válida (ex.: 203.0.113.7 ou 203.0.113.0/24)", text_=text)) from exc
    return net


def nft_script(bans: dict[str, float | None], ports: list[int], now: float | None = None,
               geo: tuple[list[str], list[str]] | None = None) -> str:
    """Tabela inet noc_toolkit inteira (recriada de uma vez, atômica): conjuntos ban4/ban6 com prazo e a regra que
    descarta esses endereços nas portas do painel; com ``geo`` (redes permitidas v4, v6), também descarta quem não
    está nelas (país não permitido)."""
    now = now or time.time()
    v4, v6 = [], []
    for k, until in sorted(bans.items()):
        try:
            net = ipaddress.ip_network(k, strict=False)
        except ValueError:
            continue
        el = str(net) if net.num_addresses > 1 else str(net.network_address)
        if until is not None:
            left = int(until - now)
            if left <= 0:
                continue
            el += f" timeout {left}s"
        (v4 if net.version == 4 else v6).append(el)
    pl = ", ".join(str(p) for p in ports)
    def setdef(name: str, typ: str, els: list[str]) -> str:
        body = f"\t\tset {name} {{ type {typ}; flags interval, timeout;"
        if els:
            body += " elements = { " + ", ".join(els) + " };"
        return body + " }"
    lines = [
        f"table inet {NFT_TABLE} {{}}",
        f"delete table inet {NFT_TABLE}",
        f"table inet {NFT_TABLE} {{",
        "\t# gerado por: noc-toolkit web-firewall nft-sync — não edite à mão",
        setdef("ban4", "ipv4_addr", v4),
        setdef("ban6", "ipv6_addr", v6)]
    if geo is not None:
        lines += [f"\t\tset geo4 {{ type ipv4_addr; flags interval; auto-merge; elements = {{ {', '.join(geo[0])} }}; }}",
                  f"\t\tset geo6 {{ type ipv6_addr; flags interval; auto-merge; elements = {{ {', '.join(geo[1])} }}; }}"]
    lines += [
        "\t\tchain input { type filter hook input priority -5; policy accept;",
        f"\t\t\ttcp dport {{ {pl} }} ip saddr @ban4 counter drop",
        f"\t\t\ttcp dport {{ {pl} }} ip6 saddr @ban6 counter drop"]
    if geo is not None:
        lines += [f"\t\t\ttcp dport {{ {pl} }} ip saddr != @geo4 counter drop",
                  f"\t\t\ttcp dport {{ {pl} }} ip6 saddr != @geo6 counter drop"]
    return "\n".join(lines + ["\t\t}", "}", ""])


def geo_sets(geo_data: dict[str, Any], allow: Iterable[str]) -> tuple[list[str], list[str]]:
    """Redes permitidas no nftables: as dos países + privadas/loopback + lista branca."""
    from .geo import ALWAYS4, ALWAYS6
    v4, v6 = list(ALWAYS4), list(ALWAYS6)
    for n in [*(geo_data.get("v4") or []), *(geo_data.get("v6") or []), *allow]:
        try:
            net = ipaddress.ip_network(str(n), strict=False)
        except ValueError:
            continue
        (v4 if net.version == 4 else v6).append(str(net))
    return v4, v6


# notas que o próprio painel grava (botões da lista de falhas): guardadas em português, mostradas no idioma de quem vê
SYSTEM_NOTES = (N_("liberado a partir das falhas"), N_("bloqueado a partir das falhas"))


def note_label(note: str | None) -> str:
    """Nota de bloqueio/lista branca: a do sistema traduzida; a digitada por alguém, como foi escrita."""
    note = note or ""
    return _(note) if note in SYSTEM_NOTES else note


def why_label(why: str | None) -> str:
    """Motivo do bloqueio no servidor ("auto 86400s", "manual"; versões antigas: "automático 1 dia") no idioma atual."""
    why = why or ""
    if why == "manual":
        return _("manual")
    if why.startswith("auto ") and why.endswith("s") and why[5:-1].isdigit():
        return _("automático · {stage}", stage=human(int(why[5:-1])))
    return why


def human(seconds: float) -> str:
    s = int(max(0, seconds))
    if s >= 86400:
        d = s // 86400
        return (_("{n} dias", n=d) if d > 1 else _("{n} dia", n=d)) + (f" {s % 86400 // 3600} h"
                                                                         if s % 86400 >= 3600 else "")
    if s >= 3600:
        return f"{s // 3600} h" + (f" {s % 3600 // 60} min" if s % 3600 >= 60 else "")
    return f"{max(1, s // 60)} min"


class Firewall:
    def __init__(self, path: Path, policy: Any = None, ban_log: Path | None = None):
        """policy: dict de parse_policy ou função que o devolve (lida a cada falha: mudar o settings.yaml vale sem
        reiniciar). ban_log: arquivo das linhas BAN/UNBAN para o fail2ban."""
        self.path = Path(path)
        self._policy = policy
        self.ban_log = Path(ban_log) if ban_log else None
        self._tlock = threading.Lock()
        self._cache: tuple[float, dict[str, Any]] | None = None

    @property
    def policy(self) -> dict[str, Any]:
        p = self._policy() if callable(self._policy) else self._policy
        return p or parse_policy({})[0]

    # ------------------------------------------------------------------ armazenamento
    def _empty(self) -> dict[str, Any]:
        return {"ips": {}, "manual": {}, "allow": {}, "events": [], "server": {}, "geo": {}}

    def sync_geo(self, pol: dict[str, Any]) -> None:
        """Leva ao estado (lido pelo sincronizador do nftables) se o bloqueio por país vale no servidor."""
        want = {"countries": pol["geo"]["countries"],
                "server": bool(pol["geo"]["countries"]) and pol["geo"]["server"]
                and pol["server"]["method"] == "nftables",
                "ports": pol["server"]["ports"]}
        if self.load().get("geo") != want:
            with self._edit() as data:
                data["geo"] = want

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
            pol = self.policy
            stages = pol["stages"]
            rec = data["ips"].setdefault(ip, {"fails": 0, "stage": 0, "until": 0, "total": 0, "first": now})
            if now - max(rec.get("last", now), rec.get("until", 0)) > pol["reset_after"]:   # tempo limpo: zera
                rec.update(fails=0, stage=0)
            rec["fails"] = rec.get("fails", 0) + 1
            rec["total"] = rec.get("total", 0) + 1
            rec["last"], rec["user"] = now, user[:64]
            if self.whitelisted(ip, data) or rec["fails"] < pol["fails"] or _loopback(ip):
                return None          # loopback = o próprio nginx sem repassar o IP: bloquear travaria todo mundo
            stage = min(rec.get("stage", 0), len(stages) - 1)
            rec.update(until=now + stages[stage], stage=min(rec.get("stage", 0) + 1, len(stages)), fails=0)
            blk = {"ip": ip, "until": rec["until"], "stage": rec["stage"], "seconds": stages[stage],
                   "label": human(stages[stage]), "server": False}
            if pol["server"]["method"] != "none" and stages[stage] >= pol["server"]["min_block"]:
                self._server_add(data, ip, rec["until"], f"auto {int(stages[stage])}s")   # código; why_label() traduz
                blk["server"] = True
            return blk

    # ------------------------------------------------------------------ bloqueio no servidor
    def _server_add(self, data: dict[str, Any], key: str, until: float | None, why: str) -> None:
        data["server"][key] = {"until": until, "why": why, "since": time.time()}
        if self.ban_log and "/" not in key:                    # fail2ban: um IP por linha
            self._log(f"BAN {key} until={'perm' if until is None else int(until)} reason={why.replace(' ', '_')}")

    def _server_del(self, data: dict[str, Any], key: str) -> bool:
        if data["server"].pop(key, None) is None:
            return False
        if self.ban_log and "/" not in key:
            self._log(f"UNBAN {key}")
        return True

    def _log(self, line: str) -> None:
        from datetime import datetime
        assert self.ban_log is not None
        self.ban_log.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.ban_log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')} noc-toolkit {line}\n")

    def server_bans(self, now: float | None = None) -> dict[str, float | None]:
        """IPs/redes que devem estar bloqueados no firewall do servidor agora (sem a lista branca)."""
        now = now or time.time()
        data = self.load()
        out: dict[str, float | None] = {}
        for k, v in data["server"].items():
            if (v.get("until") is None or v["until"] > now) and not self._white_net(k, data):
                out[k] = v.get("until")
        return out

    def _white_net(self, key: str, data: dict[str, Any]) -> bool:
        try:
            net = ipaddress.ip_network(key, strict=False)
        except ValueError:
            return False
        for w in data["allow"]:
            try:
                wn = ipaddress.ip_network(w, strict=False)
            except ValueError:
                continue
            if wn.version == net.version and (net.subnet_of(wn) or wn.subnet_of(net)):
                return True
        return False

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
            hit = self._server_del(data, key) or hit
            return hit

    def block(self, text: str, seconds: int | None, by: str, note: str = "", protect: str = "") -> str:
        net = parse_net(text)
        if (net.version == 4 and net.prefixlen < 16) or (net.version == 6 and net.prefixlen < 48):
            raise FirewallError(_("rede larga demais para bloquear (mínimo /16 no IPv4 e /48 no IPv6)"))
        if protect:
            try:
                mine = ipaddress.ip_address(protect)
            except ValueError:
                mine = None
            if mine is not None and mine in net:
                raise FirewallError(_("{net} inclui o seu próprio IP ({protect}) — você perderia o acesso", net=net, protect=protect))
        key = str(net) if net.num_addresses > 1 else str(net.network_address)
        pol = self.policy
        with self._edit() as data:
            until = time.time() + seconds if seconds else None
            data["manual"][key] = {"until": until, "by": by, "note": note[:200], "since": time.time()}
            if pol["server"]["method"] != "none" and pol["server"]["manual"] and \
                    (seconds is None or seconds >= pol["server"]["min_block"]):
                self._server_add(data, key, until, "manual")
        return key

    def allow(self, text: str, by: str, note: str = "") -> str:
        net = parse_net(text)
        key = str(net) if net.num_addresses > 1 else str(net.network_address)
        with self._edit() as data:
            data["allow"][key] = {"by": by, "note": note[:200], "since": time.time()}
            for ip, rec in data["ips"].items():                     # libera quem já estava bloqueado
                if self._in(ip, {key: 1}):
                    rec.update(fails=0, stage=0, until=0)
            for k in [k for k in data["server"] if self._white_net(k, data)]:
                self._server_del(data, k)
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
        srv = self.server_bans(now)
        for b in blocks:
            b["server"] = b["key"] in srv
            if b["server"]:
                b["server_why"] = why_label((data["server"].get(b["key"]) or {}).get("why"))
            if b.get("note"):
                b["note"] = note_label(b["note"])
        return {"blocks": sorted(blocks, key=lambda b: (b["kind"], b["key"])), "recent": recent,
                "server": srv, "policy": self.policy,
                "fails_24h": len(day), "ips_24h": len(per_ip),
                "allow": [{"key": k, **v, "note": note_label(v.get("note"))} for k, v in sorted(data["allow"].items())]}


def server_status(fw: "Firewall", pol: dict[str, Any], geo_meta: dict[str, Any] | None,
                  now: float | None = None) -> dict[str, Any]:
    """Situação do bloqueio no servidor para a tela: sincronizado, aguardando, parado, erro..."""
    now = now or time.time()
    m = pol["server"]["method"]
    if m == "none":
        return {"state": "off", "text": _("desligado")}
    if m == "fail2ban":
        last = None
        try:
            if fw.ban_log and fw.ban_log.exists():
                last = fw.ban_log.stat().st_mtime
        except OSError:
            pass
        return {"state": "fail2ban", "last": last,
                "text": _("o painel não consegue ler o fail2ban (só o root): confira com sudo fail2ban-client status noc-toolkit")}
    path = Path(pol["server"].get("status_file") or STATUS_FILE)
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(st, dict):
            raise ValueError
    except (OSError, ValueError):
        return {"state": "missing", "text": _("o sincronizador nunca rodou ({path} não existe) — instale com sudo scripts/install_server_ban.sh nftables", path=path)}
    age = now - float(st.get("ts") or 0)
    geo_on = fw.load().get("geo", {}).get("server")
    want = sync_digest(fw.server_bans(now).keys(), (geo_meta or {}).get("updated") if geo_on else None,
                       pol["server"]["ports"])
    base = {"ts": st.get("ts"), "age": age, "bans": st.get("bans", 0), "geo": st.get("geo"),
            "geo_nets": st.get("geo_nets", 0), "note": st.get("note", ""), "ports": st.get("ports")}
    if not st.get("ok"):
        return {**base, "state": "error", "text": _("a última sincronização falhou: {v}", v=st.get('error') or '?')}
    if age > 180:
        return {**base, "state": "stale", "text": _("parado: última sincronização há {age} — confira sudo systemctl status noc-toolkit-nft-sync.timer", age=human(age))}
    if st.get("digest") != want:
        if sorted(st.get("ports") or []) != sorted(pol["server"]["ports"]):
            return {**base, "state": "pending", "text": _("portas diferentes entre o settings.yaml e o timer (--ports do instalador) — reinstale com as mesmas portas")}
        return {**base, "state": "pending", "text": _("mudanças ainda não aplicadas — entram na próxima sincronização (até 1 min)")}
    return {**base, "state": "ok", "text": _("as regras no nftables batem com o painel (bloqueios, país e portas)")}


def _loopback(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False
