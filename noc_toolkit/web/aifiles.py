"""Arquivos anexados no chat com IA.

Ficam só em memória, presos à sessão do painel de quem enviou, e somem ao sair, ao reiniciar o serviço ou quando o
espaço é preciso para outros. O tipo vem do conteúdo, não do nome. Imagem e PDF seguem como estão para o fornecedor da
IA; o resto precisa ser texto e entra na conversa como texto.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from typing import Any

from ..core.i18n import gettext as _
from .aiclient import AIError
from .aisaved import text_of

MAX_FILE = 1_900_000                   # o painel aceita pedidos de até 2 MB
MAX_TEXT = 40000                       # caracteres de um arquivo de texto
MAX_SEND = 6                           # arquivos que acompanham uma pergunta (os mais recentes da conversa)
MAX_OWNER, MAX_ALL = 15_000_000, 120_000_000
KEEP = 8 * 3600


def _text(raw: bytes) -> str | None:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\0" in raw:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    odd = sum(ord(c) < 32 and c not in "\t\n\r\f\x1b\b" for c in text)
    return None if odd > len(text) // 100 else text


def read(name: str, raw: bytes) -> dict[str, Any]:
    """{"name", "kind": image, pdf ou text, "mime", "data" (bytes) ou "text"}. AIError se não servir."""
    name = " ".join(re.sub(r"[^\w .()\[\]+-]", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).split())[-100:] or "file"
    if not raw:
        raise AIError(_("{name}: arquivo vazio", name=name))
    if len(raw) > MAX_FILE:
        raise AIError(_("{name}: arquivo grande demais (máximo 1,9 MB)", name=name))
    mime = ("image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg" if raw.startswith(b"\xff\xd8\xff")
            else "image/webp" if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" else "")
    if mime:
        return {"name": name, "kind": "image", "mime": mime, "data": raw}
    if raw[:1024].lstrip().startswith(b"%PDF-"):
        return {"name": name, "kind": "pdf", "mime": "application/pdf", "data": raw}
    text = _text(raw)
    if text is None:
        raise AIError(_("{name}: tipo não aceito. Anexe imagem (PNG, JPG, WEBP), PDF ou texto (TXT, LOG, CSV, JSON). Planilha: exporte em CSV.", name=name))
    if '<details class="device"' in text and "<main" in text:                      # relatório do painel: o texto, sem o HTML
        text, note = text_of(text, MAX_TEXT)
        text = (note + "\n" if note else "") + text
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "\n" + _("ARQUIVO INCOMPLETO: só os primeiros {n} caracteres foram enviados.", n=MAX_TEXT)
    return {"name": name, "kind": "text", "mime": "text/plain", "text": text}


def _size(f: dict[str, Any]) -> int:
    return len(f.get("data") or f.get("text") or "")


class AIFiles:
    def __init__(self) -> None:
        self._files: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}      # do mais antigo ao mais novo
        self._mx = threading.Lock()

    def put(self, owner: str, name: str, raw: bytes) -> dict[str, str]:
        f = read(name, raw)
        fid = secrets.token_hex(16)
        with self._mx:
            now = time.monotonic()
            for k in [k for k, (at, _f) in self._files.items() if now - at > KEEP]:
                del self._files[k]
            self._files[(owner, fid)] = (now, f)
            for limit, mine in ((MAX_OWNER, True), (MAX_ALL, False)):
                keys = [k for k in self._files if not mine or k[0] == owner]
                total = sum(_size(self._files[k][1]) for k in keys)
                for k in keys[:-1]:
                    if total <= limit:
                        break
                    total -= _size(self._files.pop(k)[1])
        return {"id": fid, "name": f["name"], "kind": f["kind"]}

    def drop(self, owner: str) -> None:
        with self._mx:
            for k in [k for k in self._files if k[0] == owner]:
                del self._files[k]

    def attach(self, owner: str, provider: str, msgs: list[dict[str, Any]], allowed: bool) -> list[dict[str, Any]]:
        """Troca os ids de ``files`` pelos arquivos: texto entra na mensagem; imagem e PDF seguem para ``aiclient``."""
        left = MAX_SEND
        out = []
        for m in reversed(msgs):
            m = dict(m)
            media, notes = [], []
            for ref in reversed(m.pop("files", [])):
                with self._mx:
                    hit = self._files.get((owner, ref["id"]))
                f = hit[1] if hit else None
                why = ""
                if not allowed:
                    why = "sending files is turned off for this AI"
                elif f is None:
                    why = "no longer available, the person has to attach it again"
                elif left <= 0:
                    why = "left out, only the most recent files are sent"
                elif f["kind"] == "pdf" and provider == "nvidia":
                    why = "this AI does not read PDF; ask for an image or text"
                if why or f is None:
                    notes.append(f"[Attached file {ref['name']}: {why}]")
                    continue
                left -= 1
                if f["kind"] == "text":
                    notes.append(f"<file name=\"{f['name']}\">\n{f['text'].replace('</file>', '')}\n</file>")
                else:
                    media.append(f)
                    notes.append(f"[Attached file {f['name']}]")
            if notes:
                m["content"] += "\n\n" + "\n\n".join(reversed(notes))
            if media:
                m["media"] = media[::-1]
            out.append(m)
        return out[::-1]
