"""Carga de configurações (settings.yaml) com valores padrão."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    pass


DEFAULTS: dict[str, Any] = {
    "general": {
        "organization": "",          # nome do provedor/empresa (topo dos relatórios, painel, PDFs, arquivos gerados)
        "department": "",            # setor que roda o toolkit (padrão: DEFAULT_DEPARTMENT)
        "report_header": "",         # legado: vale como "department" quando este não está preenchido
        "logo": "",                  # PNG/JPG/SVG até 256 KB, relativo à instalação (ex.: config/logo.png)
        "favicon": "",               # ícone da aba (PNG/ICO/SVG até 64 KB); vazio = usa o logotipo
        "brand_color": "",           # cor da empresa (#RRGGBB) em botões, links e destaques; vazio = azul padrão
        "output_dir": "reports",
        "log_dir": "logs",
        "state_dir": "state",        # histórico entre execuções (detecção de quedas/flaps)
        "state_group": "",           # ex.: www-data — events.jsonl com 640 e esse grupo (painel sem ACL)
        "log_level": "INFO",
        "workers": 10,
        "check_saved_config": True,  # Huawei VRP: compare configuration em todos os módulos (não salva = crítico)
    },
    "web": {                         # painel web com login (noc-toolkit web)
        "session_hours": 8,
        "cookie_secure": False,      # true com HTTPS no nginx
        "behind_proxy": True,        # confia no X-Forwarded-For/Proto do nginx (1 salto)
        "require_2fa_admin": True,   # acesso total exige o aplicativo autenticador (TOTP)
        "tv_refresh": 120,           # modo TV: recarrega a cada N segundos (30 a 3600)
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
        "keyboard_interactive": True,   # senha recusada por 'password' → tenta keyboard-interactive (A10...)
    },
    "credentials": {
        "default": {
            "username_env": "NOC_SSH_USER",
            "password_env": "NOC_SSH_PASSWORD",
        }
    },
    "modules": {},
}

FORBIDDEN_KEYS = {"password", "secret", "passphrase", "key_passphrase"}


DEFAULT_DEPARTMENT = "CGR — Centro de Gerência de Rede"


LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
              ".webp": "image/webp", ".gif": "image/gif"}
LOGO_MAX_BYTES = 256 * 1024
FAVICON_TYPES = {**LOGO_TYPES, ".ico": "image/x-icon"}
FAVICON_MAX_BYTES = 64 * 1024
_IMAGES = {"logo": (LOGO_TYPES, LOGO_MAX_BYTES, "PNG, JPG, SVG, WEBP ou GIF"),
           "favicon": (FAVICON_TYPES, FAVICON_MAX_BYTES, "PNG, ICO, SVG, JPG, WEBP ou GIF")}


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
        return f"general.{key}: {path} não pode ser lido ({exc.strerror})"
    if size > limit:
        return (f"general.{key}: {path.name} tem {size // 1024} KB — o limite é {limit // 1024} KB "
                "(vai embutido em cada relatório)")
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
        return "", f"general.{key}: {p} não pode ser lido ({exc.strerror})"
    return f"data:{_IMAGES[key][0][p.suffix.lower()]};base64,{base64.b64encode(data).decode()}", None


def _lum(rgb: tuple[int, int, int]) -> float:
    def ch(c: int) -> float:
        c2 = c / 255
        return c2 / 12.92 if c2 <= 0.03928 else ((c2 + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def brand_color_check(value: Any) -> tuple[str, str | None]:
    """'#1A2b3c' → ('#1a2b3c', None); inválida ou clara demais para botão de texto branco → ('', motivo)."""
    import re as _re
    v = str(value or "").strip()
    if not v:
        return "", None
    if not _re.fullmatch(r"#?[0-9a-fA-F]{6}", v):
        return "", f"general.brand_color: '{v}' — use #RRGGBB (ex.: #e4007c)"
    v = "#" + v.lstrip("#").lower()
    rgb = tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))
    contrast = 1.05 / (_lum(rgb) + 0.05)            # contra o texto branco dos botões
    if contrast < 3:
        return "", (f"general.brand_color: {v} é clara demais (contraste {contrast:.1f}:1 com o texto branco dos "
                    "botões; mínimo 3:1) — escolha um tom mais escuro")
    return v, None


def brand_colors(settings: dict[str, Any]) -> tuple[dict[str, str], str | None]:
    """Cor da empresa para o tema claro e uma versão mais clara para o tema escuro (legível em fundo escuro)."""
    c, why = brand_color_check((settings.get("general") or {}).get("brand_color"))
    if not c:
        return {}, why
    rgb = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    dark = "#" + "".join(f"{round(x + (255 - x) * 0.45):02x}" for x in rgb)
    return {"color": c, "color_dark": dark}, None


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
           "favicon": "", "color": "", "color_dark": ""}
    out.update(brand_colors(settings)[0])
    if with_logo:
        import logging
        out["logo"], warn = logo_data_uri(settings)
        fav, fwarn = logo_data_uri(settings, "favicon")
        out["favicon"] = fav or out["logo"]
        for w in (warn, fwarn):
            if w:
                logging.getLogger(__name__).warning(w)
    return out


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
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
            data = yaml.safe_load(fh) or {}
        if not isinstance(data, dict):
            raise ConfigError(f"{path}: formato inválido (esperado um mapa YAML)")
        bad = _find_forbidden(data)
        if bad:
            raise ConfigError(
                f"{path}: segredos em texto plano não são aceitos ({', '.join(bad)}). "
                "Use variáveis de ambiente, .env ou keyring (veja README)."
            )
    settings = deep_merge(DEFAULTS, data)
    settings["_source"] = str(path) if path and path.exists() else "(padrões internos)"
    return settings


def module_settings(settings: dict[str, Any], name: str, defaults: dict[str, Any]) -> dict[str, Any]:
    return deep_merge(defaults, settings.get("modules", {}).get(name, {}) or {})

def identity_mutator(want: dict[str, str | None]):
    """mutate() do yamledit para general.organization/department/logo/favicon/brand_color (None remove)."""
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
