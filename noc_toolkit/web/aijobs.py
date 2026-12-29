"""Respostas do chat com IA em andamento.

A resposta é gerada numa thread própria e guardada em memória, para continuar quando a pessoa troca de tela: a tela nova
pede a mesma resposta pelo id e a recebe desde o começo. Nada vai para o disco. O dono é a sessão do painel, então outra
pessoa (ou a mesma, depois de sair) não alcança a resposta.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time
from typing import Any, Callable, Iterable, Iterator

from ..core.i18n import gettext as _
from .aiclient import AIError

JOB_ID = re.compile(r"^[0-9a-f]{32}$")
KEEP = 600                             # s que a resposta pronta espera por uma tela
ALONE = 60                             # s sem nenhuma tela acompanhando até parar de gerar (o uso é pago)


class _Job:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.done = self.stop = False
        self.reader = 0                                # só a última tela que pediu acompanha
        self.following = False
        self.seen = time.monotonic()


class AIJobs:
    def __init__(self) -> None:
        self._jobs: dict[tuple[str, str], _Job] = {}
        self._cv = threading.Condition()

    def start(self, owner: str, jid: str, events: Callable[[], Iterable[tuple[str, Any]]], release: Callable[[], None]) -> bool:
        """Começa a gerar. ``release`` roda no fim, dê no que der. False = o id já existe (pedido repetido)."""
        job = _Job()
        with self._cv:
            now = time.monotonic()
            for k in [k for k, j in self._jobs.items() if j.done and not j.following and now - j.seen > KEEP]:
                del self._jobs[k]
            if (owner, jid) in self._jobs:
                release()
                return False
            self._jobs[(owner, jid)] = job
        ctx = contextvars.copy_context()               # as mensagens saem no idioma de quem perguntou
        try:
            threading.Thread(target=ctx.run, args=(self._run, job, events, release), daemon=True, name="chat-ia").start()
        except RuntimeError:
            release()
            with self._cv:
                self._jobs.pop((owner, jid), None)
            raise
        return True

    def _run(self, job: _Job, events: Callable[[], Iterable[tuple[str, Any]]], release: Callable[[], None]) -> None:
        def put(kind: str, val: Any) -> None:
            with self._cv:
                job.lines.append(json.dumps({kind: val}, ensure_ascii=False) + "\n")
                self._cv.notify_all()
        try:
            for kind, val in events():
                put(kind, val)
                if job.stop or (not job.following and time.monotonic() - job.seen > ALONE):
                    break
        except AIError as exc:
            put("error", str(exc))
        except Exception:  # noqa: BLE001 — a resposta já começou: o erro vai como evento, não como página
            logging.getLogger("noc_toolkit.web").exception("chat de IA: erro inesperado")
            put("error", _("erro inesperado no chat; veja o log do painel"))
        finally:
            release()
            with self._cv:
                job.done = True
                self._cv.notify_all()

    def follow(self, owner: str, jid: str) -> Iterator[str] | None:
        """Linhas da resposta, desde o começo e até o fim. None = não existe para esta sessão."""
        with self._cv:
            job = self._jobs.get((owner, jid))
            if job is None:
                return None
            job.reader += 1
            me = job.reader
            job.seen = time.monotonic()
            self._cv.notify_all()                      # a tela anterior solta a thread dela

        def lines() -> Iterator[str]:
            at = 0
            with self._cv:
                job.following = job.following or job.reader == me
            try:
                while True:
                    with self._cv:
                        while at >= len(job.lines) and not job.done and job.reader == me:
                            self._cv.wait(30)
                        if job.reader != me:
                            break
                        new, done = job.lines[at:], job.done
                    if new:
                        at += len(new)
                        yield "".join(new)
                    elif done:
                        return
            finally:
                with self._cv:
                    if job.reader == me:
                        job.following, job.seen = False, time.monotonic()
            yield '{"moved": true}\n'
        return lines()

    def cancel(self, owner: str, jid: str) -> None:
        with self._cv:
            job = self._jobs.pop((owner, jid), None)
            if job:
                job.stop = True

    def drop(self, owner: str) -> None:
        """Fim da sessão: para o que estiver em andamento e esquece as respostas dela."""
        with self._cv:
            for k in [k for k in self._jobs if k[0] == owner]:
                self._jobs.pop(k).stop = True
