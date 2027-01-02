"""Constantes e funções que não dependem da instalação: nomes, políticas de segurança (CSP), textos das telas e cálculos."""
from __future__ import annotations

import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..core import i18n
from ..core.i18n import N_, gettext as _
from .app_js import APP_JS
from .report_csp import script_src as _report_scripts

REPORT_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,200}\.(html|json|pdf|txt)$")
PROFILE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,31}$")
DEVICE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-:]{0,252}$")
FIELD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-/]{0,63}$")
PANEL_CSP = ("default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; "
             "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
# relatórios servidos pelo painel: scripts inline só os dos modelos do toolkit (por SHA-256), nunca 'unsafe-inline'
REPORT_CSP = (f"default-src 'none'; style-src 'unsafe-inline'; script-src {_report_scripts()}; img-src data:; "
              "font-src data:; form-action 'none'; base-uri 'none'")
# relatório aberto no painel com o script das tratativas (mesma origem; nada de terceiros)
REPORT_CSP_PANEL = (f"default-src 'none'; style-src 'unsafe-inline'; script-src 'self' {_report_scripts()}; "
                    "connect-src 'self'; img-src data:; font-src data:; form-action 'self'; base-uri 'none'")
TOTAL_PERIODS = (7, 15, 30, 45, 60, 90)
SERIES_COLORS = ("#2f6fdf", "#e3832a", "#1f9a6b", "#c23b5a", "#7d5bd6", "#1597a8", "#b2861d")
MARK_COMMENTS = (N_("Manutenção programada"), N_("Falso positivo"), N_("Equipamento em desativação"),
                 N_("Chamado aberto com a operadora"), N_("Corrigido em campo"), N_("Aguardando janela de manutenção"))
MARK_MODULES = ("bgp", "ospf-mpls", "system", "environment", "gpon", "bng", "cgnat")
MODULE_LABELS = {"bgp": "BGP", "ospf-mpls": "IGP & MPLS", "system": "System", "environment": "Environment",
                 "gpon": "GPON", "bng": "BNG", "cgnat": "CGNAT", "executivo": N_("Executivo"),
                 "config-nao-salva": N_("Configuração não salva")}

REPORT_MODULES = {"bgp": "BGP Health Check", "ospf-mpls": "IGP & MPLS Health Check", "system": "System Health Check",
                  "environment": "Environment Health Check", "gpon": "GPON Health Check", "bng": "BNG Health Check",
                  "cgnat": "CGNAT Health Check", "config-nao-salva": N_("Configuração não salva (Huawei)"),
                  "executivo": N_("Relatório Executivo")}
DESC_CARDS = {"bgp_nodesc": ("bgp", N_("Peers BGP sem descrição"), "info", "INFO"),
              "if_nodesc": ("environment", N_("Interfaces ativas sem descrição"), "warning", N_("ALERTA"))}
STATUS_LABEL = {"critical": N_("CRÍTICO"), "warning": N_("ALERTA"), "ok": "OK", "info": N_("RELATÓRIO")}
FILTER_LABELS = {"tag": "#", "credential": N_("senha "), "site": "site ", "role": N_("função "), "platform": "",
                 "device": ""}
WEEKDAYS = [N_("seg"), N_("ter"), N_("qua"), N_("qui"), N_("sex"), N_("sáb"), N_("dom")]       # datetime.weekday()
# textos de dados mostrados com _s() nas telas (marcados aqui para o catálogo de traduções)
DATA_LABELS = (N_("ok"), N_("alerta"), N_("crítico"), N_("erro"), N_("interrompida"), N_("rodando"), N_("pulada"),
               N_("nenhum"), N_("ver"), N_("executar"), N_("Tema da empresa"), N_("Filtros e busca"), N_("Filtros"),
               N_("Busca"), N_("Filtrar execuções"),
               # origem e etapa gravadas em arquivo (host keys, backup, firewall, jump hosts)
               N_("coleta"), N_("verificação"), N_("rede"), N_("remoto"), N_("agendamento"), N_("linha de comando"),
               N_("Sistema"), N_("abertos"), N_("resolvidos"), "cron", N_("painel"),
               # caminho da tela gravado nas versões anteriores do settings.yaml ("Backup → servidor externo")
               N_("Equipamentos"), N_("SSH com SHA-1"), N_("Agendamentos"), N_("execuções simultâneas"), "Backup",
               N_("teste de restauração"), N_("Cifrar os backups locais"), N_("backup automático"),
               N_("servidor externo"), N_("confiar no certificado FTPS"))
# permissões por módulo (grupos): o relatório "config-nao-salva" segue o system
PERM_MODULES = ["bgp", "ospf-mpls", "system", "environment", "gpon", "bng", "cgnat", "executivo"]
PERM_ALIAS = {"config-nao-salva": "system", "executive-report": "executivo"}


def _crumbs(path: str | None) -> str:
    """Caminho de tela gravado em português ("Backup → servidor externo") no idioma de quem está vendo."""
    return " → ".join(_(p) for p in (path or "").split(" → "))


def _report_module(name: str) -> str:
    base = re.sub(r"(\.descricoes\.txt|\.pdf|\.json)$", ".html", name)
    m = re.match(r"^(.+?)_health_\d{8}_\d{6}", base)
    if m:
        return m.group(1)
    return "executivo" if base.startswith("executivo_") else "outro"


def _stamp(ymd: str, hms: str) -> datetime | None:
    try:
        return datetime.strptime(ymd + hms, "%Y%m%d%H%M%S")
    except ValueError:
        return None


def _isolated(src: str, lang: str) -> str:
    """Script numa função isolada, com a tabela de traduções dentro dela."""
    return "(function () {\n" + i18n.js_prelude(src, lang) + src + "\n})();"


def _chat_src() -> str:
    from .chat_js import CHAT_JS
    from .chat_table_js import TABLE_JS
    return TABLE_JS + CHAT_JS


def _marks_src() -> str:
    from .marks_js import MARKS_JS
    return MARKS_JS


JS_SOURCES: dict[str, Callable[[str], str]] = {
    "app_js": lambda lang: i18n.js_prelude(APP_JS, lang) + APP_JS,
    "chat_js": lambda lang: _isolated(_chat_src(), lang),
    "marks_js": lambda lang: _isolated(_marks_src(), lang)}


def _secret_key(path: Path) -> bytes:
    try:
        key = path.read_bytes()
        if len(key) >= 32:
            if path.stat().st_mode & 0o077:
                os.chmod(path, 0o600)              # só o usuário do serviço lê a chave das sessões
            return key
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(48)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return key


def _try_settings(path: Path) -> dict[str, Any] | None:
    try:
        from ..core.settings import load_settings
        return load_settings(path)
    except Exception:  # noqa: BLE001 — settings quebrado: o painel sobe e mostra o erro nas telas
        return None


def _split_list(text: str) -> list[str]:
    return [x for x in re.split(r"[,\s;]+", text or "") if x]


def _blocked_page(ip: str, until: str, left: str, manual: bool,
                  countries: list[str] | None = None) -> tuple[str, int, dict[str, str]]:
    """Página do IP bloqueado: sem menus, sem dados do painel."""
    from html import escape
    why = (_("Este endereço foi bloqueado pelo administrador.") if manual else
           _("Muitas tentativas de login com senha ou código errados a partir deste endereço."))
    if countries:
        why = _("O painel só aceita acessos de: {countries}. Este endereço não pertence a esse(s) país(es).",
                countries=", ".join(countries))
    until_html = "" if countries else "<br>" + escape(_("Liberado em:")) + f" <b>{escape(until)}</b>"
    left_html = " " + escape(_("(daqui a {left})", left=left)) if left else ""
    body = f"""<!DOCTYPE html><html lang="{i18n.html_lang()}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(_("Acesso bloqueado"))}</title>
<style>body{{margin:0;font:15px/1.5 system-ui,sans-serif;background:#f4f6f9;color:#1d2430;display:flex;min-height:100vh;
align-items:center;justify-content:center;padding:16px;box-sizing:border-box}}div{{background:#fff;border:1px solid #e1e6ee;
border-radius:12px;padding:24px;max-width:440px}}h1{{font-size:19px;margin:0 0 10px;color:#c5221f}}
@media (prefers-color-scheme:dark){{body{{background:#0f141b;color:#e4e9f0}}div{{background:#171e27;border-color:#263140}}}}</style>
</head><body><div><h1>{escape(_("Acesso bloqueado pelo firewall da aplicação"))}</h1><p>{escape(why)}</p>
<p>{escape(_("Endereço:"))} <b>{escape(ip)}</b>{until_html}{left_html}</p>
<p style="font-size:13px;opacity:.75">{escape(_("Se for você, aguarde ou peça a um administrador para desbloquear em "
                                                 "Configurações → Firewall da aplicação."))}</p></div></body></html>"""
    return body, 403, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}


def nice_step(top: float, steps: tuple[int, ...] | None = None, max_lines: int = 5) -> int:
    """Passo "redondo" do eixo Y para até max_lines linhas (1, 2, 2,5, 5 × 10^n), para qualquer tamanho de valor.

    Antes a lista parava em 1000: com 5.000+ problemas o passo caía em 10^9 e o gráfico virava uma linha no zero.
    """
    top = max(float(top), 1.0)
    for s in steps or ():
        if top / s <= max_lines:
            return int(s)
    mag = 1
    while True:
        for m in (1, 2, 5):
            if m * mag >= 1 and top / (m * mag) <= max_lines:
                return m * mag
        mag *= 10
