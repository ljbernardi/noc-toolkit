"""Carga de configurações (settings.yaml) com valores padrão."""
from __future__ import annotations

from .i18n import N_

import copy
import os
from pathlib import Path
from typing import Any

import yaml

from .utils import yaml_load
from .i18n import gettext as _


class ConfigError(Exception):
    pass


DEFAULTS: dict[str, Any] = {
    "general": {
        "language": "pt_BR",         # idioma padrão: painel sem preferência, relatórios, CLI (pt_BR | en)
        "organization": "",          # nome do provedor/empresa (topo dos relatórios, painel, PDFs, arquivos gerados)
        "department": "",            # setor que roda o toolkit (padrão: DEFAULT_DEPARTMENT)
        "report_header": "",         # legado: vale como "department" quando este não está preenchido
        "logo": "",                  # PNG/JPG/SVG até 256 KB, relativo à instalação (ex.: config/logo.png)
        "favicon": "",               # ícone da aba (PNG/ICO/SVG até 64 KB); vazio = usa o logotipo
        "brand_color": "",           # cor da empresa (#RRGGBB) em botões, links e destaques; vazio = azul padrão
        "color_theme": "",           # tema de cores do painel e dos relatórios: padrao | rosa | roxo | azul
        "output_dir": "reports",
        "log_dir": "logs",
        "state_dir": "state",        # histórico entre execuções (detecção de quedas/flaps)
        "state_group": "",           # ex.: www-data — events.jsonl com 640 e esse grupo (painel sem ACL)
        "log_level": "INFO",
        "workers": 10,
        "archive_after_days": 90,
        "events_archive_days": 800,  # state/events.jsonl: eventos mais antigos → state/events_arquivo/AAAA-MM.jsonl.gz; 0 = nunca
        "audit_syslog": False,       # cópia de cada registro da auditoria no syslog (AUTHPRIV)
        "pdf_allow_root": False,     # PDF como root exigiria o Chromium sem sandbox: recusado por padrão
        "schedule_max_parallel": 0,  # agendas (cron) rodando ao mesmo tempo; 0 = sem limite
        "schedule_queue_minutes": 30,  # sem vaga: espera até N min na fila; depois a execução é pulada    # relatórios mais antigos vão para reports/arquivo/AAAA-MM (0 = não arquiva)
        "check_saved_config": True,  # Huawei VRP: compare configuration em todos os módulos (não salva = crítico)
    },
    "web": {                         # painel web com login (noc-toolkit web)
        "session_hours": 8,
        "session_key_rotation_days": 30,   # troca automática da chave dos cookies de sessão (0 = desligada)
        "rate_limit": {"enabled": True, "default": "120/min", "endpoints": {}},   # pedidos por endpoint
        "cookie_secure": "auto",     # auto: cookie Secure quando o acesso chega por HTTPS; true/false fixa
        "hsts": True,                # Strict-Transport-Security nas respostas por HTTPS
        "behind_proxy": True,        # confia no X-Forwarded-For/Proto do nginx (1 salto)
        "require_2fa_admin": False,  # true = todo acesso total exige o aplicativo autenticador (TOTP)
        "mfa_notice": True,          # aviso no topo para quem está sem 2FA (recomenda ativar)
        "tv_refresh": 120,           # modo TV: recarrega a cada N segundos (30 a 3600)
        "threads": 8,                # atendimentos simultâneos do painel (waitress); vale ao reiniciar o serviço
        "totals_workers": 0,         # processos para ler os relatórios (Totais do servidor); 0 = núcleos − 1
        "firewall": {                # firewall da aplicação (Configurações → Firewall da aplicação)
            "fails": 5,              # falhas de login por IP para cada bloqueio
            "stages": ["10m", "1h", "1d"],   # tempo de cada bloqueio; o último se repete
            "reset_after": "1d",     # tempo sem falhas (depois do último bloqueio) que zera a contagem
            "server_ban": {"method": "none", "min_block": "1d", "manual": True, "ports": [80, 443]},
        },
    },
    "ssh": {
        "strict_host_key_checking": True,
        "known_hosts_file": "~/.ssh/known_hosts",
        "auto_hostkeys": True,          # importar hosts / restaurar backup no painel: grava as host keys novas
        "conn_timeout": 15,
        "auth_timeout": 20,
        "banner_timeout": 20,
        "read_timeout": 90,
        "keyboard_interactive": True,
        "max_logins_per_credential": 0,  # logins em andamento por perfil, somando todas as coletas; 0 = sem limite
        "legacy_algorithms": True,      # SHA-1 (kex group1/14-sha1, ssh-rsa, hmac-sha1) para equipamentos antigos;
                                        # false = desligados, exceto em equipamentos/grupos com legacy_ssh: true   # senha recusada por 'password' → tenta keyboard-interactive (A10...)
    },
    "credentials": {
        "default": {
            "username_env": "NOC_SSH_USER",
            "password_env": "NOC_SSH_PASSWORD",
        }
    },
    "modules": {},
    # backup automático (cron) e envio para servidor externo — veja core/backup_auto.py e core/backup_remote.py
    "backup": {
        "auto": {"enabled": False, "frequency": "daily", "weekday": 0, "time": "02:30", "keep": 7,
                 "with_reports": False},
        "remote": {"enabled": False, "protocol": "sftp", "keep": 0},
        "verify": {"enabled": False, "frequency": "weekly", "weekday": 1, "time": "04:00"},
        "encrypt_local": False,
    },
}

FORBIDDEN_KEYS = {"password", "secret", "passphrase", "key_passphrase"}


DEFAULT_DEPARTMENT = "CGR — Centro de Gerência de Rede"


LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
              ".webp": "image/webp", ".gif": "image/gif"}
LOGO_MAX_BYTES = 256 * 1024
FAVICON_TYPES = {**LOGO_TYPES, ".ico": "image/x-icon"}
FAVICON_MAX_BYTES = 64 * 1024
_IMAGES = {"logo": (LOGO_TYPES, LOGO_MAX_BYTES, "PNG, JPG, SVG, WEBP ou GIF"),
           "favicon": (FAVICON_TYPES, FAVICON_MAX_BYTES, "PNG, ICO, SVG, JPG, WEBP ou GIF"),
           "logo_dark": (LOGO_TYPES, LOGO_MAX_BYTES, "PNG, JPG, SVG, WEBP ou GIF")}


def install_dir(settings: dict[str, Any]) -> Path:
    """Pasta da instalação: a acima de config/ (onde está o settings.yaml); sem arquivo, a pasta atual."""
    src = Path(str(settings.get("_source") or ""))
    return src.resolve().parent.parent if src.is_file() else Path.cwd()


def logo_path(settings: dict[str, Any], key: str = "logo") -> Path | None:
    """Caminho de general.logo (ou general.favicon com key="favicon"), relativo à instalação."""
    raw = str((settings.get("general") or {}).get(key) or "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p if p.is_absolute() else install_dir(settings) / p


def logo_check(path: Path, key: str = "logo") -> str | None:
    """Motivo para não usar o arquivo como logotipo (ou favicon), ou None se está ok."""
    types, limit, names = _IMAGES[key]
    if path.suffix.lower() not in types:
        return f"general.{key}: {path.name} — use {names}"
    try:
        size = path.stat().st_size
    except OSError as exc:
        return _("general.{key}: {path} não pode ser lido ({strerror})", key=key, path=path, strerror=exc.strerror)
    if size > limit:
        return (_("general.{key}: {path} tem {size} KB — o limite é {limit} KB (vai embutido em cada relatório)", key=key, path=path.name, size=size // 1024, limit=limit // 1024))
    return None


def logo_data_uri(settings: dict[str, Any], key: str = "logo") -> tuple[str, str | None]:
    """(data: URI do logotipo/favicon, aviso). Embutido no HTML: o relatório continua um arquivo só."""
    import base64

    p = logo_path(settings, key)
    if p is None:
        return "", None
    why = logo_check(p, key)
    if why:
        return "", why
    try:
        data = p.read_bytes()
    except OSError as exc:
        return "", _("general.{key}: {p} não pode ser lido ({strerror})", key=key, p=p, strerror=exc.strerror)
    return f"data:{_IMAGES[key][0][p.suffix.lower()]};base64,{base64.b64encode(data).decode()}", None


def _lum(rgb: tuple[int, int, int]) -> float:
    def ch(c: int) -> float:
        c2 = c / 255
        return c2 / 12.92 if c2 <= 0.03928 else ((c2 + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


BRAND_CONTRAST = 4.5          # WCAG 2.2 AA para texto normal (branco sobre a cor, nos botões)
BRAND_CONTRAST_OLD = 3.0      # mínimo até a 1.16.0: cores já gravadas entre os dois são escurecidas, não descartadas


def _hex_rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def white_contrast(color: str) -> float:
    """Contraste WCAG entre '#rrggbb' e o texto branco dos botões."""
    return 1.05 / (_lum(_hex_rgb(color)) + 0.05)


def darken_to_contrast(color: str, minimum: float = BRAND_CONTRAST) -> str:
    """O tom mais próximo de color, só mais escuro, que chega ao contraste mínimo com o branco."""
    out = color
    for pct in range(99, -1, -1):
        if white_contrast(out) >= minimum:
            break
        out = "#" + "".join(f"{x * pct // 100:02x}" for x in _hex_rgb(color))
    return out


def brand_color_check(value: Any, minimum: float = BRAND_CONTRAST) -> tuple[str, str | None]:
    """'#1A2b3c' → ('#1a2b3c', None); inválida ou clara demais para botão de texto branco → ('', motivo)."""
    import re as _re
    v = str(value or "").strip()
    if not v:
        return "", None
    if not _re.fullmatch(r"#?[0-9a-fA-F]{6}", v):
        return "", f"general.brand_color: '{v}' — use #RRGGBB (ex.: #e4007c)"
    v = "#" + v.lstrip("#").lower()
    contrast = white_contrast(v)
    if contrast < minimum:
        # trunca: 4,46 não pode aparecer como "4.5:1" ao lado do mínimo
        return "", _("general.brand_color: {v} é clara demais (contraste {contrast:.1f}:1 com o texto branco dos botões; mínimo 4,5:1) — escolha um tom mais escuro, como {sugestao}", v=v, contrast=int(contrast * 10) / 10, sugestao=darken_to_contrast(v))
    return v, None


def brand_colors(settings: dict[str, Any]) -> tuple[dict[str, str], str | None]:
    """Cor da empresa para o tema claro e uma versão mais clara para o tema escuro (legível em fundo escuro).

    Cor gravada antes do mínimo de 4,5:1 (contraste entre 3 e 4,5) continua valendo, escurecida até o mínimo no tema
    claro; volta também o aviso. Abaixo de 3:1 ou inválida: sem cor, com o motivo.
    """
    c, why = brand_color_check((settings.get("general") or {}).get("brand_color"), BRAND_CONTRAST_OLD)
    if not c:
        return {}, why
    dark = "#" + "".join(f"{round(x + (255 - x) * 0.45):02x}" for x in _hex_rgb(c))
    light = darken_to_contrast(c)
    if light != c:
        why = _("general.brand_color: {v} tem menos de 4,5:1 de contraste com o texto branco dos botões; em uso no tema claro: {color}", v=c, color=light)
    return {"color": light, "color_dark": dark}, why


# ---------------------------------------------------------------------------------------------- temas de cores
# Cada tema tem a versão clara e a escura (o botão Automático/Claro/Escuro continua valendo). Chaves neutras,
# traduzidas para as variáveis do painel (--card, --fg, --line) e dos relatórios (--panel, --text, --border).
# O fundo é um cinza com um pouco da cor do tema; "bar" é a barra do topo, sempre escura.
COLOR_THEMES: dict[str, dict[str, Any]] = {
    "padrao": {"label": N_("Padrão"), "hint": N_("cinza de sala de controle"), "light": {}, "dark": {},
               "swatch": ("#d3d5d2", "#f3f4f2", "#14509e", "#17191a", "#232627", "#8ab8ff")},
    "rosa": {"label": N_("Rosa"), "hint": N_("tons de rosa/magenta"),
             "light": {"bg": "#ddcfd6", "surface": "#f8f1f4", "text": "#24141c", "muted": "#543f49",
                       "line": "#bda3af", "field": "#543f49", "head": "#ebdfe5", "accent": "#a01049", "info": "#24141c",
                       "info_bg": "#ebdfe5", "bar": "#3d0f24"},
             "dark": {"bg": "#1b1318", "surface": "#2a1f25", "text": "#f3e6ec", "muted": "#c4a9b6",
                      "line": "#5c4450", "field": "#c4a9b6", "head": "#352730", "accent": "#f79ac9", "info": "#f3e6ec",
                      "info_bg": "#352730", "bar": "#10090d"}},
    "roxo": {"label": N_("Roxo"), "hint": N_("tons de roxo"),
             "light": {"bg": "#d6d0dd", "surface": "#f5f2f8", "text": "#1d1525", "muted": "#4a4055",
                       "line": "#aea3ba", "field": "#4a4055", "head": "#e5dfeb", "accent": "#660099", "info": "#1d1525",
                       "info_bg": "#e5dfeb", "bar": "#2b0f3f"},
             "dark": {"bg": "#17131c", "surface": "#251f2c", "text": "#ece6f3", "muted": "#b9acc6",
                      "line": "#51465d", "field": "#b9acc6", "head": "#302838", "accent": "#d0a2ff", "info": "#ece6f3",
                      "info_bg": "#302838", "bar": "#0e0a12"}},
    "azul": {"label": N_("Azul"), "hint": N_("tons de azul-marinho"),
             "light": {"bg": "#cdd5de", "surface": "#f1f4f8", "text": "#101b2b", "muted": "#3b4a5d",
                       "line": "#9fadbd", "field": "#3b4a5d", "head": "#dee5ed", "accent": "#004a94", "info": "#101b2b",
                       "info_bg": "#dee5ed", "bar": "#0b2242"},
             "dark": {"bg": "#11171f", "surface": "#1c2530", "text": "#e3eaf3", "muted": "#a5b4c6",
                      "line": "#435164", "field": "#a5b4c6", "head": "#26313e", "accent": "#7db4f7", "info": "#e3eaf3",
                      "info_bg": "#26313e", "bar": "#090d13"}},
}
for _t in COLOR_THEMES.values():
    if "swatch" not in _t:
        _t["swatch"] = (_t["light"]["bg"], _t["light"]["surface"], _t["light"]["accent"],
                        _t["dark"]["bg"], _t["dark"]["surface"], _t["dark"]["accent"])
_VARS = {"panel": {"bg": "--bg", "surface": "--card", "text": "--fg", "muted": "--muted", "line": "--line", "field": "--field",
                   "head": "--head", "accent": "--accent", "info": "--info", "info_bg": "--info-bg", "bar": "--bar"},
         "report": {"bg": "--bg", "surface": "--panel", "text": "--text", "muted": "--muted", "line": "--border", "field": "--field",
                    "head": "--head", "accent": "--accent", "info": "--info", "info_bg": "--info-bg", "bar": "--bar"}}


def color_theme(settings: dict[str, Any]) -> tuple[str, str | None]:
    """Nome do tema (general.color_theme); inválido → ("padrao", aviso)."""
    v = str((settings.get("general") or {}).get("color_theme") or "").strip().lower()
    if not v:
        return "padrao", None
    if v not in COLOR_THEMES:
        return "padrao", _("general.color_theme: '{v}' não existe (use {color_themes})", v=v, color_themes=', '.join(COLOR_THEMES))
    return v, None


def theme_css(name: str, target: str) -> str:
    """CSS que troca as variáveis do painel ("panel") ou do relatório ("report") pelo tema, claro e escuro."""
    t = COLOR_THEMES.get(name) or {}
    if not t.get("light"):
        return ""
    m = _VARS[target]

    def decl(d: dict[str, str], imp: str = "", skip: tuple[str, ...] = ()) -> str:
        return ";".join(f"{m[k]}:{v}{imp}" for k, v in d.items() if k in m and k not in skip)
    lt, dk = decl(t["light"]), decl(t["dark"])
    if target == "panel":
        return (f":root{{{lt}}}:root[data-theme=dark]{{{dk}}}"
                f"@media (prefers-color-scheme:dark){{:root[data-theme=auto]{{{dk}}}}}")
    return (f":root{{{lt}}}@media (prefers-color-scheme: dark){{:root:not([data-theme=light]){{{dk}}}}}"
            f":root[data-theme=dark]{{{dk}}}"
            f"@media print{{:root{{{decl(t['light'], ' !important', ('bg', 'surface'))}}}}}")


def identity(settings: dict[str, Any], with_logo: bool = False) -> dict[str, str]:
    """Provedor e setor de general.organization/department — o "header" vai no topo de todos os relatórios.

    report_header (configurações antigas) vale como setor quando department não está preenchido. with_logo=True
    inclui o logotipo (general.logo) como data: URI em "logo" e o ícone da aba em "favicon" (general.favicon; sem
    ele, o próprio logotipo).
    """
    g = settings.get("general") or {}
    org = str(g.get("organization") or "").strip()
    dept = str(g.get("department") or g.get("report_header") or "").strip() or DEFAULT_DEPARTMENT
    out = {"organization": org, "department": dept, "header": f"{org} · {dept}" if org else dept, "logo": "",
           "favicon": "", "logo_dark": "", "color": "", "color_dark": "", "theme": "padrao", "css_panel": "",
           "css_report": ""}
    theme = color_theme(settings)[0]
    if theme != "padrao":                      # o tema escolhido vale no lugar da cor avulsa (brand_color)
        out.update(theme=theme, css_panel=theme_css(theme, "panel"), css_report=theme_css(theme, "report"))
    else:
        out.update(brand_colors(settings)[0])
    if with_logo:
        import logging
        out["logo"], warn = logo_data_uri(settings)
        fav, fwarn = logo_data_uri(settings, "favicon")
        out["favicon"] = fav or out["logo"]
        out["logo_dark"], dwarn = logo_data_uri(settings, "logo_dark") if out["logo"] else ("", None)
        for w in (warn, fwarn, dwarn):
            if w:
                logging.getLogger(__name__).warning(w)
    return out


def with_user_theme(ident: dict[str, Any], name: str) -> dict[str, Any]:
    """Identidade com o tema escolhido pelo usuário no lugar do da empresa (só a aparência; "" = o da empresa)."""
    if not name or name not in COLOR_THEMES:
        return ident
    out = dict(ident, theme=name, color="", color_dark="", user_theme=name)
    out["css_panel"], out["css_report"] = theme_css(name, "panel"), theme_css(name, "report")
    return out


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if value is None and isinstance(result.get(key), dict):
            continue                         # seção só com linhas comentadas: vale o padrão inteiro
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _find_forbidden(node: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{path}.{k}" if path else str(k)
            if str(k).lower() in FORBIDDEN_KEYS:
                hits.append(p)
            hits.extend(_find_forbidden(v, p))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            hits.extend(_find_forbidden(v, f"{path}[{i}]"))
    return hits


def resolve_path(cli_value: str | None, env_name: str, default: str) -> Path:
    value = cli_value or os.environ.get(env_name) or default
    return Path(value).expanduser()


def load_settings(path: Path | None) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if path and path.exists():
        with path.open(encoding="utf-8") as fh:
            data = yaml_load(fh) or {}
        if not isinstance(data, dict):
            raise ConfigError(_("{path}: formato inválido (esperado um mapa YAML)", path=path))
        bad = _find_forbidden(data)
        if bad:
            raise ConfigError(
                _("{path}: segredos em texto plano não são aceitos ({bad}). Use variáveis de ambiente, .env ou keyring (veja README).", path=path, bad=', '.join(bad))
            )
    settings = deep_merge(DEFAULTS, data)
    settings["_source"] = str(path) if path and path.exists() else _("(padrões internos)")
    return settings


def module_settings(settings: dict[str, Any], name: str, defaults: dict[str, Any]) -> dict[str, Any]:
    return deep_merge(defaults, settings.get("modules", {}).get(name, {}) or {})

def identity_mutator(want: dict[str, str | None]):
    """mutate() do yamledit: general.organization/department/logo/logo_dark/favicon/brand_color/color_theme."""
    def mutate(data):
        from ruamel.yaml.comments import CommentedMap
        if data is None or "general" not in data or data["general"] is None:
            data = data if data is not None else CommentedMap()
            data["general"] = CommentedMap()
        gen = data["general"]
        changes = []
        for k, v in want.items():
            old = gen.get(k)
            if v is None:
                if k in gen:
                    del gen[k]
                    changes.append((k, old, None))
            elif old != v:
                if k in gen:
                    gen[k] = v
                else:
                    gen.insert(len([x for x in ("organization", "department") if x in gen]), k, v)
                changes.append((k, old, v))
        if "department" in want and "report_header" in gen:
            changes.append(("report_header", gen["report_header"], None))
            del gen["report_header"]
        return changes
    return mutate
