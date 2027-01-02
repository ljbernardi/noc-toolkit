"""Script de todas as telas do painel, servido em /static/app.js."""
from __future__ import annotations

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
