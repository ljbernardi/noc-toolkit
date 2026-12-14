"""Script injetado nos relatórios abertos pelo painel: botão "Tratar" em cada ocorrência (resolvido/ignorar/criticidade).

O arquivo do relatório não muda: o painel acrescenta este script ao servir o HTML (com o token CSRF e a permissão
do usuário nos atributos data-*). Aberto direto do disco, o relatório continua estático.
"""

MARKS_JS = r"""
(function () {
  'use strict';
  var me = document.currentScript, base = me.getAttribute('data-base'), rep = me.getAttribute('data-report');
  var csrf = me.getAttribute('data-csrf'), can = me.getAttribute('data-can') === '1', list = me.getAttribute('data-list');
  var LV = {critical: 'CRÍTICO', warning: 'ALERTA', info: 'INFO'};
  var ST = {pendente: 'Resolvido — aguardando validação na próxima execução', validado: 'Resolvido — validado',
            nao_validado: 'Solução não validada', ativo: 'Ativo'};
  var css = document.createElement('style');
  css.textContent = [
    '.mk-btn{float:right;margin-left:8px;font:12px/1.2 inherit;padding:2px 8px;border-radius:6px;cursor:pointer;',
    'border:1px solid var(--border,#ccc);background:var(--panel,#fff);color:var(--accent,#1d4e89)}',
    '.mk-btn:hover{border-color:var(--accent,#1d4e89)}',
    '.mk-pop{position:absolute;z-index:50;width:320px;max-width:92vw;background:var(--panel,#fff);color:var(--text,#1b2230);accent-color:var(--accent,#1d4e89);',
    'border:1px solid var(--border,#ccc);border-radius:10px;box-shadow:0 10px 30px rgba(0,0,0,.35);padding:12px;font-size:13px}',
    '.mk-pop h4{margin:0 0 8px;font-size:13px}.mk-pop label{display:block;margin:5px 0;cursor:pointer}',
    '.mk-pop select,.mk-pop input[type=text]{font:inherit;padding:4px 6px;border:1px solid var(--border,#ccc);border-radius:6px;',
    'background:var(--bg,#fff);color:var(--text,#1b2230)}.mk-pop input[type=text]{width:100%;box-sizing:border-box;margin-top:6px}'+
    '.mk-pop input[type=text]::placeholder{color:var(--muted,#5e6a7b)}.mk-pop .muted{color:var(--muted,#5e6a7b)}',
    '.mk-pop .act{display:flex;gap:8px;justify-content:flex-end;margin-top:10px}',
    '.mk-pop button{font:inherit;padding:5px 12px;border-radius:6px;cursor:pointer;border:1px solid var(--accent,#1d4e89)}',
    '.mk-pop button.ok{background:var(--accent,#1d4e89);color:var(--panel,#fff);font-weight:600}.mk-pop button.sec{background:transparent;color:var(--accent,#1d4e89)}',
    '.mk-pop .err{color:var(--critical,#c02626);margin-top:6px}',
    '.mk-badge{display:block;margin-top:4px;font-size:12px;color:var(--info,#245fc0)}',
    '@media print{.mk-btn,.mk-pop,.mk-badge{display:none!important}}'].join('');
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
    return {k: tr.getAttribute('data-k') || '', device: c[1].textContent.trim(), subject: c[2].textContent.trim(),
            message: msg.textContent.replace(/\s+/g, ' ').trim(), severity: sev, sup: tr.classList.contains('sup')};
  }
  function badge(tr, m) {
    var old = tr.querySelector('.mk-badge'); if (old) { old.remove(); }
    if (!m) { return; }
    var t = m.action === 'resolved' ? '✔ ' + (ST[m.status] || 'Resolvido') :
            m.action === 'ignore' ? '⦸ Ignorado a partir da próxima execução' :
            '↕ Criticidade → ' + (LV[m.level] || m.level) + ' a partir da próxima execução';
    var b = document.createElement('span'); b.className = 'mk-badge';
    b.textContent = t + ' — ' + m.by + ' em ' + m.at_fmt + (m.note ? '. ' + m.note : '');
    tr.cells[3].appendChild(b);
  }
  function post(url, data) {
    var body = new URLSearchParams(data); body.append('csrf', csrf);
    return fetch(url, {method: 'POST', credentials: 'same-origin', body: body,
                       headers: {'X-Requested-With': 'fetch', 'Accept': 'application/json'}})
      .then(function (r) { return r.json().catch(function () { return {ok: false, error: 'HTTP ' + r.status}; }); });
  }
  var pop = null;
  function close() { if (pop) { pop.remove(); pop = null; } }
  function open(btn, tr, state) {
    close();
    var d = info(tr), m = d.k && state[d.k];
    pop = document.createElement('div'); pop.className = 'mk-pop';
    var opts = Object.keys(LV).filter(function (l) { return l !== d.severity; })
      .map(function (l) { return '<option value="' + l + '">' + LV[l] + '</option>'; }).join('');
    pop.innerHTML = '<h4>Tratar problema</h4><div class="muted small"></div>' +
      (m && m.active ? '<p class="cur"></p>' : '') +
      '<label><input type="radio" name="mk-a" value="resolved"> <b>Resolvido</b> <span class="muted">— confere na próxima execução</span></label>' +
      '<label><input type="radio" name="mk-a" value="ignore"> <b>Ignorar</b> <span class="muted">— vai para "Suprimidos/Ignorados"</span></label>' +
      '<label><input type="radio" name="mk-a" value="severity"> <b>Alterar criticidade</b> para <select name="mk-l">' + opts + '</select></label>' +
      '<input type="text" name="mk-c" maxlength="300" placeholder="Comentário (opcional)">' +
      '<div class="err" hidden></div><div class="act">' +
      (m && m.active ? '<button type="button" class="sec rm">Remover marcação</button>' : '') +
      '<button type="button" class="sec cancel">Cancelar</button><button type="button" class="ok save">Salvar</button></div>';
    pop.querySelector('.muted.small').textContent = d.device + ' · ' + d.subject;
    if (m && m.active) {
      pop.querySelector('.cur').textContent = 'Marcação atual: ' + (m.action === 'resolved' ? 'resolvido' :
        m.action === 'ignore' ? 'ignorar' : 'criticidade ' + (LV[m.level] || m.level)) + ' (' + m.by + ')';
    }
    if (d.sup) { pop.querySelectorAll('input[name=mk-a]').forEach(function (i) { if (i.value === 'ignore') { i.disabled = true; } }); }
    document.body.appendChild(pop);
    var r = btn.getBoundingClientRect();
    pop.style.top = (window.scrollY + r.bottom + 6) + 'px';
    pop.style.left = Math.max(8, window.scrollX + Math.min(r.right - 320, document.documentElement.clientWidth - 330)) + 'px';
    var err = pop.querySelector('.err');
    function done(res) {
      if (!res.ok) { err.hidden = false; err.textContent = res.error || 'não foi possível salvar'; return; }
      if (res.mark && res.mark.key) { tr.setAttribute('data-k', res.mark.key); state[res.mark.key] = res.mark; }
      badge(tr, res.mark && res.mark.active ? res.mark : null); close();
    }
    pop.querySelector('.cancel').onclick = close;
    pop.querySelector('.save').onclick = function () {
      var a = pop.querySelector('input[name=mk-a]:checked');
      if (!a) { err.hidden = false; err.textContent = 'escolha uma opção'; return; }
      post(base + '/marcar', {report: rep, k: d.k, device: d.device, subject: d.subject, message: d.message,
                              severity: d.severity, action: a.value, level: pop.querySelector('select').value,
                              comment: pop.querySelector('input[name=mk-c]').value}).then(done);
    };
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
        var b = document.createElement('button'); b.type = 'button'; b.className = 'mk-btn'; b.textContent = 'Tratar ▾';
        b.title = 'Marcar como resolvido, ignorar ou alterar a criticidade';
        b.onclick = function (e) { e.stopPropagation(); open(b, tr, state); };
        tr.cells[3].insertBefore(b, tr.cells[3].firstChild);
      });
      if (list) {
        var h = document.querySelector('header .meta');
        if (h) { var a = document.createElement('a'); a.href = list; a.textContent = 'Tratativas'; a.style.color = 'inherit';
                 h.appendChild(document.createElement('br')); h.appendChild(a); }
      }
    });
})();
"""
