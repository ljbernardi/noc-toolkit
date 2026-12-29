"""Coletas disparadas pelo painel: um processo "noc-toolkit <módulo> ..." por tarefa, com log em arquivo."""
from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import secrets
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from ..core.i18n import gettext as _

_log = logging.getLogger(__name__)
MAX_RUNNING = 2
KEEP = 200


class JobManager:
    def __init__(self, root: Path, jobs_dir: Path, base_args: list[str] | None = None):
        self.root = root
        self.dir = jobs_dir
        self.base_args = base_args or []
        self._procs: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        for meta in self.dir.glob("*.json"):      # serviço reiniciado: o que estava rodando ficou órfão
            m = self._read(meta.stem)
            if m and m.get("status") == "rodando":
                m.update(status="interrompida", finished=datetime.now().isoformat(timespec="seconds"))
                self._write(m)

    def _read(self, jid: str) -> dict[str, Any] | None:
        try:
            return json.loads((self.dir / f"{jid}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _write(self, meta: dict[str, Any]) -> None:
        p = self.dir / f"{meta['id']}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)

    def running(self) -> int:
        with self._lock:
            return sum(1 for p in self._procs.values() if p.poll() is None)

    def _take_slot(self) -> int:
        """Ocupa uma vaga e devolve o descritor da trava; sem vaga, RuntimeError.

        Tentar a trava já é checar e reservar, numa operação só: vale entre as threads do painel e entre processos. A
        vaga vai de antes do início até o fim da coleta e some sozinha se o painel morrer."""
        for n in range(1, MAX_RUNNING + 1):
            fd = os.open(self.dir / f".vaga-{n}.lock", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                os.close(fd)
            except OSError:
                os.close(fd)
                raise
        raise RuntimeError(_("já há {max_running} coletas rodando; aguarde uma terminar", max_running=MAX_RUNNING))

    def start(self, args: list[str], user: str, label: str) -> str:
        jid = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        cmd = [sys.executable, "-m", "noc_toolkit", *self.base_args, *args]
        meta = {"id": jid, "label": label, "args": args, "user": user, "status": "rodando",
                "started": datetime.now().isoformat(timespec="seconds"), "finished": None, "exit": None}
        env = {k: v for k, v in os.environ.items() if not k.startswith("NOC_") or k.startswith("NOC_TOOLKIT_")}
        env["PYTHONUNBUFFERED"] = "1"
        env["NOC_TOOLKIT_ORIGIN"] = f"painel:{user}"         # o registro das agendas mostra quem rodou
        slot = log = proc = None
        try:
            slot = self._take_slot()
            log = open(self.dir / f"{jid}.log", "wb")       # noqa: SIM115 — fica aberto com o processo
            proc = subprocess.Popen(cmd, cwd=self.root, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env, start_new_session=True)
            meta["pid"] = proc.pid
            self._write(meta)
            with self._lock:
                self._procs[jid] = proc
            threading.Thread(target=self._wait, args=(jid, proc, log, slot), daemon=True).start()
        except BaseException as exc:
            self._undo(jid, proc, log, slot)
            if isinstance(exc, (OSError, subprocess.SubprocessError)):      # sem processo, disco cheio, permissão...
                raise RuntimeError(_("não foi possível iniciar a coleta ({exc})", exc=exc)) from exc
            raise
        with contextlib.suppress(OSError):          # a coleta já começou: falha na limpeza não vira erro dela
            self._prune()
        return jid

    def _undo(self, jid: str, proc: subprocess.Popen | None, log: Any, slot: int | None) -> None:
        """Início que falhou no meio: encerra o processo, fecha o log, apaga os arquivos da tarefa e libera a vaga."""
        with self._lock:
            self._procs.pop(jid, None)
        try:
            if proc is not None:
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)       # start_new_session: o grupo é só dela
                proc.wait()
            if log is not None:
                with contextlib.suppress(OSError):
                    log.close()
            for ext in (".json", ".tmp", ".log"):
                with contextlib.suppress(OSError):
                    (self.dir / f"{jid}{ext}").unlink()
        finally:
            if slot is not None:
                os.close(slot)

    def _wait(self, jid: str, proc: subprocess.Popen, log, slot: int) -> None:
        try:
            code = proc.wait()
            log.close()
            meta = self._read(jid) or {"id": jid}
            status = {0: "ok", 1: "alerta", 2: "crítico"}.get(code, "erro")
            meta.update(status=status, exit=code, finished=datetime.now().isoformat(timespec="seconds"))
            self._write(meta)
        except OSError as exc:
            _log.warning("tarefa %s: resultado não gravado: %s", jid, exc)
        finally:                                    # a vaga volta mesmo se o resultado não puder ser gravado
            with self._lock:
                self._procs.pop(jid, None)
            os.close(slot)

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        metas = [m for p in sorted(self.dir.glob("*.json"), reverse=True)[:limit] if (m := self._read(p.stem))]
        return metas

    def get(self, jid: str) -> tuple[dict[str, Any] | None, str]:
        if not jid.replace("-", "").isalnum():
            return None, ""
        meta = self._read(jid)
        try:
            data = (self.dir / f"{jid}.log").read_bytes()
        except OSError:
            data = b""
        return meta, data[-200_000:].decode("utf-8", "replace")

    def _prune(self) -> None:
        metas = sorted(self.dir.glob("*.json"), reverse=True)
        for p in metas[KEEP:]:
            m = self._read(p.stem)
            if m and m.get("status") == "rodando":
                continue
            for f in (p, p.with_suffix(".log")):
                f.unlink(missing_ok=True)
