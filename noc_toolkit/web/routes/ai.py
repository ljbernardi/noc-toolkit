"""Chat com IA e a tela de integração."""
from __future__ import annotations

import json
import secrets
import logging
import threading
from typing import Any, Callable

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for

from ...core import i18n
from ...core.i18n import gettext as _
from .. import aiclient, aifiles, aijobs, aireports, aisaved
from ..aistore import OWN as AI_OWN, PROVIDERS as AI_PROVIDERS, SYSTEM as AI_SYSTEM, AIStoreError
from ..shared import Shared


def register(app: Flask, srv: Shared) -> None:
    from ...core import archive as _archive

    ai_jobs = aijobs.AIJobs()
    srv.ai_jobs = ai_jobs
    ai_files = aifiles.AIFiles()
    srv.ai_files = ai_files
    _ai_busy: dict[str, int] = {}
    _ai_mx = threading.Lock()

    def _ai_slot(name: str) -> Callable[[], None] | None:
        """Vaga para uma chamada à IA (ela ocupa uma thread do painel até o fim da resposta): no máximo metade das
        threads no total e 2 por usuário, para o painel continuar respondendo. None = sem vaga; senão, a liberação."""
        cap = max(1, int(app.config.get("NOC_THREADS") or 8) // 2)
        with _ai_mx:
            if sum(_ai_busy.values()) >= cap or _ai_busy.get(name, 0) >= 2:
                return None
            _ai_busy[name] = _ai_busy.get(name, 0) + 1
        done: list[bool] = []

        def release() -> None:
            with _ai_mx:
                if not done:
                    done.append(True)
                    _ai_busy[name] -= 1
                    if not _ai_busy[name]:
                        del _ai_busy[name]
        return release

    def _ai_json(code: int = 200, **data: Any) -> Response:
        return Response(json.dumps({"ok": code == 200, **data}, ensure_ascii=False), status=code,
                        mimetype="application/json")

    def _ai_full() -> Response:
        return _ai_json(503, error=_("o chat está atendendo o máximo de conversas ao mesmo tempo: tente de novo em instantes"))

    def _ai_none() -> Response:
        return _ai_json(409, error=_("Nenhuma IA configurada. Cadastre uma em Configurações → Integração com IA.") if srv.is_admin()
                        else _("Nenhuma IA configurada. Peça a quem tem acesso total no painel."))

    def _ai_reports(questions: list[str]) -> str:
        """Dados dos relatórios para a IA, com os módulos que quem pergunta pode ver. Falha na leitura não derruba o chat."""
        try:
            rows = srv.list_reports(2000)
            last: dict[str, str] = {}
            real = [r for r in rows if not r["demo"]] or rows
            for r in real:
                last.setdefault(r["module"], f"- {r['title']}, {r['ts']:%Y-%m-%d %H:%M}: {r['summary']}")
            return aireports.context(srv.net_matrix(rows), questions, srv.reports_dir(), srv.retr, list(last.values()))
        except Exception:  # noqa: BLE001
            logging.getLogger("noc_toolkit.web").exception("chat de IA: leitura dos relatórios falhou")
            return _("Os relatórios não puderam ser lidos agora.")

    def _ai_saved(questions: list[str], provider: str) -> str:
        """Relatórios antigos citados na pergunta. Só entra nome que está na pasta e módulo que a pessoa pode ver."""
        try:
            folder, rows = srv.reports_dir(), []
            for p in folder.glob("*.html"):
                info = srv._parse_name(p.name, 0)
                if info["module"] != "outro" and srv.can_view(info["module"]):
                    rows.append({"name": p.name, **info})
            have = {r["name"] for r in rows}
            rows += [r for r in _archive.totals_entries(folder) if r["name"] not in have and srv.can_view(r["module"])]

            def summary(r: dict[str, Any]) -> str:
                if r.get("archived"):
                    crit = sum(x[0] == "critical" for x in r["rows"])
                    return _("{critical} crítico(s) e {warning} alerta(s)", critical=crit, warning=len(r["rows"]) - crit)
                try:
                    p = folder / r["name"]
                    meta = srv._read_meta(p, p.stat().st_mtime)
                    return srv.retr(meta["summary"], meta["lang"])
                except OSError:
                    return ""
            return aisaved.saved(rows, questions, lambda name: (folder / name).read_text(encoding="utf-8", errors="replace"), summary,
                                 {d.name: d.host for d in srv.devices_safe()[0]}, limit=aisaved.MAX_SAVED.get(provider, aisaved.MAX_SAVED_DEFAULT))
        except Exception:  # noqa: BLE001
            logging.getLogger("noc_toolkit.web").exception("chat de IA: leitura dos relatórios gravados falhou")
            return _("Os relatórios antigos não puderam ser lidos agora.")

    def _ai_history_ok(scope: str, provider: str) -> bool:
        """Histórico: autorizado no cadastro da IA e, para quem pergunta, liberado como o Relatório executivo, que usa a mesma base."""
        return srv.ai_store.history(scope, provider) and srv.can_view("executivo")

    def _ai_history(questions: list[str]) -> str:
        try:
            return aireports.history(srv.state_dir / "events.jsonl", questions, srv.can_view, srv.retr,
                                     {d.name: (d.site or "", list(d.tags)) for d in srv.devices_safe()[0]})
        except Exception:  # noqa: BLE001
            logging.getLogger("noc_toolkit.web").exception("chat de IA: leitura do histórico falhou")
            return _("O histórico não pôde ser lido agora.")

    @app.post("/ia/abrir")
    def ai_open():
        """Abertura do chat: diz qual IA vale para o usuário. Na NVIDIA, testa e escolhe um modelo que responde."""
        try:
            hit = srv.ai_store.resolve(g.user)
        except AIStoreError as exc:
            return _ai_json(409, error=str(exc))
        if hit is None:
            return _ai_none()
        scope, provider, key = hit
        release = _ai_slot(g.user["name"])
        if release is None:
            return _ai_full()
        try:
            model = aiclient.prepare(provider, key)
        except aiclient.AIError as exc:
            return _ai_json(502, error=str(exc), label=AI_PROVIDERS[provider])
        finally:
            release()
        return _ai_json(label=AI_PROVIDERS[provider], model=model, own=scope == AI_OWN, reports=srv.ai_store.reports(scope, provider),
                        history=_ai_history_ok(scope, provider), files=srv.ai_store.files(scope, provider))

    @app.post("/ia/modelo")
    def ai_look():
        """Guarda o visual de uma imagem do chat como modelo padrão, do usuário ou do sistema. Nenhuma imagem é guardada."""
        if not srv.is_admin():
            return _ai_json(403, error=_("somente usuários com acesso total"))
        scope, raw = request.form.get("scope", ""), request.form.get("look", "")
        try:
            srv.ai_store.set_look(scope, json.loads(raw[:20000]) or {}, g.user)
            look = srv.ai_store.look(g.user)
        except AIStoreError as exc:
            return _ai_json(400, error=str(exc))
        except (ValueError, RecursionError):
            return _ai_json(400, error=_("a imagem não tem um visual para guardar"))
        srv.audit("ia-modelo", "sistema" if scope == AI_SYSTEM else g.user["name"], acao="guardado")   # i18n: ok
        return _ai_json(look=look)

    def _ai_no_files() -> Response:
        return _ai_json(403, error=_("O envio de arquivos está desativado para esta IA. Quem tem acesso total ativa em Configurações → Integração com IA."))

    @app.post("/ia/anexar")
    def ai_attach():
        """Arquivo para a próxima pergunta. Fica em memória, preso a esta sessão."""
        try:
            hit = srv.ai_store.resolve(g.user)
        except AIStoreError as exc:
            return _ai_json(409, error=str(exc))
        if hit is None:
            return _ai_none()
        if not srv.ai_store.files(*hit[:2]):
            return _ai_no_files()
        up = request.files.get("file")
        if up is None:
            return _ai_json(400, error=_("escolha um arquivo"))
        try:
            out = ai_files.put(str(session.get("sid")), up.filename or "", up.read(aifiles.MAX_FILE + 1))
        except aiclient.AIError as exc:
            return _ai_json(400, error=str(exc))
        if out["kind"] == "pdf" and hit[1] == "nvidia":
            return _ai_json(400, error=_("Os modelos da NVIDIA não leem PDF. Anexe uma imagem ou o texto."))
        srv.audit("ia-anexo", hit[1], tipo=out["kind"])   # i18n: ok
        return _ai_json(file=out)

    @app.post("/ia/mensagem")
    def ai_send():
        """Resposta em streaming, uma linha JSON por evento: model, text, end ou error. Nada da conversa vai para o disco."""
        try:
            msgs = aiclient.check_messages(json.loads(request.form.get("messages", "")))
            hit = srv.ai_store.resolve(g.user)
        except (ValueError, aiclient.AIError) as exc:           # AIStoreError é ValueError
            known = isinstance(exc, (aiclient.AIError, AIStoreError))
            return _ai_json(400, error=str(exc) if known else _("conversa inválida — recarregue a página"))
        if hit is None:
            return _ai_none()
        scope, provider, key = hit
        use_reports = srv.ai_store.reports(scope, provider)
        use_history = _ai_history_ok(scope, provider)
        asked = [m["content"] for m in msgs if m["role"] == "user"]
        use_files = srv.ai_store.files(scope, provider)
        if msgs[-1].get("files") and not use_files:
            return _ai_no_files()
        msgs = ai_files.attach(str(session.get("sid")), provider, msgs, use_files)
        data = _ai_reports(asked) + "\n\n" + _ai_saved(asked, provider) if use_reports else ""
        if use_history:
            data += "\n\n" + _ai_history(asked)
        system = aiclient.system_prompt(i18n.get(), data, use_history, use_files, srv.ai_store.look(g.user), srv.is_admin())
        release = _ai_slot(g.user["name"])
        if release is None:
            return _ai_full()
        if len(msgs) == 1:                                      # um registro por conversa, sem o conteúdo
            srv.audit("ia-conversa", provider, origem="própria" if scope == AI_OWN else "sistema", relatorios="sim" if use_reports else "não",
                  historico="sim" if use_history else "não")   # i18n: ok

        jid, sid = request.form.get("id", ""), str(session.get("sid"))
        if not aijobs.JOB_ID.match(jid):
            jid = secrets.token_hex(16)
        ai_jobs.start(sid, jid, lambda: aiclient.reply(provider, key, system, msgs), release)
        return _ai_stream(sid, jid)

    def _ai_stream(sid: str, jid: str) -> Response:
        lines = ai_jobs.follow(sid, jid)
        if lines is None:
            return _ai_json(404, error=_("Esta resposta não está mais disponível. Pergunte de novo."))
        resp = Response(lines, mimetype="application/x-ndjson")
        resp.headers["X-Accel-Buffering"] = "no"               # o nginx repassa cada pedaço na hora
        return resp

    @app.post("/ia/continuar")
    def ai_follow():
        """A tela mudou no meio da resposta: a nova recebe a mesma resposta, desde o começo."""
        return _ai_stream(str(session.get("sid")), request.form.get("id", ""))

    @app.post("/ia/parar")
    def ai_stop():
        ai_jobs.cancel(str(session.get("sid")), request.form.get("id", ""))
        return _ai_json()

    @app.get("/configuracoes/ia")
    @srv.admin_required
    def ai_page():
        try:
            view = srv.ai_store.view(g.user)
        except AIStoreError as exc:
            abort(400, str(exc))
        return render_template("ai.html", V=view, LINES=aiclient.MID_LINE)

    @app.post("/configuracoes/ia/<action>")
    @srv.admin_required
    def ai_action(action: str):
        f = request.form
        scope, provider = f.get("scope", ""), f.get("provider", "")
        label = AI_PROVIDERS.get(provider, provider)
        back = redirect(url_for("ai_page") + ("#own" if scope == AI_OWN or action == "preferida" else ""))
        try:
            if action == "gravar":
                srv.ai_store.set_key(scope, provider, f.get("key", ""), g.user, reports=f.get("reports") == "1", files=f.get("files") == "1")
                flash(_("{ia}: chave de API gravada.", ia=label), "ok")
            elif action == "remover":
                new = srv.ai_store.remove_key(scope, provider, g.user)
                flash(_("{ia}: integração removida.", ia=label), "ok")
                if new:
                    flash(_("A IA padrão do sistema agora é {ia}.", ia=AI_PROVIDERS[new]), "warning")
            elif action == "padrao":
                srv.ai_store.set_system_default(provider, g.user)
                flash(_("A IA padrão do sistema agora é {ia}.", ia=label), "ok")
            elif action == "relatorios":
                allow = f.get("allow") == "1"
                srv.ai_store.set_reports(scope, provider, allow, g.user)
                who = _("Chaves próprias") if scope == AI_OWN else label
                flash(_("{ia}: consulta aos relatórios e ao histórico autorizada.", ia=who) if allow else _("{ia}: sem acesso aos relatórios.", ia=who), "ok")
            elif action == "arquivos":
                allow = f.get("allow") == "1"
                srv.ai_store.set_files(scope, provider, allow, g.user)
                who = _("Chaves próprias") if scope == AI_OWN else label
                flash(_("{ia}: envio de arquivos ativado.", ia=who) if allow else _("{ia}: envio de arquivos desativado.", ia=who), "ok")
            elif action == "modelo":
                srv.ai_store.set_look(scope, None, g.user)
                flash(_("Modelo de imagem do sistema removido.") if scope == AI_SYSTEM else _("Seu modelo de imagem foi removido."), "ok")
                srv.audit("ia-modelo", "sistema" if scope == AI_SYSTEM else g.user["name"], acao="removido")   # i18n: ok
                return redirect(url_for("ai_page") + "#modelo")   # i18n: ok
            elif action == "preferida":
                srv.ai_store.set_user_default(f.get("choice", ""), g.user)
                flash(_("Preferência gravada (só para você)."), "ok")
            elif action != "testar":
                abort(404)
            if action in ("gravar", "testar"):
                key = srv.ai_store.key(scope, provider, g.user)
        except AIStoreError as exc:
            flash(_("Não alterado: {exc}.", exc=exc), "error")
            return back
        if action != "testar":
            extra = {"escopo": scope} if scope else {}
            if action == "relatorios" or (action == "gravar" and scope == AI_SYSTEM):
                extra["relatorios"] = "sim" if srv.ai_store.reports(scope, provider) else "não"   # i18n: ok
            if action == "arquivos" or (action == "gravar" and scope == AI_SYSTEM):
                extra["arquivos"] = "sim" if srv.ai_store.files(scope, provider) else "não"   # i18n: ok
            srv.audit("ia-" + action, provider or ("chaves próprias" if action in ("relatorios", "arquivos") else f.get("choice", "") or "padrão do sistema"), **extra)
        if action in ("gravar", "testar"):
            release = _ai_slot(g.user["name"])
            if release is None:
                flash(_("{ia}: não testado agora, há muitas conversas em andamento.", ia=label), "warning")
                return back
            try:
                flash(_("{ia}: funcionando, com o modelo {model}.", ia=label, model=aiclient.prepare(provider, key)), "ok")
            except aiclient.AIError as exc:
                flash(_("Teste da integração: {exc}", exc=exc), "error")
            finally:
                release()
        return back
