"""Aviso de versão nova no painel: compara a versão instalada com a última tag vX.Y.Z do repositório.

Lê as tags com ``git ls-remote --tags --refs origin`` na pasta da instalação (só leitura: não muda nada no
clone; usa as credenciais que o git pull já usa). Roda em segundo plano no máximo a cada CHECK_EVERY e guarda o
resultado em state/update_check.json — a página nunca espera a rede. Sem git, sem acesso ao repositório ou com
web.update_check: false, simplesmente não mostra nada.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable
from ..core.i18n import gettext as _

CHECK_EVERY = 6 * 3600
TAG = re.compile(r"refs/tags/v(\d+)\.(\d+)\.(\d+)$")


def _ver(v: str) -> tuple[int, int, int]:
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)  # type: ignore[return-value]


def latest_from_git(root: Path) -> str:
    """Maior tag vX.Y.Z do origin; levanta RuntimeError com o motivo."""
    if not (root / ".git").exists():
        raise RuntimeError(_("a instalação não é um clone do git"))
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true", "SSH_ASKPASS": "true",
           "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=10")}
    try:
        out = subprocess.run(["git", "ls-remote", "--tags", "--refs", "origin"], cwd=root, env=env,
                             capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(_("git ls-remote falhou: {exc}", exc=exc)) from exc
    if out.returncode != 0:
        raise RuntimeError((out.stderr or _("git ls-remote falhou")).strip().splitlines()[-1][:200])
    tags = [m.groups() for m in (TAG.search(ln.split("\t")[-1]) for ln in out.stdout.splitlines()) if m]
    if not tags:
        raise RuntimeError(_("nenhuma tag vX.Y.Z no repositório"))
    return "%s.%s.%s" % max(tags, key=lambda t: tuple(int(x) for x in t))


class UpdateChecker:
    def __init__(self, root: Path, state_file: Path, current: str,
                 fetch: Callable[[Path], str] = latest_from_git) -> None:
        self.root, self.path, self.current, self.fetch = root, state_file, current, fetch
        self._lock = threading.Lock()
        self._running = False

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _run(self) -> None:
        rec: dict[str, Any] = {"checked_at": time.time()}
        try:
            rec["latest"] = self.fetch(self.root)
        except Exception as exc:  # noqa: BLE001 — qualquer falha vira "não deu para verificar"
            rec["error"] = str(exc)[:300]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(rec), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass
        finally:
            with self._lock:
                self._running = False

    def status(self, refresh: bool = True, wait: bool = False) -> dict[str, Any]:
        """{"current", "latest", "newer": bool, "error", "checked_at"}; dispara nova verificação se venceu."""
        rec = self._read()
        if refresh and time.time() - float(rec.get("checked_at") or 0) > CHECK_EVERY:
            with self._lock:
                start = not self._running
                self._running = True
            if start:
                t = threading.Thread(target=self._run, daemon=True)
                t.start()
                if wait:
                    t.join(40)
                    rec = self._read()
        latest = rec.get("latest") or ""
        return {"current": self.current, "latest": latest, "error": rec.get("error", ""),
                "checked_at": rec.get("checked_at"), "newer": bool(latest) and _ver(latest) > _ver(self.current)}
