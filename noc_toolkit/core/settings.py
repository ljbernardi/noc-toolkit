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
        "output_dir": "reports",
        "log_dir": "logs",
        "state_dir": "state",        # histórico entre execuções (detecção de quedas/flaps)
        "state_group": "",           # ex.: www-data — events.jsonl com 640 e esse grupo (painel sem ACL)
        "log_level": "INFO",
        "workers": 10,
        "check_saved_config": True,  # Huawei VRP: compare configuration em todos os módulos (não salva = crítico)
    },
    "ssh": {
        "strict_host_key_checking": True,
        "known_hosts_file": "~/.ssh/known_hosts",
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


def identity(settings: dict[str, Any]) -> dict[str, str]:
    """Provedor e setor de general.organization/department — o "header" vai no topo de todos os relatórios.

    report_header (configurações antigas) vale como setor quando department não está preenchido.
    """
    g = settings.get("general") or {}
    org = str(g.get("organization") or "").strip()
    dept = str(g.get("department") or g.get("report_header") or "").strip() or DEFAULT_DEPARTMENT
    return {"organization": org, "department": dept, "header": f"{org} · {dept}" if org else dept}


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
