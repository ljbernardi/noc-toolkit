"""Script injetado nos relatórios abertos pelo painel: botão "Tratar" em cada ocorrência (resolvido/ignorar/criticidade).

O arquivo do relatório não muda: o painel acrescenta este script ao servir o HTML (com o token CSRF e a permissão
do usuário nos atributos data-*). Aberto direto do disco, o relatório continua estático.
"""

MARKS_JS = r"""
(function () {
  'use strict';
  var me = document.currentScript, base = me.getAttribute('data-base'), rep = me.getAttribute('data-report');
  var csrf = me.getAttribute('data-csrf'), can = me.getAttribute('data-can') === '1', list = me.getAttribute('data-list');
  var presets = [];
  try { presets = JSON.parse(me.getAttribute('data-comments') || '[]'); } catch (x) { presets = []; }
  var LV = {critical: _t('CRÍTICO'), warning: _t('ALERTA'), info: 'INFO'};
  var ST = {pendente: _t('Resolvido — aguardando validação na próxima execução'), validado: _t('Resolvido — validado'),
            nao_validado: _t('Solução não validada'), ativo: _t('Ativo')};
  var css = document.createElement('style');
  css.textContent = [
    '.mk-btn{float:right;margin-left:8px;font:12px/1.2 inherit;padding:2px 8px;border-radius:6px;cursor:pointer;',
    'border:1px solid var(--border,#ccc);background:var(--panel,#fff);color:var(--accent,#1d4e89)}',
    '.mk-btn:hover{border-color:var(--accent,#1d4e89)}',
    '.mk-pop{position:absolute;z-index:50;width:320px;max-width:92vw;background:var(--panel,#fff);color:var(--text,#1b2230);accent-color:var(--accent,#1d4e89);',
    'border:1px solid var(--border,#ccc);border-radius:10px;box-shadow:0 10px 30px rgba(0,0,0,.35);padding:12px;font-size:13px}',
    '.mk-pop h4{margin:0 0 8px;font-size:13px}.mk-pop label{display:block;margin:5px 0;cursor:pointer}',
    '.mk-pop select,.mk-pop input[type=text]{font:inherit;padding:4px 6px;border:1px solid var(--field,var(--border,#ccc));border-radius:6px;',
    'background:var(--bg,#fff);color:var(--text,#1b2230)}.mk-pop input[type=text]{width:100%;box-sizing:border-box;margin-top:6px}'+
    '.mk-pop input[type=text]::placeholder{color:var(--muted,#5e6a7b)}.mk-pop .muted{color:var(--muted,#5e6a7b)}',
    '.mk-pop .act{display:flex;gap:8px;justify-content:flex-end;margin-top:10px}',
    '.mk-pop button{font:inherit;padding:5px 12px;border-radius:6px;cursor:pointer;border:1px solid var(--accent,#1d4e89)}',
    '.mk-pop button.ok{background:var(--accent,#1d4e89);color:var(--panel,#fff);font-weight:600}.mk-pop button.sec{background:transparent;color:var(--accent,#1d4e89)}',
    '.mk-pop .err{color:var(--critical,#c02626);margin-top:6px}',
    '.mk-badge{display:block;margin-top:4px;font-size:12px;color:var(--info,#245fc0)}',
    '.mk-hist{margin:8px 0 2px;border-top:1px solid var(--border,#ccc);padding-top:6px;max-height:150px;overflow:auto}',
    '.mk-hist h5{margin:0 0 4px;font-size:12px;color:var(--muted,#5e6a7b);font-weight:600}',
    '.mk-hist div{font-size:12px;margin:3px 0;line-height:1.35}.mk-hist .n{color:var(--muted,#5e6a7b)}',
    '.mk-toast{position:fixed;right:18px;bottom:18px;z-index:60;max-width:360px;padding:10px 14px;border-radius:8px;',
    'background:var(--panel,#fff);color:var(--text,#1b2230);border:1px solid var(--border,#ccc);',
    'border-left:4px solid var(--ok,#1b7a43);box-shadow:0 8px 24px rgba(0,0,0,.3);font-size:13px;',
    'transition:opacity .3s,transform .3s}.mk-toast.out{opacity:0;transform:translateY(8px)}',
    '.mk-toast.err{border-left-color:var(--critical,#c02626)}',
    '.mk-toast button{margin-left:10px;font:inherit;font-weight:600;background:none;border:0;padding:0;cursor:pointer;',
    'color:var(--accent,#1d4e89);text-decoration:underline}',
    '.mk-chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:6px}.mk-chips button{font:12px/1.3 inherit;padding:2px 8px;',
    'border-radius:999px;border:1px solid var(--border,#ccc);background:var(--bg,#fff);color:var(--text,#1b2230);cursor:pointer}',
    '.mk-chips button:hover{border-color:var(--accent,#1d4e89)}',
    '@media print{.mk-btn,.mk-pop,.mk-badge,.mk-toast{display:none!important}}'].join('');
  document.head.appendChild(css);

  function rows() {
    var out = [];
    document.querySelectorAll('tr[data-k], tr.sup').forEach(function (tr) { out.push(tr); });
    document.querySelectorAll('tr[class^="sev-"]').forEach(function (tr) {   // relatórios antigos (sem data-k)
      if (!tr.hasAttribute('data-k') && tr.cells.length === 4 && tr.cells[1].querySelector('a[data-jump]')) { out.push(tr); }
    });
    return out;
  }
  function info(tr) {
    var c = tr.cells, msg = c[3].cloneNode(true);
    msg.querySelectorAll('.mk,.mk-badge,.mk-btn').forEach(function (e) { e.remove(); });
    var sev = tr.getAttribute('data-sev') || ((tr.className.match(/sev-(critical|warning|info)/) || [])[1]) || 'warning';
    // relatório traduzido pelo painel: vale o texto gravado (data-orig), que identifica a tratativa
    return {k: tr.getAttribute('data-k') || '', device: c[1].textContent.trim(),
            subject: c[2].getAttribute('data-orig') || c[2].textContent.trim(),
            message: c[3].getAttribute('data-orig') || msg.textContent.replace(/\s+/g, ' ').trim(), severity: sev, sup: tr.classList.contains('sup')};
  }
  function badge(tr, m) {
    var old = tr.querySelector('.mk-badge'); if (old) { old.remove(); }
    if (!m) { return; }
    var t = m.action === 'resolved' ? '✔ ' + (ST[m.status] || _t('Resolvido')) :
            m.action === 'ignore' ? _t('⦸ Ignorado a partir da próxima execução') :
            _t('↕ Criticidade → ') + (LV[m.level] || m.level) + _t(' a partir da próxima execução');
    var b = document.createElement('span'); b.className = 'mk-badge';
    b.textContent = t + ' — ' + m.by + _t(' em ') + m.at_fmt + (m.note ? '. ' + m.note : '');
    tr.cells[3].appendChild(b);
  }
  function post(url, data) {
    var body = new URLSearchParams(data); body.append('csrf', csrf);
    return fetch(url, {method: 'POST', credentials: 'same-origin', body: body,
                       headers: {'X-Requested-With': 'fetch', 'Accept': 'application/json'}})
      .then(function (r) { return r.json().catch(function () { return {ok: false, error: 'HTTP ' + r.status}; }); });
  }
  var pop = null, toastT = null;
  function close() { if (pop) { pop.remove(); pop = null; } }
  function toast(msg, bad, undo) {
    var t = document.querySelector('.mk-toast');
    if (!t) { t = document.createElement('div'); t.className = 'mk-toast'; t.setAttribute('role', 'status');
              t.setAttribute('aria-live', 'polite'); document.body.appendChild(t); }
    t.textContent = msg; t.classList.toggle('err', !!bad); t.classList.remove('out');
    if (undo) {
      var b = document.createElement('button'); b.type = 'button'; b.textContent = _t('Desfazer');
      b.onclick = function () { b.disabled = true; clearTimeout(toastT); undo(); };
      t.appendChild(b);
    }
    clearTimeout(toastT); toastT = setTimeout(function () { t.classList.add('out'); }, undo ? 8000 : 3500);
  }
  function what(h) {
    var a = h.action === 'resolved' ? _t('Resolvido') : h.action === 'ignore' ? _t('Ignorar') :
            _t('Criticidade → ') + (LV[h.level] || h.level || '?');
    var st = h.status === 'removido' ? _t('removida') : h.status === 'validado' ? _t('validado') :
             h.status === 'nao_validado' ? _t('solução não validada') : h.status === 'pendente' ? _t('aguardando validação') : _t('ativa');
    return a + ' — ' + st;
  }
  function history(m) {
    var items = m ? [m].concat((m.history || []).slice().reverse()) : [];
    if (!items.length) { return null; }
    var box = document.createElement('div'); box.className = 'mk-hist';
    var h = document.createElement('h5'); h.textContent = _t('Histórico deste problema'); box.appendChild(h);
    items.slice(0, 8).forEach(function (x) {
      var row = document.createElement('div'), b = document.createElement('b');
      b.textContent = what(x); row.appendChild(b);
      row.appendChild(document.createTextNode(' · ' + (x.by || '?') + _t(' em ') + (x.at_fmt || '')));
      [x.comment ? '“' + x.comment + '”' : '', x.note || ''].forEach(function (t) {
        if (t) { var n = document.createElement('div'); n.className = 'n'; n.textContent = t; row.appendChild(n); }
      });
      box.appendChild(row);
    });
    return box;
  }
  function open(btn, tr, state) {
    close();
    var d = info(tr), m = d.k && state[d.k];
    pop = document.createElement('div'); pop.className = 'mk-pop';
    var opts = Object.keys(LV).filter(function (l) { return l !== d.severity; })
      .map(function (l) { return '<option value="' + l + '">' + LV[l] + '</option>'; }).join('');
    pop.innerHTML = _t('<h4>Tratar problema</h4><div class="muted small"></div>') +
      (m && m.active ? '<p class="cur"></p>' : '') +
      _t('<label><input type="radio" name="mk-a" value="resolved"> <b>Resolvido</b> <span class="muted">— confere na próxima execução</span></label>') +
      _t('<label><input type="radio" name="mk-a" value="ignore"> <b>Ignorar</b> <span class="muted">— vai para "Suprimidos/Ignorados"</span></label>') +
      _t('<label><input type="radio" name="mk-a" value="severity"> <b>Alterar criticidade</b> para <select name="mk-l">') + opts + '</select></label>' +
      _t('<input type="text" name="mk-c" maxlength="300" placeholder="Comentário (opcional)">') +
      (presets.length ? '<div class="mk-chips"></div>' : '') +
      '<div class="muted small" style="margin-top:4px">' + _t('Enter salva · Esc cancela') + '</div>' +
      '<div class="err" hidden></div><div class="act">' +
      (m && m.active ? _t('<button type="button" class="sec rm">Remover marcação</button>') : '') +
      _t('<button type="button" class="sec cancel">Cancelar</button><button type="button" class="ok save">Salvar</button></div>');
    pop.querySelector('.muted.small').textContent = d.device + ' · ' + tr.cells[2].textContent.trim();
    if (m && m.active) {
      pop.querySelector('.cur').textContent = _t('Marcação atual: ') + (m.action === 'resolved' ? _t('resolvido') :
        m.action === 'ignore' ? _t('ignorar') : _t('criticidade ') + (LV[m.level] || m.level)) + ' (' + m.by + ')';
    }
    var chips = pop.querySelector('.mk-chips');
    if (chips) {
      presets.slice(0, 8).forEach(function (c) {
        var cb = document.createElement('button'); cb.type = 'button'; cb.textContent = c;
        cb.onclick = function () { var inp = pop.querySelector('input[name=mk-c]'); inp.value = c; inp.focus(); };
        chips.appendChild(cb);
      });
    }
    var hist = history(m);
    if (hist) { pop.insertBefore(hist, pop.querySelector('.err')); }
    if (d.sup) { pop.querySelectorAll('input[name=mk-a]').forEach(function (i) { if (i.value === 'ignore') { i.disabled = true; } }); }
    document.body.appendChild(pop);
    var r = btn.getBoundingClientRect();
    pop.style.top = (window.scrollY + r.bottom + 6) + 'px';
    pop.style.left = Math.max(8, window.scrollX + Math.min(r.right - 320, document.documentElement.clientWidth - 330)) + 'px';
    var err = pop.querySelector('.err');
    var prev = m ? JSON.parse(JSON.stringify(m)) : null;
    function apply(mk) {
      if (mk && mk.key) { tr.setAttribute('data-k', mk.key); d.k = mk.key; state[mk.key] = mk; }
      badge(tr, mk && mk.active ? mk : null);
    }
    function undo() {
      var req = prev && prev.active ?
        post(base + '/marcar', {report: rep, k: d.k, device: d.device, subject: d.subject, message: d.message,
                                severity: d.severity, action: prev.action, level: prev.level, comment: prev.comment}) :
        post(base + '/remover', {k: d.k});
      req.then(function (r) {
        if (!r.ok) { toast(_t('Não foi possível desfazer: ') + (r.error || _t('erro')), true); return; }
        apply(r.mark); toast(_t('Desfeito — ') + d.device + ' · ' + d.subject + '.');
      }, function () { toast(_t('Não foi possível desfazer: sem conexão com o painel'), true); });
    }
    function done(res) {
      if (!res.ok) { err.hidden = false; err.textContent = res.error || _t('não foi possível salvar'); return; }
      var mk = res.mark;
      apply(mk); close();
      toast(!mk || !mk.active ? _t('Marcação removida — ') + d.device + ' · ' + d.subject + '.' :
            _t('Tratativa salva: ') + what(mk).split(' — ')[0] + _t(' em ') + d.device + _t('. Vale a partir da próxima execução.'),
            false, undo);
    }
    pop.querySelector('.cancel').onclick = close;
    pop.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.isComposing && e.target.tagName !== 'BUTTON') { e.preventDefault(); save(); }
    });
    function save() {
      var a = pop.querySelector('input[name=mk-a]:checked');
      if (!a) { err.hidden = false; err.textContent = _t('escolha uma opção'); return; }
      post(base + '/marcar', {report: rep, k: d.k, device: d.device, subject: d.subject, message: d.message,
                              severity: d.severity, action: a.value, level: pop.querySelector('select').value,
                              comment: pop.querySelector('input[name=mk-c]').value}).then(done, function () {
        err.hidden = false; err.textContent = _t('sem conexão com o painel');
      });
    }
    pop.querySelector('.save').onclick = save;
    var first = pop.querySelector('input[name=mk-a]:not([disabled])');
    if (first) { first.focus(); }
    var rm = pop.querySelector('.rm');
    if (rm) { rm.onclick = function () { post(base + '/remover', {k: d.k}).then(done); }; }
  }
  document.addEventListener('click', function (e) { if (pop && !pop.contains(e.target) && !e.target.closest('.mk-btn')) { close(); } });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { close(); } });

  fetch(base + '/estado?r=' + encodeURIComponent(rep), {credentials: 'same-origin', headers: {'Accept': 'application/json'}})
    .then(function (r) { return r.ok ? r.json() : {marks: {}}; }).catch(function () { return {marks: {}}; })
    .then(function (st) {
      var state = st.marks || {};
      rows().forEach(function (tr) {
        var k = tr.getAttribute('data-k'), m = k && state[k];
        if (m && m.active && !(m.action === 'ignore' && tr.classList.contains('sup')) && m.at_iso > (st.generated || '')) { badge(tr, m); }
        if (!can) { return; }
        var b = document.createElement('button'); b.type = 'button'; b.className = 'mk-btn'; b.textContent = _t('Tratar ▾');
        b.title = _t('Marcar como resolvido, ignorar ou alterar a criticidade');
        b.onclick = function (e) { e.stopPropagation(); open(b, tr, state); };
        tr.cells[3].insertBefore(b, tr.cells[3].firstChild);
      });
      if (list) {
        var h = document.querySelector('header .meta');
        if (h) { var a = document.createElement('a'); a.href = list; a.textContent = _t('Tratativas'); a.style.color = 'inherit';
                 h.appendChild(document.createElement('br')); h.appendChild(a); }
      }
    });
})();
"""
