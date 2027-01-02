"""Painel web com login: relatórios, inventário, credenciais, tags, identificação, coletas e agendas.

Dois perfis: "leitura" (vê tudo, não altera nem executa) e "admin" (acesso total, inclusive usuários). Roda como o
dono do toolkit (systemd) em 127.0.0.1, atrás do nginx. As senhas dos equipamentos só são gravadas no .env (600),
nunca exibidas; as alterações de YAML mantêm comentários, criam backup e são validadas antes de gravar.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import html as _html
import json
import os
import re
import secrets
import logging
import tempfile
import threading
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from markupsafe import Markup
from flask import (Flask, Response, abort, flash, g, redirect, render_template, request, send_file, session,
                   url_for)

from ..core.inventory import PLATFORMS, SERIES_ALIASES, InventoryError, load_inventory, normalize_tag
from ..core import fonts as _fonts, i18n, retranslate
from ..core.i18n import N_, gettext as _
from ..core.settings import (DEFAULTS, COLOR_THEMES, color_theme, theme_css, with_user_theme, FAVICON_MAX_BYTES, FAVICON_TYPES, LOGO_MAX_BYTES, LOGO_TYPES, brand_colors, identity,
                             identity_mutator, load_settings, logo_check, logo_path)
from ..core.atomicwrite import rewrite
from ..core.filelock import locked
from ..core.yamledit import edit_inventory
from ..core.utils import csv_row, yaml_load
from . import aiclient, aifiles, aijobs, aireports, aisaved, cronblock, envfile
from .aistore import OWN as AI_OWN, PROVIDERS as AI_PROVIDERS, SYSTEM as AI_SYSTEM, AIStore, AIStoreError
from .auth import ROLES, Throttle, UserError, UserStore
from .jobs import JobManager
from .safeurl import local_path, same_origin

REPORT_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,200}\.(html|json|pdf|txt)$")
PROFILE_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,31}$")
DEVICE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{0,63}$")
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-:]{0,252}$")
FIELD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-/]{0,63}$")
PANEL_CSP = ("default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; "
             "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
# relatórios servidos pelo painel: scripts inline só os dos modelos do toolkit (por SHA-256), nunca 'unsafe-inline'
from .report_csp import allowed as allowed_scripts, script_hash, script_src as _report_scripts  # noqa: E402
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


APP_JS = """
/* tela de login: a conversa com a IA da sessão anterior não fica nesta aba */
if (document.querySelector('main input[name=user][autocomplete=username]')) {
  try { Object.keys(sessionStorage).forEach(function (k) { if (k.indexOf('noc-chat:') === 0) { sessionStorage.removeItem(k); } }); } catch (e) { /* bloqueado */ }
}
document.addEventListener('submit', function (e) {
  var m = e.target.getAttribute('data-confirm');
  if (m && !window.confirm(m)) { e.preventDefault(); }
});
document.addEventListener('change', function (e) {
  if (e.target.id === 'sel-all') {
    document.querySelectorAll('input[name=sel]').forEach(function (c) { c.checked = e.target.checked; });
  }
});
/* seletor de tags: lista com checkbox ligada ao campo de texto (tags separadas por vírgula) */
function nocTags(box) {
  var inp = box.querySelector('input[data-tagpick]');
  return inp.value.split(/[,;]+/).map(function (t) { return t.trim(); }).filter(Boolean);
}
function nocTagSync(box) {
  var cur = nocTags(box).map(function (t) { return t.toLowerCase(); });
  var n = 0;
  box.querySelectorAll('.tagdd-list input[type=checkbox]').forEach(function (c) {
    c.checked = cur.indexOf(c.value.toLowerCase()) >= 0; if (c.checked) { n++; }
  });
  var cnt = box.querySelector('.tagdd-n'); if (cnt) { cnt.textContent = n ? ' · ' + n : ''; }
}
document.addEventListener('change', function (e) {
  var box = e.target.closest && e.target.closest('.tagpick');
  if (!box || !e.target.matches('.tagdd-list input[type=checkbox]')) { return; }
  var inp = box.querySelector('input[data-tagpick]'), v = e.target.value;
  var cur = nocTags(box).filter(function (t) { return t.toLowerCase() !== v.toLowerCase(); });
  if (e.target.checked) { cur.push(v); }
  inp.value = cur.join(', ');
  nocTagSync(box);
});
document.addEventListener('input', function (e) {
  var box = e.target.closest && e.target.closest('.tagpick');
  if (!box) { return; }
  if (e.target.matches('input[data-tagpick]')) { nocTagSync(box); }
  if (e.target.matches('.tagdd-q')) {
    var q = e.target.value.trim().toLowerCase();
    box.querySelectorAll('.tagdd-list label').forEach(function (l) {
      l.style.display = !q || l.textContent.toLowerCase().indexOf(q) >= 0 ? '' : 'none';
    });
  }
});
document.addEventListener('click', function (e) {
  var b = e.target.closest && e.target.closest('.tagdd-clear');
  if (b) { var box = b.closest('.tagpick'); box.querySelector('input[data-tagpick]').value = ''; nocTagSync(box); return; }
  document.querySelectorAll('.tagpick details[open]').forEach(function (d) {   /* clique fora fecha a lista */
    if (!d.contains(e.target)) { d.removeAttribute('open'); }
  });
});
document.querySelectorAll('.tagpick').forEach(nocTagSync);
/* totais do painel: tags marcadas, OU/E só com mais de uma, busca nas tags */
function nocTotSync(f) {
  var n = f.querySelectorAll('.tot-tags input:checked').length, op = f.querySelector('.tot-op');
  if (op) { op.hidden = n < 2; }
  f.querySelectorAll('.tot-tag').forEach(function (l) { l.classList.toggle('on', l.querySelector('input').checked); });
}
document.addEventListener('change', function (e) {
  var f = e.target.closest && e.target.closest('#totfilter');
  if (f && e.target.matches('.tot-tags input')) { nocTotSync(f); }
  if (e.target.matches && e.target.matches('.seg input')) {
    e.target.closest('.segs').querySelectorAll('.seg').forEach(function (l) { l.classList.toggle('on', l.querySelector('input').checked); });
  }
});
document.addEventListener('input', function (e) {
  if (!e.target.matches || !e.target.matches('.tot-q')) { return; }
  var q = e.target.value.trim().toLowerCase();
  document.querySelectorAll('#totfilter .tot-tag').forEach(function (l) {
    l.style.display = !q || l.textContent.toLowerCase().indexOf(q) >= 0 ? '' : 'none';
  });
});
/* seleção múltipla com checkbox (Relatórios): resumo, busca, limpar, OU/E com 2+ tags */
function nocMselSync(d) {
  var n = d.querySelectorAll('.msel-list input:checked').length, sum = d.querySelector('.msel-sum');
  if (sum) { sum.textContent = n ? n + _t(' selecionado(s)') : sum.getAttribute('data-all'); }
  d.classList.toggle('has', n > 0);
  var f = d.closest('form'), op = f && f.querySelector('.rep-op');
  if (op) { op.hidden = f.querySelectorAll('input[name=t]:checked').length < 2; }
}
document.querySelectorAll('.msel').forEach(nocMselSync);
document.addEventListener('change', function (e) {
  var d = e.target.closest && e.target.closest('.msel');
  if (d) { nocMselSync(d); }
});
document.addEventListener('input', function (e) {
  if (!e.target.matches || !e.target.matches('.msel-q')) { return; }
  var q = e.target.value.trim().toLowerCase();
  e.target.closest('.msel').querySelectorAll('.msel-o').forEach(function (l) {
    l.style.display = !q || l.textContent.toLowerCase().indexOf(q) >= 0 ? '' : 'none';
  });
});
document.addEventListener('click', function (e) {
  var c = e.target.closest && e.target.closest('.msel-clear');
  if (c) { var d = c.closest('.msel'); d.querySelectorAll('.msel-list input').forEach(function (i) { i.checked = false; }); nocMselSync(d); return; }
  document.querySelectorAll('.msel[open]').forEach(function (d) { if (!d.contains(e.target)) { d.open = false; } });
});
document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') { document.querySelectorAll('.msel[open]').forEach(function (d) { d.open = false; }); }
});
/* temas de cores: prévia ao vivo ao clicar (desliga o tema gravado e aplica o escolhido; gravar mantém) */
document.addEventListener('change', function (e) {
  var box = e.target.closest && e.target.closest('[data-themes]');
  if (!box || e.target.type !== 'radio') { return; }
  box.querySelectorAll('.theme-opt').forEach(function (l) { l.classList.toggle('on', l.querySelector('input').checked); });
  var pv = box.getAttribute('data-preview'), link = box.parentNode.querySelector('.theme-preview-link');
  if (pv && link) { link.href = pv + '?tema=' + encodeURIComponent(e.target.value || 'padrao'); }
  if (!box.hasAttribute('data-live-theme')) { return; }
  var org = document.getElementById('theme-org'), live = document.getElementById('theme-live');
  if (org) { org.media = 'not all'; }
  if (!live) { live = document.createElement('style'); live.id = 'theme-live'; document.head.appendChild(live); }
  live.textContent = e.target.getAttribute('data-css') || '';
  var note = box.parentNode.querySelector('.live-note'); if (note) { note.hidden = false; }
});
document.addEventListener('change', function (e) {
  if (e.target.id !== 'rep-per') { return; }
  var d = document.querySelector('.rep-datas'); if (d) { d.hidden = e.target.value !== 'datas'; }
});
/* equipamentos em lote: "Vincular jump host" troca o campo de tag/perfil pela lista de jump hosts */
document.addEventListener('change', function (e) {
  if (!e.target.matches || !e.target.matches('select[name=action]')) { return; }
  var f = e.target.closest('form'), j = f && f.querySelector('.bulk-jump'), v = f && f.querySelector('.bulk-val');
  if (j && v) { j.hidden = e.target.value !== 'set_jump'; v.hidden = e.target.value === 'set_jump' || e.target.value === 'delete'; }
});
/* novo perfil de credencial: campos de senha só com "Senha" */
function nocCredAuth(f) { var a = f.querySelector('select[name=auth]'), pw = f.querySelector('.cred-pw');
  if (a && pw) { pw.hidden = a.value !== 'senha'; pw.querySelectorAll('input').forEach(function (i) { i.required = a.value === 'senha'; }); } }
document.querySelectorAll('form[data-credform]').forEach(nocCredAuth);
document.addEventListener('change', function (e) { var f = e.target.closest && e.target.closest('form[data-credform]'); if (f) { nocCredAuth(f); } });
/* totais em cálculo (1ª leitura dos relatórios): recarrega até terminar */
if (document.getElementById('tot-warming') || document.querySelector('[data-warm-running]')) { setTimeout(function () { location.reload(); }, 3000); }
/* menu em telas estreitas */
document.addEventListener('click', function (e) {
  var b = e.target.closest && e.target.closest('.navtoggle');
  if (!b) { return; }
  var h = b.closest('header.top'), open = !h.classList.contains('open');
  h.classList.toggle('open', open);
  b.setAttribute('aria-expanded', open ? 'true' : 'false');
  b.querySelector('.lb').textContent = open ? _t('Fechar') : _t('Menu');
});
// Backup → servidor externo: mostra só os campos do protocolo escolhido
(function () {
  var sel = document.getElementById('bk-proto');
  if (!sel) { return; }
  function upd() {
    document.querySelectorAll('.bkp[data-proto]').forEach(function (el) {
      el.hidden = el.getAttribute('data-proto').split(' ').indexOf(sel.value) < 0;
    });
  }
  sel.addEventListener('change', upd);
  upd();
})();
// "?" de ajuda: vai para o lado do título da tela
(function () {
  var q = document.querySelector('main > .helpq'), h = document.querySelector('main h1');
  if (q && h) { h.appendChild(q); }
})();
// busca no manual: esconde as seções que não têm todas as palavras e marca as ocorrências
(function () {
  var inp = document.getElementById('manq');
  if (!inp) { return; }
  var secs = Array.prototype.slice.call(document.querySelectorAll('.manual .msec'));
  var info = document.getElementById('manqinfo');
  function norm(t) { return t.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, ''); }
  function unmark(root) {
    root.querySelectorAll('mark.mq').forEach(function (m) {
      var t = document.createTextNode(m.textContent); m.parentNode.replaceChild(t, m);
    });
    root.normalize();
  }
  function mark(root, words) {
    var walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null), nodes = [], n;
    while ((n = walk.nextNode())) { if (n.nodeValue.trim()) { nodes.push(n); } }
    nodes.forEach(function (node) {
      var txt = node.nodeValue, low = norm(txt), hits = [];
      words.forEach(function (w) {
        var i = low.indexOf(w);
        while (i >= 0) { hits.push([i, i + w.length]); i = low.indexOf(w, i + w.length); }
      });
      if (!hits.length) { return; }
      hits.sort(function (a, b) { return a[0] - b[0]; });
      var frag = document.createDocumentFragment(), pos = 0;
      hits.forEach(function (h) {
        if (h[0] < pos) { return; }
        frag.appendChild(document.createTextNode(txt.slice(pos, h[0])));
        var m = document.createElement('mark'); m.className = 'mq'; m.textContent = txt.slice(h[0], h[1]);
        frag.appendChild(m); pos = h[1];
      });
      frag.appendChild(document.createTextNode(txt.slice(pos)));
      node.parentNode.replaceChild(frag, node);
    });
  }
  function run() {
    var words = norm(inp.value).split(/\\s+/).filter(function (w) { return w.length > 1; }), shown = 0;
    secs.forEach(function (s) {
      unmark(s);
      var ok = !words.length || (s.id !== 'sumario-sec' && words.every(function (w) { return norm(s.textContent).indexOf(w) >= 0; }));
      s.hidden = !ok;
      if (ok && words.length) { mark(s, words); shown++; }
    });
    if (info) { info.textContent = words.length ? (shown ? shown + _t(' seção(ões) com o termo') : _t('nada encontrado')) : ''; }
  }
  inp.addEventListener('input', run);
  inp.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { inp.value = ''; run(); }
    if (e.key === 'Enter') { e.preventDefault(); var m = document.querySelector('.manual mark.mq'); if (m) { m.scrollIntoView({block: 'center'}); } }
  });
  if (inp.value) { run(); }
})();
document.addEventListener('change', function (e) {
  var n = e.target.getAttribute && e.target.getAttribute('data-checkall');
  if (!n) { return; }
  var f = e.target.form || document;
  f.querySelectorAll('input[type=checkbox][name="' + n + '"]').forEach(function (c) { c.checked = e.target.checked; });
});

/* tela Rede: trocar de célula, tratar e coletar sem sair da matriz */
(function () {
  var box = document.getElementById('net-side'), net = document.querySelector('.net');
  if (!box || !net) { return; }
  var H = {'X-Requested-With': 'fetch', 'Accept': 'application/json'};
  function cell(dev, col) {
    return Array.prototype.filter.call(net.querySelectorAll('.mx a.cell'), function (a) {
      return a.getAttribute('data-dev') === dev && a.getAttribute('data-c').split(' ').indexOf(col) >= 0;
    })[0];
  }
  function sync() {
    var d = box.querySelector('.nd-h'); if (!d) { return; }
    net.querySelectorAll('.mx a.cell[aria-current]').forEach(function (a) { a.removeAttribute('aria-current'); });
    var c = cell(d.getAttribute('data-dev'), d.getAttribute('data-c')); if (!c) { return; }
    c.setAttribute('aria-current', 'true');
    c.classList.toggle('treated', d.getAttribute('data-treated') === '1');
  }
  function fail(form, msg) {
    var e = form.querySelector('.nd-err');
    if (!e) { e = document.createElement('p'); e.className = 'nd-err'; e.setAttribute('role', 'alert'); form.appendChild(e); }
    e.textContent = msg;
  }
  function load(href, push, focus) {
    return fetch(box.getAttribute('data-src') + new URL(href, location.href).search, {credentials: 'same-origin'})
      .then(function (r) { if (!r.ok || r.redirected) { throw new Error(r.status); } return r.text(); })
      .then(function (t) {
        box.innerHTML = t; box.scrollTop = 0; sync();
        if (push) { history.replaceState(null, '', href.split('#')[0]); }
        if (focus) { var h = box.querySelector('h2'); if (h) { h.focus({preventScroll: true}); }
          if (box.getBoundingClientRect().top > window.innerHeight * 0.6 || window.innerWidth <= 1100) { box.scrollIntoView(); } }
      }).catch(function () { location.href = href; });
  }
  function here() { var d = box.querySelector('.nd-h'); return d.getAttribute('data-href'); }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('.mx a.cell, .nd-cols a.cell');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) { return; }
    e.preventDefault(); load(a.href, true, true);
  });
  function send(form) {
    return fetch(form.getAttribute('action'), {method: 'POST', credentials: 'same-origin', headers: H, body: new URLSearchParams(new FormData(form))})
      .then(function (r) { return r.json().catch(function () { return {ok: false, error: 'HTTP ' + r.status}; }); });
  }
  function watch(job, url, log) {
    var t0 = Date.now();
    job.hidden = false;
    (function tick() {
      fetch(url, {credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (s) {
        if (!document.contains(job)) { return; }
        if (s.running) {
          job.querySelector('.st').textContent = _t('Coletando há ') + Math.round((Date.now() - t0) / 1000) + ' s';
          job.querySelector('.ln').textContent = s.last; setTimeout(tick, 2000); return;
        }
        if (s.failed) {
          job.querySelector('.st').textContent = _t('A coleta não terminou'); job.querySelector('.ln').textContent = s.last; return;
        }
        location.href = here().split('#')[0]; if (location.href === here()) { location.reload(); }
      }).catch(function () { setTimeout(tick, 5000); });
    })();
    job.querySelector('a').href = log;
  }
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!box.contains(f) || !f.hasAttribute('data-net')) { return; }
    e.preventDefault();
    var b = f.querySelector('button'); b.disabled = true;
    send(f).then(function (r) {
      b.disabled = false;
      if (!r.ok) { fail(f, r.error || _t('não foi possível salvar')); return; }
      if (r.state) { b.disabled = true; watch(box.querySelector('.nd-job'), r.state, r.log); return; }
      load(here(), false, true);
    }, function () { b.disabled = false; fail(f, _t('sem conexão com o painel')); });
  });
  var q = document.getElementById('net-q'), only = document.getElementById('net-only'), none = document.getElementById('net-none');
  /* igual a Relatórios: "#tag" só a tag exata; texto livre procura em nome, site e tags */
  function hit(tr, t) {
    if (!t || t === '#') { return true; }
    var tags = (tr.getAttribute('data-tags') || '').split(',');
    if (t.charAt(0) === '#') { return tags.indexOf(t.slice(1)) >= 0; }
    return tr.getAttribute('data-q').indexOf(t) >= 0 || tags.some(function (x) { return x.indexOf(t) >= 0; });
  }
  function filter() {
    var t = q.value.trim().toLowerCase(), n = 0;
    net.querySelectorAll('.mx tbody tr').forEach(function (tr) {
      tr.hidden = !hit(tr, t) || (only.checked && !tr.hasAttribute('data-bad'));
      if (!tr.hidden) { n++; }
    });
    net.querySelectorAll('.net-l section').forEach(function (s) { s.hidden = !s.querySelector('tbody tr:not([hidden])'); });
    none.hidden = n > 0;
  }
  if (q) { q.form.hidden = false; q.addEventListener('input', filter); only.addEventListener('change', filter);
           q.form.addEventListener('submit', function (e) { e.preventDefault(); }); filter(); }
})();
"""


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


def create_app(root: Path, settings_path: Path, inventory_path: Path, schedule_path: Path | None = None,
               global_args: list[str] | None = None) -> Flask:
    root = root.resolve()
    settings_path = settings_path if settings_path.is_absolute() else root / settings_path
    inventory_path = inventory_path if inventory_path.is_absolute() else root / inventory_path
    schedule_path = schedule_path or root / "config" / "schedule.yaml"
    boot = load_settings(settings_path)
    gen = boot["general"]
    web_cfg = boot.get("web") or {}

    def rel(p: str) -> Path:
        q = Path(str(p)).expanduser()
        return q if q.is_absolute() else root / q

    state_dir = rel(gen.get("state_dir", "state"))
    from .. import __version__ as _cur_version
    from .update_check import UpdateChecker
    updater = UpdateChecker(root, state_dir / "update_check.json", _cur_version)
    log_dir = rel(gen.get("log_dir", "logs"))
    env_path = root / ".env"
    if envfile.needs_repair(env_path):                # formato de versão anterior (ver envfile._repair)
        try:
            envfile.set_var(env_path, None, None)
            logging.getLogger("noc_toolkit.web").warning(".env: senha terminada em barra invertida regravada no formato certo")
        except OSError as exc:
            logging.getLogger("noc_toolkit.web").warning(".env com senha gravada no formato errado, e não consegui regravar: %s", exc)

    from ..core import audit as _audit_mod
    _audit_mod.configure(_s0 if (_s0 := _try_settings(settings_path)) else None)
    app = Flask(__name__, template_folder=str(Path(__file__).with_name("templates")), static_folder=None)
    from .sessionkey import SessionKeys
    skeys = SessionKeys(state_dir, float(web_cfg.get("session_key_rotation_days", 30) or 0),
                        float(web_cfg.get("session_hours", 8)))
    skeys.apply(app)                  # chave atual + a anterior (aceita até session_hours depois da troca)
    cs = str(web_cfg.get("cookie_secure", "auto")).strip().lower()
    cookie_mode = "always" if cs in ("true", "1", "yes", "sim") else "never" if cs in ("false", "0", "no", "nao", "não") \
        else "auto"
    from flask.sessions import SecureCookieSessionInterface

    class _Sessions(SecureCookieSessionInterface):
        def get_cookie_secure(self, app_: Flask) -> bool:     # auto: Secure quando o acesso chegou por HTTPS
            return cookie_mode == "always" or (cookie_mode == "auto" and request.is_secure)

        def get_cookie_name(self, app_: Flask) -> str:
            # Nome próprio no HTTPS: o navegador não deixa uma página HTTP trocar um cookie Secure de mesmo nome,
            # e quem entrou por HTTPS não conseguiria mais entrar por HTTP no mesmo endereço.
            name = str(app_.config["SESSION_COOKIE_NAME"])
            return name + "_https" if cookie_mode == "auto" and request.is_secure else name
    app.session_interface = _Sessions()
    app.config.update(
        SESSION_COOKIE_NAME="noc_session", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_SECURE=cookie_mode == "always",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=float(web_cfg.get("session_hours", 8))),
        MAX_CONTENT_LENGTH=1024 * 1024 * 1024,        # 1 GB: só a restauração de backup; o resto é limitado a 2 MB
    )
    if web_cfg.get("behind_proxy", True):
        from werkzeug.middleware.proxy_fix import ProxyFix
        from .clientip import ClientIP
        # IP do cliente: X-Forwarded-For ou X-Real-IP, só vindos do nginx (loopback/web.trusted_proxies)
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)  # type: ignore[method-assign]
        app.wsgi_app = ClientIP(app.wsgi_app, web_cfg.get("trusted_proxies") or [],  # type: ignore[method-assign]
                                int(web_cfg.get("proxy_hops", 1) or 1))

    users = UserStore(state_dir / "web_users.json")
    require_2fa_admin = bool(web_cfg.get("require_2fa_admin", False))
    PENDING_TTL = 300
    ai_store = AIStore(state_dir)

    def need_enroll(u: dict[str, Any]) -> bool:
        """Precisa cadastrar o aplicativo: 2FA ligado para o usuário (Usuários → Ativar 2FA) ou, com
        web.require_2fa_admin, todo acesso total."""
        if u.get("totp_enabled"):
            return False
        return bool(u.get("mfa_required")) or (require_2fa_admin and u.get("role") == "admin") or \
            bool(u.get("groups") and users.mfa_groups(u))
    throttle = Throttle(state_dir / "web_throttle.json")   # erros de login/confirmação: valem após reiniciar
    from .sessions import SessionRegistry
    sessions_reg = SessionRegistry(state_dir, float(web_cfg.get("session_hours", 8)) * 3600)
    from .ratelimit import RateLimiter
    limiter = RateLimiter(web_cfg.get("rate_limit") or {})
    _rl_state: dict[str, Any] = {"cfg": repr(web_cfg.get("rate_limit") or {})}

    def _rate_limit() -> Response | None:
        """Limite de pedidos por endpoint (web.rate_limit; mudanças no settings.yaml valem sem reiniciar)."""
        try:
            cur = (settings().get("web") or {}).get("rate_limit") or {}
            if repr(cur) != _rl_state["cfg"]:
                _rl_state["cfg"] = repr(cur)
                for p in limiter.configure(cur):
                    logging.getLogger("noc_toolkit.web").warning("%s", p)
        except Exception:  # noqa: BLE001 — settings quebrado: segue com os limites carregados
            pass
        ep = request.endpoint
        who = f"u:{session['user']}" if session.get("user") and ep not in ("login", "mfa") \
            else f"ip:{request.remote_addr or '?'}"
        ok, wait, rule = limiter.hit(ep, request.method, who)
        if ok:
            return None
        key = f"{rule}|{who}"
        if _rl_state.get(key, 0) < time.time():                 # uma linha de auditoria por janela, não por pedido
            _rl_state[key] = time.time() + wait
            audit("limite-requisicoes", ep or "", who=session.get("user") or f"ip {request.remote_addr}",
                  regra=rule, metodo=request.method)
        msg = _("muitos pedidos para esta função ({rule}): tente de novo em {wait} s", rule=rule, wait=wait)
        wants_json = "application/json" in request.headers.get("Accept", "") or \
            (ep or "").startswith("marks_") or request.path.endswith((".json", ".csv"))
        if wants_json:
            resp = Response(json.dumps({"ok": False, "error": msg}, ensure_ascii=False), status=429,
                            mimetype="application/json")
        else:
            resp = Response(render_template("error.html", code=429, msg=msg), status=429)
        resp.headers["Retry-After"] = str(wait)
        return resp

    def _start_session(name: str) -> str:
        return sessions_reg.new(name, request.remote_addr or "", request.headers.get("User-Agent", ""))
    from .firewall import (MANUAL_CHOICES, Firewall, FirewallError, human, parse_policy, policy_text,
                           server_status, stage_label)
    from .geo import SOURCE_V4 as GEO_V4
    from .geo import SOURCE_V6 as GEO_V6
    from .geo import LOOKUP_SOURCE as GEO_LOOKUP
    from .geo import CountryLookup, GeoAllow, GeoError
    from .geo import update as geo_update
    from .geo import record_run as geo_record_run
    from .geo import runs_status as geo_runs_status
    from .geo import update_lookup as geo_update_lookup
    _polc: dict[str, Any] = {}

    def fw_policy_full() -> tuple[dict[str, Any], list[str]]:
        """Política do settings.yaml, relida quando o arquivo muda (vale sem reiniciar)."""
        try:
            mt = settings_path.stat().st_mtime_ns
        except OSError:
            mt = 0
        if _polc.get("mt") != mt:
            pol, warns = parse_policy((settings().get("web") or {}).get("firewall"))
            _polc.update(mt=mt, pol=pol, warns=warns)
            try:
                fw.sync_geo(pol)
            except OSError:
                pass
        return _polc["pol"], _polc["warns"]

    def fw_policy() -> dict[str, Any]:
        return fw_policy_full()[0]
    fw = Firewall(state_dir / "web_firewall.json", fw_policy, ban_log=log_dir / "web-firewall.log")
    geo = GeoAllow(state_dir / "geoip")
    geo_cc = CountryLookup(state_dir / "geoip")

    def fw_summary() -> dict[str, Any]:
        """Resumo do firewall com o país de cada IP (quando a base de países existe)."""
        s = fw.summary()
        for r in s["recent"]:
            r["cc"] = geo_cc.country(r["ip"])
        for b in s["blocks"]:
            b["cc"] = geo_cc.country(b["key"]) if "/" not in b["key"] else None
        return s
    base_args = list(global_args or [])
    jobs = JobManager(root, state_dir / "web_jobs", base_args)
    app.extensions["noc"] = {"users": users, "jobs": jobs, "root": root, "firewall": fw, "updater": updater, "throttle": throttle}

    # ------------------------------------------------------------------ utilidades
    _file_cache: dict[str, tuple[Any, Any]] = {}

    def _cached(kind: str, path: Path, loader: Callable[[], Any]) -> Any:
        """Lê de novo só quando o arquivo muda (mtime/tamanho); devolve uma cópia (quem chama pode alterar)."""
        try:
            st = path.stat()
            sig: Any = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        hit = _file_cache.get(kind)
        if hit is None or hit[0] != sig or sig is None:
            val = loader()                       # exceções sobem como antes (nada fica em cache)
            _file_cache[kind] = (sig, val)
            hit = _file_cache[kind]
        return copy.deepcopy(hit[1])

    def settings() -> dict[str, Any]:
        return _cached("settings", settings_path, lambda: load_settings(settings_path))

    def reports_dir() -> Path:
        return rel(settings()["general"].get("output_dir", "reports"))

    def _kh() -> Path:
        from ..core.hostkeys import target_file
        return target_file(settings()["ssh"])

    def start_hostkeys(names: list[str] | None, reason: str) -> str | None:
        """Busca as host keys (grava as novas, alerta as trocadas) numa tarefa de fundo; None = desligado/sem vaga."""
        if not settings()["ssh"].get("auto_hostkeys", True) and reason != "manual":
            return None
        args = ["hostkeys", "scan"]
        for n in names or []:
            args += ["-d", n]
        label = (_("Host keys SSH ({reason}, {n} equipamento(s))", reason=reason, n=len(names)) if names
                 else _("Host keys SSH ({reason}, todos)", reason=reason))
        try:
            return jobs.start(args, g.user["name"], label)
        except RuntimeError as exc:
            flash(_("Verificação de host keys não iniciada: {exc}. Rode depois em Host keys.", exc=exc), "error")
            return None

    def _fw_fail(ip: str, name: str, kind: str) -> bool:
        """Conta a falha no firewall; True quando ela bloqueou o IP agora (auditado)."""
        blk = fw.fail(ip, name, kind)
        if blk:
            audit("firewall-bloqueio", ip, who=name, tempo=blk["label"], estagio=blk["stage"],
                  ate=datetime.fromtimestamp(blk["until"]).isoformat(timespec="seconds"),
                  servidor=fw.policy["server"]["method"] if blk["server"] else "não")
        return bool(blk)

    def reauth(password: str, code: str | None = None) -> bool:
        """Confirmação de senha (e código 2FA) de quem já está logado: trocar senha, backup, host key, desligar 2FA.

        Mesmo limite do login (5 erros por usuário + IP em 15 min; 50 do usuário somando todos os IPs): sem isso, quem
        tivesse um cookie de sessão copiado poderia testar senhas à vontade. No 5º erro a sessão é encerrada (o
        cookie deixa de valer) e o registro vai para a auditoria; enquanto durar o bloqueio, a confirmação é recusada
        com 429, sem testar a senha."""
        from .auth import USER_MAX_FAILS
        name = g.user["name"]
        key, gkey = f"re:{name}|{request.remote_addr or '?'}", f"reg:{name}"
        wait = throttle.locked(key) or throttle.locked(gkey, limit=USER_MAX_FAILS)
        if wait:
            abort(429, _("muitas confirmações de senha erradas: tente de novo em {wait} min", wait=wait // 60 + 1))
        if users.verify(name, password or "") and (code is None or users.totp_check(name, code or "")):
            throttle.ok(key)
            return True
        throttle.fail(key, gkey)
        audit("reautenticacao-falhou", name, endpoint=request.endpoint or "")
        if throttle.locked(key) or throttle.locked(gkey, limit=USER_MAX_FAILS):
            audit("reautenticacao-bloqueada", name, endpoint=request.endpoint or "")
            sessions_reg.drop(session.get("sid"))
            session.clear()
            flash(_("Muitas confirmações de senha erradas: a sessão foi encerrada por segurança. Entre de novo daqui a 15 minutos."), "error")
            abort(redirect(url_for("login")))
        return False

    def audit(action: str, target: str = "", who: str | None = None, **extra: Any) -> None:
        """who: nome tentado no login/2FA que falhou — sem logar ninguém (g.user fica vazio)."""
        from ..core import audit as _audit
        _audit.write(log_dir, who or (getattr(g, "user", None) or {}).get("name"), request.remote_addr, action,
                     target, **extra)

    def devices_safe() -> tuple[list[Any], str | None]:
        try:
            return _cached("inventory", inventory_path, lambda: load_inventory(inventory_path)), None
        except InventoryError as exc:
            return [], str(exc)

    def yaml_edit(path: Path, mutate: Callable[[Any], Any], validate: Callable[[Path], Any] | None,
                  pre_text: Callable[[str], str] | None = None) -> Any:
        """Prévia → valida uma cópia → grava (com backup, mantendo dono e ACL). Erro de validação não grava nada.

        Tudo sob a mesma trava entre processos: o que foi validado é o que é gravado."""
        with locked(path):
            return _yaml_edit(path, mutate, validate, pre_text)

    def _yaml_edit(path: Path, mutate: Callable[[Any], Any], validate: Callable[[Path], Any] | None,
                   pre_text: Callable[[str], str] | None) -> Any:
        result, _unused, text = edit_inventory(path, mutate, dry_run=True, pre_text=pre_text)
        g._last_backup = None
        if validate is not None:
            fd, tmp = tempfile.mkstemp(prefix=".web-check-", suffix=".yaml", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                validate(Path(tmp))
            finally:
                os.unlink(tmp)
        _unused, bak, _unused = edit_inventory(path, mutate, backup=True, pre_text=pre_text)
        g._last_backup = bak
        return result

    def inv_edit(mutate: Callable[[Any], Any]) -> Any:
        from ..core.inventory_import import ensure_inventory
        ensure_inventory(inventory_path)
        return yaml_edit(inventory_path, mutate, load_inventory)

    def settings_edit(mutate: Callable[[Any], Any], pre_text: Callable[[str], str] | None = None,
                      origin: str = "") -> Any:
        res = yaml_edit(settings_path, mutate, load_settings, pre_text)
        _backup_meta(getattr(g, "_last_backup", None), origin)
        return res

    def _bak_meta_path() -> Path:
        return state_dir / "settings_backups.json"

    def _backup_meta(bak: Path | None, origin: str = "") -> None:
        """Quem gerou cada settings.yaml.bak-… (a cópia é do arquivo ANTES dessa gravação)."""
        if bak is None:
            return
        try:
            with locked(_bak_meta_path()):
                _write_backup_meta(bak, origin)
        except OSError:
            pass

    def _write_backup_meta(bak: Path, origin: str) -> None:
        try:
            meta = json.loads(_bak_meta_path().read_text(encoding="utf-8")) if _bak_meta_path().exists() else {}
        except (OSError, ValueError):
            meta = {}
        meta[bak.name] = {"user": (getattr(g, "user", None) or {}).get("name", ""), "ip": request.remote_addr or "",
                          "origin": origin or (request.endpoint or ""), "path": request.path,
                          "when": datetime.now().isoformat(timespec="seconds")}
        if len(meta) > 400:
            for k in sorted(meta)[:-400]:
                meta.pop(k, None)
        tmp = _bak_meta_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _bak_meta_path())

    def raw_inventory() -> dict[str, Any]:
        import yaml
        try:
            return _cached("raw_inventory", inventory_path,
                           lambda: yaml_load(inventory_path.read_text(encoding="utf-8")) or {})
        except OSError:
            return {}

    def is_admin() -> bool:
        return bool(getattr(g, "user", None)) and g.user.get("role") == "admin"

    def perms() -> dict[str, str]:
        if not getattr(g, "user", None):
            return {}
        if "_perms" not in g:
            g._perms = users.permissions(g.user, PERM_MODULES)
        return g._perms

    def can_view(module: str) -> bool:
        m = PERM_ALIAS.get(module, module)
        p = perms()
        if m not in p:                                    # módulo fora da lista (ex.: "outro"): quem vê tudo
            return all(v != "nenhum" for v in p.values())
        return p[m] in ("ver", "executar")

    def can_exec(module: str) -> bool:
        return perms().get(PERM_ALIAS.get(module, module)) == "executar"

    # ------------------------------------------------------------------ sessão, CSRF, cabeçalhos
    @app.before_request
    def _auth():
        g.user = None
        try:
            if skeys.tick(app):
                audit("chave-sessao-rotacionada", "state/web_secret.key", who="sistema",
                      dias=web_cfg.get("session_key_rotation_days", 30))
        except OSError as exc:                     # state sem gravação: segue com a chave atual
            logging.getLogger("noc_toolkit.web").warning("rotação da chave de sessão falhou: %s", exc)
        i18n.configure(settings())
        i18n.set_lang(_pick_lang())
        res = _auth_inner()
        if g.get("user"):
            i18n.set_lang(_pick_lang())
        return res

    @app.teardown_request
    def _lang_reset(exc: BaseException | None = None) -> None:
        i18n.reset()       # o idioma do usuário não vaza para o que roda depois na mesma thread

    @app.get("/idioma/<lang>")
    def set_language(lang: str):
        """Troca de idioma pela tela de login (fica na sessão) ou, logado, grava na conta."""
        code = i18n.normalize(lang)
        if not code:
            abort(404)
        if (g.get("user") or {}).get("role"):
            try:
                users.set_pref(g.user["name"], "language", code)
            except UserError:
                abort(400)
        session["lang"] = code
        return redirect(local_path(request.args.get("next", ""), url_for("index")))

    def _auth_inner():
        if (request.content_length or 0) > 2 * 1024 * 1024 and request.path != "/backup":
            abort(413)
        if request.method in ("POST", "PUT", "PATCH") and request.content_length is None \
                and "chunked" in request.headers.get("Transfer-Encoding", "").lower() and request.path != "/backup":
            abort(411)              # corpo sem tamanho declarado escaparia do limite de 2 MB acima
        blk = fw.blocked(request.remote_addr or "")
        if blk and request.endpoint not in ("health", "favicon"):
            until = _("sem prazo (bloqueio manual)") if blk["until"] is None else \
                i18n.fmt_dt(datetime.fromtimestamp(blk["until"]))
            return _blocked_page(request.remote_addr or "?", until,
                                 human(blk["until"] - time.time()) if blk["until"] else "", blk["kind"] == "manual")
        ccs = fw_policy()["geo"]["countries"]
        if ccs and request.endpoint not in ("health", "favicon") and geo.allowed(request.remote_addr or "") is False \
                and not fw.whitelisted(request.remote_addr or ""):
            return _blocked_page(request.remote_addr or "?", "", "", False, countries=ccs)
        limited = _rate_limit()
        if limited is not None:
            return limited
        if request.endpoint in ("login", "app_js", "font", "health", "mfa", "favicon", "set_language"):
            if request.endpoint == "set_language":
                name = session.get("user")
                u = users.get(name) if name else None
                if u and u.get("rev") == session.get("rev") and (not u.get("totp_enabled") or session.get("mfa")) \
                        and sessions_reg.valid(session.get("sid"), name, request.remote_addr or ""):
                    g.user = u
                return None
            if request.method == "POST" and not _csrf_ok():
                # página de login aberta antes de reiniciar o serviço, ou o cookie não voltou: renova e explica
                session.clear()
                flash(_cookie_hint(), "error")
                return redirect(request.full_path if request.query_string else request.path)
            return None
        name = session.get("user")
        if name:
            u = users.get(name)
            if u and u.get("rev") == session.get("rev") and (not u.get("totp_enabled") or session.get("mfa")) \
                    and sessions_reg.valid(session.get("sid"), name, request.remote_addr or ""):
                g.user = u
        if request.endpoint == "backup_gate":              # consulta do nginx: só 204, 401 ou 403 (redirecionar viraria erro 500)
            return Response(status=401 if g.user is None else 204 if is_admin() and not need_enroll(g.user) else 403)
        if g.user is None:
            if session.get("pending") and request.method == "GET":   # senha certa, falta o código
                return redirect(url_for("mfa"))
            # tira só o login: o token do formulário (csrf) fica — senão um pedido paralelo do navegador
            # (ex.: /favicon.ico) troca o token e o login que está na tela falha
            for k in ("user", "rev", "mfa", "sid"):
                session.pop(k, None)
            if request.method == "GET":
                return redirect(url_for("login", next=request.full_path if request.query_string else request.path))
            abort(401)
        if request.method == "POST":
            _check_csrf()
        if need_enroll(g.user) and request.endpoint not in ("mfa_setup", "logout"):
            if request.method == "GET":
                return redirect(url_for("mfa_setup"))
            abort(403, _("ative o login em dois fatores antes de continuar"))
        return None

    def _csrf_ok() -> bool:
        tok = session.get("csrf")
        sent = request.form.get("csrf", "")
        return bool(tok) and hmac.compare_digest(str(tok), str(sent))

    def _cookie_hint() -> str:
        if app.config["SESSION_COOKIE_SECURE"] and request.scheme != "https":
            return (_("O navegador não guardou o cookie da sessão: web.cookie_secure está ligado e o acesso é por HTTP. Use HTTPS ou ponha web.cookie_secure: false no config/settings.yaml e reinicie o serviço."))
        if not request.cookies.get(app.session_interface.get_cookie_name(app)):
            return (_("Sessão renovada: entre de novo. Se repetir, o navegador está bloqueando o cookie deste endereço — libere cookies para ele."))
        return _("A página estava aberta havia muito tempo (ou o serviço reiniciou): entre de novo.")

    def _check_csrf() -> None:
        if not _csrf_ok():
            abort(400, _("sessão expirada ou formulário inválido — recarregue a página"))

    CACHEABLE = ("font", "favicon", "app_js", "chat_js", "marks_js")       # definem o próprio Cache-Control

    _js_cache: dict[tuple[str, str], tuple[bytes, str]] = {}

    def _js(endpoint: str, lang: str) -> tuple[bytes, str]:
        """(script no idioma, hash curto do conteúdo). Montado uma vez por idioma: só muda reiniciando o serviço."""
        hit = _js_cache.get((endpoint, lang))
        if hit is None:
            body = JS_SOURCES[endpoint](lang).encode("utf-8")
            hit = _js_cache[(endpoint, lang)] = (body, hashlib.sha256(body).hexdigest()[:12])
        return hit

    def js_url(endpoint: str) -> str:
        lang = i18n.get()
        return url_for(endpoint, l=lang, v=_js(endpoint, lang)[1])

    def _js_response(endpoint: str) -> Response:
        """Com o hash certo na URL, o navegador guarda por um ano; versão nova muda a URL."""
        body, tag = _js(endpoint, i18n.normalize(request.args.get("l")) or i18n.get())
        resp = Response(body, mimetype="application/javascript")
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable" if request.args.get("v") == tag else "no-cache"
        resp.set_etag(tag)
        return resp.make_conditional(request)

    app.jinja_env.globals["js_url"] = js_url

    @app.after_request
    def _headers(resp: Response) -> Response:
        resp.headers.setdefault("Content-Security-Policy", PANEL_CSP)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if resp.status_code != 200 or request.endpoint not in CACHEABLE:
            resp.headers["Cache-Control"] = "no-store"
        if request.is_secure and web_cfg.get("hsts", True):
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp

    # ------------------------------------------------------------------ paginação (20 / 50 / todos)
    PER_PAGE = ("20", "50", "todos")

    def paginate(items: list[Any], name: str = "") -> tuple[list[Any], dict[str, Any]]:
        """Página atual da lista + dados do paginador. Escolha de itens por página fica na sessão do usuário."""
        per = request.args.get("pp", "")
        if per in PER_PAGE:
            session["pp"] = per
        else:
            per = session.get("pp", "20") if session.get("pp") in PER_PAGE else "20"
        total = len(items)
        size = (total or 1) if per == "todos" else int(per)
        pages = max(1, -(-total // size))
        try:
            page = min(max(1, int(request.args.get("pg", "1"))), pages)
        except ValueError:
            page = 1
        start = (page - 1) * size
        chunk = items[start:start + size]
        return chunk, {"total": total, "page": page, "pages": pages, "per": per, "start": start + 1 if total else 0,
                       "end": start + len(chunk), "name": name}

    def page_url(**changes: Any) -> str:
        """URL da página atual com os mesmos filtros, trocando só o que for passado (pg, pp...)."""
        from urllib.parse import urlencode
        args = [(k, v) for k, v in request.args.items(multi=True) if k not in changes]
        for k, v in changes.items():
            if v not in (None, ""):
                args.append((k, str(v)))
        return request.path + ("?" + urlencode(args) if args else "")

    app.jinja_env.globals["page_url"] = page_url

    # ------------------------------------------------------------------ idiomas (core/i18n.py)
    app.jinja_env.globals.update(FONT_FACES=_fonts.FACES, font_css=_fonts.embedded_css)
    i18n.install_jinja(app.jinja_env)
    app.jinja_env.filters["crumbs"] = _crumbs

    def retr(value: Any, lang: str = "") -> str:
        """Texto gravado num relatório (no idioma ``lang``; sem ele, general.language) no idioma de quem está vendo."""
        return retranslate.text(str(value or ""), lang or i18n.default())

    app.jinja_env.filters["retr"] = retr

    def _pick_lang() -> str:
        """Idioma desta requisição: o do usuário (Minha conta) → o escolhido na tela de login → o do navegador →
        general.language."""
        u = g.get("user") or {}
        pref = (u.get("prefs") or {}).get("language", "") if u.get("role") else ""
        return (i18n.normalize(pref) or i18n.normalize(session.get("lang"))
                or i18n.best_match(request.headers.get("Accept-Language")) or i18n.default())

    def _http_note() -> bool:
        """Aviso para administradores: painel acessado sem HTTPS (fora do próprio servidor)."""
        if request.is_secure or not (g.get("user") or {}).get("role") or not is_admin():
            return False
        if not (settings().get("web") or {}).get("http_notice", True):
            return False
        host = (request.host or "").rsplit(":", 1)[0].strip("[]")
        return host not in ("127.0.0.1", "localhost", "::1")

    def _bk_alarm() -> dict[str, Any] | None:
        """Alarme do teste de restauração (só para administradores)."""
        if not (g.get("user") or {}).get("role") or not is_admin():
            return None
        try:
            from ..core import backup_verify as _bver
            return _bver.alarm(state_dir)
        except Exception:  # noqa: BLE001
            return None

    @app.context_processor
    def _ctx() -> dict[str, Any]:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        try:
            ident = identity(settings(), with_logo=True)
            ident = with_user_theme(ident, ((g.get("user") or {}).get("prefs") or {}).get("color_theme", ""))
        except Exception:  # noqa: BLE001 — o painel abre mesmo com o settings.yaml quebrado
            ident = {"header": "NOC Automation Toolkit", "logo": "", "favicon": "", "organization": ""}
        from .. import __version__
        try:
            from ..core.hostkeys import alerts as _hk_alerts
            hk_alerts = len(_hk_alerts(state_dir)) if (g.get("user") or {}).get("role") else 0
        except Exception:  # noqa: BLE001
            hk_alerts = 0
        try:
            auth_fails = len(_authfails().load()) if (g.get("user") or {}).get("role") else 0
        except Exception:  # noqa: BLE001
            auth_fails = 0
        me = g.get("user") if (g.get("user") or {}).get("role") else None    # só usuário que entrou de fato
        # chat com IA: só para quem tem uma IA que possa usar; {"reports": bool, "history": bool}
        ai_chat = ai_store.status(me) if me and not need_enroll(me) else None
        if ai_chat:
            ai_chat["history"] = ai_chat["history"] and can_view("executivo")
        ai_tab = hashlib.sha256(f"chat:{session.get('sid')}".encode()).hexdigest()[:16] if ai_chat else ""
        upd = None
        if is_admin() and (settings().get("web") or {}).get("update_check", True) is not False:
            try:
                upd = updater.status()
            except Exception:  # noqa: BLE001
                upd = None
        from .clientip import PEER_KEY, SOURCE_KEY, is_loopback
        ip_warn = None
        if is_admin() and web_cfg.get("behind_proxy", True) and request.environ.get(SOURCE_KEY) == "direto" \
                and is_loopback(request.remote_addr or "") and request.environ.get(PEER_KEY) \
                and request.host.split(":")[0].strip("[]") not in ("127.0.0.1", "localhost", "::1"):
            # acesso direto na porta do painel (túnel SSH) não passa pelo nginx: aí 127.0.0.1 é o certo
            ip_warn = request.remote_addr
        from .manual import help_anchor as _help
        return {"help_anchor": _help(request.endpoint) if g.get("user") else None,
                "csrf": session["csrf"], "me": me, "is_admin": is_admin(), "ident": ident, "upd": upd,
                "ip_warn": ip_warn, "mfa_note": _mfa_note(me),
                "install_root": str(root), "ai_chat": ai_chat, "ai_tab": ai_tab,
                "hk_alerts": hk_alerts, "auth_fails": auth_fails, "bk_alarm": _bk_alarm(), "http_note": _http_note(),
                "REPORT_MODULES": i18n.lazy_dict(REPORT_MODULES), "STATUS_LABEL": i18n.lazy_dict(STATUS_LABEL),
                "FILTER_LABELS": i18n.lazy_dict(FILTER_LABELS),
                "require_2fa_admin": require_2fa_admin, "can_view": can_view, "can_exec": can_exec,
                "PERM_MODULES": PERM_MODULES,
                "version": __version__, "ROLES": i18n.lazy_dict(ROLES), "MODULE_LABELS": i18n.lazy_dict(MODULE_LABELS),
                "WEEKDAYS": [_(d) for d in WEEKDAYS]}

    def _mfa_note(me: dict[str, Any] | None) -> dict[str, Any] | None:
        """Aviso no topo: a própria conta sem 2FA (e, para acesso total, quantos usuários estão sem)."""
        if not me or not web_cfg.get("mfa_notice", True) or request.endpoint in ("mfa_setup", "mfa", "login"):
            return None
        mine = not me.get("totp_enabled")
        others = 0
        if is_admin():
            others = sum(1 for u in users.list() if not u.get("totp_enabled") and u["name"] != me.get("name"))
        if not mine and not others:
            return None
        return {"mine": mine, "others": others}

    def admin_required(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not is_admin():
                abort(403, _("somente usuários com acesso total"))
            return fn(*a, **kw)
        return wrapper

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(411)
    @app.errorhandler(413)
    @app.errorhandler(429)
    def _err(exc):
        code = getattr(exc, "code", 500)
        msg = getattr(exc, "description", "") or _("erro")
        if code == 413:
            msg = _("arquivo grande demais (limite 2 MB)")
        return render_template("error.html", code=code, msg=msg), code

    @app.get("/static/app.js")
    def app_js():
        return _js_response("app_js")

    @app.get("/static/chat.js")
    def chat_js():
        return _js_response("chat_js")

    @app.get("/static/fontes/<name>.woff2")
    def font(name: str):
        """Fontes da interface; também na tela de login."""
        data = _fonts.read(name)
        if data is None:
            abort(404)
        resp = Response(data, mimetype="font/woff2")
        resp.headers["Cache-Control"] = "public, max-age=2592000"
        return resp

    @app.get("/favicon.ico")
    def favicon():
        """O navegador pede o ícone sozinho, inclusive na tela de login."""
        try:
            logo = identity(settings(), with_logo=True).get("favicon", "")
        except Exception:  # noqa: BLE001
            logo = ""
        if logo.startswith("data:") and ";base64," in logo:
            import base64
            mime, b64 = logo[5:].split(";base64,", 1)
            resp = Response(base64.b64decode(b64), mimetype=mime)
            resp.headers["Cache-Control"] = "max-age=3600"
            if "svg" in mime:       # SVG aberto direto na mesma origem: nada de script, nem com o arquivo adulterado
                resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
            return resp
        return Response(status=204)

    @app.get("/health")
    def health():
        return {"ok": True}

    # ------------------------------------------------------------------ login
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        first = not users.list()
        if request.method == "POST" and not first:
            name = request.form.get("user", "").strip().lower()[:64]
            pw = request.form.get("password", "")
            ip = request.remote_addr or "?"
            from .auth import USER_MAX_FAILS
            # trava por usuário + IP (5 erros): quem erra de outro IP não trava o usuário legítimo; o usuário
            # inteiro só trava com muitas falhas somadas de todos os IPs (ataque distribuído)
            wait = throttle.locked(f"u:{name}|{ip}") or throttle.locked(f"ug:{name}", limit=USER_MAX_FAILS)
            if wait:
                flash(_("Muitas tentativas. Tente de novo em {wait} min.", wait=wait // 60 + 1), "error")
                return render_template("login.html", first=first), 429
            u = users.verify(name, pw)
            if not u:
                throttle.fail(f"u:{name}|{ip}", f"ug:{name}")
                audit("login-falhou", name, who=name)
                if _fw_fail(ip, name, "senha"):
                    return redirect(url_for("login"))
                flash(_("Usuário ou senha inválidos."), "error")
                return render_template("login.html", first=first), 401
            throttle.ok(f"u:{name}|{ip}")
            nxt = local_path(request.args.get("next", ""), url_for("index"))
            session.clear()
            session.permanent = True
            if u["totp_enabled"]:                    # senha certa: falta o código do aplicativo
                session.update(pending=u["name"], prev=u["rev"], pts=int(time.time()), nxt=nxt,
                               csrf=secrets.token_urlsafe(32))
                return redirect(url_for("mfa"))
            session.update(user=u["name"], rev=u["rev"], csrf=secrets.token_urlsafe(32), sid=_start_session(u["name"]))
            users.touch_login(u["name"])
            fw.ok(ip)
            g.user = u
            audit("login", metodo="senha")
            return redirect(url_for("mfa_setup") if need_enroll(u) else nxt)
        return render_template("login.html", first=first)

    @app.route("/2fa", methods=["GET", "POST"])
    def mfa():
        name = session.get("pending")
        if not name or time.time() - session.get("pts", 0) > PENDING_TTL:
            session.clear()
            flash(_("Tempo esgotado: entre de novo."), "error")
            return redirect(url_for("login"))
        if request.method == "POST":
            ip = request.remote_addr or "?"
            wait = throttle.locked(f"2fa:{name}")
            if wait:
                flash(_("Muitas tentativas. Tente de novo em {wait} min.", wait=wait // 60 + 1), "error")
                return render_template("mfa.html"), 429
            u = users.get(name)
            how = users.totp_check(name, request.form.get("code", "")) if u and u["rev"] == session.get("prev") \
                else None
            if not how:
                throttle.fail(f"2fa:{name}")
                audit("2fa-falhou", name, who=name)
                if _fw_fail(ip, name, "2fa"):
                    session.clear()
                    return redirect(url_for("login"))
                flash(_("Código inválido ou já usado."), "error")
                return render_template("mfa.html"), 401
            throttle.ok(f"2fa:{name}")
            fw.ok(ip)
            nxt = local_path(session.get("nxt"), url_for("index"))
            session.clear()
            session.permanent = True
            session.update(user=name, rev=u["rev"], mfa=True, csrf=secrets.token_urlsafe(32), sid=_start_session(name))
            users.touch_login(name)
            g.user = u
            audit("login", metodo="senha+2fa" if how == "totp" else "senha+recuperacao")
            if how == "recuperacao":
                left = users.get(name)["recovery_left"]
                flash(_("Você entrou com um código de recuperação (restam {left}). Se perdeu o celular, peça a um administrador para redefinir o 2FA e cadastre de novo.", left=left), "error")
            return redirect(nxt)
        return render_template("mfa.html")

    @app.route("/2fa/ativar", methods=["GET", "POST"])
    def mfa_setup():
        from .totp import qr_data_uri, uri
        name = g.user["name"]
        if g.user.get("totp_enabled"):
            flash(_("O login em dois fatores já está ativo."), "ok")
            return redirect(url_for("account"))
        secret = users.totp_begin(name)
        if request.method == "POST":
            try:
                codes = users.totp_confirm(name, request.form.get("code", ""))
            except UserError as exc:
                flash(_("Não ativado: {exc}.", exc=exc), "error")
            else:
                session["mfa"] = True
                audit("2fa-ativado", name)
                return render_template("mfa_codes.html", codes=codes)
        issuer = (identity(settings()).get("organization") or "NOC Toolkit")[:40]
        otp = uri(secret, name, f"{issuer} NOC")
        return render_template("mfa_setup.html", qr=qr_data_uri(otp), uri=otp,
                               secret=" ".join(secret[i:i + 4] for i in range(0, len(secret), 4)),
                               required=need_enroll(g.user))

    @app.post("/2fa/desativar")
    def mfa_disable():
        if need_enroll({**g.user, "totp_enabled": False}):
            abort(403, _("o 2FA da sua conta é obrigatório (definido por um administrador, por um grupo seu ou web.require_2fa_admin)"))
        if not reauth(request.form.get("password", ""), request.form.get("code", "")):
            flash(_("Senha ou código incorreto."), "error")
            return redirect(url_for("account"))
        users.totp_reset(g.user["name"])
        audit("2fa-desativado", g.user["name"])
        session.clear()
        flash(_("Login em dois fatores desativado. Entre de novo."), "ok")
        return redirect(url_for("login"))

    @app.post("/logout")
    def logout():
        audit("logout")
        ai_jobs.drop(str(session.get("sid")))
        ai_files.drop(str(session.get("sid")))
        sessions_reg.drop(session.get("sid"))     # o cookie (mesmo copiado) deixa de valer na hora
        session.clear()
        return redirect(url_for("login"))

    @app.get("/manual")
    def manual_page():
        """Manual de operação (noc_toolkit/web/MANUAL.md), para qualquer usuário logado."""
        from . import manual as _manual
        try:
            body, heads = _manual.load()
        except OSError as exc:
            from markupsafe import Markup, escape
            body, heads = Markup(_("<div class=\"flash error\">Manual não encontrado: {exc}</div>", exc=escape(str(exc)))), []  # texto escapado  # nosec B704
        return render_template("manual.html", body=body, heads=[h for h in heads if h[0] == 2])

    @app.get("/sobre")
    def about_page():
        """Versão, autor, licença e repositório do toolkit, para qualquer usuário logado."""
        from .. import AUTHOR_URL, LICENSE_NAME, LICENSE_URL, REPO_URL, __author__
        return render_template("about.html", author=__author__, author_url=AUTHOR_URL, repo_url=REPO_URL,
                               license_name=LICENSE_NAME, license_url=LICENSE_URL)

    @app.get("/manual.pdf")
    def manual_pdf():
        """Manual em PDF (Chromium do servidor), com a identificação da empresa no topo."""
        from ..core.pdf import PdfError, html_to_pdf
        from ..core.report import report_theme
        from . import manual as _manual
        from .. import __version__
        s = settings()
        try:
            body, heads = _manual.load()
        except OSError as exc:
            flash(_("Manual não encontrado: {exc}", exc=exc), "error")
            return redirect(url_for("manual_page"))
        html = render_template("manual_export.html", body=body, org=identity(s, with_logo=True), now=datetime.now(),
                               version=__version__, theme_default=report_theme(s))
        with tempfile.TemporaryDirectory(prefix="noc-manual-") as td:
            try:
                data = html_to_pdf(html, Path(td) / "manual.pdf", s, portrait=True).read_bytes()
            except PdfError as exc:
                flash(_("PDF não gerado: {exc}", exc=exc), "error")
                return redirect(url_for("manual_page"))
        audit("manual-pdf", "manual de operação")
        name = f"manual-noc-toolkit-v{__version__}.pdf"
        return Response(data, mimetype="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.route("/conta", methods=["GET", "POST"])
    def account():
        if request.method == "POST" and request.form.get("action") == "encerrar-outras":
            n = sessions_reg.drop_user(g.user["name"], keep=session.get("sid"))
            audit("sessoes-encerradas", g.user["name"], quantas=n)
            flash(_("{n} outra(s) sessão(ões) encerrada(s).", n=n) if n else _("Nenhuma outra sessão aberta."), "ok")
            return redirect(url_for("account") + "#sessoes")
        if request.method == "POST":
            if not reauth(request.form.get("current", "")):
                flash(_("Senha atual incorreta."), "error")
            elif request.form.get("new") != request.form.get("confirm"):
                flash(_("A confirmação não confere com a senha nova."), "error")
            else:
                try:
                    users.set_password(g.user["name"], request.form.get("new", ""))
                except UserError as exc:
                    flash(_("Senha não alterada: {exc}.", exc=exc), "error")
                else:
                    audit("senha-propria")
                    session["rev"] = users.get(g.user["name"])["rev"]
                    flash(_("Senha alterada."), "ok")
                    return redirect(url_for("account"))
        return render_template("account.html", my_lang=(g.user.get("prefs") or {}).get("language", ""),
                               sys_lang=i18n.available().get(i18n.default(), i18n.default()), THEMES=COLOR_THEMES, org_theme=color_theme(settings())[0],
                               THEME_CSS={k: theme_css(k, "panel") for k in COLOR_THEMES},
                               my_theme=(g.user.get("prefs") or {}).get("color_theme", ""),
                               my_sessions=sessions_reg.of_user(g.user["name"]), my_sid=session.get("sid"),
                               fromts=lambda t: i18n.fmt_dt(datetime.fromtimestamp(float(t))))

    # ------------------------------------------------------------------ relatórios
    _meta_cache: dict[tuple[str, float], dict[str, Any]] = {}

    def _read_meta(p: Path, mtime: float) -> dict[str, Any]:
        key = (p.name, mtime)
        if key in _meta_cache:
            return _meta_cache[key]
        # até o primeiro <h2 (o status vem antes): logotipo e fontes embutidos empurram o status para depois dos 96 KB
        with p.open("rb") as fh:
            raw = b""
            while len(raw) < 2 * 1024 * 1024 and b"<h2" not in raw:
                part = fh.read(96 * 1024)
                if not part:
                    break
                raw += part
        head = raw.decode("utf-8", "replace")
        m = re.search(r'<div class="banner (critical|warning|ok)">\s*(.*?)\s*</div>', head, re.S)
        title = re.search(r"<h1>(.*?)</h1>", head, re.S)
        summary = _html.unescape(re.sub(r"<[^>]+>", "", m.group(2))) if m else ""
        # "Status geral: CRÍTICO — ..." / "Overall status: CRITICAL — ...": tira o rótulo em qualquer idioma
        summary = re.sub(r"^[^:—<]{2,40}:\s*[^\s—-]+\s*[—-]\s*", "", " ".join(summary.split()))
        filters: dict[str, list[str]] = {}
        fm = re.search(r'<meta name="noc-filters" content="([^"]*)">', head)
        if fm:
            for part in _html.unescape(fm.group(1)).split(";"):
                k, _unused, v = part.partition("=")
                if re.fullmatch(r"[a-z]+", k) and v:
                    filters[k] = [x.strip() for x in v.split(",") if x.strip()]
        counts: dict[str, int] = {}
        cm = re.search(r'<meta name="noc-counts" content="([^"]*)">', head)
        if cm:
            for part in cm.group(1).split(";"):
                km = re.fullmatch(r"([a-z0-9_]+)=(\d+)", part.strip())
                if km:
                    counts[km.group(1)] = int(km.group(2))
        tm = re.search(r'<meta name="noc-tags" content="([^"]*)">', head)
        dtags = [t.strip().lower() for t in _html.unescape(tm.group(1)).split(",") if t.strip()] if tm else []
        out = {"status": m.group(1) if m else "info", "summary": summary, "filters": filters, "counts": counts,
               "title": _html.unescape(re.sub(r"<[^>]+>", "", title.group(1))).strip() if title else p.name,
               "dtags": dtags, "lang": retranslate.doc_lang(head)}
        if len(_meta_cache) > 5000:
            _meta_cache.clear()
        _meta_cache[key] = out
        return out

    def _parse_name(name: str, mtime: float) -> dict[str, Any]:
        info: dict[str, Any] = {"module": "outro", "ts": datetime.fromtimestamp(mtime), "demo": "_DEMO" in name,
                                "period": ""}
        m = re.match(r"^(.+?)_health_(\d{8})_(\d{6})(?:_DEMO)?\.html$", name)
        if m:
            info["module"] = m.group(1)
            info["ts"] = _stamp(m.group(2), m.group(3)) or info["ts"]
            return info
        m = re.match(r"^executivo_quedas_(\d{8})-(\d{8})_(\d{8})_(\d{6})(?:_DEMO)?\.html$", name)
        if m:
            info["module"] = "executivo"
            info["ts"] = _stamp(m.group(3), m.group(4)) or info["ts"]
            a_, b_ = m.group(1), m.group(2)
            info["period"] = f"{a_[6:8]}/{a_[4:6]} a {b_[6:8]}/{b_[4:6]}/{b_[0:4]}"
        return info

    def list_reports(limit: int | None = None) -> list[dict[str, Any]]:
        d = reports_dir()
        if not d.is_dir():
            return []
        rows = []
        for p in d.glob("*.html"):
            try:
                st = p.stat()
            except OSError:
                continue
            rows.append({"name": p.name, "size": st.st_size, **_parse_name(p.name, st.st_mtime), "_p": p,
                         "_mt": st.st_mtime})
        if getattr(g, "user", None):                    # grupos: só os módulos liberados para o usuário
            rows = [r for r in rows if can_view(r["module"])]
        rows.sort(key=lambda r: (r["ts"], r["name"]), reverse=True)
        rows = rows[:limit] if limit else rows
        for r in rows:
            p = r.pop("_p")
            try:
                r.update(_read_meta(p, r.pop("_mt")))
            except OSError:
                r.update(status="info", summary="", filters={}, counts={}, title=p.name, dtags=[], lang="")
            r["orig"] = f"{r['title']} {r['summary']}"               # a busca acha pelo texto gravado e pelo traduzido
            r["title"], r["summary"] = retr(r["title"], r["lang"]), retr(r["summary"], r["lang"])
            r["mtime"] = r["ts"]
            r["tags"] = sorted({*r["dtags"], *[t.lower() for t in r["filters"].get("tag", [])]})
            r["pdf"] = p.with_suffix(".pdf").name if p.with_suffix(".pdf").exists() else None
            r["json"] = p.with_suffix(".json").name if p.with_suffix(".json").exists() else None
            txt = p.name[:-5] + ".descricoes.txt"
            r["txt"] = txt if (p.parent / txt).exists() else None
        return rows

    def _ago(ts: datetime, now: datetime) -> str:
        s = max(0, int((now - ts).total_seconds()))
        if s < 60:
            return _("agora")
        if s < 3600:
            return _("há {n} min", n=s // 60)
        if s < 86400:
            return _("há {h}h{m:02d}", h=s // 3600, m=(s % 3600) // 60)
        d = s // 86400
        return _("há {n} dia", n=d) if d == 1 else _("há {n} dias", n=d)

    # ------------------------------------------------------------------ totais do servidor (Início)
    from ..core import archive as _archive
    from . import matrix as _matrix, totals as _totals
    TOTALS_SYNC_MAX = 40          # até tantos relatórios novos: lê na hora (em paralelo); acima: em segundo plano
    _totals.configure(state_dir / "cache" / "relatorios")
    _prune_at = [0.0]
    _archive_at = [time.time() - 86400 + 300]          # primeira passada 5 min depois de subir o painel
    _archive_lock = threading.Lock()

    def _auto_archive(force: bool = False) -> threading.Thread | None:
        """Uma vez por dia: relatórios com mais de general.archive_after_days dias vão para o arquivo mensal."""
        if (not force and time.time() - _archive_at[0] < 86400) or not _archive_lock.acquire(blocking=False):
            return None
        _archive_at[0] = time.time()
        days = int((settings().get("general") or {}).get("archive_after_days") or 0)
        rdir = reports_dir()

        def run() -> None:
            try:
                res = _archive.archive(rdir, days)
                if res.files or res.errors:
                    logging.getLogger("noc_toolkit.web").info("arquivo mensal: %d arquivo(s) em %s%s", res.files, ", ".join(sorted(res.months)),
                             f"; erros: {'; '.join(res.errors)}" if res.errors else "")
                    from ..core import audit as _audit
                    _audit.write(log_dir, "sistema", "127.0.0.1", "relatorios-arquivados", f"{res.files} arquivo(s)",
                                 meses=",".join(sorted(res.months)), erros=len(res.errors))
                if res.moved:
                    _totals.prune(x.name for x in rdir.glob("*.html"))
            except Exception as exc:  # noqa: BLE001
                logging.getLogger("noc_toolkit.web").warning("arquivo mensal falhou: %s", exc)
            finally:
                _archive_lock.release()
        if days > 0 and rdir.is_dir() and os.access(rdir, os.W_OK):
            th = threading.Thread(target=run, name="noc-arquivo", daemon=True)
            th.start()
            return th
        _archive_lock.release()
        return None

    app.extensions["noc"]["archive_now"] = lambda: _auto_archive(force=True)

    @app.before_request
    def _archive_tick():
        if request.endpoint not in ("static", "app_js", "font", None):
            _auto_archive()

    def _totals_params() -> dict[str, Any]:
        raw_tags = [request.args.get("tag", ""), *request.args.getlist("t")]
        tags = sorted({t.strip().lower() for x in raw_tags for t in re.split(r"[,;]+", x) if t.strip()})
        try:
            days = int(request.args.get("dias", "0"))
        except ValueError:
            days = 0
        sit = request.args.get("sit", "")
        return {"tags": tags, "op": "and" if request.args.get("op") == "and" else "or",
                "days": days if days in TOTAL_PERIODS else 0,
                "sit": sit if sit in ("abertos", "resolvidos") else "", "dev": request.args.get("dev", ""),
                "evo": "modulo" if request.args.get("evo") == "modulo" else ""}

    def _totals_reports(rows: list[dict[str, Any]] | None = None,
                        real: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Relatórios que entram nos Totais: de módulo (sem o executivo); só os reais quando houver algum."""
        if rows is None:
            rows = list_reports()
            real = [r for r in rows if not r["demo"]]
        src = [r for r in (real or rows) if r["module"] != "executivo"]
        rdir = reports_dir()
        reps = []
        for r in src:
            p = rdir / r["name"]
            try:
                reps.append({**r, "path": p, "mtime": p.stat().st_mtime})
            except OSError:
                continue
        # arquivo mensal (relatórios antigos): as ocorrências já vêm do resumo do mês
        arch = [e for e in _archive.totals_entries(rdir)
                if e["module"] != "executivo" and (not getattr(g, "user", None) or can_view(e["module"]))]
        if real or any(not e["demo"] for e in arch):
            arch = [e for e in arch if not e["demo"]]
            if not real:                      # só os arquivados são reais: as demonstrações atuais saem
                reps = [r for r in reps if not r.get("demo")]
        seen = {r["name"] for r in reps}
        reps.extend(e for e in arch if e["name"] not in seen)
        return reps

    def _totals_data(rows: list[dict[str, Any]], real: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
        tp = _totals_params()
        rdir = reports_dir()
        reps = _totals_reports(rows, real)
        if time.time() - _prune_at[0] > 3600:              # limpa do cache os relatórios apagados
            _prune_at[0] = time.time()
            try:
                _totals.prune(x.name for x in rdir.glob("*.html"))
            except OSError:
                pass
        devs, _unused = devices_safe()
        since = datetime.combine(datetime.now().date() - timedelta(days=tp["days"] - 1), datetime.min.time()) \
            if tp["days"] else None
        workers = _totals.effective_workers((settings().get("web") or {}).get("totals_workers"))
        pend = _totals.pending(reps)
        if _totals.warm_status()["running"] or len(pend) > TOTALS_SYNC_MAX:
            # muitos relatórios ainda não lidos (1ª abertura): lê em segundo plano e a tela mostra o progresso
            t = _totals.aggregate([], {})
            t["warming"] = _totals.warm_start(reps, workers)
            t["demo_only"] = False
            t["evolution"], t["chart"] = [], None
            return t, tp
        if pend:
            _totals.parse_many(pend, workers)
        t = _totals.aggregate_cached(reps, {d.name: [x.lower() for x in d.tags] for d in devs}, tp["tags"],
                                     tp["op"], status=tp["sit"], since=since)
        t["demo_only"] = not real and bool(rows)
        evo = t["evolution"][-(tp["days"] or 90):]
        t["evolution"] = evo
        if evo:
            top = max([e["open"] for e in evo] + [1])
            step = nice_step(top)
            top = -(-top // step) * step
            W, H, L, B, T = 1100, 220, 64, 30, 12
            slot = (W - L - 16) / max(len(evo) - 1, 1)
            def pt(i: int, v: int) -> tuple[float, float]:
                return round(L + slot * i, 1), round(H - B - (H - B - T) * v / top, 1)
            series = []
            if tp["evo"] == "modulo":            # uma linha por módulo (os 7 de maior volume)
                mods_ = sorted({m for e in evo for m in e["by_module"]},
                               key=lambda m: -max(e["by_module"].get(m, 0) for e in evo))[:7]
                for i_, m in enumerate(mods_):
                    vals = [e["by_module"].get(m, 0) for e in evo]
                    series.append({"module": m, "label": _(MODULE_LABELS.get(m, _(REPORT_MODULES.get(m, m)))),
                                   "color": SERIES_COLORS[i_ % len(SERIES_COLORS)], "last": vals[-1],
                                   "first": vals[0], "line": " ".join(f"{x},{y}" for x, y in
                                                                      (pt(i, v) for i, v in enumerate(vals)))})
            t["evo_chart"] = {"W": W, "H": H, "L": L, "B": B, "T": T, "top": top, "step": step, "series": series,
                              "open": " ".join(f"{x},{y}" for x, y in (pt(i, e["open"]) for i, e in enumerate(evo))),
                              "crit": " ".join(f"{x},{y}" for x, y in (pt(i, e["critical"]) for i, e in enumerate(evo))),
                              "pts": [{"x": pt(i, e["open"])[0], "y": pt(i, e["open"])[1], "yc": pt(i, e["critical"])[1],
                                       "e": e, "label": i % max(1, len(evo) // 10) == 0 or i == len(evo) - 1}
                                      for i, e in enumerate(evo)], "slot": slot}
            a, b = evo[0]["open"], evo[-1]["open"]
            t["trend"] = {"first": a, "last": b, "delta": b - a, "first_d": evo[0]["d"], "last_d": evo[-1]["d"]}
        return t, tp

    @app.get("/totais.csv")
    def totals_csv():
        import csv
        import io
        allrows = list_reports()
        real = [r for r in allrows if not r["demo"]]
        t, tp = _totals_data(allrows, real)
        if t.get("warming"):
            flash(_("Os totais ainda estão sendo calculados (leitura dos relatórios) — baixe o CSV em instantes."),
                  "error")
            return redirect(url_for("index", view="totais"))
        items = [p for p in t["problems"] if not tp["dev"] or p["device"] == tp["dev"]]
        buf = io.StringIO()
        buf.write("\ufeff")                                   # BOM: o Excel abre com acentos certos
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow([_("Situação"), _("Severidade"), _("Módulo"), _("Equipamento"), _("Tags"), _("Objeto"),
                    _("Descrição"), _("Vezes"), _("Primeira vez"), _("Última vez"), _("Relatório")])
        for p in items:
            w.writerow(csv_row([_("aberto") if p["open"] else _("resolvido"),
                                _("CRÍTICO") if p["severity"] == "critical" else _("ALERTA"),
                                _(REPORT_MODULES.get(p["module"], p["module"])), p["device"], " ".join(p["tags"]),
                                retr(p["subject"], p["lang"]), retr(p["message"], p["lang"]), p["count"], i18n.fmt_dt(p["first"]),
                                i18n.fmt_dt(p["last"]), p["report"]]))
        audit("exportar-totais", f"{len(items)} problema(s)", tags=",".join(tp["tags"]), dias=tp["days"],
              situacao=tp["sit"])
        name = f"totais_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def net_matrix(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Matriz da tela Rede, só com os módulos que o usuário pode ver (list_reports já filtra)."""
        devs, _unused = devices_safe()
        return _matrix.build(list_reports(2000) if rows is None else rows, reports_dir(),
                             {d.name: d.site or "" for d in devs}, marks_store.load(),
                             tags={d.name: d.tags for d in devs})

    def net_context(net: dict[str, Any]) -> dict[str, Any]:
        """O que o painel lateral mostra: a célula pedida em ?eq=&col= ou a pior da rede."""
        pick = _matrix.find(net, request.args.get("eq", ""), request.args.get("col", "")) or _matrix.worst(net)
        if not pick:
            return {"net": net, "nd": None}
        dev, cell = pick
        names = {d.name for d in devices_safe()[0]}
        mod = cell["module"]
        return {"net": net, "nd": dev, "nc": cell, "COLS": _matrix.COLUMNS, "nd_can": is_admin() or can_exec(mod),
                "nd_collect": can_exec(mod) and dev["name"] in names and bool(FIELD_RE.match(dev["name"])),
                "nd_ago": _ago(cell["ts"], datetime.now()), "mark_presets": mark_comments(),
                "MODULE_LABELS": i18n.lazy_dict(MODULE_LABELS),
                "nd_marks": {p["key"]: _mark_view(p["mark"]) for p in cell["problems"] if p["mark"]}}

    @app.get("/rede/detalhe")
    def net_detail():
        """Só o painel lateral, para trocar de célula sem recarregar a tela."""
        return render_template("_net_detail.html", **net_context(net_matrix()))

    @app.get("/")
    def index():
        tv = request.args.get("tv", "0") not in ("", "0")
        rows = list_reports(2000)
        now = datetime.now()
        real = [r for r in rows if not r["demo"]]
        last: dict[str, dict[str, Any]] = {}
        for r in rows:                                  # mais recente por módulo, preferindo os que não são demo
            k = r["module"]
            if k not in last or (last[k]["demo"] and not r["demo"]):
                last[k] = r
        order = list(REPORT_MODULES)
        last = dict(sorted(last.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))
        for r in last.values():
            r["ago"] = _ago(r["ts"], now)
            r["stale"] = (now - r["ts"]).total_seconds() > 86400 and r["module"] != "executivo"
        desc = []
        for key, (dmod, dtitle, dsev, dpill) in DESC_CARDS.items():
            dtitle, dpill = _(dtitle), _(dpill)
            r = last.get(dmod)
            if not r or key not in r["counts"]:
                continue
            n, c = r["counts"][key], r["counts"]
            if key == "bgp_nodesc":
                sub = (_("{n} peer(s) sem descrição — IPv4 {bgp_nodesc_v4} · IPv6 {bgp_nodesc_v6} · em {bgp_nodesc_devices} equipamento(s).", n=n, bgp_nodesc_v4=c.get('bgp_nodesc_v4', 0), bgp_nodesc_v6=c.get('bgp_nodesc_v6', 0), bgp_nodesc_devices=c.get('bgp_nodesc_devices', 0))) if n \
                    else _("todos os peers verificados têm descrição.")
            else:
                sub = (_("{n} interface(s) ativa(s) sem descrição em {if_nodesc_devices} equipamento(s).", n=n, if_nodesc_devices=c.get('if_nodesc_devices', 0))) \
                    if n else _("todas as interfaces ativas verificadas têm descrição.")
            desc.append({"key": key, "title": dtitle, "cls": dsev if n else "ok", "pill": dpill if n else "OK", "n": n,
                         "sub": sub, "r": r, "mod": dmod})
        # relatórios por dia (14 dias)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        days = []
        for i in range(13, -1, -1):
            d = today - timedelta(days=i)
            days.append({"d": d, "n": 0, "critical": 0, "warning": 0, "ok": 0, "info": 0})
        idx = {x["d"].date(): x for x in days}
        for r in rows:
            x = idx.get(r["ts"].date())
            if x:
                x["n"] += 1
                x[r["status"]] = x.get(r["status"], 0) + 1
        top = max([x["n"] for x in days] + [1])
        step = nice_step(top)
        top = -(-top // step) * step
        chart = {"W": 1100, "H": 200, "L": 36, "B": 34, "T": 10, "top": top, "step": step, "days": days}
        chart["slot"] = (chart["W"] - chart["L"] - 10) / len(days)
        chart["bw"] = min(chart["slot"] - 2, 46)
        if tv:
            try:
                refresh = max(30, min(3600, int(request.args.get("refresh", web_cfg.get("tv_refresh", 120)))))
            except ValueError:
                refresh = 120
            tv_theme = "light" if request.args.get("theme") == "light" else "dark"
            extra_tv = {}
            tvt = tv_color_theme(settings())
            if tvt:
                try:
                    extra_tv["ident"] = with_user_theme(identity(settings(), with_logo=True), tvt)
                except Exception:  # noqa: BLE001
                    pass
            return render_template("index_tv.html", **extra_tv, net=net_matrix(rows), rows=rows, real=real, last=last, desc=desc, now=now,
                                   recent=[dict(r, ago=_ago(r["ts"], now)) for r in (real or rows)[:10]],
                                   count24=sum(1 for r in rows if (now - r["ts"]).total_seconds() <= 86400),
                                   crit=sum(1 for r in last.values() if r["status"] == "critical"),
                                   warn=sum(1 for r in last.values() if r["status"] == "warning"),
                                   refresh=refresh, tv_theme=tv_theme, running=jobs.running())
        view = "totais" if request.args.get("view") == "totais" else "ultima"
        if view == "totais":                 # os Totais usam todos os relatórios (a lista acima para em 2000)
            all_rows = list_reports()
            totals, tp = _totals_data(all_rows, [r for r in all_rows if not r["demo"]])
        else:
            totals, tp = None, _totals_params()
        tpage, TP = [], None
        if totals:
            items = [p for p in totals["problems"] if not tp["dev"] or p["device"] == tp["dev"]]
            tpage, TP = paginate(items, _("problema(s)"))
        sched_alerts = schedule_alerts() if is_admin() else None
        from ..core import backup_auto as _bauto
        bk_health = _bauto.health(settings(), state_dir) if is_admin() else None
        netctx = net_context(net_matrix(rows)) if view != "totais" else {}
        return render_template("index.html", **netctx, sched_alerts=sched_alerts, bk_health=bk_health, rows=rows, real=real, last=last, desc=desc,
                               chart=chart,
                               view=view, totals=totals, sel_tags=tp["tags"], op=tp["op"], tp=tp, meta=inv_meta(),
                               PERIODS=TOTAL_PERIODS, tpage=tpage, TP=TP,
                               **({} if "MODULE_LABELS" in netctx else {"MODULE_LABELS": i18n.lazy_dict(MODULE_LABELS)}),
                               dev=request.args.get("dev", ""), REPORT_MODULES=i18n.lazy_dict(REPORT_MODULES),
                               count24=sum(1 for r in rows if (now - r["ts"]).total_seconds() <= 86400),
                               crit=sum(1 for r in last.values() if r["status"] == "critical"),
                               warn=sum(1 for r in last.values() if r["status"] == "warning"),
                               jobs=visible_jobs(5), running=jobs.running(),
                               fwsum=fw_summary() if is_admin() else None)

    @app.post("/preferencias/tema")
    def theme_pref():
        """Automático → Claro → Escuro → Automático (cada usuário o seu, guardado no servidor)."""
        cur = (g.user.get("prefs") or {}).get("theme", "auto")
        nxt = request.form.get("theme") or {"auto": "light", "light": "dark", "dark": "auto"}.get(cur, "auto")
        try:
            users.set_pref(g.user["name"], "theme", nxt)
        except UserError:
            abort(400)
        return redirect(local_path(request.form.get("back", ""), url_for("index")))

    @app.post("/preferencias/idioma")
    def language_pref():
        """Idioma do painel só deste usuário ("" = o padrão do sistema, general.language)."""
        v = request.form.get("language", "")
        code = i18n.normalize(v) if v else ""
        if v and not code:
            abort(400)
        try:
            users.set_pref(g.user["name"], "language", code)
        except UserError:
            abort(400)
        session.pop("lang", None)
        i18n.set_lang(code or i18n.default())
        audit("idioma-usuario", code or "padrão")
        flash(_("Idioma atualizado."), "ok")
        return redirect(url_for("account"))

    @app.post("/preferencias/cores")
    def color_pref():
        """Tema de cores só deste usuário no painel e nos relatórios abertos por ele ("" = o da empresa)."""
        v = request.form.get("color_theme", "")
        try:
            users.set_pref(g.user["name"], "color_theme", v)
        except UserError:
            abort(400)
        audit("tema-usuario", v or "empresa")
        flash(_("Tema de cores atualizado (só para você).") if v else _("Voltou a usar o tema da empresa."), "ok")
        return redirect(url_for("account"))

    REPORT_FILTER_KEYS = ("q", "t", "tag", "op", "h", "modulo", "periodo", "de", "ate")
    PERIODS_REP = {"24h": (N_("Últimas 24 h"), timedelta(hours=24)), "7d": (N_("Últimos 7 dias"), timedelta(days=7)),
                   "30d": (N_("Últimos 30 dias"), timedelta(days=30))}

    def module_order() -> list[str]:
        """Ordem de prioridade dos módulos (web.module_priority): decide onde o problema repetido fica listado."""
        default = [m for m in REPORT_MODULES if m != "executivo"]
        raw = (settings().get("web") or {}).get("module_priority") or []
        if not isinstance(raw, list):
            raw = []
        first = [str(m).strip().lower() for m in raw if str(m).strip().lower() in default]
        first = list(dict.fromkeys(first))
        return first + [m for m in default if m not in first]

    def _date(v: str) -> datetime | None:
        try:
            return datetime.strptime(v, "%Y-%m-%d")
        except (TypeError, ValueError):
            return None

    def _reports_ctx() -> dict[str, Any]:
        """Filtros da tela Relatórios (texto, tags OU/E, equipamentos, módulos, período) e o que eles mostram."""
        from .totals import consolidate, parse_report, tag_match
        q = request.args.get("q", "").strip().lower()
        def multi(*names: str) -> list[str]:
            vals = [v for n in names for v in request.args.getlist(n)]
            return sorted({x.strip() for v in vals for x in re.split(r"[,;]+", v) if x.strip()})
        mods_sel = multi("modulo")
        tags_sel = sorted({t.lower().lstrip("#") for t in multi("t", "tag")})
        hosts_sel = multi("h")
        op = "and" if request.args.get("op") == "and" else "or"
        periodo = request.args.get("periodo", "")
        de, ate = _date(request.args.get("de", "")), _date(request.args.get("ate", ""))
        now = datetime.now()
        since = until = None
        if periodo in PERIODS_REP:
            since = now - PERIODS_REP[periodo][1]
        elif periodo == "datas" or (de or ate):
            periodo = "datas"
            since = de
            until = ate + timedelta(days=1) if ate else None
            if since and until and since >= until:
                since, until = until - timedelta(days=1), since + timedelta(days=1)
        else:
            periodo = ""
        allrows = list_reports()
        devs, _unused = devices_safe()
        dev_tags = {d.name: [t.lower() for t in d.tags] for d in devs}
        rdir = reports_dir()
        exact = q.startswith("#") and len(q) > 1

        def report_devs(r: dict[str, Any]) -> set[str]:
            p = rdir / r["name"]
            try:
                return parse_report(p, p.stat().st_mtime)[1]
            except OSError:
                return set()

        def hit(r: dict[str, Any]) -> bool:
            if since and r["ts"] < since or until and r["ts"] >= until:
                return False
            if mods_sel and r["module"] not in mods_sel:
                return False
            if hosts_sel or tags_sel:
                rdevs = report_devs(r)
                if hosts_sel and not rdevs & set(hosts_sel):
                    return False
                if tags_sel:
                    cand = rdevs & set(hosts_sel) if hosts_sel else rdevs
                    by_dev = any(tag_match(dev_tags.get(d, []), tags_sel, op) for d in cand)
                    if not by_dev and not tag_match(r["tags"], tags_sel, op):
                        return False
            if exact:
                return q[1:] in r["tags"]
            return not q or q in " ".join([r["name"], r["title"], r["summary"], r["orig"], *r["tags"]]).lower()
        rows = [r for r in allrows if hit(r)]
        mods = sorted({r["module"] for r in allrows} | set(mods_sel),
                      key=lambda m: (list(REPORT_MODULES).index(m) if m in REPORT_MODULES else 99, m))
        tags = sorted({t for r in allrows for t in r["tags"]} | set(inv_meta()["tags"]))
        hosts = sorted({d.name for d in devs} | set(hosts_sel), key=str.lower)
        # problemas da última leitura de cada módulo filtrado, sem repetir o mesmo problema do mesmo host
        src = [r for r in rows if r["module"] != "executivo"]
        src = [r for r in src if not r["demo"]] or src
        reps = []
        for r in src:
            p = rdir / r["name"]
            try:
                reps.append({**r, "path": p, "mtime": p.stat().st_mtime})
            except OSError:
                continue
        order = module_order()
        probs = consolidate(reps, dev_tags, tags_sel, op, hosts_sel, order)
        query = [(k, v) for k in REPORT_FILTER_KEYS for v in request.args.getlist(k) if v.strip()]
        if periodo != "datas":
            query = [(k, v) for k, v in query if k not in ("de", "ate")]
        if periodo == "":
            query = [(k, v) for k, v in query if k != "periodo"]
        from urllib.parse import urlencode
        per_txt = (_(PERIODS_REP[periodo][0]) if periodo in PERIODS_REP else
                   _("de {start} até {end}", start=i18n.fmt_dt(de, "date") if de else "…",
                     end=i18n.fmt_dt(ate, "date") if ate else _("hoje"))
                   if periodo == "datas" else "")
        return dict(qs_pairs=query, rows=rows, total=len(rows), q=q, mods=mods, mods_sel=mods_sel, tags=tags, tags_sel=tags_sel,
                    hosts=hosts, hosts_sel=hosts_sel, op=op, probs=probs, periodo=periodo,
                    de=request.args.get("de", "") if periodo == "datas" else "",
                    ate=request.args.get("ate", "") if periodo == "datas" else "", per_txt=per_txt,
                    filtered=bool(q or mods_sel or tags_sel or hosts_sel or periodo), order=order,
                    qs=urlencode(query), tag_counts=inv_meta()["tag_counts"],
                    mod_labels={m: _(REPORT_MODULES.get(m, m)) for m in set(mods) | set(order)})

    @app.get("/relatorios")
    def reports():
        """Lista de relatórios com filtros de seleção múltipla: tags (OU/E), equipamentos (OU), módulos (OU), período."""
        ctx = _reports_ctx()
        ctx["rows"], ctx["LP"] = paginate(ctx["rows"], _("relatório(s)"))
        saved = ((g.user.get("prefs") or {}).get("filters") or {})
        months = _archive.months(reports_dir())
        return render_template("reports.html", saved=sorted(saved.items(), key=lambda kv: kv[0].lower()),
                               PERIODS_REP={k: (_(v[0]), v[1]) for k, v in PERIODS_REP.items()}, archive_months=months, can_all=_can_view_all(),
                               archive_days=int((settings().get("general") or {}).get("archive_after_days") or 0),
                               **ctx)

    @app.post("/relatorios/filtros")
    def report_filter_save():
        from urllib.parse import parse_qsl, urlencode
        label = request.form.get("label", "")
        if request.form.get("delete") == "1":
            if users.delete_filter(g.user["name"], label):
                flash(_("Filtro \"{label}\" apagado.", label=label), "ok")
            return redirect(url_for("reports"))
        pairs = [(k, v) for k, v in parse_qsl(request.form.get("qs", ""), keep_blank_values=False)
                 if k in REPORT_FILTER_KEYS][:200]
        try:
            users.save_filter(g.user["name"], label, urlencode(pairs))
        except UserError as exc:
            flash(_("Filtro não salvo: {exc}.", exc=exc), "error")
            return redirect(url_for("reports") + ("?" + urlencode(pairs) if pairs else ""))
        flash(_("Filtro \"{label}\" salvo.", label=' '.join(label.split())[:40]), "ok")
        return redirect(url_for("reports") + ("?" + urlencode(pairs) if pairs else ""))

    def _problems_flat(ctx: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for S in ctx["probs"]["sections"]:
            for p in S["rows"]:
                if p["ref"] is None:
                    out.append({**p, "module_label": ctx["mod_labels"].get(p["module"], p["module"]),
                                "also_labels": [ctx["mod_labels"].get(m, m) for m in p["also"]], "ts": S["ts"]})
        return out

    def _filter_summary(ctx: dict[str, Any]) -> list[str]:
        out = []
        if ctx["q"]:
            out.append(_("texto: {q}", q=ctx['q']))
        if ctx["tags_sel"]:
            out.append(_("tags: {tags}", tags=f" {_('E') if ctx['op'] == 'and' else _('OU')} ".join("#" + t for t in ctx["tags_sel"])))
        if ctx["hosts_sel"]:
            out.append(_("equipamentos: {hosts}", hosts=f" {_('OU')} ".join(ctx["hosts_sel"])))
        if ctx["mods_sel"]:
            out.append(_("módulos: {mods}", mods=f" {_('OU')} ".join(ctx["mod_labels"].get(m, m) for m in ctx["mods_sel"])))
        if ctx["per_txt"]:
            out.append(_("período: {per}", per=ctx['per_txt']))
        return out or [_("sem filtro (todos os relatórios)")]

    @app.get("/relatorios/problemas.csv")
    def report_problems_csv():
        import csv
        import io
        ctx = _reports_ctx()
        items = _problems_flat(ctx)
        buf = io.StringIO()
        buf.write("\ufeff")
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow([_("Severidade"), _("Módulo"), _("Equipamento"), _("Objeto"), _("Descrição"), _("Também em"),
                    _("Data da leitura"), _("Relatório")])
        for p in items:
            w.writerow(csv_row([_("CRÍTICO") if p["severity"] == "critical" else _("ALERTA"), p["module_label"],
                                p["device"], retr(p["subject"], p["lang"]), retr(p["message"], p["lang"]), ", ".join(p["also_labels"]),
                                i18n.fmt_dt(p["ts"]), p["report"]]))
        audit("exportar-problemas", f"{len(items)} problema(s)", formato="csv", filtro="; ".join(_filter_summary(ctx)))
        name = f"problemas_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/relatorios/problemas.pdf")
    def report_problems_pdf():
        from ..core.pdf import PdfError, html_to_pdf, safe_pdf_name
        from ..core.report import report_theme
        ctx = _reports_ctx()
        title = request.args.get("titulo", "").strip()
        try:
            title = safe_pdf_name(title) if title else ""
        except PdfError as exc:
            flash(_("PDF não gerado: {exc}", exc=exc), "error")
            return redirect(url_for("reports") + ("?" + ctx["qs"] if ctx["qs"] else "") + "#problemas")
        s = settings()
        org = identity(s, with_logo=True)
        from .. import __version__
        html = render_template("problems_export.html", P=ctx["probs"], mod_labels=ctx["mod_labels"],
                               filtros=_filter_summary(ctx), org=org, now=datetime.now(), who=g.user["name"],
                               version=__version__, title=title, theme_default=report_theme(s))
        with tempfile.TemporaryDirectory(prefix="noc-problemas-") as td:
            try:
                pdf = html_to_pdf(html, Path(td) / "problemas.pdf", s, title=title or None)
                data = pdf.read_bytes()
            except PdfError as exc:
                flash(_("PDF não gerado: {exc}", exc=exc), "error")
                return redirect(url_for("reports") + ("?" + ctx["qs"] if ctx["qs"] else "") + "#problemas")
        audit("exportar-problemas", f"{ctx['probs']['total']} problema(s)", formato="pdf", titulo=title,
              filtro="; ".join(_filter_summary(ctx)))
        from urllib.parse import quote
        name = (title or f"problemas_{datetime.now().strftime('%Y%m%d_%H%M')}") + ".pdf"
        ascii_name = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
        return Response(data, mimetype="application/pdf",
                        headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; "
                                                        f"filename*=UTF-8''{quote(name)}"})

    def _can_view_all() -> bool:
        return is_admin() or all(can_view(m) for m in REPORT_MODULES)

    @app.get("/relatorios/arquivo/<month>.tar.gz")
    def report_archive_file(month: str):
        """Baixa o .tar.gz de um mês do arquivo (tem relatórios de todos os módulos: só quem vê todos)."""
        if not _archive.MONTH_RE.match(month):
            abort(404)
        if not _can_view_all():
            abort(403, _("o arquivo mensal tem relatórios de todos os módulos"))
        p = _archive.archive_dir(reports_dir()) / f"{month}.tar.gz"
        if not p.is_file():
            abort(404)
        audit("baixar-arquivo-mensal", month)
        return send_file(p, mimetype="application/gzip", as_attachment=True,
                         download_name=f"relatorios-{month}.tar.gz")

    @app.get("/relatorios/<name>")
    def report_file(name: str):
        if not REPORT_NAME.match(name) or name.startswith("."):
            abort(404)
        if not can_view(_report_module(name)):
            abort(403, _("seu grupo não tem acesso a este módulo"))
        p = reports_dir() / name
        if not p.is_file():
            abort(404)
        ext = name.rsplit(".", 1)[1]
        mime = {"html": "text/html", "json": "application/json", "pdf": "application/pdf",
                "txt": "text/plain"}[ext]
        mod = _report_module(name)
        if ext == "html" and request.args.get("baixar") != "1" and \
                (mod in MARK_MODULES or _report_lang(name) not in ("", i18n.get())):
            # relatório aberto no painel: no idioma do usuário e com o botão "Tratar" (o arquivo em disco não muda)
            doc = retranslate.document(p.read_text(encoding="utf-8", errors="replace"),
                                       script_ok=lambda s: script_hash(s) in allowed_scripts())
            if mod not in MARK_MODULES:
                resp = Response(doc, mimetype="text/html")
                resp.headers["Content-Security-Policy"] = REPORT_CSP
                return resp
            tag = (f'<script src="{_html.escape(js_url("marks_js"))}" data-base="{url_for("marks_page")}" '
                   f'data-list="{url_for("marks_page")}" data-report="{_html.escape(name)}" '
                   f'data-csrf="{_html.escape(session.get("csrf", ""))}" '
                   f'data-can="{1 if (is_admin() or can_exec(mod)) else 0}" '
                   f'data-comments="{_html.escape(json.dumps(mark_comments(), ensure_ascii=False))}"></script>')
            # a meta CSP do arquivo (feita para abrir do disco) bloquearia o script: no painel vale o cabeçalho
            doc = re.sub(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">', "", doc, count=1)
            ut = (g.user.get("prefs") or {}).get("color_theme", "")
            if ut in COLOR_THEMES:            # tema escolhido pelo usuário vale também no relatório aberto pelo painel
                doc = re.sub(r'<style id="theme-org">.*?</style>', "", doc, count=1, flags=re.S)
                css = theme_css(ut, "report")
                j = doc.find("</head>")
                if css and j >= 0:
                    doc = doc[:j] + f'<style id="theme-user">{css}</style>' + doc[j:]
            i = doc.rfind("</body>")
            doc = doc[:i] + tag + doc[i:] if i >= 0 else doc + tag
            resp = Response(doc, mimetype="text/html")
            resp.headers["Content-Security-Policy"] = REPORT_CSP_PANEL
            return resp
        resp = send_file(p, mimetype=mime, as_attachment=request.args.get("baixar") == "1", download_name=name,
                         max_age=0)
        if ext == "html":
            resp.headers["Content-Security-Policy"] = REPORT_CSP
        if ext in ("txt", "json"):
            resp.headers["Content-Type"] = f"{mime}; charset=utf-8"
        return resp

    @app.post("/relatorios/<name>/pdf")
    def report_pdf(name: str):
        """Gera (ou regera) o PDF de um relatório HTML — qualquer perfil: não acessa equipamento nem configuração."""
        from ..core.pdf import PdfError, html_to_pdf, safe_pdf_name
        if not REPORT_NAME.match(name) or not name.endswith(".html") or name.startswith("."):
            abort(404)
        if not can_view(_report_module(name)):
            abort(403, _("seu grupo não tem acesso a este módulo"))
        src = reports_dir() / name
        if not src.is_file():
            abort(404)
        title = request.form.get("title", "").strip()
        try:
            title = safe_pdf_name(title) if title else ""
            pdf = html_to_pdf(src.read_text(encoding="utf-8"), src.with_suffix(".pdf"), settings(),
                              only_problems=request.form.get("only_problems") == "1", title=title or None)
        except PdfError as exc:
            flash(_("PDF não gerado: {exc}", exc=exc), "error")
            return redirect(same_origin(request.referrer, request.host_url, url_for("reports")))
        audit("pdf", name, titulo=title, so_problemas=request.form.get("only_problems") == "1")
        if request.form.get("open", "1") == "1":       # o formulário abre em nova aba: vai direto ao PDF
            return redirect(url_for("report_file", name=pdf.name))
        flash(_("PDF gerado: {pdf}.", pdf=pdf.name), "ok")
        return redirect(local_path(request.form.get("back", ""), url_for("reports")))

    # ------------------------------------------------------------------ tratativas (resolvido / ignorar / criticidade)
    from ..core.marks import ACTIONS as MARK_ACTIONS, STATUS_LABEL as MARK_STATUS, MarkStore, issue_key
    marks_store = MarkStore(state_dir / "tratativas.json", group=gen.get("state_group"))

    def _report_lang(name: str) -> str:
        p = reports_dir() / name
        try:
            return _read_meta(p, p.stat().st_mtime)["lang"] if REPORT_NAME.match(name) else ""
        except OSError:                       # relatório já apagado: vale o general.language
            return ""

    def _mark_view(m: dict[str, Any]) -> dict[str, Any]:
        out = {k: m.get(k, "") for k in ("key", "module", "device", "subject", "message", "severity_orig", "action",
                                         "level", "by", "comment", "active", "status", "note", "report",
                                         "checked_report")}
        lang = _report_lang(out["report"])
        out["subject"], out["message"] = retr(out["subject"], lang), retr(out["message"], lang)

        def fmt(ts: Any) -> str:
            try:
                return i18n.fmt_dt(datetime.fromisoformat(str(ts)))
            except ValueError:
                return ""
        out["at_iso"] = m.get("at", "")
        out["at_fmt"] = fmt(m.get("at", ""))
        out["history"] = [{**{k: h.get(k, "") for k in ("action", "level", "status", "by", "note", "comment")},
                           "at_fmt": fmt(h.get("at", ""))} for h in (m.get("history") or []) if isinstance(h, dict)]
        return out

    def mark_comments() -> list[str]:
        """Comentários prontos da janela "Tratar" (web.marks_comments no settings.yaml; [] desliga)."""
        raw = (settings().get("web") or {}).get("marks_comments", MARK_COMMENTS)
        if not isinstance(raw, list):
            return [_(c) for c in MARK_COMMENTS]
        return [" ".join(str(c).split())[:80] for c in raw if str(c).strip()][:12]

    def _wants_json() -> bool:
        return request.headers.get("X-Requested-With") == "fetch" or \
            "application/json" in request.headers.get("Accept", "")

    def _mark_reply(ok: bool, error: str = "", mark: dict[str, Any] | None = None, code: int = 200):
        if _wants_json():
            return Response(json.dumps({"ok": ok, "error": error, "mark": mark}, ensure_ascii=False),
                            status=code if not ok else 200, mimetype="application/json")
        flash(error if not ok else _("Tratativa registrada."), "error" if not ok else "ok")
        return redirect(url_for("marks_page"))

    @app.get("/static/tratativas.js")
    def marks_js():
        return _js_response("marks_js")

    @app.get("/tratativas")
    def marks_page():
        show = request.args.get("ver", "ativas")
        rows = [_mark_view(m) for m in marks_store.load().values() if can_view(m.get("module", ""))]
        if show == "ativas":
            rows = [r for r in rows if r["active"] or r["status"] == "nao_validado"]
        rows.sort(key=lambda r: r["at_iso"], reverse=True)
        rows.sort(key=lambda r: (0 if r["status"] == "nao_validado" else 1 if r["active"] else 2))
        rows, P = paginate(rows, _("tratativa(s)"))
        return render_template("marks.html", rows=rows, P=P, show=show, ACTIONS=i18n.lazy_dict(MARK_ACTIONS), MSTATUS=i18n.lazy_dict(MARK_STATUS),
                               LV={"critical": _("CRÍTICO"), "warning": _("ALERTA"), "info": "INFO"},
                               MODLAB=i18n.lazy_dict(MODULE_LABELS), can_mark=lambda m: is_admin() or can_exec(m))

    @app.get("/tratativas/estado")
    def marks_state():
        name = request.args.get("r", "")
        if not REPORT_NAME.match(name) or _report_module(name) not in MARK_MODULES:
            abort(404)
        mod = _report_module(name)
        if not can_view(mod):
            abort(403)
        try:
            gen_at = datetime.fromtimestamp((reports_dir() / name).stat().st_mtime).isoformat(timespec="seconds")
        except OSError:
            gen_at = ""
        marks = {k: _mark_view(m) for k, m in marks_store.load().items() if m.get("module") == mod}
        return Response(json.dumps({"generated": gen_at, "marks": marks}, ensure_ascii=False),
                        mimetype="application/json")

    @app.post("/tratativas/marcar")
    def marks_set():
        name = request.form.get("report", "")
        if not REPORT_NAME.match(name) or _report_module(name) not in MARK_MODULES:
            return _mark_reply(False, _("relatório inválido"), code=400)
        mod = _report_module(name)
        if not (is_admin() or can_exec(mod)):
            return _mark_reply(False, _("seu perfil não pode tratar problemas deste módulo"), code=403)
        path = reports_dir() / name
        try:
            doc = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return _mark_reply(False, _("relatório não encontrado"), code=404)
        f = {k: " ".join(request.form.get(k, "").split())[:500] for k in ("device", "subject", "message")}
        if not f["device"] or f'data-jump="{_html.escape(f["device"], quote=True)}"' not in doc:
            return _mark_reply(False, _("equipamento não encontrado no relatório"), code=400)
        k = request.form.get("k", "")
        if not (re.fullmatch(r"[0-9a-f]{20}", k) and f'data-k="{k}"' in doc):
            k = issue_key(mod, f["device"], f["subject"], f["message"])
        try:
            m = marks_store.set(key=k, module=mod, report=name, by=g.user["name"],
                                severity=request.form.get("severity", ""), action=request.form.get("action", ""),
                                level=request.form.get("level", ""), comment=request.form.get("comment", ""), **f)
        except ValueError as exc:
            return _mark_reply(False, str(exc), code=400)
        except OSError as exc:
            return _mark_reply(False, _("não foi possível gravar state/tratativas.json: {exc}", exc=exc.strerror or exc), code=500)
        audit("tratativa", f'{f["device"]} · {f["subject"]}', modulo=mod, acao=m["action"], nivel=m["level"],
              relatorio=name, comentario=m["comment"])
        return _mark_reply(True, mark=_mark_view(m))

    @app.post("/tratativas/remover")
    def marks_remove():
        k = request.form.get("k", "")
        cur = marks_store.load().get(k) if re.fullmatch(r"[0-9a-f]{20}", k) else None
        if not cur:
            return _mark_reply(False, _("marcação não encontrada"), code=404)
        if not (is_admin() or can_exec(cur.get("module", ""))):
            return _mark_reply(False, _("seu perfil não pode tratar problemas deste módulo"), code=403)
        m = marks_store.remove(k, g.user["name"])
        audit("tratativa-removida", f'{cur.get("device")} · {cur.get("subject")}', modulo=cur.get("module"),
              acao=cur.get("action"))
        return _mark_reply(True, mark=_mark_view(m) if m else None)

    # ------------------------------------------------------------------ relatório executivo
    @app.route("/executivo", methods=["GET", "POST"])
    def executive():
        """Relatório executivo de quedas a partir do histórico (sem acessar a rede) — qualquer perfil."""
        from ..modules import REGISTRY
        if not can_view("executivo"):
            abort(403, _("seu grupo não tem acesso ao relatório executivo"))
        if request.method == "POST":
            if not can_exec("executivo"):
                abort(403, _("seu grupo pode ver, mas não gerar o relatório executivo"))
            f = request.form
            args = ["executive-report"]
            if f.get("mode") == "dates":
                for key, opt in (("since", "--since"), ("until", "--until")):
                    v = f.get(key, "").strip()
                    if v:
                        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                            flash(_("Data inválida (use o calendário)."), "error")
                            return redirect(url_for("executive"))
                        args += [opt, v]
                if "--since" not in args:
                    flash(_("Informe a data de início."), "error")
                    return redirect(url_for("executive"))
            else:
                days = f.get("days", "7").strip()
                if not days.isdigit() or not 1 <= int(days) <= 366:
                    flash(_("Período: 1 a 366 dias."), "error")
                    return redirect(url_for("executive"))
                args += ["--days", days]
            for m in f.getlist("modules"):
                if m in REGISTRY:
                    args += ["-m", m]
            if f.get("json") == "1":
                args.append("--json")
            title = f.get("pdf_title", "").strip()
            if title:
                from ..core.pdf import PdfError, safe_pdf_name
                try:
                    args += ["--pdf-title", safe_pdf_name(title)]
                except PdfError as exc:
                    flash(str(exc), "error")
                    return redirect(url_for("executive"))
            elif f.get("pdf") == "1":
                args.append("--pdf")
            try:
                jid = jobs.start(args, g.user["name"], _("Relatório executivo (") + " ".join(args[1:]) + ")")
            except RuntimeError as exc:
                flash(str(exc), "error")
                return redirect(url_for("executive"))
            audit("executivo", " ".join(args[1:]), job=jid)
            return redirect(url_for("run_view", jid=jid))
        rows = [r for r in list_reports() if r["module"] == "executivo"][:50]
        return render_template("executive.html", rows=rows, modules=[(k, _(MODULE_LABELS.get(k, k))) for k in REGISTRY],
                               today=datetime.now().strftime("%Y-%m-%d"))

    # ------------------------------------------------------------------ equipamentos
    def inv_meta() -> dict[str, Any]:
        from ..core.overrides import CATALOG, LEVEL_LABEL
        raw = raw_inventory()
        groups = sorted((raw.get("groups") or {}).keys())
        creds = sorted((settings().get("credentials") or {}).keys())
        plats = list(PLATFORMS) + [p for p in SERIES_ALIASES if p not in PLATFORMS]
        tags = {str(t).lower() for x in (raw.get("devices") or []) if isinstance(x, dict)
                for t in ([x["tags"]] if isinstance(x.get("tags"), str) else (x.get("tags") or []))}
        for gv in (raw.get("groups") or {}).values():
            if isinstance(gv, dict):
                tags.update(str(t).lower() for t in ([gv["tags"]] if isinstance(gv.get("tags"), str)
                                                     else (gv.get("tags") or [])))
        counts: dict[str, int] = {}
        for d in devices_safe()[0]:                       # tags efetivas: as do equipamento e as do grupo
            for t in {x.lower() for x in d.tags}:
                counts[t] = counts.get(t, 0) + 1
        tags = sorted({t for t in tags if t} | set(counts))
        squash: dict[str, list[str]] = {}                 # regiao-sul, regiao_sul e regiaosul: a mesma tag?
        for t in tags:
            squash.setdefault(re.sub(r"[^a-z0-9]", "", t), []).append(t)
        similar = {t: [o for o in squash[re.sub(r"[^a-z0-9]", "", t)] if o != t] for t in tags}
        return {"groups": groups, "credentials": creds, "platforms": plats, "catalog": i18n.lazy_dict(CATALOG),
                "levels": i18n.lazy_dict(LEVEL_LABEL), "tags": tags, "tag_counts": counts,
                "tag_similar": {t: v for t, v in similar.items() if v},
                "jump_hosts": sorted((settings().get("jump_hosts") or {}).keys())}

    @app.get("/equipamentos")
    def hosts():
        devs, inv_err = devices_safe()
        q = request.args.get("q", "").strip().lower()
        tag = request.args.get("tag", "").strip().lower()
        want = {t.strip() for t in re.split(r"[,;]+", tag) if t.strip()}       # várias tags: qualquer uma (OU)
        adm = is_admin()            # perfil de credencial e jump host: só quem tem acesso total (busca e colunas)
        rows = [d for d in devs if (not q or q in " ".join([d.name, d.host, d.platform, d.site, d.role,
                                                              *((d.credential, d.jump_host) if adm else ()),
                                                              *d.tags]).lower())
                and (not want or want & {t.lower() for t in d.tags})]
        raw = {str(x.get("name")): x for x in (raw_inventory().get("devices") or []) if isinstance(x, dict)}
        rows, P = paginate(rows, _("equipamento(s)"))
        return render_template("hosts.html", rows=rows, P=P, total=len(devs), q=q, tag=tag, inv_err=inv_err, raw=raw,
                               meta=inv_meta(), inv_path=inventory_path)

    def _device_form() -> dict[str, Any]:
        f = request.form
        name = f.get("name", "").strip()
        host = f.get("host", "").strip()
        if not DEVICE_NAME_RE.match(name):
            raise ValueError(_("nome: letras, números, ponto, -, _ ou : (até 64)"))
        if not HOST_RE.match(host):
            raise ValueError(_("host: IP ou nome DNS válido"))
        plat = f.get("platform", "").strip()
        if plat not in PLATFORMS and plat not in SERIES_ALIASES:
            raise ValueError(_("plataforma inválida"))
        port = f.get("port", "").strip() or "22"
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError(_("porta inválida"))
        out: dict[str, Any] = {"name": name, "host": host, "platform": plat, "port": int(port)}
        for k in ("group", "site", "role", "credential", "series", "jump_host"):
            v = f.get(k, "").strip()
            if v and not FIELD_RE.match(v):
                raise ValueError(_("{k}: caracteres inválidos", k=k))
            out[k] = v
        if out["jump_host"] and out["jump_host"] not in ("direto",) \
                and out["jump_host"] not in (settings().get("jump_hosts") or {}):
            raise ValueError(_("jump host '{jump_host}' não existe (Configurações → Jump hosts)", jump_host=out['jump_host']))
        ov: dict[str, str] = {}
        from ..core.overrides import LEVELS
        for k, lv in zip(f.getlist("ov_key"), f.getlist("ov_level")):
            k = k.strip()
            if not k or not lv:
                continue
            if not re.fullmatch(r"[\w .:/@\-]{1,64}", k) or lv not in LEVELS:
                raise ValueError(_("ajuste de criticidade inválido: {k}", k=k))
            ov[k] = lv
        out["overrides"] = ov
        tags = []
        for t in re.split(r"[,;]+", f.get("tags", "")):
            n = normalize_tag(t)
            if n and n not in tags:
                tags.append(n)
        out["tags"] = tags
        return out

    def _apply_device(node, form: dict[str, Any], defaults_port: int = 22) -> None:
        from ruamel.yaml.comments import CommentedSeq
        node["name"] = form["name"]
        node["host"] = form["host"]
        node["platform"] = form["platform"]
        if form["port"] != defaults_port or "port" in node:
            node["port"] = form["port"]
        for k in ("group", "site", "role", "credential", "series", "jump_host"):
            if form.get(k):
                node[k] = form[k]
            elif k in node:
                del node[k]
        if form["tags"]:
            seq = CommentedSeq(form["tags"])
            seq.fa.set_flow_style()
            node["tags"] = seq
        elif "tags" in node:
            del node["tags"]
        if form.get("overrides"):
            from ruamel.yaml.comments import CommentedMap
            node["severity_overrides"] = CommentedMap(sorted(form["overrides"].items()))
        elif "severity_overrides" in node:
            del node["severity_overrides"]

    @app.route("/equipamentos/novo", methods=["GET", "POST"])
    @app.route("/equipamentos/<name>/editar", methods=["GET", "POST"])
    def host_form(name: str | None = None):
        raw = {str(x.get("name")): x for x in (raw_inventory().get("devices") or []) if isinstance(x, dict)}
        if name is not None and name not in raw:
            abort(404)
        if request.method == "POST":
            if not is_admin():
                abort(403)
            try:
                form = _device_form()
            except ValueError as exc:
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return render_template("host_form.html", name=name, d=request.form, meta=inv_meta(),
                                       ov=dict(zip(request.form.getlist("ov_key"), request.form.getlist("ov_level")))), 400

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap, CommentedSeq
                if data.get("devices") is None:
                    data["devices"] = CommentedSeq()
                if form["group"] and form["group"] not in (data.get("groups") or {}):
                    raise InventoryError(_("grupo '{group}' não existe no inventário", group=form['group']))
                devs = data["devices"]
                names = {str(d.get("name")).lower(): d for d in devs if isinstance(d, dict)}
                if form["name"].lower() in names and (name is None or form["name"].lower() != name.lower()):
                    raise InventoryError(_("já existe um equipamento '{form}'", form=form['name']))
                dport = int((data.get("defaults") or {}).get("port", 22) or 22)
                if name is None:
                    node = CommentedMap()
                    devs.append(node)
                else:
                    node = names[name.lower()]
                _apply_device(node, form, dport)
                return form["name"]

            try:
                inv_edit(mutate)
            except (InventoryError, ValueError) as exc:
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return render_template("host_form.html", name=name, d=request.form, meta=inv_meta(),
                                       ov=dict(zip(request.form.getlist("ov_key"), request.form.getlist("ov_level")))), 400
            audit("equipamento-" + ("novo" if name is None else "editado"), form["name"])
            flash(_("Equipamento {form} gravado.", form=form['name']), "ok")
            return redirect(url_for("hosts", q=form["name"]))
        d = dict(raw.get(name, {})) if name else {"port": 22}
        if isinstance(d.get("tags"), list):
            d["tags"] = ", ".join(map(str, d["tags"]))
        ov = d.get("severity_overrides") if isinstance(d.get("severity_overrides"), dict) else {}
        lim = sum(len(d[m]) for m in _ss.DEVICE_MODULES if isinstance(d.get(m), dict)) if name else 0
        return render_template("host_form.html", name=name, d=d, meta=inv_meta(), ov=dict(ov), lim_count=lim)

    @app.post("/equipamentos/lote")
    @admin_required
    def hosts_bulk():
        sel = [s for s in request.form.getlist("sel") if s]
        action = request.form.get("action", "")
        value = request.form.get("value", "").strip()
        if not sel:
            flash(_("Selecione pelo menos um equipamento."), "error")
            return redirect(url_for("hosts"))
        tagset: list[str] = []
        if action in ("add_tag", "remove_tag"):
            for t in re.split(r"[,;]+", value):
                n_ = normalize_tag(t)
                if n_ and n_ not in tagset:
                    tagset.append(n_)
            if not tagset:
                flash(_("Informe a tag."), "error")
                return redirect(url_for("hosts"))
        if action == "set_credential" and value not in (settings().get("credentials") or {}):
            flash(_("Perfil de credencial inexistente."), "error")
            return redirect(url_for("hosts"))
        if action == "set_jump":
            value = request.form.get("jump_value", "").strip()
            if value and value != "direto" and value not in (settings().get("jump_hosts") or {}):
                flash(_("Jump host inexistente."), "error")
                return redirect(url_for("hosts"))
        wanted = {s.lower() for s in sel}

        def mutate(data):
            from ruamel.yaml.comments import CommentedSeq
            devs = data.get("devices") or []
            n = 0
            for d in list(devs):
                if not isinstance(d, dict) or str(d.get("name", "")).lower() not in wanted:
                    continue
                n += 1
                if action == "delete":
                    devs.remove(d)
                elif action == "set_credential":
                    d["credential"] = value
                elif action == "set_jump":
                    if value:                  # "direto" grava explicitamente (anula o de defaults/grupo)
                        d["jump_host"] = value
                    elif "jump_host" in d:
                        del d["jump_host"]
                else:
                    cur = [str(t) for t in (d.get("tags") or [])] if not isinstance(d.get("tags"), str) \
                        else [d["tags"]]
                    if action == "add_tag":
                        cur += [t for t in tagset if t not in [c.lower() for c in cur]]
                    else:
                        cur = [c for c in cur if c.lower() not in tagset]
                    if cur:
                        seq = CommentedSeq(cur)
                        seq.fa.set_flow_style()
                        d["tags"] = seq
                    elif "tags" in d:
                        del d["tags"]
            return n

        if action not in ("add_tag", "remove_tag", "set_credential", "set_jump", "delete"):
            abort(400)
        try:
            n = inv_edit(mutate)
        except (InventoryError, ValueError) as exc:
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("hosts"))
        audit("equipamentos-lote", ",".join(sel)[:500], acao=action, valor=value)
        tl = ", ".join(tagset)
        labels = {"add_tag": _("tag(s) {tl} adicionada(s)", tl=tl), "remove_tag": _("tag(s) {tl} removida(s)", tl=tl),
                  "set_credential": _("credencial {value} aplicada", value=value), "delete": _("apagados"),
                  "set_jump": (_("jump host {value} vinculado", value=value) if value and value != "direto" else
                               _("acesso direto (sem jump host)") if value else _("jump host removido (vale o do grupo/padrão)"))}
        flash(_("{n} equipamento(s): {action}. (tags herdadas do grupo continuam valendo)", n=n, action=labels[action]), "ok")
        return redirect(url_for("hosts"))

    @app.post("/equipamentos/<name>/apagar")
    @admin_required
    def host_delete(name: str):
        def mutate(data):
            devs = data.get("devices") or []
            for d in list(devs):
                if isinstance(d, dict) and str(d.get("name")) == name:
                    devs.remove(d)
                    return True
            return False
        if inv_edit(mutate):
            audit("equipamento-apagado", name)
            flash(_("Equipamento {v} apagado (há backup do devices.yaml).", v=name), "ok")
        return redirect(url_for("hosts"))

    @app.get("/equipamentos/modelo/<kind>")
    def hosts_template(kind: str):
        """Modelos de importação (TXT e CSV) para baixar."""
        src = {"txt": root / "inventory" / "devices.example.txt", "csv": root / "inventory" / "devices.example.csv"}
        if kind not in src:
            abort(404)
        f = src[kind]
        if not f.is_file():
            f = Path(__file__).resolve().parents[2] / "inventory" / f.name
        if not f.is_file():
            abort(404, _("modelo não encontrado na instalação (inventory/devices.example.*)"))
        return send_file(f, mimetype="text/csv" if kind == "csv" else "text/plain", as_attachment=True,
                         download_name=f"modelo-equipamentos.{kind}", max_age=0)

    @app.route("/equipamentos/importar", methods=["GET", "POST"])
    def hosts_import():
        if request.method == "POST":
            if not is_admin():
                abort(403)
            from ..core.inventory_import import (COLUMN_LABELS, ImportFileError, apply_entries, apply_tag_map,
                                                 decode_upload, new_tags, parse_tag_map, parse_txt, suggest_columns)
            imp_dir = state_dir / "web_import"
            imp_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(imp_dir, 0o700)
            up = request.files.get("file")
            token = request.form.get("token", "")
            if up and up.filename:
                data = up.read()
                try:
                    text = decode_upload(data, up.filename)
                except ImportFileError as exc:
                    flash(_("Arquivo não aceito: {exc}.", exc=exc), "error")
                    return redirect(url_for("hosts_import"))
                token = secrets.token_hex(16)
                fd = os.open(imp_dir / f"{token}.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                fname = up.filename
            elif re.fullmatch(r"[0-9a-f]{32}", token) and (imp_dir / f"{token}.txt").is_file():
                text = (imp_dir / f"{token}.txt").read_text(encoding="utf-8")
                fname = request.form.get("fname", "")[:200]
            else:
                flash(_("Escolha o arquivo TXT, CSV ou XLSX."), "error")
                return redirect(url_for("hosts_import"))
            sug = suggest_columns(text)
            jump_names = sorted((settings().get("jump_hosts") or {}).keys())
            jump_bad = _jump.chain_errors(settings())
            def_jump = request.form.get("jump_default", "").strip().lower()
            if def_jump and def_jump != "direto" and def_jump not in jump_names:
                flash(_("Jump host '{def_jump}' não existe — importação sem jump host padrão.", def_jump=def_jump), "error")
                def_jump = ""
            cols = request.form.getlist("col")
            mapped = bool(cols) and len(cols) == sug["ncols"]
            has_header = request.form.get("has_header") == "1" if mapped else sug["header"]
            try:
                res = parse_txt(text, columns=cols if mapped else None, skip_header=has_header if mapped else None,
                                jump_hosts=jump_names, default_jump=def_jump, jump_problems=jump_bad)
            except ImportFileError as exc:
                if mapped:
                    flash(f"{exc}.", "error")
                    res = parse_txt(text, jump_hosts=jump_names, default_jump=def_jump, jump_problems=jump_bad)
                    mapped = False
                else:
                    flash(_("Arquivo não aceito: {exc}.", exc=exc), "error")
                    return redirect(url_for("hosts_import"))
            except Exception as exc:  # noqa: BLE001
                flash(_("Arquivo não aceito: {exc}.", exc=exc), "error")
                return redirect(url_for("hosts_import"))
            order = cols if mapped else (res.order if res.header else sug["order"])
            try:
                import yaml as _yaml
                from ..core.inventory_import import inventory_tags
                existing = inventory_tags(_yaml.safe_load(inventory_path.read_text(encoding="utf-8")) or {}) \
                    if inventory_path.exists() else set()
            except Exception:  # noqa: BLE001
                existing = set()
            try:
                tagmap = parse_tag_map(request.form.getlist("tagmap"))
            except ImportFileError as exc:
                flash(f"{exc}.", "error")
                tagmap = {}
            bad = [f"{a} → {b}" for a, b in tagmap.items() if b not in existing]
            if bad:                                   # só troca por tag que já existe no inventário
                flash(_("Troca ignorada (a tag de destino não existe no inventário): {bad}.", bad=', '.join(bad)), "error")
                tagmap = {a: b for a, b in tagmap.items() if b in existing}
            tag_used = apply_tag_map(res.entries, tagmap)
            only_new = request.form.get("only_new") == "1"
            replace = request.form.get("replace_tags") == "1"
            preview = request.form.get("apply") != "1"
            if preview:
                rep, _unused, _unused = edit_inventory(inventory_path, lambda d: apply_entries(d, res.entries, only_new, replace),
                                           dry_run=True) if inventory_path.exists() else (None, None, None)
                return render_template("import.html", tagmap=tagmap, tag_used=tag_used, res=res, rep=rep, only_new=only_new, replace=replace,
                                       jump_names=jump_names, def_jump=def_jump,
                                       preview=True, token=token, fname=fname, sug=sug,
                                       order=(order + [""] * sug["ncols"])[:sug["ncols"]], labels=COLUMN_LABELS,
                                       has_header=has_header, mapped=mapped,
                                       newtags=new_tags(res.entries, existing))
            try:
                rep = inv_edit(lambda d: apply_entries(d, res.entries, only_new, replace))
            except (InventoryError, ValueError) as exc:
                flash(_("Não importado: {exc}.", exc=exc), "error")
                return redirect(url_for("hosts_import"))
            (imp_dir / f"{token}.txt").unlink(missing_ok=True)
            audit("importacao", fname, added=len(rep.added), updated=len(rep.updated),
                  colunas=",".join(COLUMN_LABELS.get(c, c) for c in order) if mapped else "detectadas",
                  **({"jump_host": def_jump} if def_jump else {}),
                  **({"tags_trocadas": ", ".join(f"{a}->{b}" for a, b in tagmap.items())} if tagmap else {}))
            flash(_("Importado: {n} novo(s), {n2} atualizado(s), {n3} sem mudança.", n=len(rep.added), n2=len(rep.updated), n3=len(rep.unchanged)), "ok")
            names = [*rep.added, *[n for n, _unused in rep.updated]]
            jid = start_hostkeys(names, _("importação")) if names else None
            if jid:
                flash(_("Buscando as host keys SSH dos equipamentos importados (grava as novas e alerta se alguma mudou) — acompanhe em Coletas."), "ok")
                return redirect(url_for("run_view", jid=jid))
            return redirect(url_for("hosts"))
        return render_template("import.html", preview=False,
                               jump_names=sorted((settings().get("jump_hosts") or {}).keys()), def_jump="")

    # ------------------------------------------------------------------ tags
    @app.get("/tags")
    def tags():
        devs, inv_err = devices_safe()
        count: dict[str, int] = {}
        for d in devs:
            for t in d.tags:
                count[t.lower()] = count.get(t.lower(), 0) + 1
        similar: dict[str, list[str]] = {}
        for t in count:
            similar.setdefault(normalize_tag(t), []).append(t)
        dupes = {k: v for k, v in similar.items() if len(v) > 1}
        return render_template("tags.html", count=sorted(count.items()), dupes=dupes, inv_err=inv_err,
                               untagged=sum(1 for d in devs if not d.tags))

    @app.post("/tags/<action>")
    @admin_required
    def tags_action(action: str):
        from ..core.inventory_import import fix_tags, rename_tag
        old = request.form.get("old", "").strip()
        new = request.form.get("new", "").strip()
        if action == "renomear":
            if not old or not normalize_tag(new):
                flash(_("Informe a tag atual e a nova."), "error")
                return redirect(url_for("tags"))
            ch = inv_edit(lambda d: rename_tag(d, old, normalize_tag(new)))
        elif action == "remover":
            if not old:
                abort(400)
            ch = inv_edit(lambda d: rename_tag(d, old, None))
        elif action == "corrigir":
            ch = inv_edit(lambda d: fix_tags(d, normalize=True))
        else:
            abort(404)
        audit("tags-" + action, old, new=new)
        flash(_("{n} lugar(es) alterado(s) no inventário.", n=len(ch)), "ok")
        return redirect(url_for("tags"))

    # ------------------------------------------------------------------ jump hosts (gateway SSH)
    from ..core import jumphost as _jump

    def _jump_rows() -> list[dict[str, Any]]:
        s = settings()
        devs, _unused = devices_safe()
        rows = []
        for name, sp in sorted(_jump.specs(s).items()):
            rows.append({"name": name, "host": sp.host, "port": sp.port, "credential": sp.credential,
                         "learn": sp.learn_host_keys, "description": sp.description, "via": sp.via,
                         "path": _jump.chain_text(name, s), "path_ok": not _jump.chain_text(name, s).startswith("("),
                         "hops": len(_jump.chain_text(name, s).split(" → ")),
                         "feeds": _jump.users_of(name, s),
                         "used": sum(1 for d in devs if d.jump_host == name),
                         "auth": _("chave") if ((s.get("credentials") or {}).get(sp.credential) or {}).get("key_file")
                         else _("senha"), "cred_issue": _profile_issue(sp.credential, s),
                         "cred_ok": sp.credential in (s.get("credentials") or {})})
        return rows

    def _jump_form() -> dict[str, Any]:
        f = request.form
        name = f.get("name", "").strip().lower()
        host = f.get("host", "").strip()
        port = f.get("port", "22").strip() or "22"
        cred = f.get("credential", "").strip()
        if not _jump.NAME_RE.match(name):
            raise ValueError(_("nome: minúsculas, números, - ou _ (até 32)"))
        if not _jump.HOST_RE.match(host):
            raise ValueError(_("host: IP ou nome DNS válido"))
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError(_("porta inválida"))
        if cred not in (settings().get("credentials") or {}):
            raise ValueError(_("escolha um perfil de credencial (Configurações → Credenciais)"))
        desc = " ".join(f.get("description", "").split())[:120]
        via = f.get("via", "").strip()
        if via:
            s = settings()
            sp = _jump.specs(s)
            if via not in sp:
                raise ValueError(_("o jump host anterior '{via}' não existe", via=via))
            if via == name or via == f.get("old", ""):
                raise ValueError(_("o jump host não pode passar por ele mesmo"))
            # cadeia simulada com a alteração: laço ou mais de MAX_HOPS são recusados antes de gravar
            sim = {k: v for k, v in sp.items() if k != f.get("old", "")}
            sim[name] = _jump.JumpSpec(name, host, int(port), cred, via=via)
            for k, v in list(sim.items()):
                if v.via == f.get("old", "") and f.get("old", ""):
                    sim[k] = _jump.JumpSpec(v.name, v.host, v.port, v.credential, via=name)
            try:
                for k in sim:
                    _jump.chain(k, s, sim)
            except _jump.JumpHostError as exc:
                raise ValueError(str(exc)) from None
        return {"name": name, "host": host, "port": int(port), "credential": cred,
                "learn_host_keys": f.get("learn_host_keys") == "1", "description": desc, "via": via}

    @app.get("/jump-hosts")
    @admin_required
    def jump_hosts():
        return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(), creds=sorted((settings().get("credentials") or {})),
                               test=None, strict=(settings().get("ssh") or {}).get("strict_host_key_checking", True))

    @app.post("/jump-hosts/gravar")
    @admin_required
    def jump_save():
        old = request.form.get("old", "")
        try:
            jf = _jump_form()
        except ValueError as exc:
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("jump_hosts"))

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("jump_hosts") is None:
                data["jump_hosts"] = CommentedMap()
            jh = data["jump_hosts"]
            if jf["name"] in jh and jf["name"] != old:
                raise ValueError(_("já existe o jump host '{jf}'", jf=jf['name']))
            node = CommentedMap([("host", jf["host"]), ("port", jf["port"]), ("credential", jf["credential"]),
                                 ("learn_host_keys", jf["learn_host_keys"])])
            if jf["via"]:
                node["via"] = jf["via"]
            if jf["description"]:
                node["description"] = jf["description"]
            if old and old in jh and old != jf["name"]:
                del jh[old]
                for other in jh.values():                  # renomeado: quem passava por ele segue passando
                    if isinstance(other, dict) and other.get("via") == old:
                        other["via"] = jf["name"]
            jh[jf["name"]] = node
        if old and old != jf["name"]:
            devs, _unused = devices_safe()
            if any(d.jump_host == old for d in devs):
                flash(_("O jump host {old} está em uso: troque nos equipamentos antes de renomear.", old=old), "error")
                return redirect(url_for("jump_hosts"))
        try:
            settings_edit(mutate)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("jump_hosts"))
        audit("jump-host-" + ("editado" if old else "novo"), jf["name"], host=f"{jf['host']}:{jf['port']}",
              credencial=jf["credential"], aprende_chaves=jf["learn_host_keys"], via=jf["via"] or "-")
        flash(_("Jump host {jf} gravado.", jf=jf['name']), "ok")
        return redirect(url_for("jump_hosts"))

    @app.post("/jump-hosts/<name>/apagar")
    @admin_required
    def jump_delete(name: str):
        devs, _unused = devices_safe()
        used = [d.name for d in devs if d.jump_host == name]
        if used:
            flash(_("O jump host {v} é usado por {n} equipamento(s); desvincule antes.", v=name, n=len(used)), "error")
            return redirect(url_for("jump_hosts"))
        feeds = _jump.users_of(name, settings())
        if feeds:
            flash(_("Os jump hosts {feeds} passam por {v}; troque o 'via' deles antes.", feeds=', '.join(feeds), v=name), "error")
            return redirect(url_for("jump_hosts"))

        def mutate(data):
            if name not in (data.get("jump_hosts") or {}):
                raise ValueError(_("não existe"))
            del data["jump_hosts"][name]
        try:
            settings_edit(mutate)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não apagado: {exc}.", exc=exc), "error")
            return redirect(url_for("jump_hosts"))
        audit("jump-host-apagado", name)
        flash(_("Jump host {v} apagado.", v=name), "ok")
        return redirect(url_for("jump_hosts"))

    @app.post("/jump-hosts/<name>/testar")
    @admin_required
    def jump_test(name: str):
        """Conecta no jump host: fingerprint, se ela já está no known_hosts, login e se dá para aprender chaves."""
        s = settings()
        sp = _jump.specs(s).get(name)
        if sp is None:
            abort(404)
        ssh_cfg = s.get("ssh") or {}
        res: dict[str, Any] = {"name": name, "steps": []}
        if sp.via:
            res["steps"].append(("ok", _("Caminho: {s} (alcançado por {via}).", s=_jump.chain_text(name, s), via=sp.via)))
            _jump.close_all()
        try:
            key = _jump.hop_key(name, dict(s, _env=_dotenv()), timeout=float(ssh_cfg.get("conn_timeout", 15)))
            res["fp"], res["ktype"] = _jump.fingerprint(key), key.get_name()
            known = _jump._host_keys(ssh_cfg).lookup(_jump.hostspec(sp.host, sp.port))
            res["known"] = bool(known) and any(k.asbytes() == key.asbytes() for k in known.values())
            res["mismatch"] = bool(known) and not res["known"]
            res["steps"].append(("ok", _("Jump host respondeu: chave {get_name} {fp}", get_name=key.get_name(), fp=res['fp'])))
        except Exception as exc:  # noqa: BLE001
            _jump.close_all()
            res["steps"].append(("erro", _("Não consegui conectar em {host}:{port}", host=sp.host, port=sp.port)
                                         + (_(" (por {via})", via=sp.via) if sp.via else "") + f": {exc}"))
            return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(), creds=sorted((s.get("credentials") or {})),
                                   test=res, strict=ssh_cfg.get("strict_host_key_checking", True))
        if res["mismatch"]:
            res["steps"].append(("erro", _("A chave é DIFERENTE da gravada no known_hosts (troca de servidor ou ataque) — confira antes de qualquer coisa.")))
        elif not res["known"] and ssh_cfg.get("strict_host_key_checking", True):
            res["steps"].append(("alerta", _("Chave ainda não está no known_hosts: confira a fingerprint com quem administra o jump host e clique em Confiar.")))
        elif _profile_issue(sp.credential, s):
            res["steps"].append(("erro", _("Login não testado: {s}.", s=_profile_issue(sp.credential, s))))
        else:
            _jump.close_all()
            try:
                c = _jump.client(name, s, env=_dotenv())
                kf = ((s.get("credentials") or {}).get(sp.credential) or {}).get("key_file")
                res["steps"].append(("ok", _("Login com o perfil {credential} aceito", credential=sp.credential)
                                           + (_(" (chave SSH).") if kf else ".")))
                try:
                    _i, out, _e = c.exec_command("command -v ssh-keygen || echo SEM", timeout=10)
                    has = "SEM" not in out.read(4096).decode("utf-8", "replace")
                except Exception:  # noqa: BLE001 — sem exec (só encaminhamento ou só SFTP)
                    has = None
                if has:
                    res["steps"].append(("ok", _("ssh-keygen disponível: dá para aprender as chaves que o jump host já conhece.")))
                else:
                    try:
                        c.open_sftp().close()
                        sftp_ok = True
                    except Exception:  # noqa: BLE001
                        sftp_ok = False
                    why = _("Sem ssh-keygen no jump host") if has is False else _("O jump host não aceita comandos")
                    res["steps"].append(("ok", _("{why}: o toolkit lê o known_hosts dele por SFTP (fallback) para aprender as chaves.", why=why)) if sftp_ok else
                                        ("alerta", _("{why} e não tem SFTP: as chaves dos equipamentos precisam estar no known_hosts deste servidor (Host keys → Buscar). Instale o openssh-client no jump host para o aprendizado funcionar.", why=why)))
            except Exception as exc:  # noqa: BLE001
                res["steps"].append(("erro", str(exc)))
            finally:
                _jump.close_all()
        audit("jump-host-teste", name, resultado=res["steps"][-1][0])
        return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(), creds=sorted((s.get("credentials") or {})),
                               test=res, strict=ssh_cfg.get("strict_host_key_checking", True))

    @app.post("/jump-hosts/<name>/testar-caminho")
    @admin_required
    def jump_test_chain(name: str):
        """Testa a cadeia inteira até o jump host (rede, host key e login em cada salto) e mostra onde parou."""
        s = settings()
        if name not in _jump.specs(s):
            abort(404)
        ssh_cfg = s.get("ssh") or {}
        r = _jump.test_chain(name, s, env=_dotenv(), timeout=float(ssh_cfg.get("conn_timeout", 15)))
        res: dict[str, Any] = {"name": name, "steps": [], "chain": r}
        if r.get("error"):
            res["steps"].append(("erro", _("Caminho inválido: {error}", error=r['error'])))
        elif r["ok"]:
            res["steps"].append(("ok", _("Caminho completo: {path} ({n} saltos).", path=' → '.join(r['path']), n=len(r['path']))))
        else:
            h = r["hops"][-1]
            res["steps"].append(("erro", _("Parou no salto {n} de {n2} ({h}), etapa {etapa}: {msg}.", n=h['n'], n2=len(r['path']), h=h['name'], etapa=_(h['etapa']), msg=h['msg'])))
        audit("jump-host-teste-caminho", name, caminho=" > ".join(r.get("path") or []),
              resultado="ok" if r["ok"] else f"parou em {r.get('stopped') or name}")
        return render_template("jump_hosts.html", max_hops=_jump.MAX_HOPS, rows=_jump_rows(),
                               creds=sorted((s.get("credentials") or {})), test=res,
                               strict=ssh_cfg.get("strict_host_key_checking", True))

    @app.post("/jump-hosts/<name>/confiar")
    @admin_required
    def jump_trust(name: str):
        s = settings()
        sp = _jump.specs(s).get(name)
        if sp is None:
            abort(404)
        ssh_cfg = s.get("ssh") or {}
        want = request.form.get("fp", "")
        try:
            key = _jump.hop_key(name, dict(s, _env=_dotenv()), timeout=float(ssh_cfg.get("conn_timeout", 15)))
        except Exception as exc:  # noqa: BLE001
            flash(_("Não consegui conectar em {host}:{port}: {exc}", host=sp.host, port=sp.port, exc=exc), "error")
            return redirect(url_for("jump_hosts"))
        finally:
            _jump.close_all()
        fp = _jump.fingerprint(key)
        if fp != want:
            flash(_("A chave mudou entre o teste e a confirmação — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("jump_hosts"))
        known = _jump._host_keys(ssh_cfg).lookup(_jump.hostspec(sp.host, sp.port))
        if known:
            flash(_("Já existe outra chave gravada para este jump host no known_hosts — remova a antiga (Host keys) antes de confiar numa nova."), "error")
            return redirect(url_for("jump_hosts"))
        path = _jump.save_known_host(ssh_cfg, sp.host, sp.port, key, note=f"jump host {name} confirmado no painel "
                                     f"por {g.user['name']} ({fp})")
        audit("jump-host-confiar", name, chave=f"{key.get_name()} {fp}", arquivo=str(path))
        flash(_("Chave {fp} do jump host {v} gravada em {path}.", fp=fp, v=name, path=path), "ok")
        return redirect(url_for("jump_hosts"))

    # ------------------------------------------------------------------ credenciais
    @app.get("/credenciais")
    @admin_required
    def credentials(ctest: dict[str, Any] | None = None):
        s = settings()
        devs, _unused = devices_safe()
        have = envfile.defined(env_path)
        rows = []
        for name, cfg in sorted((s.get("credentials") or {}).items()):
            cfg = cfg or {}
            pw_env = cfg.get("password_env", "")
            rows.append({"name": name, "username": cfg.get("username") or (f"${cfg['username_env']}"
                                                                          if cfg.get("username_env") else ""),
                         "user_env": cfg.get("username_env", ""), "user_ok": bool(cfg.get("username")) or
                         cfg.get("username_env", "") in have, "pw_env": pw_env, "pw_ok": pw_env in have,
                         "key": cfg.get("key_file", ""), "used": sum(1 for d in devs if d.credential == name),
                         "jumps": sorted(j for j, sp in _jump.specs(s).items() if sp.credential == name),
                         "kp_env": cfg.get("key_passphrase_env", ""),
                         "kp_ok": cfg.get("key_passphrase_env", "") in have, **_pubkey(cfg.get("key_file", "")),
                         "issue": _profile_issue(name, s)})
        return render_template("credentials.html", rows=rows, env_path=env_path, keys_dir=_keys_dir(),
                               devnames=sorted(d.name for d in devs), ctest=ctest)

    def _dotenv() -> dict[str, Any]:
        """Variáveis do .env só para uma ação do painel (testar jump host) — não entram no ambiente do processo."""
        try:
            from dotenv import dotenv_values
            return {k: v for k, v in dotenv_values(env_path).items() if v} if env_path.is_file() else {}
        except OSError:
            return {}

    def _keys_dir() -> Path:
        return state_dir / "ssh_keys"

    def _pubkey(key_file: str) -> dict[str, Any]:
        """Chave pública (para o authorized_keys) e fingerprint de uma chave privada; nunca o conteúdo privado."""
        if not key_file:
            return {}
        kf = Path(key_file).expanduser()
        out: dict[str, Any] = {"key_exists": kf.is_file()}
        pub = kf.with_name(kf.name + ".pub")
        line = ""
        try:
            if pub.is_file() and pub.stat().st_size < 16384:
                line = pub.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
        except (OSError, IndexError):
            line = ""
        if not line and kf.is_file():
            try:
                import paramiko
                k = paramiko.PKey.from_path(str(kf))
                line = f"{k.get_name()} {k.get_base64()}"
            except Exception:  # noqa: BLE001 — cifrada com senha, formato desconhecido
                line = ""
        if line:
            parts = line.split()
            if len(parts) >= 2:
                import base64 as _b64
                import hashlib as _hl
                try:
                    out["fp"] = "SHA256:" + _b64.b64encode(_hl.sha256(_b64.b64decode(parts[1])).digest()) \
                        .decode().rstrip("=")
                except Exception:  # noqa: BLE001
                    pass
                out["pub"] = " ".join(parts[:2]) + " noc-toolkit"
        return out

    def _gen_key(name: str) -> Path:
        """Chave ed25519 nova para o perfil em state/ssh_keys/<perfil>_ed25519 (600) + .pub."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519
        kd = _keys_dir()
        kd.mkdir(parents=True, exist_ok=True)
        os.chmod(kd, 0o700)
        path = kd / f"{name}_ed25519"
        k = ed25519.Ed25519PrivateKey.generate()
        priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
                               serialization.NoEncryption())
        pub = k.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise FileExistsError(str(path)) from None
        with os.fdopen(fd, "wb") as fh:
            fh.write(priv)
        pf = path.with_name(path.name + ".pub")
        pf.write_bytes(pub + f" noc-toolkit-{name}\n".encode())
        os.chmod(pf, 0o644)
        return path

    def _profile_issue(profile: str, s: dict[str, Any] | None = None) -> str:
        """O que falta para o perfil logar sem terminal (como roda o painel, o cron e as coletas) — "" = pronto."""
        s = s or settings()
        cfg = (s.get("credentials") or {}).get(profile)
        if cfg is None:
            return _("o perfil '{profile}' não existe (Configurações → Credenciais)", profile=profile)
        cfg = cfg or {}
        env = _dotenv()
        unreadable = env_path.exists() and not os.access(env_path, os.R_OK)
        where = (_("o painel não consegue ler {env_path} (dono/permissão: o arquivo precisa ser do usuário do serviço, chmod 600)", env_path=env_path)) if unreadable else ""

        def has(var: Any) -> bool:
            return bool(var) and bool(env.get(str(var)) or os.environ.get(str(var)))
        if not cfg.get("username") and not has(cfg.get("username_env")):
            return where or (_("o perfil '{profile}' está sem usuário — Credenciais → {profile} → Gravar usuário", profile=profile))
        kf = cfg.get("key_file")
        if kf:
            k = Path(str(kf)).expanduser()
            if not k.is_file() or not os.access(k, os.R_OK):
                return _("a chave {k} do perfil '{profile}' não existe ou o serviço não consegue ler", k=k, profile=profile)
            if cfg.get("key_passphrase_env") and not has(cfg["key_passphrase_env"]):
                return where or _("a senha da chave do perfil '{profile}' ({key_passphrase_env}) não está no .env", profile=profile, key_passphrase_env=cfg['key_passphrase_env'])
            return ""
        if not has(cfg.get("password_env")):
            return where or (_("o perfil '{profile}' está sem senha — Credenciais → {profile} → senha / chave → Gravar senha (ou Gerar chave ed25519)", profile=profile))
        return ""

    def _login_test(dev: Any, profile: str, s: dict[str, Any]) -> dict[str, Any]:
        """Abre e fecha uma sessão SSH no equipamento com o perfil (pelo jump host dele): só login, nada é alterado."""
        import time as _time

        from ..core.connection import SSHSession, classify_error
        from ..core.credentials import resolve_credential
        from ..core.sshinfo import host_lookup_key
        res: dict[str, Any] = {"profile": profile, "device": dev.name, "addr": host_lookup_key(dev),
                               "platform": dev.platform_label, "via": dev.jump_host, "steps": [], "ok": False}
        issue = _profile_issue(profile, s)
        jspec = _jump.specs(s).get(dev.jump_host) if dev.jump_host else None
        jissue = (_("o jump host '{jump_host}' não existe (Configurações → Jump hosts)", jump_host=dev.jump_host) if dev.jump_host and
                  jspec is None else _profile_issue(jspec.credential, s) if jspec else "")
        if issue:
            res["steps"].append(("erro", _("Login não testado: {issue}.", issue=issue)))
        elif jissue:
            res["steps"].append(("erro", _("Login não testado: jump host {jump_host}: {jissue}.", jump_host=dev.jump_host, jissue=jissue)))
        else:
            env = _dotenv()
            run_s = dict(s, _env=env, general={**(s.get("general") or {}), "state_dir": str(state_dir)})
            t0 = _time.monotonic()
            try:
                cred = resolve_credential(profile, run_s, interactive=False, env=env)
                res["method"] = _("chave SSH") if cred.key_file else _("senha")
                if dev.jump_host:
                    res["steps"].append(("ok", _("Acesso pelo jump host {jump_host}.", jump_host=dev.jump_host)))
                with SSHSession(dev, cred, s["ssh"], settings=run_s) as sess:
                    res["elapsed"] = _time.monotonic() - t0
                    if sess.jump_key == "aprendida":
                        res["steps"].append(("ok", _("Host key do equipamento aceita: o jump host já a conhecia (gravada no known_hosts).")))
                    prompt = (getattr(sess.conn, "base_prompt", "") or "").strip()
                    res["steps"].append(("ok", _("Login aceito com o perfil {profile} ({method}) em {elapsed:.1f}s", profile=profile, method=res['method'], elapsed=res['elapsed']) + (_(" — prompt {prompt}", prompt=prompt) if prompt else "")
                                         + "."))
                    try:
                        info = sess.ssh_info() or {}
                    except Exception:  # noqa: BLE001
                        info = {}
                    res["ssh"] = {k: v for k, v in info.items() if k in ("kex", "host_key", "cipher", "server") and v}
                    res["ok"] = True
            except Exception as exc:  # noqa: BLE001
                res["elapsed"] = _time.monotonic() - t0
                msg = classify_error(exc)
                if i18n.has_text(msg, N_("Host key desconhecida")):
                    msg += _(" Busque a chave em Equipamentos → Host keys → Buscar as que faltam e teste de novo.")
                res["steps"].append(("erro", msg))
            finally:
                if dev.jump_host:
                    _jump.close_all()
        return res

    # ------------------------------------------------------------------ falhas de autenticação
    from ..core.authfail import AuthFailures

    def _authfails() -> AuthFailures:
        return AuthFailures(state_dir, (settings().get("general") or {}).get("state_group"))

    # "Testar todos" roda fora da requisição: um login de cada vez passa fácil do limite do nginx (120 s).
    # Um por vez de propósito: cada teste fecha as sessões com os jump hosts ao terminar.
    _af_lock = threading.Lock()
    _af_scan: dict[str, Any] = {"running": False, "done": 0, "total": 0, "last": None}

    _sha1_lock = threading.Lock()
    _sha1_scan: dict[str, Any] = {"running": False, "done": 0, "total": 0, "last": None}

    def _ssh_rows() -> dict[str, Any]:
        from ..core.sshlegacy import SshAlgos
        data = SshAlgos(state_dir).load()
        devs, _unused = devices_safe()
        raw = {str(x.get("name")): x for x in (raw_inventory().get("devices") or []) if isinstance(x, dict)}
        glob = bool((settings().get("ssh") or {}).get("legacy_algorithms", True))
        rows, modern = [], 0
        for d in devs:
            e = data.get(d.name)
            if not e:
                continue
            eff = d.vars.get("legacy_ssh")
            if e.get("legacy"):
                rows.append({"name": d.name, **e, "legacy_dev": raw.get(d.name, {}).get("legacy_ssh"),
                             "legacy_eff": glob if eff is None else bool(eff), "from_group": eff is not None and
                             "legacy_ssh" not in raw.get(d.name, {})})
            else:
                modern += 1
        rows.sort(key=lambda r: (r.get("legacy_dev") is True, r["name"]))
        return {"rows": rows, "modern": modern, "seen": len([d for d in devs if d.name in data]),
                "total": len(devs), "glob": glob, "missing": [r["name"] for r in rows if not r.get("legacy_dev")
                                                               and not r.get("from_group")]}

    @app.route("/equipamentos/ssh-sha1", methods=["GET", "POST"])
    @admin_required
    def ssh_sha1_page():
        """Equipamentos que ainda negociam SSH com SHA-1, para liberar o legado só neles (legacy_ssh: true)."""
        if request.method == "POST":
            action = request.form.get("action", "")
            names = [n for n in request.form.getlist("name") if DEVICE_NAME_RE.match(n)][:2000]
            if action in ("liberar", "remover"):
                if not names:
                    flash(_("Marque ao menos um equipamento."), "error")
                    return redirect(url_for("ssh_sha1_page"))
                want = set(names)

                def mutate(data):
                    n = 0
                    for d in data.get("devices") or []:
                        if str(d.get("name")) in want:
                            if action == "liberar":
                                d["legacy_ssh"] = True
                            elif "legacy_ssh" in d:
                                del d["legacy_ssh"]
                            n += 1
                    return n
                inv_edit(mutate)
                audit("ssh-sha1-" + action, f"{len(names)} equipamento(s)", equipamentos=",".join(names)[:500])
                flash((_("SHA-1 liberado (legacy_ssh: true) em ") if action == "liberar" else
                       _("Exceção legacy_ssh removida de ")) + _("{n} equipamento(s).", n=len(names)), "ok")
                return redirect(url_for("ssh_sha1_page"))
            if action == "verificar":
                devs, _unused = devices_safe()
                if not devs:
                    flash(_("Nenhum equipamento no inventário."), "error")
                    return redirect(url_for("ssh_sha1_page"))
                if not _sha1_lock.acquire(blocking=False):
                    flash(_("Já há uma verificação rodando."), "error")
                    return redirect(url_for("ssh_sha1_page"))
                s, who, ip = settings(), g.user["name"], request.remote_addr or ""
                workers = int((s.get("general") or {}).get("workers") or 10)
                _sha1_scan.update(running=True, done=0, total=len(devs),
                                  started=datetime.now().isoformat(timespec="seconds"))

                def prog(n: int, total: int) -> None:
                    _sha1_scan["done"] = n

                def job() -> None:
                    from ..core import audit as _audit
                    from ..core import sshlegacy
                    try:
                        res = sshlegacy.scan(devs, s, workers=workers, progress=prog, state_dir=state_dir)
                        _sha1_scan["last"] = {"when": datetime.now().isoformat(timespec="seconds"),
                                              "sha1": len(res["sha1"]), "atual": len(res["atual"]),
                                              "erro": {n: res["results"][n]["error"] for n in res["erro"]}}
                        _audit.write(log_dir, who, ip, "ssh-sha1-verificacao", f"{len(devs)} equipamento(s)",
                                     sha1=len(res["sha1"]), atual=len(res["atual"]), erro=len(res["erro"]))
                    except Exception as exc:  # noqa: BLE001 — aparece na página
                        _sha1_scan["last"] = {"when": datetime.now().isoformat(timespec="seconds"),
                                              "falha": str(exc)[:300]}
                    finally:
                        _sha1_scan["running"] = False
                        _sha1_lock.release()
                th = threading.Thread(target=job, name="noc-ssh-sha1", daemon=True)
                th.start()
                th.join(timeout=8.0)
                if th.is_alive():
                    flash(_("Verificação iniciada em {n} equipamento(s) (só a troca de chaves SSH, sem login). A página atualiza sozinha até terminar.", n=len(devs)), "ok")
                return redirect(url_for("ssh_sha1_page"))
            if action in ("desligar-global", "ligar-global"):
                st = _ssh_rows()
                if action == "desligar-global" and st["missing"] and request.form.get("forcar") != "1":
                    flash(_("{n} equipamento(s) ainda negociam SHA-1 sem a exceção legacy_ssh: {missing}{v}. Libere neles primeiro (senão deixam de conectar) ou confirme marcando 'desligar mesmo assim'.", n=len(st['missing']), missing=', '.join(st['missing'][:10]), v='…' if len(st['missing']) > 10 else ''), "error")
                    return redirect(url_for("ssh_sha1_page"))
                val = action == "ligar-global"

                def mutate_s(data):
                    from ruamel.yaml.comments import CommentedMap
                    if data.get("ssh") is None:
                        data["ssh"] = CommentedMap()
                    data["ssh"]["legacy_algorithms"] = val
                settings_edit(mutate_s, origin="Equipamentos → SSH com SHA-1")
                audit("ssh-sha1-global", "ligado" if val else "desligado")
                flash(_("SHA-1 ") + (_("liberado para todos os equipamentos (ssh.legacy_algorithms: true).") if val else
                                  _("desligado; continua só nos equipamentos com legacy_ssh: true.")), "ok")
                return redirect(url_for("ssh_sha1_page"))
            abort(400)
        st = _ssh_rows()
        page, P = paginate(st["rows"], _("equipamento(s)"))
        return render_template("ssh_sha1.html", rows=page, P=P, **{k: v for k, v in st.items() if k != "rows"},
                               nlegacy=len(st["rows"]), scan=dict(_sha1_scan))

    @app.get("/equipamentos/falhas-autenticacao")
    def auth_failures_page():
        """Equipamentos em que o login SSH falhou (um por equipamento; sai da lista quando o login passa).

        Só leitura (GET não grava): quem saiu do inventário só some da tela; o arquivo é limpo pelo "Testar"
        (acesso total). Perfil de credencial e jump host aparecem só para quem tem acesso total."""
        st = _authfails()
        items = st.load()
        devs, _unused = devices_safe()
        by = {d.name: d for d in devs}
        if devs:                                # saiu do inventário: fora da tela
            items = {k: v for k, v in items.items() if k in by}
        adm = is_admin()
        rows = []
        for name, e in sorted(items.items(), key=lambda kv: kv[1].get("last", ""), reverse=True):
            d = by.get(name)
            row = {"name": name, **e, "credential_now": d.credential if d else e.get("credential", ""),
                   "jump_now": d.jump_host if d else e.get("jump_host", "")}
            if not adm:
                for k in ("credential", "credential_now", "jump_host", "jump_now"):
                    row[k] = ""
            rows.append(row)
        page, P = paginate(rows, _("equipamento(s)"))
        return render_template("auth_failures.html", rows=page, P=P, total=len(rows), scan=dict(_af_scan))

    def _af_test(name: str, st: AuthFailures, s: dict[str, Any], who: str, ip: str) -> dict[str, Any] | None:
        """Testa um equipamento da lista. Não usa a requisição (g, request): também roda em segundo plano."""
        from ..core import audit as _audit
        devs, _unused = devices_safe()
        dev = next((d for d in devs if d.name == name), None)
        if dev is None:
            st.remove(name)
            return None
        res = _login_test(dev, dev.credential or "default", s)
        now = datetime.now().isoformat(timespec="seconds")
        if res["ok"]:
            st.remove(name)
        else:
            with st.edit() as cur:
                if name in cur:
                    cur[name]["test"] = {"when": now, "by": who, "message": res["steps"][-1][1][:300]}
        _audit.write(log_dir, who, ip, "falha-autenticacao-teste", name, perfil=dev.credential or "default",
                     resultado="ok" if res["ok"] else "falha",
                     motivo="" if res["ok"] else res["steps"][-1][1][:200])
        return res

    @app.post("/equipamentos/falhas-autenticacao/testar")
    @admin_required
    def auth_failures_test():
        s = settings()
        st = _authfails()
        devs, _unused = devices_safe()
        if devs:                                # limpa quem saiu do inventário (a tela só esconde)
            gone = [n for n in st.load() if n not in {d.name for d in devs}]
            if gone:
                with st.edit() as cur:
                    for n in gone:
                        cur.pop(n, None)
        every = request.form.get("all") == "1"
        listed = st.load()
        names = [n for n in (list(listed) if every else [request.form.get("name", "")]) if n in listed]
        if not names:
            flash(_("Equipamento não está na lista."), "error")
            return redirect(url_for("auth_failures_page"))
        if not _af_lock.acquire(blocking=False):
            flash(_("Já há um teste de autenticação rodando. Aguarde terminar."), "error")
            return redirect(url_for("auth_failures_page"))
        who, ip, lang = g.user["name"], request.remote_addr or "", i18n.get()
        if not every:
            n = names[0]
            try:
                res = _af_test(n, st, s, who, ip)
            finally:
                _af_lock.release()
            if res and res["ok"]:
                flash(_("{n}: login aceito com o perfil {profile} ({method}) — saiu da lista.", n=n, profile=res['profile'], method=res.get('method', '')),
                      "ok")
            elif res:
                flash(_("{n}: continua falhando — {steps}", n=n, steps=res['steps'][-1][1]), "error")
            return redirect(url_for("auth_failures_page"))

        def job() -> None:
            ok: list[str] = []
            fail: list[str] = []
            last: dict[str, Any] = {"by": who, "ok": ok, "fail": fail}
            try:
                i18n.set_lang(lang)             # thread nova: sem isto as mensagens sairiam no idioma do sistema
                for i, n in enumerate(names):
                    if n in st.load():          # uma coleta pode ter tirado da lista enquanto os outros eram testados
                        res = _af_test(n, st, s, who, ip)
                        if res is not None:
                            (ok if res["ok"] else fail).append(n)
                    _af_scan["done"] = i + 1
            except Exception as exc:  # noqa: BLE001 — aparece na página
                last["falha"] = str(exc)[:300]
            finally:
                last["when"] = datetime.now().isoformat(timespec="seconds")
                _af_scan.update(running=False, last=last)
                _af_lock.release()
        _af_scan.update(running=True, done=0, total=len(names))
        th = threading.Thread(target=job, name="noc-falhas-auth", daemon=True)
        try:
            th.start()
        except RuntimeError:                    # sem thread disponível: não deixa a tela presa em "em andamento"
            _af_scan["running"] = False
            _af_lock.release()
            raise
        th.join(timeout=8.0)                    # lista curta: o resultado já sai na volta; senão, segue em 2º plano
        return redirect(url_for("auth_failures_page"))

    @app.post("/credenciais/<name>/testar")
    @admin_required
    def credential_test(name: str):
        """Login de verdade com o perfil num equipamento escolhido (só abre a sessão: nada é alterado)."""
        import dataclasses
        s = settings()
        _profile(name)
        devs, _unused = devices_safe()
        dname = request.form.get("device", "").strip()
        dev = next((d for d in devs if d.name == dname), None) or \
            next((d for d in devs if d.name.lower() == dname.lower()), None)
        if dev is None:
            flash(_("Equipamento '{dname}' não está no inventário — escolha um da lista.", dname=dname), "error")
            return redirect(url_for("credentials") + f"#perfil-{name}")
        res = _login_test(dataclasses.replace(dev, credential=name), name, s)
        audit("credencial-teste", name, equipamento=dev.name, resultado="ok" if res["ok"] else "falha",
              motivo="" if res["ok"] else res["steps"][-1][1][:200])
        return credentials(ctest=res)

    @app.post("/credenciais/<name>/chave")
    @admin_required
    def credential_key(name: str):
        """Login por chave SSH no perfil: gerar ed25519, usar um arquivo do servidor ou tirar a chave."""
        cfg = _profile(name)
        action = request.form.get("action", "")
        kd = _keys_dir()
        if action == "gerar":
            if cfg.get("key_file"):
                flash(_("O perfil {v} já usa a chave {key_file}: remova antes de gerar outra.", v=name, key_file=cfg['key_file']), "error")
                return redirect(url_for("credentials"))
            try:
                key_path, kp = str(_gen_key(name)), None
            except FileExistsError as exc:
                flash(_("Já existe {exc}: apague o arquivo no servidor ou use-o em 'Usar chave do servidor'.", exc=exc), "error")
                return redirect(url_for("credentials"))
        elif action == "usar":
            key_path = request.form.get("key_file", "").strip()
            kp = request.form.get("passphrase", "")
            kf = Path(key_path).expanduser()
            if not key_path or not kf.is_absolute() or ".." in kf.parts:
                flash(_("Informe o caminho completo da chave privada no servidor (ex.: /opt/sistemas/noc-toolkit/state/ssh_keys/bastiao_ed25519)."), "error")
                return redirect(url_for("credentials"))
            if not kf.is_file():
                flash(_("Arquivo não encontrado (ou sem permissão para o serviço ler): {kf}.", kf=kf), "error")
                return redirect(url_for("credentials"))
            if kf.stat().st_mode & 0o077:
                flash(_("{kf} pode ser lida por outros usuários: rode chmod 600 {kf} (o SSH recusa chave aberta).", kf=kf),
                      "error")
                return redirect(url_for("credentials"))
            try:
                import paramiko
                paramiko.PKey.from_path(str(kf), passphrase=(kp.encode() if kp else None))
            except paramiko.PasswordRequiredException:
                flash(_("A chave é protegida por senha: informe a senha da chave."), "error")
                return redirect(url_for("credentials"))
            except Exception:  # noqa: BLE001 — não mostra nada do conteúdo
                flash(_("O arquivo não é uma chave privada SSH válida (ou a senha da chave está errada)."), "error")
                return redirect(url_for("credentials"))
            key_path = str(kf)
        elif action == "remover":
            old = str(cfg.get("key_file") or "")

            def mutate_rm(data):
                prof = _cred_node(data, name)
                for k in ("key_file", "key_passphrase_env"):
                    _cred_drop(prof, name, k)
            settings_edit(mutate_rm)
            if cfg.get("key_passphrase_env"):
                envfile.set_var(env_path, str(cfg["key_passphrase_env"]), None)
            removed = False
            if old and Path(old).resolve().parent == kd.resolve() and Path(old).name == f"{name}_ed25519":
                for f in (Path(old), Path(old + ".pub")):        # só a chave que o painel gerou para o perfil
                    f.unlink(missing_ok=True)
                removed = True
            audit("credencial-chave-removida", name, arquivo=old, apagada=removed)
            flash(_("Chave SSH tirada do perfil {v}", v=name) + (_(" (e apagada do servidor).") if removed else
                                                          _("; o arquivo {old} foi mantido.", old=old)), "ok")
            return redirect(url_for("credentials"))
        else:
            abort(400)
        var = "NOC_" + re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_KEY_PASSPHRASE"

        def mutate(data):
            prof = _cred_node(data, name)
            prof["key_file"] = key_path
            if kp:
                prof["key_passphrase_env"] = var
            else:
                _cred_drop(prof, name, "key_passphrase_env")
        try:
            settings_edit(mutate)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("credentials"))
        if kp:
            envfile.set_var(env_path, var, kp)
        audit("credencial-chave-" + ("gerada" if action == "gerar" else "definida"), name, arquivo=key_path,
              senha_da_chave=bool(kp))
        flash(_("Perfil {v} passa a entrar com a chave {key_path}", v=name, key_path=key_path) + (
            _(". Copie a chave pública abaixo para o ~/.ssh/authorized_keys do usuário no jump host/equipamento.")
            if action == "gerar" else "."), "ok")
        return redirect(url_for("credentials") + f"#perfil-{name}")

    def _cred_node(data: Any, name: str) -> Any:
        """Perfil `name` no settings.yaml para editar. Um perfil que só existe pelo padrão interno (ex.: "default"
        sem a seção credentials no arquivo) é criado no arquivo com os valores que estão valendo."""
        from ruamel.yaml.comments import CommentedMap
        if data.get("credentials") is None:
            data["credentials"] = CommentedMap()
        creds = data["credentials"]
        if creds.get(name) is None:
            base = (DEFAULTS.get("credentials") or {}).get(name) or {}
            creds[name] = CommentedMap((k, v) for k, v in base.items())
        return creds[name]

    def _cred_drop(prof: Any, name: str, key: str) -> None:
        """Tira `key` do perfil. Se o padrão interno tem essa chave (ex.: username_env do "default"), grava null:
        só apagar a linha faria o padrão voltar a valer na mesclagem."""
        if key in ((DEFAULTS.get("credentials") or {}).get(name) or {}):
            prof[key] = None
        elif key in prof:
            del prof[key]

    def _profile(name: str) -> dict[str, Any]:
        cfg = (settings().get("credentials") or {}).get(name)
        if cfg is None:
            abort(404)
        return cfg or {}

    @app.post("/credenciais/novo")
    @admin_required
    def credential_new():
        name = request.form.get("name", "").strip().lower()
        user = request.form.get("username", "").strip()
        pw = request.form.get("password", "")
        auth = request.form.get("auth", "senha")
        if auth not in ("senha", "chave", "depois"):
            abort(400)
        if auth == "senha" and (not pw or pw != request.form.get("confirm", pw)):
            flash(_("Informe a senha (e a mesma na confirmação) — ou escolha entrar por chave SSH."), "error")
            return redirect(url_for("credentials"))
        if auth != "senha":
            pw = ""
        if not PROFILE_RE.match(name):
            flash(_("Nome do perfil: letras minúsculas, números, - ou _ (até 32)."), "error")
            return redirect(url_for("credentials"))
        if not user or len(user) > 64 or any(c in user for c in " \r\n\t:"):
            flash(_("Usuário SSH inválido."), "error")
            return redirect(url_for("credentials"))
        var = "NOC_" + re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_PASSWORD"

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("credentials") is None:
                data["credentials"] = CommentedMap()
            if name in data["credentials"]:
                raise ValueError(_("o perfil '{v}' já existe", v=name))
            data["credentials"][name] = CommentedMap([("username", user), ("password_env", var)])
            return name
        try:
            settings_edit(mutate)
        except (ValueError, Exception) as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("credentials"))
        if pw:
            try:
                envfile.set_var(env_path, var, pw)
            except (OSError, ValueError) as exc:
                flash(_("Perfil {v} criado, mas a senha NÃO foi gravada no {env_path}: {exc}. Confira dono e permissão do arquivo (do usuário do serviço, chmod 600) e grave a senha de novo.", v=name, env_path=env_path, exc=exc), "error")
                return redirect(url_for("credentials") + f"#perfil-{name}")
        key = None
        if auth == "chave":
            try:
                key = _gen_key(name)
            except FileExistsError as exc:
                key = Path(str(exc))           # sobrou de um perfil apagado com o mesmo nome: reaproveita
            except OSError as exc:
                flash(_("Perfil {v} criado, mas a chave não foi gerada: {exc}.", v=name, exc=exc), "error")
                return redirect(url_for("credentials") + f"#perfil-{name}")

            def mutate_key(data):
                prof = _cred_node(data, name)
                prof["key_file"] = str(key)
                _cred_drop(prof, name, "password_env")
            settings_edit(mutate_key)
        audit("credencial-nova", name, senha=bool(pw), chave=bool(key))
        issue = _profile_issue(name)
        if key is not None:
            flash(_("Perfil {v} criado com chave SSH. Copie a chave pública (abaixo, em \"chave pública\") para o ~/.ssh/authorized_keys do usuário {user} no jump host/equipamento.", v=name, user=user), "ok")
        elif issue:
            flash(_("Perfil {v} criado, mas ainda não dá para usar: {issue}.", v=name, issue=issue), "error")
        else:
            flash(_("Perfil {v} criado e pronto: senha gravada no .env (as coletas, o cron e o painel já usam).", v=name),
                  "ok")
        return redirect(url_for("credentials") + f"#perfil-{name}")

    @app.post("/credenciais/<name>/senha")
    @admin_required
    def credential_password(name: str):
        cfg = _profile(name)
        var = cfg.get("password_env")
        pw = request.form.get("password", "")
        if not var:
            def mutate(data):
                _cred_node(data, name)["password_env"] = v
            v = "NOC_" + re.sub(r"[^A-Z0-9]", "_", name.upper()) + "_PASSWORD"
            settings_edit(mutate)
            var = v
        if request.form.get("clear") == "1":
            envfile.set_var(env_path, var, None)
            audit("credencial-senha-removida", name)
            flash(_("Senha do perfil {v} removida do .env.", v=name), "ok")
        elif not pw or pw != request.form.get("confirm", ""):
            flash(_("Senha vazia ou a confirmação não confere."), "error")
        else:
            try:
                envfile.set_var(env_path, var, pw)
            except (ValueError, OSError) as exc:
                flash(_("Não gravado no {env_path}: {exc}. Confira dono e permissão (usuário do serviço, chmod 600).", env_path=env_path, exc=exc),
                      "error")
                return redirect(url_for("credentials"))
            audit("credencial-senha", name)
            flash(_("Senha do perfil {v} gravada no .env (vale para as próximas coletas).", v=name), "ok")
        return redirect(url_for("credentials"))

    @app.post("/credenciais/<name>/usuario")
    @admin_required
    def credential_user(name: str):
        _profile(name)
        user = request.form.get("username", "").strip()
        if not user or len(user) > 64 or any(c in user for c in " \r\n\t:"):
            flash(_("Usuário SSH inválido."), "error")
            return redirect(url_for("credentials"))

        def mutate(data):
            p = _cred_node(data, name)
            p["username"] = user
            _cred_drop(p, name, "username_env")
        settings_edit(mutate)
        audit("credencial-usuario", name)
        flash(_("Usuário do perfil {v} alterado.", v=name), "ok")
        return redirect(url_for("credentials"))

    @app.post("/credenciais/<name>/apagar")
    @admin_required
    def credential_delete(name: str):
        cfg = _profile(name)
        devs, _unused = devices_safe()
        used = [d.name for d in devs if d.credential == name]
        if used:
            flash(_("O perfil {v} é usado por {n} equipamento(s); troque a credencial deles antes.", v=name, n=len(used)), "error")
            return redirect(url_for("credentials"))

        if name in (DEFAULTS.get("credentials") or {}):
            flash(_("O perfil {v} é o padrão interno do toolkit e não pode ser apagado (ele volta a valer sozinho). Para não usar, troque a credencial dos equipamentos; para mudar, edite usuário, senha ou chave.", v=name),
                  "error")
            return redirect(url_for("credentials"))

        def mutate(data):
            creds = data.get("credentials") or {}
            if name in creds:
                del creds[name]
        settings_edit(mutate)
        if cfg.get("password_env"):
            envfile.set_var(env_path, cfg["password_env"], None)
        audit("credencial-apagada", name)
        flash(_("Perfil {v} apagado (e a senha removida do .env).", v=name), "ok")
        return redirect(url_for("credentials"))

    def tv_color_theme(s: dict[str, Any]) -> str:
        v = str((s.get("general") or {}).get("tv_color_theme") or "").strip().lower()
        return v if v in COLOR_THEMES else ""

    @app.get("/identificacao/previa")
    @admin_required
    def identity_preview():
        """O relatório mais recente com o tema escolhido — só a resposta muda; nada é gravado."""
        tema = request.args.get("tema", "padrao")
        if tema not in COLOR_THEMES:
            abort(404)
        reps = [r for r in list_reports() if r["module"] in MARK_MODULES]
        reps = [r for r in reps if not r["demo"]] or reps
        if not reps:
            return render_template("error.html", code=404,
                                   msg=_("Nenhum relatório ainda: rode uma coleta (ou uma demonstração) para ver a prévia do tema.")), 404
        try:
            doc = (reports_dir() / reps[0]["name"]).read_text(encoding="utf-8", errors="replace")
        except OSError:
            abort(404)
        doc = re.sub(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">', "", doc, count=1)
        doc = re.sub(r'<style id="theme-(?:org|user)">.*?</style>', "", doc, flags=re.S)
        css = theme_css(tema, "report")
        j = doc.find("</head>")
        if css and j >= 0:
            doc = doc[:j] + f'<style id="theme-preview">{css}</style>' + doc[j:]
        bar = ('<div style="position:sticky;top:0;z-index:99;background:#ffb700;color:#15181a;padding:8px 28px;'
               'font-size:15px">'
               + _("Prévia do tema <b>{label}</b> em {reps} — nada foi gravado. Use o botão de tema do relatório para ver "
                   "claro e escuro.", label=_html.escape(_(COLOR_THEMES[tema]["label"])),
                   reps=_html.escape(reps[0]["name"])) + "</div>")
        k = doc.find(">", doc.find("<body")) + 1 if "<body" in doc else 0
        doc = doc[:k] + bar + doc[k:]
        resp = Response(doc, mimetype="text/html")
        resp.headers["Content-Security-Policy"] = REPORT_CSP
        return resp

    # ------------------------------------------------------------------ identificação
    # ------------------------------------------------------------------ Configurações do sistema (settings.yaml)
    from ..core import settings_schema as _ss
    _schema_cache: dict[str, Any] = {}

    def _schema() -> list[Any]:
        ex = root / "config" / "settings.example.yaml"
        try:
            mt = ex.stat().st_mtime
        except OSError:
            mt = 0.0
        if _schema_cache.get("mt") != mt:
            _schema_cache.update(mt=mt, fields=_ss.build(ex))
        return _schema_cache["fields"]

    def _raw_settings() -> dict[str, Any]:
        try:
            return _cached("raw_settings", settings_path,
                           lambda: yaml_load(settings_path.read_text(encoding="utf-8")) or {})
        except OSError:
            return {}

    @app.route("/configuracoes/sistema", methods=["GET", "POST"])
    @admin_required
    def system_settings_page():
        """Configurações → Sistema: as opções do config/settings.yaml (em branco = vale o padrão)."""
        fields = _schema()
        secs = _ss.sections(fields)
        raw = _raw_settings()
        mods = _ss.module_defaults()
        if request.method == "POST":
            if not is_admin():
                abort(403)
            sid = request.form.get("section", "")
            sec = next((x for x in secs if x["id"] == sid), None)
            if sec is None:
                abort(400)
            sets: dict[tuple[str, ...], Any] = {}
            unsets: list[tuple[str, ...]] = []
            try:
                for f in sec["fields"]:
                    has_new, new = _ss.parse_input(f, request.form.get(f.name, ""))
                    has_old, old = _ss.get_path(raw, f.path)
                    if has_new and (not has_old or old != new):
                        sets[f.path] = new
                    elif not has_new and has_old and old not in (None, [], ""):
                        unsets.append(f.path)        # vazio no arquivo ([] / nada) já equivale ao campo em branco
            except ValueError as exc:
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
            if not sets and not unsets:
                flash(_("Nada mudou."), "ok")
                return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
            if request.form.get("confirm") != "1":
                # prévia: o que muda (antigo → novo / padrão) antes de gravar
                changes = []
                byp = {f.path: f for f in sec["fields"]}
                for pth in [*sets, *unsets]:
                    f = byp[pth]
                    _h, old = _ss.get_path(raw, pth)
                    hd, dv = _ss.code_default(pth, mods)
                    new = (_ss.show(f, sets[pth]) if pth in sets else
                           _("padrão ({dv})", dv=_ss.show(f, dv)) if hd else _("padrão"))
                    changes.append({"name": ".".join(pth), "old": _ss.show(f, old), "new": new,
                                    "unset": pth not in sets, "restart": pth in _ss.RESTART})
                keep = [(f.name, request.form.get(f.name, "")) for f in sec["fields"]]
                return _system_settings_view(open_id=sid, preview={"sid": sid, "label": sec["label"],
                                                                    "changes": changes, "keep": keep})

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap
                for path, val in sets.items():
                    node = data
                    for k in path[:-1]:
                        if not isinstance(node.get(k), dict):
                            node[k] = CommentedMap()
                        node = node[k]
                    new = _ss_flow(val)
                    old = node.get(path[-1])
                    if hasattr(old, "ca") and hasattr(new, "ca"):     # mantém o comentário da linha
                        new._yaml_comment = old.ca
                    node[path[-1]] = new
            try:
                settings_edit(mutate, pre_text=(lambda t: _ss.comment_out(t, unsets)) if unsets else None,
                              origin=f"Sistema → {sec['label']}")
            except Exception as exc:  # noqa: BLE001 — validação do settings.yaml: nada é gravado
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
            changed = [".".join(p) for p in [*sets, *unsets]]
            audit("configuracoes-sistema", sec["label"],
                  alterado="; ".join(f"{'.'.join(p)}={str(v)[:60]}" for p, v in sets.items())[:900],
                  padrao=", ".join(".".join(p) for p in unsets)[:600])
            msg = _("Gravado ({n} opção(ões)).", n=len(changed))
            if unsets:
                msg += _(" {n} em branco: comentada(s) no arquivo, vale o padrão.", n=len(unsets))
            if any(p in _ss.RESTART for p in [*sets, *unsets]):
                msg += _(" Algumas só valem depois de reiniciar: sudo systemctl restart noc-toolkit-web.")
            flash(msg, "ok")
            return redirect(url_for("system_settings_page", s=sid) + f"#{sid}")
        return _system_settings_view(open_id=request.args.get("s", ""))

    _BAK_RE = re.compile(r"^settings\.yaml\.bak-(\d{8})_(\d{6})$")

    def _settings_backups(limit: int = 30) -> list[dict[str, Any]]:
        try:
            meta = json.loads(_bak_meta_path().read_text(encoding="utf-8")) if _bak_meta_path().exists() else {}
        except (OSError, ValueError):
            meta = {}
        out = []
        for p in settings_path.parent.glob(settings_path.name + ".bak-*"):
            m = _BAK_RE.match(p.name.replace(settings_path.name, "settings.yaml", 1))
            if not m or not p.is_file():
                continue
            try:
                ts = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
                size = p.stat().st_size
            except (ValueError, OSError):
                continue
            out.append({"name": p.name, "ts": ts, "size": size, **(meta.get(p.name) or {})})
        out.sort(key=lambda x: x["ts"], reverse=True)
        return out[:limit]

    def _bak_file(name: str) -> Path:
        if not _BAK_RE.match(name.replace(settings_path.name, "settings.yaml", 1)) or "/" in name:
            abort(404)
        p = settings_path.parent / name
        if not p.is_file():
            abort(404)
        return p

    @app.get("/configuracoes/sistema/versao/<name>")
    @admin_required
    def system_settings_version(name: str):
        """Diferenças entre uma cópia .bak e o settings.yaml atual."""
        import difflib
        p = _bak_file(name)
        old = p.read_text(encoding="utf-8", errors="replace").splitlines()
        cur = settings_path.read_text(encoding="utf-8", errors="replace").splitlines()
        diff = list(difflib.unified_diff(old, cur, fromfile=name, tofile=settings_path.name, lineterm="", n=2))
        info = next((b for b in _settings_backups(400) if b["name"] == name), {"name": name})
        return render_template("settings_version.html", info=info, diff=diff)

    @app.post("/configuracoes/sistema/restaurar")
    @admin_required
    def system_settings_restore():
        name = request.form.get("name", "")
        p = _bak_file(name)
        try:
            load_settings(p)                      # cópia inválida não volta
        except Exception as exc:  # noqa: BLE001
            flash(_("Não restaurado: a cópia {v} não é uma configuração válida ({exc}).", v=name, exc=exc), "error")
            return redirect(url_for("system_settings_page") + "#versoes")
        text = p.read_text(encoding="utf-8")
        import shutil
        with locked(settings_path):
            bak = settings_path.with_name(f"{settings_path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
            if bak.exists():
                time.sleep(1.05)
                bak = settings_path.with_name(f"{settings_path.name}.bak-{datetime.now():%Y%m%d_%H%M%S}")
            shutil.copy2(settings_path, bak)          # o atual também vira versão: a restauração tem volta
            rewrite(settings_path, text)              # mantém dono, grupo e ACL
        _backup_meta(bak, f"antes de restaurar {name}")
        audit("configuracoes-restaurar", name, copia_do_atual=bak.name)
        flash(_("settings.yaml restaurado da versão de {v}/{v2} {v3}:{v4}. A configuração anterior ficou em {bak}. Algumas opções só valem depois de reiniciar o serviço.", v=name[-15:-7][6:8], v2=name[-15:-7][4:6], v3=name[-6:-4], v4=name[-4:-2], bak=bak.name), "ok")
        return redirect(url_for("system_settings_page") + "#versoes")

    def _system_settings_view(open_id: str = "", preview: dict[str, Any] | None = None):
        fields = _schema()
        secs = _ss.sections(fields)
        raw = _raw_settings()
        mods = _ss.module_defaults()
        if preview:                                         # a seção da prévia mostra os valores digitados
            typed = dict(preview["keep"])
        view = []
        for sec in secs:
            rows = []
            for f in sec["fields"]:
                has, cur = _ss.get_path(raw, f.path)
                hd, dv = _ss.code_default(f.path, mods)
                dtxt = _ss.fmt(f, dv) if hd and dv is not None else ""
                etxt = _ss.fmt(f, f.example) if f.example is not None else ""
                if f.kind == "list":
                    dtxt, etxt = dtxt.replace("\n", ", "), etxt.replace("\n", ", ")
                if f.kind in ("bool", "choice"):
                    dtxt = {"true": _("sim"), "false": _("não")}.get(dtxt, dtxt)
                ph = (_("padrão: {dtxt}", dtxt=dtxt) if dtxt else _("padrão: vazio") if hd else
                      _("exemplo: {etxt}", etxt=etxt) if etxt else _("vazio"))
                value = _ss.fmt(f, cur) if has else ""
                if preview and sec["id"] == preview["sid"]:
                    value = typed.get(f.name, "")
                rows.append({"f": f, "value": value,
                             "set": has and cur not in (None, [], ""), "ph": ph,
                             "restart": f.path in _ss.RESTART})
            view.append({**sec, "rows": rows, "n_set": sum(1 for r in rows if r["set"])})
        return render_template("system_settings.html", secs=view, open_id=open_id, preview=preview,
                               own_pages=_ss.OWN_PAGES, settings_file=str(settings_path),
                               backups=_settings_backups() if is_admin() else [])

    def _ss_flow(val: Any) -> Any:
        """Listas curtas de números/palavras em uma linha ([a, b]); as outras em bloco."""
        if isinstance(val, list):
            from ruamel.yaml.comments import CommentedSeq
            seq = CommentedSeq(val)
            if all(isinstance(x, (int, float)) or (isinstance(x, str) and re.fullmatch(r"[\w.-]+", x))
                   for x in val) and len(val) <= 12:
                seq.fa.set_flow_style()
            return seq
        return val

    @app.route("/equipamentos/<name>/limites", methods=["GET", "POST"])
    def host_limits(name: str):
        """Limites dos módulos só para este equipamento (devices.yaml → <módulo>: {chave: valor})."""
        raw_devs = {str(x.get("name")): x for x in (raw_inventory().get("devices") or []) if isinstance(x, dict)}
        if name not in raw_devs:
            abort(404)
        node = raw_devs[name]
        fields = _schema()
        s = settings()
        mods = _ss.module_defaults()
        module = request.values.get("m", "") or next(
            (m for m in _ss.DEVICE_MODULES if isinstance(node.get(m), dict) and node.get(m)), "system")
        if module not in _ss.DEVICE_MODULES:
            abort(404)
        mfields = _ss.device_fields(fields, module)
        if request.method == "POST":
            if not is_admin():
                abort(403)
            sets: dict[str, Any] = {}
            unsets: list[str] = []
            try:
                for f in mfields:
                    has_new, new = _ss.parse_input(f, request.form.get(f.name, ""))
                    cur = (node.get(module) or {}) if isinstance(node.get(module), dict) else {}
                    if has_new and cur.get(f.key) != new:
                        sets[f.key] = new
                    elif not has_new and f.key in cur:
                        unsets.append(f.key)
            except ValueError as exc:
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("host_limits", name=name, m=module))
            if not sets and not unsets:
                flash(_("Nada mudou."), "ok")
                return redirect(url_for("host_limits", name=name, m=module))

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap
                for d in data.get("devices") or []:
                    if str(d.get("name")) != name:
                        continue
                    if not isinstance(d.get(module), dict):
                        d[module] = CommentedMap()
                    for k, v in sets.items():
                        d[module][k] = _ss_flow(v)
                    for k in unsets:
                        d[module].pop(k, None)
                    if not d[module]:
                        del d[module]
                    return
                raise ValueError(_("equipamento não encontrado"))
            try:
                inv_edit(mutate)
            except Exception as exc:  # noqa: BLE001
                flash(_("Nada gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("host_limits", name=name, m=module))
            audit("equipamento-limites", name, modulo=module,
                  alterado="; ".join(f"{k}={str(v)[:60]}" for k, v in sets.items())[:900],
                  global_=", ".join(unsets)[:600])
            flash(_("{v}: {n} limite(s) próprio(s) gravado(s)", v=name, n=len(sets))
                  + (_(", {n} voltaram ao valor global", n=len(unsets)) if unsets else "") + ".", "ok")
            return redirect(url_for("host_limits", name=name, m=module))
        cur = node.get(module) if isinstance(node.get(module), dict) else {}
        gl = ((s.get("modules") or {}).get(module) or {})
        rows = []
        for f in mfields:
            hd, dv = _ss.code_default(f.path, mods)
            gv = gl[f.key] if f.key in gl else dv if hd else None
            src = "settings.yaml" if f.key in gl else _("padrão") if hd else ""
            rows.append({"f": f, "value": _ss.fmt(f, cur[f.key]) if f.key in cur else "", "set": f.key in cur,
                         "ph": f"global: {_ss.show(f, gv)}" + (f" ({src})" if src else "")})
        counts = {m: len(node[m]) if isinstance(node.get(m), dict) else 0 for m in _ss.DEVICE_MODULES}
        group = str(node.get("group") or "")
        return render_template("host_limits.html", name=name, module=module, rows=rows, counts=counts,
                               modules=_ss.DEVICE_MODULES, group=group)

    @app.route("/desempenho", methods=["GET", "POST"])
    @admin_required
    def performance_page():
        """Configurações → Desempenho: coletas simultâneas, threads do painel e processos dos Totais."""
        s = settings()
        g, w = s.get("general") or {}, s.get("web") or {}
        if request.method == "POST":
            if not is_admin():
                abort(403)
            act = request.form.get("action", "gravar")
            if act == "ler":
                reps = _totals_reports()
                if request.form.get("limpar") == "1":
                    n = _totals.clear_cache()
                    audit("totais-cache-limpo", f"{n} arquivo(s)")
                _totals.warm_start(reps, _totals.effective_workers(w.get("totals_workers")))
                flash(_("Leitura dos relatórios iniciada em segundo plano — acompanhe abaixo."), "ok")
                return redirect(url_for("performance_page"))
            vals: dict[str, int] = {}
            for key, lo, hi, label in (("workers", 1, 200, _("Coletas: conexões SSH simultâneas")),
                                       ("threads", 2, 64, _("Painel: threads")),
                                       ("totals_workers", 0, 64, _("Totais: processos"))):
                raw = request.form.get(key, "").strip()
                if not raw.isdigit() or not lo <= int(raw) <= hi:
                    flash(_("{label}: use um número de {lo} a {hi}.", label=label, lo=lo, hi=hi), "error")
                    return redirect(url_for("performance_page"))
                vals[key] = int(raw)

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap
                for sec in ("general", "web"):
                    if data.get(sec) is None:
                        data[sec] = CommentedMap()
                data["general"]["workers"] = vals["workers"]
                data["web"]["threads"] = vals["threads"]
                data["web"]["totals_workers"] = vals["totals_workers"]
            try:
                settings_edit(mutate)
            except Exception as exc:  # noqa: BLE001
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return redirect(url_for("performance_page"))
            changed = {k: v for k, v in vals.items()
                       if v != {"workers": g.get("workers", 10), "threads": w.get("threads", 8),
                                "totals_workers": w.get("totals_workers", 0)}[k]}
            audit("desempenho", "configuração gravada", **{k: str(v) for k, v in vals.items()})
            msg = _("Gravado.")
            if "threads" in changed:
                msg += _(" As threads do painel valem depois de reiniciar o serviço (sudo systemctl restart noc-toolkit-web).")
            flash(msg, "ok")
            return redirect(url_for("performance_page"))
        reps = _totals_reports()
        warm = _totals.warm_status()
        pend = len(_totals.pending(reps)) if not warm["running"] else None
        return render_template("performance.html", workers=g.get("workers", 10), threads=w.get("threads", 8),
                               totals_workers=w.get("totals_workers", 0), cpus=_totals.cpu_count(),
                               eff=_totals.effective_workers(w.get("totals_workers")), warm=warm,
                               total_reports=len(reps), pending=pend,
                               running_threads=app.config.get("NOC_THREADS"))

    @app.route("/identificacao", methods=["GET", "POST"])
    @admin_required
    def identity_page():
        s = settings()
        if request.method == "POST":
            if not is_admin():
                abort(403)
            want: dict[str, str | None] = {}
            org = request.form.get("organization", "").strip()
            dept = request.form.get("department", "").strip()
            for k, v in (("organization", org), ("department", dept)):
                if len(v) > 120 or any(c in v for c in "\r\n"):
                    flash(_("{k}: até 120 caracteres, sem quebra de linha.", k=k), "error")
                    return redirect(url_for("identity_page"))
                want[k] = v or None
            theme = request.form.get("color_theme", "")
            if theme:
                if theme not in COLOR_THEMES:
                    flash(_("Tema de cores inválido."), "error")
                    return redirect(url_for("identity_page"))
                cur_t = str((s.get("general") or {}).get("color_theme") or "padrao").lower()
                if theme != cur_t:
                    want["color_theme"] = None if theme == "padrao" else theme
                    want["brand_color"] = None             # o tema substitui a cor avulsa antiga
            if "tv_color_theme" in request.form:
                tvt = request.form.get("tv_color_theme", "")
                if tvt and tvt not in COLOR_THEMES:
                    flash(_("Tema do modo TV inválido."), "error")
                    return redirect(url_for("identity_page"))
                if tvt != str((s.get("general") or {}).get("tv_color_theme") or ""):
                    want["tv_color_theme"] = tvt or None
            for key, label, types, limit in (("logo", _("Logotipo"), LOGO_TYPES, LOGO_MAX_BYTES),
                                             ("logo_dark", _("Logotipo do modo escuro"), LOGO_TYPES, LOGO_MAX_BYTES),
                                             ("favicon", _("Ícone da aba"), FAVICON_TYPES, FAVICON_MAX_BYTES)):
                up = request.files.get(key)
                if up and up.filename:
                    ext = Path(up.filename).suffix.lower()
                    data = up.read()
                    if ext not in types:
                        flash(_("{label}: use {types}.", label=label, types=', '.join(t[1:].upper() for t in types)), "error")
                        return redirect(url_for("identity_page"))
                    if len(data) > limit:
                        flash(_("{label}: até {limit} KB.", label=label, limit=limit // 1024), "error")
                        return redirect(url_for("identity_page"))
                    for old in settings_path.parent.glob(f"{key}.*"):     # troca de formato: não deixa sobra
                        if old.suffix.lower() in types and old.suffix.lower() != ext:
                            old.unlink(missing_ok=True)
                    dest = settings_path.parent / f"{key}{ext}"
                    tmp = dest.with_name(f".{key}-upload{ext}")
                    tmp.write_bytes(data)
                    os.chmod(tmp, 0o644)
                    os.replace(tmp, dest)
                    want[key] = str(dest.relative_to(root)) if dest.is_relative_to(root) else str(dest)
                elif request.form.get(f"remove_{key}") == "1":
                    want[key] = None
            ch = settings_edit(identity_mutator(want))
            audit("identificacao", org, department=dept, logo="logo" in want, favicon="favicon" in want,
                  logo_escuro="logo_dark" in want,
                  tema=want.get("color_theme", "padrao") if "color_theme" in want else "")
            flash(_("Identificação gravada (vale para os próximos relatórios).") if ch else _("Nada a alterar."), "ok")
            return redirect(url_for("identity_page"))
        lp, fp, dp = logo_path(s), logo_path(s, "favicon"), logo_path(s, "logo_dark")
        dwarn = (logo_check(dp, "logo_dark") if dp.is_file() else _("{dp} não existe", dp=dp)) if dp else None
        warn = (logo_check(lp) if lp.is_file() else _("{lp} não existe", lp=lp)) if lp else None
        fwarn = (logo_check(fp, "favicon") if fp.is_file() else _("{fp} não existe", fp=fp)) if fp else None
        g_ = s.get("general") or {}
        return render_template("identity.html", org=g_.get("organization") or "",
                               dept=g_.get("department") or g_.get("report_header") or "", logo=lp, warn=warn,
                               favicon=fp, fwarn=fwarn, twarn=color_theme(s)[1], THEMES=COLOR_THEMES,
                               logo_dark=dp, dwarn=dwarn, THEME_CSS={k: theme_css(k, "panel") for k in COLOR_THEMES},
                               org_theme=color_theme(s)[0], tv_colors=tv_color_theme(s))

    # ------------------------------------------------------------------ host keys SSH
    @app.route("/host-keys", methods=["GET", "POST"])
    @admin_required
    def ssh_keys():
        from ..core import hostkeys as hk
        from ..core.sshinfo import host_lookup_key, missing_host_keys
        s = settings()
        devs, inv_err = devices_safe()
        if request.method == "POST":
            if not is_admin():
                abort(403)
            action = request.form.get("action", "")
            if action == "verificar":
                names = [n for n in request.form.getlist("name") if n]
                if request.form.get("only_missing") == "1":
                    names = [d.name for d in missing_host_keys(devs, s["ssh"])[0]]
                    if not names:
                        flash(_("Todos os equipamentos já têm host key gravada."), "ok")
                        return redirect(url_for("ssh_keys"))
                jid = start_hostkeys(names or None, "manual")
                audit("hostkeys-verificacao", ",".join(names)[:300] or "todos")
                return redirect(url_for("run_view", jid=jid) if jid else url_for("ssh_keys"))
            if action == "aceitar":
                name = request.form.get("name", "")
                dev = next((d for d in devs if d.name == name), None)
                if dev is None:
                    abort(404)
                if not reauth(request.form.get("password", "")):
                    audit("hostkey-senha-incorreta", name)
                    flash(_("Senha incorreta: nada foi trocado."), "error")
                    return redirect(url_for("ssh_keys"))
                try:
                    res = hk.replace(dev, s["ssh"], state_dir, request.form.get("b64", ""),
                                     timeout=float(s["ssh"].get("conn_timeout", 15)), settings=s)
                except hk.HostKeyError as exc:
                    audit("hostkey-troca-recusada", name, motivo=str(exc)[:200])
                    flash(_("Não trocada: {exc}", exc=exc), "error")
                    return redirect(url_for("ssh_keys"))
                audit("hostkey-trocada", name, host=res["name"], nova=res["new"]["sha256"],
                      antiga=",".join(o["sha256"] for o in res["old"]))
                flash(_("{v}: host key trocada para {sha256} ({removed} entrada(s) antiga(s) removida(s); cópia known_hosts.bak-* criada). As próximas coletas já usam a chave nova.", v=name, sha256=res['new']['sha256'], removed=res['removed']), "ok")
                return redirect(url_for("ssh_keys"))
            abort(400)
        valid = {d.name for d in devs}
        if devs:
            hk.dismiss_missing(state_dir, valid)
        rows = hk.alerts(state_dir)
        missing, used = missing_host_keys(devs, s["ssh"])
        in_alert = {r["device"] for r in rows}
        missing = [d for d in missing if d.name not in in_alert]
        st = hk.load_state(state_dir)
        from ..core import jumphost as _jh
        notes = _jh.key_notes(s["ssh"]) if any(d.jump_host for d in devs) else {}
        miss_names = {d.name for d in missing}
        jrows = []
        for d in devs:
            if not d.jump_host:
                continue
            k = host_lookup_key(d)
            state = "troca" if d.name in in_alert else "falta" if d.name in miss_names else "gravada"
            jrows.append({"name": d.name, "key": k, "jump": d.jump_host, "state": state,
                          "origin": notes.get(k, "") if state == "gravada" else ""})
        via = {d.name: d.jump_host for d in devs if d.jump_host}
        return render_template("hostkeys.html", rows=rows, missing=missing, total=len(devs), files=used,
                               target=hk.target_file(s["ssh"]), last=st.get("last_check"), inv_err=inv_err,
                               auto=s["ssh"].get("auto_hostkeys", True), key_of=host_lookup_key, jrows=jrows,
                               via=via)

    # ------------------------------------------------------------------ firewall da aplicação
    @app.route("/firewall", methods=["GET", "POST"])
    @admin_required
    def firewall_page():
        me_ip = request.remote_addr or ""
        if request.method == "POST":
            action, key = request.form.get("action", ""), request.form.get("key", "").strip()
            try:
                if action == "desbloquear":
                    in_server = key in fw.server_bans()
                    if fw.unblock(key):
                        audit("firewall-desbloqueio", key)
                        flash(_("{key} desbloqueado.", key=key), "ok")
                        meth = fw.policy["server"]["method"]
                        if in_server and meth == "fail2ban":
                            flash(_("{key} também estava bloqueado no fail2ban, que não lê desbloqueios: no servidor, sudo fail2ban-client set noc-toolkit unbanip {key}", key=key), "error")
                        elif in_server and meth == "nftables":
                            flash(_("No nftables sai na próxima sincronização (até 1 min)."), "ok")
                elif action == "bloquear":
                    dur = request.form.get("duration", "1h")
                    if dur not in MANUAL_CHOICES:
                        abort(400)
                    k = fw.block(key, MANUAL_CHOICES[dur], g.user["name"], request.form.get("note", ""),
                                 protect=me_ip)
                    audit("firewall-bloqueio-manual", k, duracao=dur, nota=request.form.get("note", "")[:200])
                    flash(_("{k} bloqueado", k=k) + (_(" sem prazo.") if MANUAL_CHOICES[dur] is None
                                             else _(" por {dur}.", dur=human(MANUAL_CHOICES[dur]))), "ok")
                elif action == "liberar":
                    k = fw.allow(key, g.user["name"], request.form.get("note", ""))
                    audit("firewall-lista-branca-add", k, nota=request.form.get("note", "")[:200])
                    flash(_("{k} na lista branca: nunca é bloqueado (as falhas continuam na auditoria).", k=k), "ok")
                elif action == "geo-update":
                    pol = fw_policy()
                    notes: list[str] = []
                    ok_all = True
                    if pol["geo"]["countries"]:
                        try:
                            res = geo_update(state_dir / "geoip", pol["geo"]["countries"],
                                             pol["geo"]["source_v4"] or GEO_V4, pol["geo"]["source_v6"] or GEO_V6)
                            audit("firewall-paises-atualizado", ",".join(res["countries"]), ipv4=res["total_v4"],
                                  ipv6=res["total_v6"])
                            flash(_("Redes de {countries} atualizadas: {total_v4} IPv4 e {total_v6} IPv6.", countries=', '.join(res['countries']), total_v4=res['total_v4'], total_v6=res['total_v6']), "ok")
                            notes.append(_("redes de {countries}: {v4} IPv4, {v6} IPv6",
                                           countries=', '.join(res['countries']), v4=res['total_v4'], v6=res['total_v6']))
                        except GeoError as exc:
                            audit("firewall-paises-falhou", ",".join(pol["geo"]["countries"]), erro=str(exc)[:200])
                            flash(_("Lista de redes não atualizada: {exc}.", exc=exc), "error")
                            notes.append(_("ERRO nas redes: {exc}", exc=exc))
                            ok_all = False
                    if pol["geo"]["lookup"]:
                        try:
                            m = geo_update_lookup(state_dir / "geoip", pol["geo"]["lookup_source"] or GEO_LOOKUP,
                                                  force=request.form.get("force") == "1")
                            if m:
                                audit("firewall-base-paises", m["source"], ipv4=m["v4"], ipv6=m["v6"])
                                flash(_("Base de países atualizada: {v4} faixas IPv4 e {v6} IPv6.", v4=m['v4'], v6=m['v6']), "ok")
                                notes.append(_("base de países: {v4} faixas IPv4, {v6} IPv6", v4=m['v4'], v6=m['v6']))
                            else:
                                flash(_("Base de países já é deste mês."), "ok")
                                notes.append(_("base de países já era deste mês"))
                        except GeoError as exc:
                            flash(_("Base de países não atualizada: {exc}.", exc=exc), "error")
                            notes.append(_("ERRO na base de países: {exc}", exc=exc))
                            ok_all = False
                    try:
                        geo_record_run(state_dir / "geoip", _("painel ({user})", user=g.user['name']), ok_all,
                                       notes or [_("nada a atualizar")])
                    except OSError:
                        pass
                elif action == "remover":
                    if fw.disallow(key):
                        audit("firewall-lista-branca-remove", key)
                        flash(_("{key} saiu da lista branca.", key=key), "ok")
                else:
                    abort(400)
            except FirewallError as exc:
                flash(f"{exc}.", "error")
            return redirect(url_for("firewall_page"))
        pol, warns = fw_policy_full()
        gmeta = geo.loaded()
        return render_template("firewall.html", s=fw_summary(), me_ip=me_ip, now=time.time(), human=human,
                               ccmeta=geo_cc.meta(), gruns=geo_runs_status(state_dir / "geoip"),
                               gmeta=gmeta, me_geo=geo.allowed(me_ip) if pol["geo"]["countries"] else None,
                               sync=server_status(fw, pol, gmeta),
                               stage_label=lambda n: stage_label(pol, n), pol=pol, pol_text=policy_text(pol),
                               pol_warns=warns, white_me=fw.whitelisted(me_ip),
                               ts=lambda t: i18n.fmt_dt(datetime.fromtimestamp(t), "datetime_short"))

    # ------------------------------------------------------------------ coletas
    @app.route("/coletas", methods=["GET", "POST"])
    def runs():
        from ..modules import REGISTRY
        if request.method == "POST":
            mod = request.form.get("module", "")
            if mod not in REGISTRY and mod != "executive-report":
                abort(400)
            if not can_exec(mod):
                abort(403, _("seu grupo não pode executar este módulo"))
            args = [mod]
            label = _(MODULE_LABELS.get(mod, mod))
            if mod != "executive-report":
                for field_, opt in (("device", "-d"), ("site", "-s"), ("role", "-r"), ("tag", "-t"),
                                    ("platform", "-p"), ("credential", "-c")):
                    for v in _split_list(request.form.get(field_, "")):
                        if not FIELD_RE.match(v) or " " in v:
                            flash(_("Filtro inválido: {v}", v=v), "error")
                            return redirect(url_for("runs"))
                        args += [opt, v]
                for flag in ("json", "pdf"):
                    if request.form.get(flag) == "1":
                        args.append(f"--{flag}")
            else:
                days = request.form.get("days", "7").strip()
                if not days.isdigit() or not 1 <= int(days) <= 366:
                    abort(400)
                args += ["--days", days]
            if len(args) > 1:
                label += " (" + " ".join(args[1:]) + ")"
            try:
                jid = jobs.start(args, g.user["name"], label)
            except RuntimeError as exc:
                if _wants_json():
                    return {"ok": False, "error": str(exc)}, 409
                flash(str(exc), "error")
                return redirect(url_for("runs"))
            audit("coleta", " ".join(args), job=jid)
            if _wants_json():
                return {"ok": True, "state": url_for("run_state", jid=jid), "log": url_for("run_view", jid=jid)}
            return redirect(url_for("run_view", jid=jid))
        return render_template("runs.html", modules=[(k, _(MODULE_LABELS.get(k, k))) for k in REGISTRY if can_exec(k)],
                               jobs=visible_jobs(50),
                               meta=inv_meta(), running=jobs.running(), exec_exec=can_exec("executivo"))

    def job_visible(meta: dict[str, Any]) -> bool:
        args = meta.get("args") or [""]
        if args[0] == "schedule":
            return is_admin() or all(v != "nenhum" for v in perms().values())
        if args[0] == "hostkeys":
            return is_admin()
        return can_view(args[0])

    def visible_jobs(n: int) -> list[dict[str, Any]]:
        return [m for m in jobs.list(300) if job_visible(m)][:n]

    @app.get("/coletas/<jid>/estado")
    def run_state(jid: str):
        """Andamento de uma coleta, para o painel lateral da tela Rede."""
        meta, log = jobs.get(jid)
        if meta is None:
            abort(404)
        if not job_visible(meta):
            abort(403)
        lines = [x.strip() for x in log.splitlines() if x.strip()]
        return {"status": meta.get("status", ""), "running": meta.get("status") == "rodando",
                "failed": meta.get("status") in ("erro", "interrompida"),   # i18n: ok
                "last": lines[-1][:200] if lines else ""}

    @app.get("/coletas/<jid>")
    def run_view(jid: str):
        meta, log = jobs.get(jid)
        if meta is None:
            abort(404)
        if not job_visible(meta):
            abort(403, _("seu grupo não tem acesso a este módulo"))
        files = []
        for m in re.finditer(r"^([^:\n]{2,60}):[ \t]+(/[^\n]+?)[ \t]*$", log, re.M):       # rótulo no idioma da execução
            fname = Path(m.group(2)).name
            if REPORT_NAME.match(fname) and fname not in [x[1] for x in files] and (reports_dir() / fname).is_file():
                files.append((m.group(1), fname))
        return render_template("run.html", job=meta, log=log, files=files)

    # ------------------------------------------------------------------ agendas
    def sched_load() -> tuple[list[Any], str | None]:
        from ..core.schedule import ScheduleError, load_schedule
        from ..modules import REGISTRY
        if not schedule_path.exists() or not sched_raw():
            return [], None
        try:
            return load_schedule(schedule_path, REGISTRY), None
        except ScheduleError as exc:
            return [], str(exc)

    def sched_raw(path: Path | None = None) -> list[dict[str, Any]]:
        import yaml
        try:
            data = yaml.safe_load((path or schedule_path).read_text(encoding="utf-8")) or {}
        except OSError:
            return []
        jl = data.get("jobs") if isinstance(data, dict) else None
        return [j for j in jl if isinstance(j, dict)] if isinstance(jl, list) else []

    def sched_validate(p: Path) -> None:
        from ..core.schedule import load_schedule
        from ..modules import REGISTRY
        if sched_raw(p):                  # sem nenhuma agenda também vale (o cron fica sem linhas)
            load_schedule(p, REGISTRY)

    def cron_text(jl: list[Any]) -> str:
        import shutil
        import sys
        from ..core.schedule import crontab
        exe = str(Path(sys.executable).with_name("noc-toolkit"))
        if not Path(exe).exists():
            exe = shutil.which("noc-toolkit") or exe
        logrel = str(log_dir / "schedule.log")
        return crontab(jl, root, exe, schedule_path.resolve(), logrel, base_args, lock_dir=state_dir / "locks")

    _sched_cache: dict[str, Any] = {"at": 0.0, "val": None}

    def schedule_alerts(force: bool = False) -> dict[str, Any]:
        """Agendas ativas que passaram do horário sem execução registrada (cache de 2 min; lê o crontab)."""
        if not force and _sched_cache["val"] is not None and time.time() - _sched_cache["at"] < 120:
            return _sched_cache["val"]
        from ..core import schedlog
        jl, err = sched_load()
        val: dict[str, Any] = {"missed": [], "cron": "ok", "err": err}
        if jl:
            try:
                installed = cronblock.current_block(cronblock.read_crontab())
                if not installed:
                    val["cron"] = "nao_instalado"
                elif installed != cron_text(jl).strip("\n"):
                    val["cron"] = "desatualizado"
            except (RuntimeError, OSError):
                val["cron"] = "erro"
            slog = schedlog.for_settings(settings(), root)
            try:
                val["missed"] = schedlog.missed(jl, slog.runs(limit=2000), datetime.now(),
                                                schedlog.tracking_since(slog))
            except Exception:  # noqa: BLE001 — o aviso nunca derruba a página
                val["missed"] = []
        _sched_cache.update(at=time.time(), val=val)
        return val

    @app.get("/agendas")
    def schedules():
        jl, err = sched_load()
        try:
            installed = cronblock.current_block(cronblock.read_crontab())
            cron_err = None
        except (RuntimeError, OSError) as exc:
            installed, cron_err = None, str(exc)
        expected = cron_text(jl).strip("\n") if jl else ""
        from ..core import schedlog
        slog = schedlog.for_settings(settings(), root)
        runs = slog.runs(limit=1000)
        for r in runs:
            for m in r["results"]:
                m["status"] = schedlog.EXIT_LABEL.get(m.get("rc", 0), "erro")
                if m.get("report") and not can_view(_report_module(m["report"])):
                    m["report"] = ""
        last = {}
        for r in runs:
            last.setdefault(r.get("job", ""), r)
        sel_job, sel_res = request.args.get("agenda", ""), request.args.get("resultado", "")
        dur_chart = _duration_chart(runs, sel_job)
        shown = [r for r in runs if (not sel_job or r.get("job") == sel_job) and (not sel_res or r["status"] == sel_res)]
        runs_page, runs_P = paginate(shown, _("execução(ões)"))
        return render_template("schedules.html", jobs=jl, err=err, installed=installed, cron_err=cron_err,
                               in_sync=(installed or "") == expected, expected=expected, path=schedule_path,
                               runs=runs_page, P=runs_P,
                               last_runs=last, sel_job=sel_job, sel_res=sel_res,
                               dur=dur_chart, alerts=schedule_alerts(force=True), slots=_slots_view(),
                               run_jobs=sorted({r.get("job", "") for r in runs} | {j.name for j in (jl or [])}))

    def _slots_view() -> dict[str, Any]:
        from ..core import jobslots
        lim = jobslots.limits(settings())
        try:
            busy = jobslots.busy(state_dir, lim.max_parallel)
        except OSError:
            busy = []
        return {"max": lim.max_parallel, "queue": lim.queue_minutes, "busy": busy}

    @app.post("/agendas/limite")
    @admin_required
    def schedule_limits():
        """Execuções simultâneas das agendas (general.schedule_max_parallel / schedule_queue_minutes)."""
        mx, qm = request.form.get("max_parallel", "").strip(), request.form.get("queue_minutes", "").strip()
        if not mx.isdigit() or int(mx) > 64 or not qm.isdigit() or int(qm) > 1440:
            flash(_("Use de 0 a 64 execuções simultâneas (0 = sem limite) e de 0 a 1440 minutos de fila."), "error")
            return redirect(url_for("schedules") + "#limite")

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if not isinstance(data.get("general"), dict):
                data["general"] = CommentedMap()
            data["general"]["schedule_max_parallel"] = int(mx)
            data["general"]["schedule_queue_minutes"] = int(qm)
        try:
            settings_edit(mutate, origin="Agendamentos → execuções simultâneas")
        except Exception as exc:  # noqa: BLE001
            flash(_("Não gravado: {exc}.", exc=exc), "error")
            return redirect(url_for("schedules") + "#limite")
        audit("agendas-limite", f"{mx} simultânea(s)", fila_minutos=qm)
        flash((_("Sem limite de agendas simultâneas.") if int(mx) == 0 else
               _("Até {mx} agenda(s) ao mesmo tempo; as outras esperam até {qm} min na fila e, depois disso, são puladas (aparecem como PULADA no log).", mx=mx, qm=qm)) + _(" Vale a partir da próxima execução — não precisa reinstalar o cron."), "ok")
        return redirect(url_for("schedules") + "#limite")

    DUR_COLORS = ("#2f6fdf", "#e3832a", "#1f9a6b", "#c23b5a", "#7d5bd6", "#1597a8", "#b2861d", "#6b7280")

    def _duration_chart(runs: list[dict[str, Any]], only: str = "", days: int = 30) -> dict[str, Any] | None:
        """Linha da duração (s) de cada execução concluída, por agenda, nos últimos N dias."""
        since = datetime.now() - timedelta(days=days)
        pts: dict[str, list[tuple[datetime, float, str]]] = {}
        for r in runs:
            if r.get("seconds") is None or r["start_dt"] < since or (only and r.get("job") != only):
                continue
            pts.setdefault(r.get("job", ""), []).append((r["start_dt"], float(r["seconds"]), r["status"]))
        if not pts:
            return None
        jobs_ = sorted(pts, key=lambda j: -len(pts[j]))[:8]
        allp = [p for j in jobs_ for p in pts[j]]
        t0, t1 = min(p[0] for p in allp), max(p[0] for p in allp)
        span = max((t1 - t0).total_seconds(), 3600)
        top = max(p[1] for p in allp) or 1
        step = nice_step(top, (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400))
        top = -(-top // step) * step
        W, H, L, B, T, Rm = 1100, 230, 84, 30, 12, 16
        def X(t: datetime) -> float:
            return round(L + (W - L - Rm) * (t - t0).total_seconds() / span, 1)
        def Y(v: float) -> float:
            return round(H - B - (H - B - T) * v / top, 1)
        def fmt(v: float) -> str:
            v = int(round(v))
            return f"{v // 60} min" + (f" {v % 60} s" if v % 60 else "") if v >= 60 else f"{v} s"
        series = []
        for i, j in enumerate(sorted(jobs_)):
            ps = sorted(pts[j])
            series.append({"job": j, "color": DUR_COLORS[i % len(DUR_COLORS)],
                           "line": " ".join(f"{X(t)},{Y(v)}" for t, v, _unused in ps),
                           "pts": [{"x": X(t), "y": Y(v), "t": t, "v": fmt(v), "st": st} for t, v, st in ps],
                           "avg": fmt(sum(v for _unused, v, _unused in ps) / len(ps)), "max": fmt(max(v for _unused, v, _unused in ps)),
                           "last": fmt(ps[-1][1]), "n": len(ps)})
        ticks = [{"y": Y(v), "label": fmt(v)} for v in range(0, int(top) + 1, int(step))]
        nx = 6
        xt = [{"x": X(t0 + timedelta(seconds=span * k / nx)),
               "label": i18n.fmt_dt(t0 + timedelta(seconds=span * k / nx), "date_short" if span > 2 * 86400 else "datetime_short")}
              for k in range(nx + 1)]
        return {"W": W, "H": H, "L": L, "B": B, "T": T, "series": series, "ticks": ticks, "xt": xt,
                "omitted": max(0, len(pts) - len(jobs_)), "days": days}

    @app.get("/agendas/log")
    @admin_required
    def schedule_log():
        """Últimas linhas da saída das agendas do cron (logs/schedule.log), para conferência."""
        p = log_dir / "schedule.log"
        try:
            with p.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 256 * 1024))
                text = fh.read().decode("utf-8", "replace")
        except OSError as exc:
            text = _("(não foi possível ler {p}: {exc})", p=p, exc=exc.strerror or exc)
        lines = text.splitlines()[-1500:]
        return render_template("schedule_log.html", text="\n".join(lines), path=p)

    def _sched_form() -> dict[str, Any]:
        from ..modules import REGISTRY
        f = request.form
        job: dict[str, Any] = {"name": f.get("name", "").strip()}
        from ..core.schedule import one_line
        desc = one_line(f.get("description", ""))
        if desc:
            job["description"] = desc
        mods = [m for m in f.getlist("modules") if m in REGISTRY]
        if not mods:
            raise ValueError(_("escolha pelo menos um módulo"))
        job["modules"] = mods
        for k in ("tags", "credential", "site", "role", "platform", "device"):
            vals = _split_list(f.get(k, ""))
            if vals:
                job[k] = vals
        if f.get("mode") == "cron":
            job["cron"] = " ".join(f.get("cron", "").split())
        else:
            job["at"] = _split_list(f.get("at", ""))
            days = f.get("days", "").strip()
            if days:
                job["days"] = _split_list(days)
        for flag in ("json", "pdf", "pdf_only_problems"):
            if f.get(flag) == "1":
                job[flag] = True
        lang = i18n.normalize(f.get("lang", ""))
        if lang:
            job["lang"] = lang
        if f.get("enabled") != "1":
            job["enabled"] = False
        return job

    @app.route("/agendas/nova", methods=["GET", "POST"])
    @app.route("/agendas/<name>/editar", methods=["GET", "POST"])
    def schedule_form(name: str | None = None):
        from ..modules import REGISTRY
        cur = next((j for j in sched_raw() if str(j.get("name")) == name), None) if name else None
        if name and cur is None:
            abort(404)
        if request.method == "POST":
            if not is_admin():
                abort(403)
            try:
                job = _sched_form()
            except ValueError as exc:
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return redirect(request.path)
            if not schedule_path.exists():
                with locked(schedule_path, mode=0o640):
                    if not schedule_path.exists():
                        schedule_path.write_text("# Agendas do NOC Automation Toolkit (editadas pelo painel web)\n"
                                                 "jobs:\n", encoding="utf-8")

            def mutate(data):
                from ruamel.yaml.comments import CommentedMap, CommentedSeq
                if data.get("jobs") is None:
                    data["jobs"] = CommentedSeq()
                items = data["jobs"]
                names = [str(j.get("name")) if isinstance(j, dict) else "" for j in items]
                if job["name"] in names and job["name"] != name:
                    raise ValueError(_("já existe a agenda '{job}'", job=job['name']))
                from ruamel.yaml.scalarstring import DoubleQuotedScalarString as Q
                node = CommentedMap()
                for k, v in job.items():
                    if k in ("at", "cron"):           # "18:00" sem aspas vira número (base 60) no YAML
                        v = [Q(x) for x in v] if isinstance(v, list) else Q(v)
                    if isinstance(v, list):
                        seq = CommentedSeq(v)
                        seq.fa.set_flow_style()
                        v = seq
                    node[k] = v
                if name is None:
                    items.append(node)
                else:
                    old = items[names.index(name)]
                    for k in ("workers", "include_raw"):      # campos que o formulário não mostra
                        if k in old and k not in node:
                            node[k] = old[k]
                    items[names.index(name)] = node
            try:
                yaml_edit(schedule_path, mutate, sched_validate)
            except Exception as exc:  # noqa: BLE001 — ScheduleError, ValueError: mostra e não grava
                flash(_("Não gravado: {exc}.", exc=exc), "error")
                return redirect(request.path)
            audit("agenda-" + ("nova" if name is None else "editada"), job["name"])
            flash(_("Agenda {job} gravada. Instale no cron para valer.", job=job['name']), "ok")
            return redirect(url_for("schedules"))
        def lst(v):
            return [] if v is None else [str(x) for x in v] if isinstance(v, list) else [str(v)]
        return render_template("schedule_form.html", name=name, r=cur or {}, lst=lst, modules=list(REGISTRY),
                               meta=inv_meta())

    @app.post("/agendas/<name>/apagar")
    @admin_required
    def schedule_delete(name: str):
        def mutate(data):
            items = data.get("jobs") or []
            for j in list(items):
                if isinstance(j, dict) and str(j.get("name")) == name:
                    items.remove(j)
        yaml_edit(schedule_path, mutate, sched_validate)
        audit("agenda-apagada", name)
        flash(_("Agenda {v} apagada. Reinstale no cron para remover a linha.", v=name), "ok")
        return redirect(url_for("schedules"))

    @app.post("/agendas/instalar")
    @admin_required
    def schedule_install():
        jl, err = sched_load()
        if err:
            flash(_("schedule.yaml com erro: {err}", err=err), "error")
            return redirect(url_for("schedules"))
        try:
            cronblock.install(cron_text(jl) if jl else None, lock_dir=state_dir / "locks")
        except (RuntimeError, OSError) as exc:
            flash(_("crontab não atualizado: {exc}", exc=exc), "error")
            return redirect(url_for("schedules"))
        audit("cron-instalado", f"{len(jl)} agenda(s)")
        flash(_("Crontab atualizado com {n} agenda(s).", n=len(jl)), "ok")
        return redirect(url_for("schedules"))

    @app.post("/agendas/<name>/rodar")
    @admin_required
    def schedule_run(name: str):
        jl, _unused = sched_load()
        if name not in [j.name for j in jl]:
            abort(404)
        try:
            jid = jobs.start(["schedule", "run", "--file", str(schedule_path), name], g.user["name"],
                             _("Agenda {name}", name=name))
        except RuntimeError as exc:
            flash(str(exc), "error")
            return redirect(url_for("schedules"))
        audit("agenda-rodada", name, job=jid)
        return redirect(url_for("run_view", jid=jid))

    # ------------------------------------------------------------------ chat com IA
    ai_jobs = aijobs.AIJobs()
    ai_files = aifiles.AIFiles()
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
        return _ai_json(409, error=_("Nenhuma IA configurada. Cadastre uma em Configurações → Integração com IA.") if is_admin()
                        else _("Nenhuma IA configurada. Peça a quem tem acesso total no painel."))

    def _ai_reports(questions: list[str]) -> str:
        """Dados dos relatórios para a IA, com os módulos que quem pergunta pode ver. Falha na leitura não derruba o chat."""
        try:
            rows = list_reports(2000)
            last: dict[str, str] = {}
            real = [r for r in rows if not r["demo"]] or rows
            for r in real:
                last.setdefault(r["module"], f"- {r['title']}, {r['ts']:%Y-%m-%d %H:%M}: {r['summary']}")
            return aireports.context(net_matrix(rows), questions, reports_dir(), retr, list(last.values()))
        except Exception:  # noqa: BLE001
            logging.getLogger("noc_toolkit.web").exception("chat de IA: leitura dos relatórios falhou")
            return _("Os relatórios não puderam ser lidos agora.")

    def _ai_saved(questions: list[str], provider: str) -> str:
        """Relatórios antigos citados na pergunta. Só entra nome que está na pasta e módulo que a pessoa pode ver."""
        try:
            folder, rows = reports_dir(), []
            for p in folder.glob("*.html"):
                info = _parse_name(p.name, 0)
                if info["module"] != "outro" and can_view(info["module"]):
                    rows.append({"name": p.name, **info})
            have = {r["name"] for r in rows}
            rows += [r for r in _archive.totals_entries(folder) if r["name"] not in have and can_view(r["module"])]

            def summary(r: dict[str, Any]) -> str:
                if r.get("archived"):
                    crit = sum(x[0] == "critical" for x in r["rows"])
                    return _("{critical} crítico(s) e {warning} alerta(s)", critical=crit, warning=len(r["rows"]) - crit)
                try:
                    p = folder / r["name"]
                    meta = _read_meta(p, p.stat().st_mtime)
                    return retr(meta["summary"], meta["lang"])
                except OSError:
                    return ""
            return aisaved.saved(rows, questions, lambda name: (folder / name).read_text(encoding="utf-8", errors="replace"), summary,
                                 {d.name: d.host for d in devices_safe()[0]}, limit=aisaved.MAX_SAVED.get(provider, aisaved.MAX_SAVED_DEFAULT))
        except Exception:  # noqa: BLE001
            logging.getLogger("noc_toolkit.web").exception("chat de IA: leitura dos relatórios gravados falhou")
            return _("Os relatórios antigos não puderam ser lidos agora.")

    def _ai_history_ok(scope: str, provider: str) -> bool:
        """Histórico: autorizado no cadastro da IA e, para quem pergunta, liberado como o Relatório executivo, que usa a mesma base."""
        return ai_store.history(scope, provider) and can_view("executivo")

    def _ai_history(questions: list[str]) -> str:
        try:
            return aireports.history(state_dir / "events.jsonl", questions, can_view, retr,
                                     {d.name: (d.site or "", list(d.tags)) for d in devices_safe()[0]})
        except Exception:  # noqa: BLE001
            logging.getLogger("noc_toolkit.web").exception("chat de IA: leitura do histórico falhou")
            return _("O histórico não pôde ser lido agora.")

    @app.post("/ia/abrir")
    def ai_open():
        """Abertura do chat: diz qual IA vale para o usuário. Na NVIDIA, testa e escolhe um modelo que responde."""
        try:
            hit = ai_store.resolve(g.user)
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
        return _ai_json(label=AI_PROVIDERS[provider], model=model, own=scope == AI_OWN, reports=ai_store.reports(scope, provider),
                        history=_ai_history_ok(scope, provider), files=ai_store.files(scope, provider))

    @app.post("/ia/modelo")
    def ai_look():
        """Guarda o visual de uma imagem do chat como modelo padrão, do usuário ou do sistema. Nenhuma imagem é guardada."""
        if not is_admin():
            return _ai_json(403, error=_("somente usuários com acesso total"))
        scope, raw = request.form.get("scope", ""), request.form.get("look", "")
        try:
            ai_store.set_look(scope, json.loads(raw[:20000]) or {}, g.user)
            look = ai_store.look(g.user)
        except AIStoreError as exc:
            return _ai_json(400, error=str(exc))
        except (ValueError, RecursionError):
            return _ai_json(400, error=_("a imagem não tem um visual para guardar"))
        audit("ia-modelo", "sistema" if scope == AI_SYSTEM else g.user["name"], acao="guardado")   # i18n: ok
        return _ai_json(look=look)

    def _ai_no_files() -> Response:
        return _ai_json(403, error=_("O envio de arquivos está desativado para esta IA. Quem tem acesso total ativa em Configurações → Integração com IA."))

    @app.post("/ia/anexar")
    def ai_attach():
        """Arquivo para a próxima pergunta. Fica em memória, preso a esta sessão."""
        try:
            hit = ai_store.resolve(g.user)
        except AIStoreError as exc:
            return _ai_json(409, error=str(exc))
        if hit is None:
            return _ai_none()
        if not ai_store.files(*hit[:2]):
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
        audit("ia-anexo", hit[1], tipo=out["kind"])   # i18n: ok
        return _ai_json(file=out)

    @app.post("/ia/mensagem")
    def ai_send():
        """Resposta em streaming, uma linha JSON por evento: model, text, end ou error. Nada da conversa vai para o disco."""
        try:
            msgs = aiclient.check_messages(json.loads(request.form.get("messages", "")))
            hit = ai_store.resolve(g.user)
        except (ValueError, aiclient.AIError) as exc:           # AIStoreError é ValueError
            known = isinstance(exc, (aiclient.AIError, AIStoreError))
            return _ai_json(400, error=str(exc) if known else _("conversa inválida — recarregue a página"))
        if hit is None:
            return _ai_none()
        scope, provider, key = hit
        use_reports = ai_store.reports(scope, provider)
        use_history = _ai_history_ok(scope, provider)
        asked = [m["content"] for m in msgs if m["role"] == "user"]
        use_files = ai_store.files(scope, provider)
        if msgs[-1].get("files") and not use_files:
            return _ai_no_files()
        msgs = ai_files.attach(str(session.get("sid")), provider, msgs, use_files)
        data = _ai_reports(asked) + "\n\n" + _ai_saved(asked, provider) if use_reports else ""
        if use_history:
            data += "\n\n" + _ai_history(asked)
        system = aiclient.system_prompt(i18n.get(), data, use_history, use_files, ai_store.look(g.user), is_admin())
        release = _ai_slot(g.user["name"])
        if release is None:
            return _ai_full()
        if len(msgs) == 1:                                      # um registro por conversa, sem o conteúdo
            audit("ia-conversa", provider, origem="própria" if scope == AI_OWN else "sistema", relatorios="sim" if use_reports else "não",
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
    @admin_required
    def ai_page():
        try:
            view = ai_store.view(g.user)
        except AIStoreError as exc:
            abort(400, str(exc))
        return render_template("ai.html", V=view, LINES=aiclient.MID_LINE)

    @app.post("/configuracoes/ia/<action>")
    @admin_required
    def ai_action(action: str):
        f = request.form
        scope, provider = f.get("scope", ""), f.get("provider", "")
        label = AI_PROVIDERS.get(provider, provider)
        back = redirect(url_for("ai_page") + ("#own" if scope == AI_OWN or action == "preferida" else ""))
        try:
            if action == "gravar":
                ai_store.set_key(scope, provider, f.get("key", ""), g.user, reports=f.get("reports") == "1", files=f.get("files") == "1")
                flash(_("{ia}: chave de API gravada.", ia=label), "ok")
            elif action == "remover":
                new = ai_store.remove_key(scope, provider, g.user)
                flash(_("{ia}: integração removida.", ia=label), "ok")
                if new:
                    flash(_("A IA padrão do sistema agora é {ia}.", ia=AI_PROVIDERS[new]), "warning")
            elif action == "padrao":
                ai_store.set_system_default(provider, g.user)
                flash(_("A IA padrão do sistema agora é {ia}.", ia=label), "ok")
            elif action == "relatorios":
                allow = f.get("allow") == "1"
                ai_store.set_reports(scope, provider, allow, g.user)
                who = _("Chaves próprias") if scope == AI_OWN else label
                flash(_("{ia}: consulta aos relatórios e ao histórico autorizada.", ia=who) if allow else _("{ia}: sem acesso aos relatórios.", ia=who), "ok")
            elif action == "arquivos":
                allow = f.get("allow") == "1"
                ai_store.set_files(scope, provider, allow, g.user)
                who = _("Chaves próprias") if scope == AI_OWN else label
                flash(_("{ia}: envio de arquivos ativado.", ia=who) if allow else _("{ia}: envio de arquivos desativado.", ia=who), "ok")
            elif action == "modelo":
                ai_store.set_look(scope, None, g.user)
                flash(_("Modelo de imagem do sistema removido.") if scope == AI_SYSTEM else _("Seu modelo de imagem foi removido."), "ok")
                audit("ia-modelo", "sistema" if scope == AI_SYSTEM else g.user["name"], acao="removido")   # i18n: ok
                return redirect(url_for("ai_page") + "#modelo")   # i18n: ok
            elif action == "preferida":
                ai_store.set_user_default(f.get("choice", ""), g.user)
                flash(_("Preferência gravada (só para você)."), "ok")
            elif action != "testar":
                abort(404)
            if action in ("gravar", "testar"):
                key = ai_store.key(scope, provider, g.user)
        except AIStoreError as exc:
            flash(_("Não alterado: {exc}.", exc=exc), "error")
            return back
        if action != "testar":
            extra = {"escopo": scope} if scope else {}
            if action == "relatorios" or (action == "gravar" and scope == AI_SYSTEM):
                extra["relatorios"] = "sim" if ai_store.reports(scope, provider) else "não"   # i18n: ok
            if action == "arquivos" or (action == "gravar" and scope == AI_SYSTEM):
                extra["arquivos"] = "sim" if ai_store.files(scope, provider) else "não"   # i18n: ok
            audit("ia-" + action, provider or ("chaves próprias" if action in ("relatorios", "arquivos") else f.get("choice", "") or "padrão do sistema"), **extra)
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

    # ------------------------------------------------------------------ usuários
    @app.get("/usuarios")
    @admin_required
    def users_page():
        rows = users.list()
        for u in rows:
            u["mfa_groups"] = users.mfa_groups(u)
        return render_template("users.html", rows=rows, groups=users.groups())

    @app.post("/usuarios/<action>")
    @admin_required
    def users_action(action: str):
        name = request.form.get("name", "").strip().lower()
        # dar acesso, trocar senha e mexer no 2FA, inclusive o próprio, pedem a senha de quem altera: com uma sessão
        # copiada não dá para tomar a conta nem criar outra
        if action in ("novo", "senha", "perfil", "2fa", "2fa-desativar") and not reauth(request.form.get("my_password", "")):
            flash(_("Não alterado: confirme com a sua senha do painel (campo Sua senha)."), "error")
            return redirect(url_for("users_page"))
        try:
            if action == "novo":
                if request.form.get("password") != request.form.get("confirm"):
                    raise UserError(_("a confirmação não confere com a senha"))
                users.add(name, request.form.get("password", ""), request.form.get("role", "leitura"))
                msg = _("Usuário {name} criado.", name=name)
            elif action == "senha":
                if request.form.get("password") != request.form.get("confirm"):
                    raise UserError(_("a confirmação não confere com a senha"))
                users.set_password(name, request.form.get("password", ""))
                msg = _("Senha de {v} redefinida (sessões abertas dele foram encerradas).", v=name)
            elif action == "perfil":
                users.set_role(name, request.form.get("role", ""))
                if request.form.get("role") != "admin":
                    ai_store.drop_user(name)             # leitura só usa a IA padrão do sistema
                msg = _("Perfil de {name} alterado.", name=name)
            elif action == "grupos":
                users.set_user_groups(name, request.form.getlist("groups"))
                msg = _("Grupos de {name} atualizados.", name=name)
            elif action == "2fa":
                users.totp_reset(name)
                msg = (_("2FA de {v} redefinido: no próximo login ele cadastra o aplicativo de novo (sessões abertas encerradas).", v=name))
            elif action == "2fa-ativar":
                users.set_mfa_required(name, True)
                msg = (_("2FA ativado para {v}: no próximo acesso ele cadastra o aplicativo autenticador (sessões abertas encerradas).", v=name))
            elif action == "2fa-desativar":
                if require_2fa_admin and (users.get(name) or {}).get("role") == "admin":
                    raise UserError(_("web.require_2fa_admin está ligado: acesso total sempre exige 2FA"))
                users.set_mfa_required(name, False)
                msg = _("2FA desativado para {v}: entra só com a senha (sessões abertas encerradas).", v=name)
            elif action == "apagar":
                if name == g.user["name"]:
                    raise UserError(_("você não pode apagar o próprio usuário"))
                users.delete(name)
                sessions_reg.drop_user(name)
                ai_store.drop_user(name)
                msg = _("Usuário {name} apagado.", name=name)
            else:
                abort(404)
        except (UserError, AIStoreError) as exc:
            flash(_("Não alterado: {exc}.", exc=exc), "error")
            return redirect(url_for("users_page"))
        audit("usuario-" + action, name, role=request.form.get("role"))
        if name == g.user["name"]:
            u = users.get(name)
            if u:
                session["rev"] = u["rev"]
                if action in ("2fa", "2fa-ativar", "2fa-desativar"):
                    session.clear()
                    flash(msg + _(" Entre de novo."), "ok")
                    return redirect(url_for("login"))
        flash(msg, "ok")
        return redirect(url_for("users_page"))

    @app.route("/grupos", methods=["GET", "POST"])
    @admin_required
    def groups_page():
        if request.method == "POST":
            action = request.form.get("action", "salvar")
            name = request.form.get("name", "").strip().lower()
            try:
                if action == "apagar":
                    users.delete_group(name)
                    msg = _("Grupo {name} apagado.", name=name)
                else:
                    perms_ = {m: request.form.get(f"perm_{m}", "nenhum") for m in PERM_MODULES}
                    mfa_on = request.form.get("mfa") == "1"
                    users.set_group(name, request.form.get("desc", ""), perms_, PERM_MODULES, mfa=mfa_on)
                    msg = _("Grupo {name} gravado.", name=name)
                    if mfa_on:
                        pend = [u["name"] for u in users.list()
                                if name in (u.get("groups") or []) and not u.get("totp_enabled")]
                        msg += (_(" 2FA exigido dos membros: {pend} cadastra(m) o aplicativo no próximo acesso.", pend=', '.join(pend)) if pend else _(" 2FA exigido dos membros (todos já têm)."))
            except UserError as exc:
                flash(_("Não alterado: {exc}.", exc=exc), "error")
                return redirect(url_for("groups_page"))
            audit("grupo-" + action, name, perms={m: request.form.get(f"perm_{m}") for m in PERM_MODULES
                                                  if request.form.get(f"perm_{m}") not in (None, "nenhum")},
                  exige_2fa=request.form.get("mfa") == "1" if action != "apagar" else None)
            flash(msg, "ok")
            return redirect(url_for("groups_page"))
        members: dict[str, list[str]] = {}
        no_mfa: dict[str, list[str]] = {}
        for u in users.list():
            for gname in u.get("groups") or []:
                members.setdefault(gname, []).append(u["name"])
                if not u.get("totp_enabled"):
                    no_mfa.setdefault(gname, []).append(u["name"])
        return render_template("groups.html", groups=users.groups(), members=members, no_mfa=no_mfa,
                               labels={**i18n.lazy_dict(REPORT_MODULES), "executivo": _("Relatório executivo")})

    @app.get("/auditoria")
    @admin_required
    def audit_page():
        from ..core import audit as _audit
        if request.args.get("aba") == "logs":
            return _tool_logs_view()
        from .audit_labels import label as audit_label
        rows, check = _audit.read(log_dir)
        q = request.args.get("q", "").strip().lower()
        if q:   # a busca vale para o registro gravado e para o rótulo da ação no idioma de quem vê
            rows = [r for r in rows if q in json.dumps(r, ensure_ascii=False).lower()
                    or q in audit_label(r.get("action")).lower()]
        page, P = paginate(list(reversed(rows)), _("registro(s)"))
        return render_template("audit.html", rows=page, P=P, check=check, q=q, audit_label=audit_label,
                               total=len(rows), path=log_dir / _audit.FILE)

    def _tool_logs_query(max_bytes: int | None = None) -> dict[str, Any]:
        """Filtros da aba Logs de execução (mesma leitura para a tela e para a exportação)."""
        from . import toollogs
        a = request.args
        src = a.get("fonte", "toolkit")
        if src not in toollogs.SOURCES:
            src = "toolkit"
        q = a.get("q", "").strip()[:200]
        hosts_sel = [h for h in a.getlist("h") if h][:50]
        tags_sel = [t for t in a.getlist("t") if t][:20]
        ip = a.get("ip", "").strip()[:200]
        ips = [x for x in re.split(r"[\s,;]+", ip) if x]
        lvl = a.get("nivel", "")
        if lvl not in toollogs.LEVELS:
            lvl = ""
        devs, _unused = devices_safe()
        tag_targets = None
        if tags_sel:
            want = {t.lower() for t in tags_sel}
            hit = [d for d in devs if want & {t.lower() for t in d.tags}]
            tag_targets = sorted({d.name for d in hit} | {d.host for d in hit}) or ["\x00nada"]
        entries = toollogs.read(log_dir, src) if max_bytes is None else toollogs.read(log_dir, src, max_bytes)
        from ..core import logmsg
        tr = logmsg.translate if i18n.get() != i18n.SOURCE else None
        shown = toollogs.filter_entries(entries, q, hosts_sel, ips, tag_targets, lvl, translate=tr)
        return {"src": src, "q": q, "hosts_sel": hosts_sel, "tags_sel": tags_sel, "ip": ip, "ips": ips, "lvl": lvl,
                "devs": devs, "tag_targets": tag_targets, "entries": entries, "shown": shown,
                "filtered": bool(q or hosts_sel or tags_sel or ip or lvl)}

    def _tool_logs_view():
        """Auditoria → Logs de execução: noc-toolkit.log / schedule.log com filtros de tag, host, IP e palavras."""
        from . import toollogs
        from ..core import logmsg as _logmsg
        Q = _tool_logs_query()
        page, P = paginate(Q["shown"], _("registro(s)"))
        tag_counts: dict[str, int] = {}
        for d in Q["devs"]:
            for t in d.tags:
                tag_counts[t] = tag_counts.get(t, 0) + 1
        files = [(p.name, p.stat().st_size) for p in toollogs._files(log_dir, Q["src"])]
        qs = request.query_string.decode("utf-8", "replace")
        return render_template("audit.html", aba="logs", logs=page, P=P, total=len(Q["entries"]),
                               matched=len(Q["shown"]), src=Q["src"], sources={k: (v[0], _(v[1])) for k, v in toollogs.SOURCES.items()}, q=Q["q"], ip=Q["ip"],
                               lvl=Q["lvl"], levels=toollogs.LEVELS, hosts=sorted(d.name for d in Q["devs"]),
                               hosts_sel=Q["hosts_sel"], tags=sorted(tag_counts, key=str.lower), tags_sel=Q["tags_sel"],
                               tag_counts=tag_counts, filtered=Q["filtered"], files=files, log_dir=log_dir,
                               ntargets=len(Q["tag_targets"] or []), qs=qs, tr=_logmsg.translate,
                               files_total=sum(sz for _n, sz in files),
                               hl_text=lambda t, _w=[*Q["q"].split(), *Q["hosts_sel"], *Q["ips"]][:12]:
                               toollogs.highlight(t, _w))

    def _download(data: bytes | str, name: str, mimetype: str) -> Response:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return Response(data, mimetype=mimetype,
                        headers={"Content-Disposition": f'attachment; filename="{name}"',
                                 "Cache-Control": "no-store"})

    @app.get("/auditoria/logs/baixar")
    @admin_required
    def tool_logs_download():
        """Baixa todos os arquivos de log da fonte (atual + rotações) num .zip, sem filtro."""
        from . import toollogs
        src = request.args.get("fonte", "toolkit")
        if src not in toollogs.SOURCES:
            src = "toolkit"
        data, names = toollogs.zip_files(log_dir, src)
        if not names:
            flash(_("Nenhum arquivo de log para baixar ainda."), "error")
            return redirect(url_for("audit_page", aba="logs", fonte=src))
        audit("logs-baixar", ", ".join(names), fonte=src, bytes=len(data))
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        return _download(data, f"noc-toolkit-logs_{src}_{stamp}.zip", "application/zip")

    @app.get("/auditoria/logs/exportar")
    @admin_required
    def tool_logs_export():
        """Exporta os registros que casam com os filtros da tela (arquivos inteiros, sem o limite da tela)."""
        from . import toollogs
        Q = _tool_logs_query(max_bytes=None)
        fmt = "csv" if request.args.get("formato") == "csv" else "txt"
        from ..core import logmsg
        body = (toollogs.to_csv(Q["shown"], logmsg.translate if i18n.get() != i18n.SOURCE else None) if fmt == "csv"
                else toollogs.to_text(Q["shown"]))
        filtro = "; ".join(x for x in [f"palavras={Q['q']}" if Q["q"] else "",
                                       f"tags={','.join(Q['tags_sel'])}" if Q["tags_sel"] else "",
                                       f"hosts={','.join(Q['hosts_sel'])}" if Q["hosts_sel"] else "",
                                       f"ip={Q['ip']}" if Q["ip"] else "", f"nivel={Q['lvl']}" if Q["lvl"] else ""]
                           if x)
        audit("logs-exportar", f"{len(Q['shown'])} registro(s)", fonte=Q["src"], formato=fmt, filtro=filtro or "nenhum")
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        name = f"noc-toolkit-logs_{Q['src']}_{'filtrado' if Q['filtered'] else 'completo'}_{stamp}.{fmt}"
        return _download(body, name, "text/csv; charset=utf-8" if fmt == "csv" else "text/plain; charset=utf-8")

    @app.get("/auditoria/baixar")
    @admin_required
    def audit_download():
        """Auditoria do painel: o arquivo inteiro (JSON por linha, encadeado) ou o resultado da busca em CSV."""
        from ..core import audit as _audit
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        q = request.args.get("q", "").strip().lower()
        if request.args.get("formato") == "csv":
            import csv
            import io
            from .toollogs import _csv_safe
            from .audit_labels import label as audit_label
            rows, _check = _audit.read(log_dir)
            if q:
                rows = [r for r in rows if q in json.dumps(r, ensure_ascii=False).lower()
                        or q in audit_label(r.get("action")).lower()]
            buf = io.StringIO()
            buf.write("\ufeff")
            w = csv.writer(buf, delimiter=";")
            # títulos e rótulo da ação no idioma de quem exporta; a chave da ação segue como foi gravada
            w.writerow([_("Quando"), _("Usuário"), _("IP"), _("Ação"), _("Descrição da ação"), _("Alvo"),
                        _("Detalhes")])
            for r in rows:
                det = " ".join(f"{k}={v}" for k, v in r.items() if k not in ("ts", "user", "ip", "action", "target",
                                                                              "prev", "hash"))
                w.writerow([_csv_safe(str(r.get(k) or "")) for k in ("ts", "user", "ip", "action")]
                           + [_csv_safe(audit_label(r.get("action"))), _csv_safe(str(r.get("target") or "")),
                              _csv_safe(det)])
            audit("auditoria-exportar", f"{len(rows)} registro(s)", formato="csv", filtro=q or "nenhum")
            return _download(buf.getvalue(), f"auditoria_{'filtrada' if q else 'completa'}_{stamp}.csv",
                             "text/csv; charset=utf-8")
        path = log_dir / _audit.FILE
        try:
            data = path.read_bytes()
        except OSError:
            flash(_("Log de auditoria ainda não existe."), "error")
            return redirect(url_for("audit_page"))
        audit("auditoria-baixar", _audit.FILE, bytes=len(data))
        return _download(data, f"web-audit_{stamp}.log", "text/plain; charset=utf-8")

    # ------------------------------------------------------------------ backup e restauração
    def _confirm_password() -> bool:
        return reauth(request.form.get("password", ""))

    @app.route("/backup", methods=["GET", "POST"])
    @admin_required
    def backup_page():
        from .. import __version__
        from ..core import backup as bk
        if request.method == "POST":
            action = request.form.get("action", "")
            if action == "gerar":
                try:
                    dest = bk.create(root, state_dir, log_dir, reports_dir(), g.user["name"], known_hosts=_kh(),
                                     with_reports=request.form.get("reports") == "1",
                                     label=request.form.get("label", ""), version=__version__,
                                     encrypt_password=bk.local_password(settings(), _dotenv()))
                except (OSError, bk.BackupError) as exc:
                    audit("backup-falhou", "", erro=str(exc)[:200])
                    flash(_("Backup não gerado: {exc}", exc=exc), "error")
                    return redirect(_bk_back())
                audit("backup-gerado", dest.name, tamanho=dest.stat().st_size,
                      relatorios=request.form.get("reports") == "1", cifrado=dest.name.endswith(".enc"))
                flash(_("Backup gerado: {dest}.", dest=dest.name), "ok")
                return redirect(_bk_back())
            if not _confirm_password():
                audit("backup-senha-incorreta", request.form.get("name", ""), acao=action)
                flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
                return redirect(_bk_back())
            if action == "apagar":
                name = request.form.get("name", "")
                f = bk.backup_dir(state_dir) / name
                if not bk.LOCAL_NAME_RE.match(name) or not f.is_file():
                    abort(404)
                f.unlink()
                audit("backup-apagado", name)
                flash(_("Backup {v} apagado.", v=name), "ok")
                return redirect(_bk_back())
            if action == "restaurar":
                if request.form.get("confirm", "").strip().upper() != "RESTAURAR":
                    flash(_("Digite RESTAURAR para confirmar."), "error")
                    return redirect(_bk_back())
                up = request.files.get("file")
                if up and up.filename:
                    src = bk.backup_dir(state_dir) / ("noc-toolkit-backup_" + datetime.now().strftime("%Y%m%d_%H%M%S")
                                                      + "_enviado.tar.gz")
                    fd = os.open(src, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as fh:
                        up.save(fh)
                    audit("backup-enviado", src.name, arquivo_original=up.filename[:200])
                else:
                    name = request.form.get("name", "")
                    src = bk.backup_dir(state_dir) / name
                    if not bk.LOCAL_NAME_RE.match(name) or not src.is_file():
                        abort(404)
                return _restore_file(src, php_config=request.form.get("php_config") == "1")
            abort(400)
        return render_template("backup.html", rows=bk.list_backups(state_dir), **_backup_ctx())

    @app.get("/backup/permitido")
    def backup_gate():
        """O nginx pergunta aqui (auth_request) antes de receber um envio grande em /backup: sem isto, qualquer um na rede
        encheria o disco do servidor com envios de até 1 GB. Respondido em _auth_inner."""
        abort(404)

    def _restore_file(src: Path, origin: str = "", keep_plain: bool = False, php_config: bool = False) -> Any:
        """Restaura `src` (decifra antes, se for .enc): backup do estado atual, restauração, auditoria e avisos."""
        from .. import __version__
        from ..core import backup as bk
        from ..core.backup_crypt import PASSWORD_ENV as ENC_ENV
        orig = src
        env = _dotenv()
        try:
            src = bk.decrypt_for_restore(src, state_dir, request.form.get("enc_password") or env.get(ENC_ENV))
            man = bk.inspect(src)
            # cópia do estado atual: cifrada se backup.encrypt_local estiver ligado; sem a senha no .env, usa a
            # digitada para decifrar o backup; sem nenhuma, sai em claro (com aviso) para não travar a restauração
            try:
                pre_pw = bk.local_password(settings(), env)
            except bk.BackupError:
                pre_pw = request.form.get("enc_password") or None
                if not pre_pw:
                    flash(_("backup.encrypt_local está ligado, mas falta a senha de criptografia no .env: a cópia do estado anterior ficou em claro."), "error")
            pre = bk.create(root, state_dir, log_dir, reports_dir(), g.user["name"], known_hosts=_kh(),
                            with_reports=bool(man.get("with_reports")), label="antes-da-restauracao",
                            version=__version__, encrypt_password=pre_pw)
            audit("backup-gerado", pre.name, motivo="automático antes da restauração")
            res = bk.restore(src, root, state_dir, reports_dir(), known_hosts=_kh(), php_config=php_config)
        except (OSError, bk.BackupError, ValueError) as exc:
            audit("backup-restauracao-falhou", orig.name, erro=str(exc)[:300], origem=origin or "servidor")
            flash(_("Restauração não feita: {exc}", exc=exc), "error")
            return redirect(_bk_back())
        finally:
            if src != orig and not keep_plain:  # cópia decifrada temporária: não fica em claro no disco
                src.unlink(missing_ok=True)
        src = orig
        audit("backup-restaurado", src.name, arquivos=len(res["restored"]),
              gerado_em=res["manifest"].get("created"), gerado_por=res["manifest"].get("user"),
              versao=res["manifest"].get("version"), copia_anterior=pre.name,
              known_hosts_acrescentadas=res.get("known_hosts_added", 0), origem=origin or "servidor",
              chave_sessao_trocada=res.get("session_key_rotated", False))
        flash(_("Backup {src} restaurado: {n} arquivo(s). Cópia do estado anterior: {pre}. O log de auditoria não foi alterado. Reinicie o serviço (sudo systemctl restart noc-toolkit-web) para recarregar os usuários; a chave das sessões foi trocada (a do backup nunca é restaurada), então todos entram de novo depois do reinício.", src=src.name, n=len(res['restored']), pre=pre.name), "ok")
        if bk.PHP_CONFIG in res.get("skipped", []):
            flash(_("{php_config} do backup não foi restaurado (é código PHP, executado pelo painel PHP): o atual ficou. Para trazê-lo, restaure de novo pelo servidor ou por arquivo marcando 'Restaurar também web/config.php'.", php_config=bk.PHP_CONFIG), "info")
        if start_hostkeys(None, _("restauração de backup")):
            flash(_("Conferindo as host keys SSH de todos os equipamentos restaurados (grava as que faltam e alerta as trocadas) — veja em Host keys."), "ok")
        return redirect(_bk_back())

    @app.post("/backup/externo/restaurar")
    @admin_required
    def backup_remote_restore():
        """Baixa um backup do servidor externo (decifra se for .enc) e restaura."""
        from ..core import backup as bk
        from ..core import backup_remote as brem
        name = request.form.get("name", "")
        if not brem.REMOTE_NAME_RE.match(name):
            abort(400)
        if not _confirm_password():
            audit("backup-senha-incorreta", name, acao="restaurar-externo")
            flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
            return redirect(url_for("backup_page", aba="restaurar"))
        if request.form.get("confirm", "").strip().upper() != "RESTAURAR":
            flash(_("Digite RESTAURAR para confirmar."), "error")
            return redirect(url_for("backup_page", aba="restaurar"))
        s = settings()
        rcfg = brem.config(s)
        local = bk.backup_dir(state_dir) / name
        try:
            if not local.is_file():
                local = brem.fetch(rcfg, _dotenv(), name, bk.backup_dir(state_dir), s.get("ssh") or {})
        except brem.RemoteError as exc:
            audit("backup-externo-baixar-falhou", name, origem=brem.describe(rcfg), erro=str(exc)[:300])
            flash(_("Não consegui baixar {v} de {rcfg}: {exc}", v=name, rcfg=brem.describe(rcfg), exc=exc), "error")
            return redirect(url_for("backup_page", aba="restaurar"))
        audit("backup-externo-baixado", name, origem=brem.describe(rcfg), tamanho=local.stat().st_size)
        from ..core.backup_crypt import PASSWORD_ENV as ENC_ENV
        why = bk.remote_plain_problem(name, local, _dotenv().get(ENC_ENV),
                                      plain_ok=request.form.get("plain_ok") == "1")
        if why:
            audit("backup-externo-recusado", name, origem=brem.describe(rcfg), motivo=why[:300])
            flash(_("Restauração não feita: {why}", why=why), "error")
            if name.endswith(".enc"):
                local.unlink(missing_ok=True)      # arquivo trocado: não fica com nome de backup cifrado
            return redirect(url_for("backup_page", aba="restaurar"))
        # backup.encrypt_local ligado: fica o .enc baixado (cifrado) e a cópia decifrada sai; desligado: fica o
        # .tar.gz decifrado na lista e o .enc baixado sai
        enc_local = bool((s.get("backup") or {}).get("encrypt_local"))
        try:
            return _restore_file(local, origin=brem.describe(rcfg), keep_plain=not enc_local)
        finally:
            if local.name.endswith(".enc") and not enc_local:
                local.unlink(missing_ok=True)

    @app.post("/backup/verificacao")
    @admin_required
    def backup_verify_save():
        from ..core import backup_auto as bauto
        from ..core import backup_verify as bver
        f = request.form
        t = f.get("time", "").strip()
        try:
            wd = int(f.get("weekday") or 0)
        except ValueError:
            wd = -1
        if not bauto.valid_time(t) or not 0 <= wd <= 6:
            flash(_("Horário (HH:MM) ou dia da semana inválido."), "error")
            return redirect(url_for("backup_page", aba="restaurar") + "#teste")
        vals = {"enabled": f.get("enabled") == "1", "frequency": "daily" if f.get("frequency") == "daily" else "weekly",
                "weekday": wd, "time": t}

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("verify") is None:
                data["backup"]["verify"] = CommentedMap()
            for k, v in vals.items():
                data["backup"]["verify"][k] = v
        settings_edit(mutate, origin="Backup → teste de restauração")
        err = _backup_cron_install()
        when = bver.when_text(bver.config({"backup": {"verify": vals}}))
        audit("backup-teste-restauracao-config", "ligado" if vals["enabled"] else "desligado", quando=when,
              crontab="ok" if not err else f"erro: {err[:150]}")
        flash((_("Teste periódico de restauração ") + (_("ligado: {when}.", when=when) if vals["enabled"] else _("desligado.")))
              + (_(" Crontab não atualizado: {err}", err=err) if err else _(" Crontab atualizado.")), "error" if err else "ok")
        return redirect(url_for("backup_page", aba="restaurar") + "#teste")

    @app.post("/backup/verificacao/testar")
    @admin_required
    def backup_verify_now():
        from ..core import backup_remote as brem
        from ..core import backup_verify as bver
        source = request.form.get("source", "")
        name = request.form.get("name", "")
        if source not in ("", "remoto", "local") or (name and not brem.REMOTE_NAME_RE.match(name)):
            abort(400)
        if not _verify_running.acquire(blocking=False):
            flash(_("Já há um teste de restauração rodando."), "error")
            return redirect(url_for("backup_page", aba="restaurar") + "#teste")
        s, env, who, ip = settings(), _dotenv(), g.user["name"], request.remote_addr or ""

        def job() -> None:
            from ..core import audit as _audit
            try:
                bver.run(state_dir, s, env, who, origin="painel", name=name, source=source,
                         audit=lambda a, t, **kw: _audit.write(log_dir, who, ip, a, t, **kw))
            finally:
                _verify_running.release()
        th = threading.Thread(target=job, name="noc-backup-teste", daemon=True)
        th.start()
        th.join(timeout=8.0)                    # teste rápido: o resultado já sai na volta; senão, segue em 2º plano
        if th.is_alive():
            flash(_("Teste de restauração iniciado (download, decifragem e conferência). Recarregue a página para ver o resultado."), "ok")
        else:
            last = bver.load(state_dir).get("last") or {}
            if last.get("ok"):
                flash(_("Teste de restauração OK: {file} — {files} arquivo(s) conferidos pelo manifesto e SHA-256.", file=last.get('file'), files=last['summary']['files']) + (_(" Alarme encerrado.") if not bver.alarm(state_dir) and
                                                     (bver.load(state_dir).get("last_alarm") or {}).get("closed_at")
                                                     == last.get("finished") else ""), "ok")
            else:
                flash(_("Teste de restauração FALHOU: {error}", error=last.get('error')), "error")
        return redirect(url_for("backup_page", aba="restaurar") + "#teste")

    @app.post("/backup/verificacao/reconhecer")
    @admin_required
    def backup_verify_ack():
        from ..core import backup_verify as bver
        a = bver.acknowledge(state_dir, g.user["name"], request.form.get("note", ""))
        if a is None:
            flash(_("Nenhum alarme ativo para reconhecer."), "error")
        else:
            audit("backup-alarme-reconhecido", a.get("last_fail", {}).get("file", ""), nota=a.get("ack_note", ""),
                  falhas=a.get("fails", 1))
            flash(_("Alarme reconhecido. Ele continua registrado até um teste de restauração passar (manual ou o periódico)."), "ok")
        return redirect(local_path(request.form.get("next", ""), url_for("index")))

    @app.post("/backup/externo/senha-cifra")
    @admin_required
    def backup_encryption_password():
        from ..core.backup_crypt import PASSWORD_ENV as ENC_ENV, new_password
        if not _confirm_password():
            flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
            return redirect(url_for("backup_page") + "#externo")
        if request.form.get("action") == "gerar":
            pw = new_password()
        else:
            pw = request.form.get("enc_password", "")
            if len(pw) < 12 or pw != request.form.get("enc_confirm", ""):
                flash(_("A senha de criptografia precisa ter 12 caracteres ou mais e ser confirmada igual."), "error")
                return redirect(url_for("backup_page") + "#externo")
        had = bool(_dotenv().get(ENC_ENV))
        try:
            envfile.set_var(env_path, ENC_ENV, pw)
        except ValueError as exc:
            flash(_("Senha não gravada: {exc}", exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        audit("backup-cifra-senha", ENC_ENV, acao="gerada" if request.form.get("action") == "gerar" else "definida",
              substituiu=had)
        if request.form.get("action") == "gerar":
            # mostrada uma vez: fica só na memória do painel, com um código de uso único e validade curta; nada vai
            # no cookie (o cookie da sessão é assinado, não cifrado) nem na URL
            tok = secrets.token_urlsafe(24)
            with _onetime_lock:
                now = time.time()
                for k in [k for k, (_v, exp, _u) in _onetime.items() if exp < now]:
                    _onetime.pop(k, None)
                _onetime[tok] = (pw, now + 120, g.user["name"])
            session["bk_newpw_tok"] = tok
        flash(_("Senha de criptografia gravada no .env.") + (_(" Backups já cifrados com a senha anterior só abrem com ela: guarde as duas.") if had else ""), "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/cifrar-local")
    @admin_required
    def backup_encrypt_local():
        """Liga/desliga backup.encrypt_local (os backups novos em state/backups saem cifrados com a senha do .env)."""
        from ..core.backup_crypt import PASSWORD_ENV as ENC_ENV
        on = request.form.get("on") == "1"
        if on and len(_dotenv().get(ENC_ENV) or "") < 12:
            flash(_("Grave antes a senha de criptografia (Servidor externo → Senha de criptografia dos backups): é a mesma para os backups locais."), "error")
            return redirect(url_for("backup_page") + "#cifra-local")

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            data["backup"]["encrypt_local"] = on
        settings_edit(mutate, origin="Backup → Cifrar os backups locais")
        audit("backup-cifra-local", "ligada" if on else "desligada")
        flash(_("Backups locais ") + (_("passam a ser gerados cifrados (.tar.gz.enc). Os antigos continuam como estão: apague os em claro que não precisar mais.") if on else
                                   _("voltam a ser gerados em claro (.tar.gz).")), "ok")
        return redirect(url_for("backup_page") + "#cifra-local")

    def _bk_back() -> str:
        aba = request.form.get("aba") or request.args.get("aba") or ""
        return url_for("backup_page", aba=aba) if aba in ("restaurar",) else url_for("backup_page")

    def _backup_ctx() -> dict[str, Any]:
        from ..core import backup_auto as bauto
        from ..core import backup_remote as brem
        from ..core.backup_crypt import PASSWORD_ENV as ENC_ENV
        s = settings()
        acfg, rcfg = bauto.config(s), brem.config(s)
        env = _dotenv()
        installed, cron_err = None, ""
        try:
            installed = cronblock.current_block(cronblock.read_crontab(), cronblock.BACKUP)
        except (RuntimeError, OSError) as exc:
            cron_err = str(exc)
        expected = _backup_cron_text(s)
        return {"aba": request.args.get("aba", ""), "acfg": acfg, "rcfg": rcfg, "when": bauto.when_text(acfg),
                "weekdays": bauto.WEEKDAYS, "protocols": brem.PROTOCOLS, "status": bauto.load_status(state_dir),
                "rproblems": brem.problems(rcfg, env) if rcfg["enabled"] or rcfg.get("host") or rcfg.get("bucket")
                else [], "rdesc": brem.describe(rcfg),
                "has_pw": bool(env.get(str(rcfg.get("password_env") or ""))),
                "has_s3": bool(env.get(str(rcfg.get("access_key_env") or "")))
                and bool(env.get(str(rcfg.get("secret_key_env") or ""))),
                "has_kp": bool(env.get("NOC_BACKUP_KEY_PASSPHRASE")),
                "cron_ok": (installed or None) == (expected or None), "cron_installed": installed,
                "cron_err": cron_err, "trust": session.get("bk_trust"), "cert": session.get("bk_cert"),
                "rtls_fp": brem.show_fingerprint(rcfg["tls_fingerprint"]) if len(rcfg["tls_fingerprint"]) == 64
                else str((((s.get("backup") or {}).get("remote") or {}).get("tls_fingerprint")) or ""),
                "rport": (((s.get("backup") or {}).get("remote") or {}).get("port") or ""),
                "has_enc": len(env.get(ENC_ENV) or "") >= 12,
                "enc_local": bool((s.get("backup") or {}).get("encrypt_local")),
                "rwarnings": brem.warnings(rcfg, env) if rcfg["enabled"] else [], "newpw": _take_onetime(session.pop("bk_newpw_tok", None)),
                "health": bauto.health(s, state_dir), **_remote_listing(rcfg, env, s), **_verify_ctx(s)}

    _verify_running = threading.Lock()
    _onetime: dict[str, tuple[str, float, str]] = {}      # código → (segredo, validade, usuário): mostrar uma vez
    _onetime_lock = threading.Lock()

    def _take_onetime(tok: str | None) -> str | None:
        """Segredo guardado para ser mostrado uma única vez, só para o mesmo usuário e dentro da validade."""
        if not tok:
            return None
        with _onetime_lock:
            item = _onetime.pop(tok, None)
        if not item or item[1] < time.time() or item[2] != (g.get("user") or {}).get("name"):
            return None
        return item[0]

    def _verify_ctx(s: dict[str, Any]) -> dict[str, Any]:
        from ..core import backup_verify as bver
        vcfg = bver.config(s)
        data = bver.load(state_dir)
        return {"vcfg": vcfg, "vwhen": bver.when_text(vcfg), "vlast": data.get("last"),
                "vhist": (data.get("history") or [])[:10], "vlast_alarm": data.get("last_alarm"),
                "vrunning": _verify_running.locked()}

    def _remember_cert(exc: Exception) -> None:
        """FTPS com certificado que não passou na cadeia de CAs: guarda para o botão 'Confiar neste certificado'."""
        from ..core import backup_remote as brem
        if isinstance(exc, brem.UnknownCert):
            session["bk_cert"] = {"host": exc.host, "port": exc.port, "fp": exc.fingerprint, "reason": exc.reason}

    def _remote_listing(rcfg: dict[str, Any], env: dict[str, str], s: dict[str, Any]) -> dict[str, Any]:
        """Lista do servidor externo na aba Restauração (só quando pedida: conecta no destino)."""
        from ..core import backup_remote as brem
        if request.args.get("aba") != "restaurar" or request.args.get("remoto") != "1":
            return {"remote_list": None, "remote_err": ""}
        try:
            items = brem.list_remote(rcfg, env, s.get("ssh") or {})
        except brem.UnknownHostKey as exc:
            session["bk_trust"] = {"host": exc.host, "port": exc.port, "type": exc.key.get_name(),
                                   "fp": exc.fingerprint}
            return {"remote_list": None, "remote_err": _("{exc} (na aba Backup, servidor externo)", exc=exc)}
        except brem.RemoteError as exc:
            _remember_cert(exc)
            return {"remote_list": None, "remote_err": str(exc)}
        return {"remote_list": items, "remote_err": ""}

    def _backup_cron_text(s: dict[str, Any]) -> str | None:
        import shutil
        import sys
        from ..core import backup_auto as bauto
        from ..core import backup_remote as brem
        acfg = bauto.config(s)
        rcfg = brem.config(s)
        if rcfg["enabled"]:
            acfg["_remote"] = brem.describe(rcfg)
        exe = str(Path(sys.executable).with_name("noc-toolkit"))
        if not Path(exe).exists():
            exe = shutil.which("noc-toolkit") or exe
        from ..core import backup_verify as bver
        parts = [bauto.cron_block(acfg, root, exe, str(log_dir / "backup.log"), base_args, state_dir / "locks"),
                 bver.cron_line(bver.config(s), root, exe, str(log_dir / "backup.log"), base_args, state_dir / "locks")]
        parts = [x for x in parts if x]
        return "\n".join(parts) if parts else None

    def _backup_cron_install() -> str:
        """Instala/remove a linha do backup automático no crontab (bloco próprio). "" = ok, senão o erro."""
        try:
            cronblock.install(_backup_cron_text(settings()), cronblock.BACKUP, lock_dir=state_dir / "locks")
            return ""
        except (RuntimeError, OSError) as exc:
            return str(exc)

    @app.post("/backup/automatico")
    @admin_required
    def backup_auto_save():
        from ..core import backup_auto as bauto
        f = request.form
        t = f.get("time", "").strip()
        if not bauto.valid_time(t):
            flash(_("Horário inválido (use HH:MM, ex.: 02:30)."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        try:
            keep = int(f.get("keep") or 7)
            wd = int(f.get("weekday") or 0)
        except ValueError:
            flash(_("Retenção e dia da semana precisam ser números."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        if not 1 <= keep <= 365 or not 0 <= wd <= 6:
            flash(_("Retenção entre 1 e 365 backups."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        vals = {"enabled": f.get("enabled") == "1", "frequency": "weekly" if f.get("frequency") == "weekly" else "daily",
                "weekday": wd, "time": t, "keep": keep, "with_reports": f.get("with_reports") == "1"}

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("auto") is None:
                data["backup"]["auto"] = CommentedMap()
            for k, v in vals.items():
                data["backup"]["auto"][k] = v
        settings_edit(mutate, origin="Backup → backup automático")
        err = _backup_cron_install()
        audit("backup-automatico-config", "ligado" if vals["enabled"] else "desligado",
              quando=bauto.when_text(bauto.config({"backup": {"auto": vals}})), manter=keep,
              relatorios=vals["with_reports"], crontab="ok" if not err else f"erro: {err[:150]}")
        if err:
            flash(_("Configuração gravada, mas o crontab não foi atualizado: {err}", err=err), "error")
        else:
            flash(_("Backup automático ") + (_("ligado: {vals}, mantendo {keep} no servidor.", vals=bauto.when_text(bauto.config({'backup': {'auto': vals}})), keep=keep) if vals["enabled"] else _("desligado."))
                  + _(" Crontab atualizado."), "ok")
        return redirect(url_for("backup_page") + "#automatico")

    @app.post("/backup/externo")
    @admin_required
    def backup_remote_save():
        from ..core import backup_remote as brem
        f = request.form
        proto = f.get("protocol", "sftp")
        if proto not in brem.PROTOCOLS:
            abort(400)
        host = f.get("host", "").strip()
        user = f.get("username", "").strip()
        path_ = f.get("path", "").strip()
        keyf = f.get("key_file", "").strip()
        bucket = f.get("bucket", "").strip()
        region = f.get("region", "").strip() or "us-east-1"
        endpoint = f.get("endpoint", "").strip()
        bad = []
        if host and not re.match(r"^[A-Za-z0-9.\-:\[\]]{1,253}$", host):
            bad.append(_("servidor inválido"))
        if user and (len(user) > 64 or any(c in user for c in " \r\n\t:")):
            bad.append(_("usuário inválido"))
        if any(c in path_ for c in "\r\n\x00") or ".." in path_.split("/") or len(path_) > 200:
            bad.append(_("pasta inválida"))
        if bucket and not re.match(r"^[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]$", bucket):
            bad.append(_("bucket inválido (minúsculas, números, ponto e hífen)"))
        if not re.match(r"^[a-z0-9-]{2,30}$", region):
            bad.append(_("região inválida (ex.: sa-east-1)"))
        if endpoint and not re.match(r"^https?://[A-Za-z0-9.\-:\[\]]+/?$", endpoint):
            bad.append(_("endpoint inválido (ex.: https://s3.exemplo.net)"))
        if proto == "s3" and endpoint.lower().startswith("http://") and f.get("allow_http") != "1":
            bad.append(_("endpoint por http:// bloqueado (sem TLS): use https://, ou marque 'Permitir endpoint http://' só em laboratório"))
        if keyf and not Path(keyf).is_absolute():
            bad.append(_("a chave SSH precisa de caminho absoluto"))
        ca_file = f.get("ca_file", "").strip()
        if ca_file and (not Path(ca_file).is_absolute() or any(c in ca_file for c in "\r\n\x00")):
            bad.append(_("o arquivo de CA precisa de caminho absoluto"))
        try:
            tls_fp = brem.norm_fingerprint(f.get("tls_fingerprint", ""))
        except ValueError as exc:
            tls_fp = ""
            bad.append(str(exc))
        try:
            port = int(f.get("port") or 0)
            keep = int(f.get("keep") or 0)
        except ValueError:
            port, keep = -1, -1
        if not 0 <= port <= 65535 or not 0 <= keep <= 365:
            bad.append(_("porta ou retenção inválida"))
        if bad:
            flash(_("Não gravado: ") + "; ".join(bad) + ".", "error")
            return redirect(url_for("backup_page") + "#externo")
        vals = {"enabled": f.get("enabled") == "1", "protocol": proto, "host": host, "port": port or None,
                "username": user, "path": path_, "key_file": keyf, "tls": f.get("tls") == "1",
                "tls_verify": f.get("tls_verify") == "1", "ca_file": ca_file,
                "tls_fingerprint": brem.show_fingerprint(tls_fp) if tls_fp else "",
                "passive": "1" in f.getlist("passive") or not f.getlist("passive"), "keep": keep,
                "encrypt": f.get("encrypt") == "1", "bucket": bucket, "region": region,
                "endpoint": endpoint, "allow_http": f.get("allow_http") == "1"}

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("remote") is None:
                data["backup"]["remote"] = CommentedMap()
            node = data["backup"]["remote"]
            for k, v in vals.items():
                if v in ("", None) and k not in ("enabled", "encrypt"):
                    if k in node:
                        del node[k]
                else:
                    node[k] = v
        settings_edit(mutate, origin="Backup → servidor externo")
        changed = []
        for field, var in (("password", brem.PASSWORD_ENV), ("s3_access", brem.S3_ACCESS_ENV),
                           ("s3_secret", brem.S3_SECRET_ENV), ("key_passphrase", "NOC_BACKUP_KEY_PASSPHRASE")):
            v = f.get(field, "")
            if f.get(field + "_clear") == "1" or (field.startswith("s3_") and f.get("s3_clear") == "1"):
                envfile.set_var(env_path, var, None)
                changed.append(f"{var} removida")
            elif v:
                try:
                    envfile.set_var(env_path, var, v)
                except ValueError as exc:
                    flash(_("{var} não gravada: {exc}", var=var, exc=exc), "error")
                    continue
                changed.append(f"{var} gravada")
        err = _backup_cron_install()            # o comentário da linha do cron mostra o destino
        audit("backup-externo-config", brem.describe(brem.config(settings())),
              ligado=vals["enabled"], segredos=", ".join(changed) or "sem alteração")
        flash(_("Servidor externo gravado") + (_(" e ligado") if vals["enabled"] else _(" (desligado)"))
              + (_("; {changed} no .env", changed=', '.join(changed)) if changed else "") + "."
              + (_(" Crontab não atualizado: {err}", err=err) if err else ""), "error" if err else "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/externo/testar")
    @admin_required
    def backup_remote_test():
        from ..core import backup_remote as brem
        s = settings()
        rcfg = brem.config(s)
        try:
            msg = brem.test(rcfg, _dotenv(), s.get("ssh") or {}, tmp_dir=state_dir)
        except brem.UnknownHostKey as exc:
            session["bk_trust"] = {"host": exc.host, "port": exc.port, "type": exc.key.get_name(),
                                   "fp": exc.fingerprint}
            audit("backup-externo-teste", brem.describe(rcfg), resultado="host key desconhecida")
            flash(_("Teste: {exc}", exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        except brem.RemoteError as exc:
            _remember_cert(exc)
            audit("backup-externo-teste", brem.describe(rcfg), resultado=f"erro: {str(exc)[:200]}")
            flash(_("Teste de envio para {rcfg} falhou: {exc}", rcfg=brem.describe(rcfg), exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        session.pop("bk_trust", None)
        session.pop("bk_cert", None)
        audit("backup-externo-teste", brem.describe(rcfg), resultado="ok")
        flash(_("Teste: {msg}.", msg=msg), "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/externo/confiar")
    @admin_required
    def backup_remote_trust():
        from ..core import jumphost as _jump
        pend = session.get("bk_trust") or {}
        s = settings()
        ssh_cfg = s.get("ssh") or {}
        if not pend or request.form.get("fp") != pend.get("fp"):
            flash(_("Nada para confirmar — teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        try:
            key = _jump.server_key(pend["host"], int(pend["port"]), timeout=15.0, ssh_cfg=ssh_cfg)
        except Exception as exc:  # noqa: BLE001
            flash(_("Não consegui conectar em {host}:{port}: {exc}", host=pend['host'], port=pend['port'], exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        fp = _jump.fingerprint(key)
        if fp != pend["fp"]:
            session.pop("bk_trust", None)
            flash(_("A chave mudou entre o teste e a confirmação — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        if _jump._host_keys(ssh_cfg).lookup(_jump.hostspec(pend["host"], int(pend["port"]))):
            flash(_("Já existe outra chave gravada para este servidor no known_hosts — remova a antiga antes."), "error")
            return redirect(url_for("backup_page") + "#externo")
        path = _jump.save_known_host(ssh_cfg, pend["host"], int(pend["port"]), key,
                                     note=f"servidor de backup confirmado no painel por {g.user['name']} ({fp})")
        session.pop("bk_trust", None)
        audit("backup-externo-confiar", f"{pend['host']}:{pend['port']}", chave=f"{key.get_name()} {fp}",
              arquivo=str(path))
        flash(_("Chave {fp} do servidor de backup gravada em {path}. Teste o envio de novo.", fp=fp, path=path), "ok")
        return redirect(url_for("backup_page") + "#externo")

    @app.post("/backup/externo/confiar-certificado")
    @admin_required
    def backup_remote_trust_cert():
        """Fixa a fingerprint do certificado FTPS mostrado no teste (servidor com certificado autoassinado)."""
        from ..core import backup_remote as brem
        pend = session.get("bk_cert") or {}
        if not pend or request.form.get("fp") != pend.get("fp"):
            flash(_("Nada para confirmar — teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        rcfg = brem.config(settings())
        if rcfg["protocol"] != "ftp" or str(rcfg.get("host")) != pend["host"] or int(rcfg["port"]) != int(pend["port"]):
            session.pop("bk_cert", None)
            flash(_("O servidor externo mudou desde o teste — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")
        try:
            fp = brem.show_fingerprint(brem.probe_cert(pend["host"], int(pend["port"]), float(rcfg["timeout"])))
        except Exception as exc:  # noqa: BLE001
            flash(_("Não consegui conectar em {host}:{port}: {exc}", host=pend['host'], port=pend['port'], exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        if fp != pend["fp"]:
            session.pop("bk_cert", None)
            flash(_("O certificado mudou entre o teste e a confirmação — nada foi gravado. Teste de novo."), "error")
            return redirect(url_for("backup_page") + "#externo")

        def mutate(data):
            from ruamel.yaml.comments import CommentedMap
            if data.get("backup") is None:
                data["backup"] = CommentedMap()
            if data["backup"].get("remote") is None:
                data["backup"]["remote"] = CommentedMap()
            data["backup"]["remote"]["tls_fingerprint"] = fp
        settings_edit(mutate, origin="Backup → confiar no certificado FTPS")
        session.pop("bk_cert", None)
        audit("backup-externo-confiar-certificado", f"{pend['host']}:{pend['port']}", certificado=fp)
        flash(_("Certificado {fp} fixado para {host}:{port} (backup.remote.tls_fingerprint). Teste o envio de novo.", fp=fp, host=pend['host'], port=pend['port']), "ok")
        return redirect(url_for("backup_page") + "#externo")

    _bk_running = threading.Lock()

    @app.post("/backup/automatico/rodar")
    @admin_required
    def backup_auto_run_now():
        from .. import __version__
        from ..core import backup_auto as bauto
        if not _bk_running.acquire(blocking=False):
            flash(_("Já há um backup automático rodando."), "error")
            return redirect(url_for("backup_page") + "#automatico")
        s, env, who = settings(), _dotenv(), g.user["name"]
        ip = request.remote_addr or ""
        kh, rdir = _kh(), reports_dir()

        def job() -> None:
            from ..core import audit as _audit
            try:
                bauto.run(root, state_dir, log_dir, rdir, s, env, who, version=__version__, known_hosts=kh,
                          origin="painel", audit=lambda a, t, **kw: _audit.write(log_dir, who, ip, a, t, **kw))
            finally:
                _bk_running.release()
        threading.Thread(target=job, name="noc-backup-auto", daemon=True).start()
        flash(_("Backup automático iniciado agora (gera, aplica a retenção e envia, se configurado). Recarregue a página em alguns segundos para ver o resultado."), "ok")
        return redirect(url_for("backup_page") + "#automatico")

    @app.post("/backup/enviar")
    @admin_required
    def backup_send():
        from ..core import backup as bk
        from ..core import backup_remote as brem
        name = request.form.get("name", "")
        f = bk.backup_dir(state_dir) / name
        if not bk.LOCAL_NAME_RE.match(name) or not f.is_file():
            abort(404)
        s = settings()
        rcfg = brem.config(s)
        try:
            res = brem.send(f, rcfg, _dotenv(), s.get("ssh") or {})
        except brem.UnknownHostKey as exc:
            session["bk_trust"] = {"host": exc.host, "port": exc.port, "type": exc.key.get_name(),
                                   "fp": exc.fingerprint}
            flash(_("Não enviado: {exc}", exc=exc), "error")
            return redirect(url_for("backup_page") + "#externo")
        except brem.RemoteError as exc:
            _remember_cert(exc)
            audit("backup-envio-externo-falhou", name, destino=brem.describe(rcfg), erro=str(exc)[:300])
            flash(_("Não enviado para {rcfg}: {exc}", rcfg=brem.describe(rcfg), exc=exc), "error")
            return redirect(url_for("backup_page"))
        audit("backup-enviado-externo", name, destino=res.location, apagados=len(res.pruned))
        flash(_("Backup {v} enviado: {location}.", v=name, location=res.location) + (_(" Apagados no destino (retenção): {pruned}.", pruned=', '.join(res.pruned))
                                                           if res.pruned else "")
              + (f" {res.prune_note}." if res.prune_note else ""), "ok")
        return redirect(url_for("backup_page"))

    @app.post("/backup/baixar")
    @admin_required
    def backup_download():
        from ..core import backup as bk
        name = request.form.get("name", "")
        f = bk.backup_dir(state_dir) / name
        if not bk.LOCAL_NAME_RE.match(name) or not f.is_file():
            abort(404)
        if not _confirm_password():
            audit("backup-senha-incorreta", name, acao="baixar")
            flash(_("Senha incorreta — confirme com a sua senha do painel."), "error")
            return redirect(url_for("backup_page"))
        audit("backup-baixado", name)
        return send_file(f, mimetype="application/octet-stream" if name.endswith(".enc") else "application/gzip",
                         as_attachment=True, download_name=name, max_age=0)

    return app
