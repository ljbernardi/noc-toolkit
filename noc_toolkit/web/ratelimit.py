"""Limite de pedidos por endpoint do painel (janela deslizante), por usuário logado ou, sem login, por IP.

Cada endpoint tem o seu limite (``web.rate_limit.endpoints``, sobre os padrões de ``DEFAULTS``); os demais usam
``web.rate_limit.default``. Formato: ``"N/s"``, ``"N/min"``, ``"N/h"`` (ou ``N/30s``, ``N/5min``); ``0`` ou ``off``
desliga o limite daquele endpoint. A chave pode ter o método: ``"runs:POST"`` vale só para o POST de /coletas.
Passou do limite: 429 com ``Retry-After`` (JSON para quem pede JSON). Contagem na memória de cada processo.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from typing import Any
from ..core.i18n import gettext as _

# endpoints pesados (Chromium, coleta, leitura de todos os relatórios) e os de login, que atraem força bruta
DEFAULTS: dict[str, str] = {
    "login:POST": "10/min",
    "mfa:POST": "10/min",
    "mfa_setup:POST": "10/min",
    "runs:POST": "6/min",                  # disparar coleta
    "report_pdf": "6/min",                 # PDF de relatório (Chromium)
    "report_problems_pdf": "6/min",
    "manual_pdf": "6/min",
    "totals_csv": "10/min",
    "report_problems_csv": "10/min",
    "marks_set": "60/min",                 # tratativas (API JSON)
    "marks_remove": "60/min",
    "marks_state": "120/min",
    "hosts_import:POST": "10/min",
    "jump_test": "10/min",
    "jump_test_chain": "10/min",
    "credential_test": "10/min",
    "ai_open": "15/min",                   # chat com IA: chamadas pagas e que ocupam uma thread
    "ai_send": "20/min",
    "ai_attach": "30/min", "ai_look": "30/min",
    "ai_follow": "60/min",                 # a cada troca de tela com resposta em andamento
    "ai_action": "15/min",
    "auth_failures_test": "10/min",
    "backup_remote_test": "10/min",
    "backup_verify_now": "6/min",
    "backup_auto_run_now": "6/min",
    "backup_send": "6/min",
    "backup_download": "10/min",
    "backup_page:POST": "10/min",          # gerar/restaurar/apagar backup
}
EXEMPT = {"health", "favicon", "app_js", "chat_js", "marks_js", "static", "backup_gate"}
_RATE = re.compile(r"^\s*(\d+)\s*/\s*(\d*)\s*(s|seg|sec|m|min|h|hora|hour)\s*$", re.I)
_UNIT = {"s": 1, "seg": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "hora": 3600, "hour": 3600}
MAX_KEYS = 20000


def parse_rate(value: Any) -> tuple[int, float] | None:
    """'10/min' → (10, 60.0); 0/off/false → None (sem limite). ValueError se inválido."""
    if value in (0, "0", None, False) or str(value).strip().lower() in ("off", "false", "no", "nao", "não", ""):
        return None
    m = _RATE.match(str(value))
    if not m or int(m.group(1)) <= 0:
        raise ValueError(_("limite inválido: {value!r} (use N/s, N/min ou N/h, ex.: 30/min)", value=value))
    return int(m.group(1)), float(int(m.group(2) or 1) * _UNIT[m.group(3).lower()])


class RateLimiter:
    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._mx = threading.Lock()
        self.configure(cfg or {})

    def configure(self, cfg: dict[str, Any]) -> list[str]:
        """Aplica web.rate_limit; devolve os problemas (limites inválidos são ignorados, o padrão vale)."""
        bad: list[str] = []
        self.enabled = cfg.get("enabled", True) is not False
        try:
            self.default = parse_rate(cfg.get("default", "120/min"))
        except ValueError as exc:
            bad.append(f"web.rate_limit.default: {exc}")
            self.default = (120, 60.0)
        rules: dict[str, tuple[int, float] | None] = {}
        for k, v in {**DEFAULTS, **(cfg.get("endpoints") or {})}.items():
            try:
                rules[str(k)] = parse_rate(v)
            except ValueError as exc:
                bad.append(f"web.rate_limit.endpoints.{k}: {exc}")
                if k in DEFAULTS:
                    rules[str(k)] = parse_rate(DEFAULTS[k])
        self.rules = rules
        return bad

    def rule(self, endpoint: str, method: str) -> tuple[str, tuple[int, float] | None]:
        for key in (f"{endpoint}:{method.upper()}", endpoint):
            if key in self.rules:
                return key, self.rules[key]
        return "*", self.default

    def hit(self, endpoint: str | None, method: str, who: str, now: float | None = None) -> tuple[bool, int, str]:
        """Conta um pedido. (permitido, segundos para tentar de novo, regra aplicada)."""
        if not self.enabled or not endpoint or endpoint in EXEMPT:
            return True, 0, ""
        name, rate = self.rule(endpoint, method)
        if rate is None:
            return True, 0, name
        limit, window = rate
        now = time.time() if now is None else now
        bucket = (endpoint if name == "*" else name, who)
        with self._mx:
            q = self._hits.get(bucket)
            if q is None:
                if len(self._hits) >= MAX_KEYS:
                    self._gc(now)
                q = self._hits[bucket] = deque()
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(window - (now - q[0])) + 1), name
            q.append(now)
            return True, 0, name

    def _gc(self, now: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or now - q[-1] > 3600]:
            self._hits.pop(k, None)
        if len(self._hits) >= MAX_KEYS:                      # muitas chaves recentes: descarta as mais antigas
            for k in sorted(self._hits, key=lambda k: self._hits[k][-1])[:len(self._hits) // 4]:
                self._hits.pop(k, None)
