"""Script do chat com IA do painel (o botão suspenso em todas as telas).

A conversa fica só nesta aba do navegador (sessionStorage, com chave da sessão): continua ao trocar de tela e some ao
sair. O mesmo vale para o quadro aberto ou fechado e o rascunho. A resposta em andamento tem um id, gerado aqui: se a
tela mudar no meio, a nova pede ao painel a mesma resposta (web/aijobs.py). A resposta chega aos poucos (uma linha JSON por evento) e entra na tela como texto, nunca como HTML.
"""

CHAT_JS = r"""
  'use strict';
  var box = document.getElementById('aichat'), btn = document.getElementById('aichat-btn');
  if (!box || !btn) { return; }
  var logEl = box.querySelector('.ai-log'), form = box.querySelector('form'), inp = form.querySelector('textarea');
  var go = form.querySelector('.ai-go'), stat = box.querySelector('.ai-st'), cfg = box.getAttribute('data-config');
  var rep = box.getAttribute('data-reports') === '1', hist = box.getAttribute('data-history') === '1', noteEl = form.querySelector('p');
  var KEY = 'noc-chat:' + box.getAttribute('data-tab'), UI = KEY + ':ui', msgs = [], ready = false, busy = null, turn = 0, label = '', model = '';
  var ui = {};                                                  // open, draft, ai (IA já verificada), wait (resposta em andamento)

  try {
    Object.keys(sessionStorage).forEach(function (k) {          // conversa de outra sessão nesta aba
      if (k.indexOf('noc-chat:') === 0 && k !== KEY && k !== UI) { sessionStorage.removeItem(k); }
    });
  } catch (e) { /* bloqueado */ }
  function restore() {
    try { msgs = JSON.parse(sessionStorage.getItem(KEY) || '[]'); } catch (e) { msgs = []; }
    try { ui = JSON.parse(sessionStorage.getItem(UI) || '{}') || {}; } catch (e) { ui = {}; }
    if (!Array.isArray(msgs)) { msgs = []; }
  }
  function keep() { try { sessionStorage.setItem(UI, JSON.stringify(ui)); } catch (e) { /* cheio ou bloqueado */ } }
  function save() {
    try { sessionStorage.setItem(KEY, JSON.stringify(msgs.slice(-100))); } catch (e) { /* cheio ou bloqueado */ }
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (text !== undefined) { e.textContent = text; }
    return e;
  }
  function inline(parent, text) {                               // `código` e **negrito**; o resto é texto puro
    text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/).forEach(function (p) {
      if (/^`[^`]+`$/.test(p)) { parent.appendChild(el('code', '', p.slice(1, -1))); }
      else if (/^\*\*[^*]+\*\*$/.test(p)) { parent.appendChild(el('b', '', p.slice(2, -2))); }
      else if (p) { parent.appendChild(document.createTextNode(p)); }
    });
  }
  function render(into, text) {
    into.textContent = '';
    var code = null, list = null, para = null, table = null;
    text.split('\n').forEach(function (ln) {
      var m;
      if (/^\s*```/.test(ln)) {
        if (code) { code = null; } else { code = el('pre'); code.tabIndex = 0; into.appendChild(code); }
        list = para = null; return;
      }
      if (code) { code.appendChild(document.createTextNode((code.firstChild ? '\n' : '') + ln)); return; }
      if (/^\s*\|.*\|\s*$/.test(ln)) {                              // tabela: a primeira linha é o cabeçalho
        if (/^[\s|:-]+$/.test(ln)) { return; }
        var row = el('tr'), cell = table ? 'td' : 'th';
        ln.trim().slice(1, -1).replace(/\\\|/g, '\u0001').split('|').forEach(function (c) {
          var x = el(cell); inline(x, c.replace(/\u0001/g, '|').replace(/<br\s*\/?>/gi, ' ').trim()); row.appendChild(x);
        });
        if (!table) { var wrap = el('div', 'ai-tb'); wrap.tabIndex = 0; table = el('table'); wrap.appendChild(table); into.appendChild(wrap); }
        table.appendChild(row); list = para = null; return;
      }
      table = null;
      if (!ln.trim()) { list = para = null; return; }
      if ((m = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/.exec(ln))) {
        var tag = m[1] ? 'OL' : 'UL';
        if (!list || list.tagName !== tag) { list = el(tag); if (m[1]) { list.start = +m[1]; } into.appendChild(list); }
        var li = el('li'); inline(li, m[2]); list.appendChild(li); para = null; return;
      }
      if ((m = /^#{1,6}\s+(.*)$/.exec(ln))) {
        var h = el('p'), b = el('b'); inline(b, m[1]); h.appendChild(b); into.appendChild(h); list = para = null; return;
      }
      if (para) { para.appendChild(el('br')); } else { para = el('p'); into.appendChild(para); list = null; }
      inline(para, ln);
    });
  }

  function nearEnd() { return logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 60; }
  function toEnd() { logEl.scrollTop = logEl.scrollHeight; }
  function bubble(role, text) {
    var d = el('div', 'ai-m ' + role), who = el('div', 'ai-w', role === 'user' ? _t('Você') : _t('IA')), t = el('div', 'ai-t');
    if (role === 'user') { t.textContent = text; } else { render(t, text); }
    d.appendChild(who); d.appendChild(t); logEl.appendChild(d);
    return t;
  }
  function note(text, err, retry) {
    var p = el('div', 'ai-n' + (err ? ' err' : ''), text);
    if (retry) {
      var b = el('button', 'sec', _t('Tentar de novo')); b.type = 'button';
      b.addEventListener('click', function () { p.remove(); inp.focus(); retry(); });
      var acts = el('div'); acts.appendChild(b); p.appendChild(acts);
      if (cfg) { var a = el('a', '', _t('Configurar')); a.href = cfg; acts.appendChild(a); }
    }
    logEl.appendChild(p); toEnd();
  }
  function status(text) { stat.textContent = text; }
  function sync() {
    go.textContent = busy ? _t('Parar') : _t('Enviar');
    go.disabled = !busy && !ready;
  }
  function empty() {
    if (!msgs.length && !logEl.querySelector('.ai-m')) { logEl.appendChild(el('p', 'ai-e muted', hist ? _t('Pergunte sobre a última leitura ou o que caiu nos últimos dias. Cite o equipamento para a IA receber os detalhes dele, ou o arquivo ou a data de um relatório antigo. Ela só recebe o que você pode ver.')
      : rep ? _t('Pergunte sobre a última leitura da rede. Cite o equipamento para a IA receber os detalhes dele, ou o arquivo ou a data de um relatório antigo. Ela só recebe os relatórios que você pode ver.')
      : _t('Pergunte sobre redes, protocolos ou uma saída de comando. A IA não vê os dados do painel, só o que você escrever aqui.'))); }
  }
  function draw() { logEl.textContent = ''; msgs.forEach(function (m) { bubble(m.role, m.content); }); empty(); toEnd(); }

  function failure(r) {                                         // resposta que não é o fluxo: JSON do chat ou página de erro
    if (r.status === 401 || r.redirected) { return Promise.resolve(_t('Sua sessão terminou. Entre de novo no painel.')); }
    return r.json().then(function (j) { return j.error; }).catch(function () { return ''; }).then(function (t) {
      return t || _t('O painel não conseguiu atender. Recarregue a página e tente de novo.');
    });
  }
  function post(url, data, signal) {
    var fd = new URLSearchParams(data); fd.append('csrf', form.elements.csrf.value);
    return fetch(url, {method: 'POST', body: fd, credentials: 'same-origin', signal: signal,
                       headers: {Accept: 'application/json', 'X-Requested-With': 'fetch'}});
  }
  function shown() { return label + ' · ' + model + (hist ? ' · ' + _t('consulta os relatórios e o histórico') : rep ? ' · ' + _t('consulta os relatórios') : ''); }

  function connect() {
    var my = ++turn, was = ui.ai;
    if (was && was.id === box.getAttribute('data-ia') && Date.now() - was.at < 600000) {     // já verificada em outra tela
      label = was.label; model = was.model; ready = true; status(shown()); sync(); return;
    }
    ready = false; sync(); status(_t('Verificando se a IA está respondendo…'));
    post(box.getAttribute('data-open'), {}).then(function (r) {
      if (!r.ok) { return failure(r).then(function (t) { throw new Error(t); }); }
      return r.json();
    }, function () { throw new Error(_t('Sem conexão com o painel.')); }).then(function (j) {
      if (my !== turn) { return; }
      label = j.label + (j.own ? ' ' + _t('(sua chave)') : ''); model = j.model; ready = true;
      ui.ai = {id: box.getAttribute('data-ia'), label: label, model: model, at: Date.now()}; keep();
      if (j.reports !== rep || j.history !== hist) {                                  // autorização mudou depois que a tela abriu
        rep = j.reports; hist = j.history;
        noteEl.textContent = rep ? _t('O texto e trechos dos relatórios vão para o fornecedor da IA. Não cole senhas nem chaves.') : _t('O texto vai para o fornecedor da IA. Não cole senhas nem chaves.');
        var e = logEl.querySelector('.ai-e'); if (e) { e.remove(); } empty();
      }
      status(shown()); sync();
    }).catch(function (e) {
      if (my !== turn) { return; }
      status(_t('Sem resposta da IA')); note(e.message, true, connect);
    });
  }

  function newId() {
    var a = new Uint8Array(16); crypto.getRandomValues(a);
    return Array.prototype.map.call(a, function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
  }
  function send() {
    var text = inp.value.trim();
    if (!text || busy || !ready) { return; }
    var first = logEl.querySelector('.ai-e'); if (first) { first.remove(); }
    msgs.push({role: 'user', content: text}); save(); bubble('user', text);
    inp.value = ''; grow(); ui.draft = ''; ui.wait = {id: newId(), at: Date.now()}; keep();
    answer(true);
  }
  function answer(fresh) {                                      // fresh: pergunta nova; senão, a resposta que já estava em andamento
    var ctl = new AbortController(), out = bubble('assistant', ''), id = ui.wait.id, tries = 0;
    var acc = '', err = '', cut = false, ended = false, moved = false, frame = 0;
    busy = ctl; sync(); logEl.setAttribute('aria-busy', 'true'); out.appendChild(el('span', 'muted', _t('Escrevendo…'))); toEnd();
    function paint() { frame = 0; var end = nearEnd(); render(out, acc); if (end) { toEnd(); } }
    function line(s) {
      if (!s.trim()) { return; }
      var ev = JSON.parse(s);
      if (ev.model && ev.model !== model) {
        if (model) { out.parentNode.insertBefore(el('div', 'ai-n', _t('O modelo parou de responder. Trocado para:') + ' ' + ev.model), out); }
        model = ev.model; if (ui.ai) { ui.ai.model = model; keep(); }
        if (label) { status(shown()); }
      }
      if (ev.text) { acc += ev.text; if (!frame) { frame = requestAnimationFrame(paint); } }
      if (ev.end) { ended = true; cut = ev.end === 'cut'; }
      if (ev.error) { err = ev.error; }
      if (ev.moved) { moved = true; }
    }
    function finish() {
      if (frame) { cancelAnimationFrame(frame); }
      if (busy !== ctl) { return; }                             // conversa apagada enquanto a resposta chegava
      busy = null; sync(); logEl.setAttribute('aria-busy', 'false');
      if (moved) { out.parentNode.remove(); note(_t('A resposta continua em outra aba.')); return; }
      ui.wait = null; if (err) { ui.ai = null; } keep();
      if (acc) { msgs.push({role: 'assistant', content: acc}); save(); paint(); } else { out.parentNode.remove(); }
      if (ctl.signal.aborted) { note(_t('Resposta interrompida.')); }
      else if (err) { note(err, true); }
      else if (cut) { note(_t('A resposta passou do tamanho máximo e foi cortada. Peça para continuar.')); }
      if (!acc && !ctl.signal.aborted && !inp.value && msgs.length && msgs[msgs.length - 1].role === 'user') {   // pronto para reenviar
        inp.value = msgs.pop().content; save(); ui.draft = inp.value; keep(); grow();
        var mine = logEl.querySelectorAll('.ai-m.user'); if (mine.length) { mine[mine.length - 1].remove(); }
      }
      if (!ready && !box.hidden) { connect(); }
    }
    function again(why) {                                       // a rede caiu ou esta tela está saindo: nada é dado como perdido ainda
      if (ctl.signal.aborted || busy !== ctl) { finish(); return; }
      if (++tries > 6) { err = why; finish(); return; }
      setTimeout(function () { if (busy === ctl) { if (ctl.signal.aborted) { finish(); } else { go1(false); } } }, 700 * tries);
    }
    function go1(first) {
      var data = first ? {id: id, messages: JSON.stringify(msgs.slice(-100))} : {id: id};
      acc = ''; ended = false;
      post(box.getAttribute(first ? 'data-send' : 'data-follow'), data, ctl.signal).then(function (r) {
        if (r.status === 404 && !first && ui.wait && Date.now() - ui.wait.at < 20000) {     // a pergunta ainda pode estar chegando
          return failure(r).then(function (t) { again(t); return true; });
        }
        if (!r.ok || !r.body) { return failure(r).then(function (t) { err = t; }); }
        var rd = r.body.getReader(), dec = new TextDecoder(), buf = '';
        return rd.read().then(function step(x) {
          buf += dec.decode(x.value || new Uint8Array(), {stream: !x.done});
          var parts = buf.split('\n'); buf = parts.pop(); parts.forEach(line);
          if (x.done) { line(buf); return; }
          return rd.read().then(step);
        });
      }).then(function (waiting) {
        if (waiting) { return; }
        if (ended || err || moved) { finish(); } else { again(_t('A conexão com o painel caiu no meio da resposta.')); }
      }, function () { again(_t('A conexão com o painel caiu no meio da resposta.')); });
    }
    go1(fresh);
  }
  function stop() {
    if (!busy) { return; }
    var id = ui.wait && ui.wait.id; busy.abort();
    if (id) { post(box.getAttribute('data-stop'), {id: id}).catch(function () { /* o painel para sozinho em 1 min */ }); }
  }

  function grow() { inp.style.height = 'auto'; inp.style.height = Math.min(inp.scrollHeight + 2, 160) + 'px'; }
  function show(on) { box.hidden = !on; btn.setAttribute('aria-expanded', on ? 'true' : 'false'); }
  function open() { show(true); ui.open = true; keep(); grow(); toEnd(); inp.focus(); if (!busy && !ready) { connect(); } }
  function askAbout(name) {                                     // "Perguntar à IA" de um relatório: cita o arquivo, sem enviar nem apagar o rascunho
    var text = inp.value.replace(/\s+$/, '');
    if (text.indexOf(name) < 0) { inp.value = (text ? text + '\n' + _t('Relatório:') + ' ' + name : _t('Sobre o relatório') + ' ' + name + ':') + ' '; }
    ui.draft = inp.value; open(); inp.setSelectionRange(inp.value.length, inp.value.length); inp.scrollTop = inp.scrollHeight;
  }
  function close() { show(false); ui.open = false; keep(); btn.focus(); }
  function start() {                                            // cada tela começa como a anterior estava, sem tirar o foco da página
    logEl.setAttribute('aria-live', 'off');                      // a conversa redesenhada não é lida de novo em voz alta
    setTimeout(function () { logEl.removeAttribute('aria-live'); }, 1000);
    restore(); draw(); inp.value = ui.draft || ''; show(!!ui.open);
    if (ui.open) { grow(); toEnd(); if (!ui.wait || ui.ai) { connect(); } }
    if (ui.wait) { answer(false); }
  }
  btn.addEventListener('click', function () { if (box.hidden) { open(); } else { close(); } });
  box.querySelector('.ai-x').addEventListener('click', close);
  box.querySelector('.ai-new').addEventListener('click', function () {
    stop(); busy = null; ui.wait = null; ui.draft = ''; keep();
    msgs = []; save(); logEl.setAttribute('aria-busy', 'false'); draw(); sync(); inp.focus();
  });
  box.addEventListener('keydown', function (e) { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  inp.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  inp.addEventListener('input', function () { grow(); ui.draft = inp.value; keep(); });
  form.addEventListener('submit', function (e) { e.preventDefault(); if (busy) { stop(); } else { send(); } });
  window.addEventListener('pageshow', function (e) {            // voltou pelo histórico do navegador: a conversa andou em outra tela
    if (e.persisted) { if (busy) { var b = busy; busy = null; b.abort(); } ready = false; start(); }
  });
  document.querySelectorAll('[data-ask-ai]').forEach(function (b) {
    b.hidden = false; b.addEventListener('click', function () { askAbout(b.getAttribute('data-ask-ai')); });
  });
  btn.hidden = false; start();
"""
