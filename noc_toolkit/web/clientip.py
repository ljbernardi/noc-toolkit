"""IP real do cliente atrás do nginx (auditoria, firewall, bloqueio por país).

O painel escuta em 127.0.0.1 e o nginx repassa. O IP do cliente vem nos cabeçalhos que o nginx acrescenta:
X-Forwarded-For (o último endereço da lista, ou o N-ésimo do fim com web.proxy_hops) ou, na falta dele,
X-Real-IP. Os cabeçalhos só são aceitos quando a conexão vem de um proxy confiável (loopback ou
web.trusted_proxies) — um cliente direto não consegue forjar o IP. Sem nenhum dos dois cabeçalhos, o IP visto
é o do próprio nginx (127.0.0.1): o painel avisa quem tem acesso total.

X-Forwarded-Proto e X-Forwarded-Host (lidos depois pelo ProxyFix: HTTP ou HTTPS e nome do site) seguem a mesma
regra: vindos de quem não é proxy confiável, são descartados.
"""
from __future__ import annotations

import ipaddress
from typing import Any, Callable, Iterable

SOURCE_KEY = "noc.ip_source"          # "x-forwarded-for" | "x-real-ip" | "direto"
PEER_KEY = "noc.proxy_peer"


def _ip(value: str) -> str | None:
    v = value.strip().strip('"')
    if v.startswith("[") and "]" in v:                       # [2001:db8::1]:443
        v = v[1:v.index("]")]
    elif v.count(":") == 1 and "." in v:                     # 203.0.113.7:51234
        v = v.split(":", 1)[0]
    try:
        return str(ipaddress.ip_address(v))
    except ValueError:
        return None


def is_loopback(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


class ClientIP:
    def __init__(self, app: Callable[..., Any], trusted: Iterable[str] = (), hops: int = 1) -> None:
        self.app = app
        self.hops = max(1, int(hops or 1))
        self.trusted = []
        for t in trusted or []:
            try:
                self.trusted.append(ipaddress.ip_network(str(t).strip(), strict=False))
            except ValueError:
                continue

    def _trusted(self, peer: str) -> bool:
        try:
            a = ipaddress.ip_address(peer)
        except ValueError:
            return False
        return a.is_loopback or any(a in n for n in self.trusted)

    def __call__(self, environ: dict[str, Any], start_response: Callable[..., Any]) -> Any:
        peer = environ.get("REMOTE_ADDR", "") or ""
        environ[PEER_KEY] = peer
        environ[SOURCE_KEY] = "direto"
        if self._trusted(peer):
            xff = [x for x in (environ.get("HTTP_X_FORWARDED_FOR") or "").split(",") if x.strip()]
            real = _ip(environ.get("HTTP_X_REAL_IP") or "")
            ip = None
            if xff:
                ip = _ip(xff[-min(self.hops, len(xff))])
                if ip:
                    environ[SOURCE_KEY] = "x-forwarded-for"
            if not ip and real:
                ip, environ[SOURCE_KEY] = real, "x-real-ip"
            if ip:
                environ["REMOTE_ADDR"] = ip
        else:
            for h in ("HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST"):
                environ.pop(h, None)
        return self.app(environ, start_response)
