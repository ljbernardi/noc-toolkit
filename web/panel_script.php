<?php
/** Painel de relatórios (web/index.php) — script da página: filtros, tema, modo TV e os pop-ups. */
declare(strict_types=1);

if (!defined('NOC_PANEL')) {          // só pelo index.php: aberto direto, não existe
    http_response_code(404);
    exit;
}
?>
<script>
(function(){
  const q = document.getElementById('q'), mod = document.getElementById('mod'), st = document.getElementById('st');
  const tag = document.getElementById('tag') || {value: '', addEventListener: function(){}};
  const nodemo = document.getElementById('nodemo'), count = document.getElementById('count');
  const rows = Array.from(document.querySelectorAll('#list tr[data-row]'));
  const days = Array.from(document.querySelectorAll('#list tr[data-dayrow]'));
  let hours = 0, day = '';
  const now = <?= $now ?>;
  function apply(){
    const t = q.value.trim().toLowerCase();
    let n = 0; const seen = new Set();
    // "#tag": só relatórios com essa tag exata (dos equipamentos ou do filtro -t); texto livre: nome, resumo ou tag
    function match(r, t){
      if (!t) return true;
      const tags = (r.dataset.dtags || '').split(',').filter(Boolean);
      if (t.charAt(0) === '#') return tags.indexOf(t.slice(1)) >= 0;
      return r.textContent.toLowerCase().includes(t) || tags.some(function(x){ return x.includes(t); });
    }
    rows.forEach(function(r){
      const ok = match(r, t) && (!mod.value || r.dataset.mod === mod.value)
        && (!st.value || r.dataset.st === st.value) && (!nodemo.checked || r.dataset.demo === '0')
        && (!tag.value || (tag.value === '-' ? !r.dataset.tags : r.dataset.tags.split(',').indexOf(tag.value) >= 0))
        && (!hours || now - Number(r.dataset.ts) <= hours * 3600) && (!day || r.dataset.day === day);
      r.hidden = !ok;
      if (ok){ n++; seen.add(r.dataset.day); }
    });
    days.forEach(function(d){ d.hidden = !seen.has(d.dataset.dayrow); });
    count.textContent = <?= js(t('{n} de {total} relatório(s)')) ?>.replace('{n}', n).replace('{total}', rows.length) + (day ? <?= js(t(' · dia {day} (clique de novo no gráfico para limpar)')) ?>.replace('{day}', day.split('-').reverse().join('/')) : '');
    try { localStorage.setItem('noc-index', JSON.stringify({mod: mod.value, st: st.value, tag: tag.value, nodemo: nodemo.checked, hours: hours})); } catch(e) {}
  }
  try {
    const s = JSON.parse(localStorage.getItem('noc-index') || '{}');
    if (s.mod) mod.value = s.mod; if (s.st) st.value = s.st; nodemo.checked = !!s.nodemo; hours = s.hours || 0;
    if (s.tag && Array.from(tag.options || []).some(function(o){ return o.value === s.tag; })) tag.value = s.tag;
  } catch(e) {}
  document.querySelectorAll('#range button').forEach(function(b){
    b.classList.toggle('on', Number(b.dataset.h) === hours);
    b.addEventListener('click', function(){
      hours = Number(b.dataset.h);
      document.querySelectorAll('#range button').forEach(function(x){ x.classList.toggle('on', x === b); });
      apply();
    });
  });
  [q, mod, st, tag, nodemo].forEach(function(el){ el.addEventListener('input', apply); el.addEventListener('change', apply); });
  const tip = document.getElementById('tip');
  document.querySelectorAll('[data-tip]').forEach(function(el){
    el.addEventListener('mousemove', function(ev){
      tip.textContent = el.dataset.tip; tip.hidden = false;
      const w = tip.offsetWidth, x = ev.clientX + 14 + w > window.innerWidth ? ev.clientX - w - 14 : ev.clientX + 14;
      tip.style.left = x + 'px'; tip.style.top = (ev.clientY + 14) + 'px';
    });
    el.addEventListener('mouseleave', function(){ tip.hidden = true; });
    el.addEventListener('click', function(){ day = (day === el.dataset.day) ? '' : el.dataset.day; apply(); });
  });
  apply();
})();
</script>
<?php if ($tv): ?>
<script>
/* modo TV: relógio e recarga automática */
(function(){
  var c = document.getElementById('clock'), n = document.getElementById('tv-next');
  var left = parseInt(n.getAttribute('data-refresh'), 10);
  function pad(x){ return (x < 10 ? '0' : '') + x; }
  setInterval(function(){
    var d = new Date(); c.textContent = pad(d.getHours()) + ':' + pad(d.getMinutes());
    left--; n.textContent = <?= js(t('atualiza em {n} s')) ?>.replace('{n}', Math.max(left, 0));
    if (left <= 0) location.reload();
  }, 1000);
})();
</script>
<?php else: ?>
<script>
/* tema: automático (segue o sistema) → claro → escuro; a escolha fica no navegador (noc-theme) e vale para o
   painel e os relatórios abertos por ele, sincronizada entre abas. Sem escolha, vale o padrão configurado. */
(function(){
  var b = document.getElementById('theme-btn'), root = document.documentElement;
  if (!b) return;
  var label = {auto: <?= js(t('Tema automático')) ?>, light: <?= js(t('Tema claro')) ?>, dark: <?= js(t('Tema escuro')) ?>}, next = {auto: 'light', light: 'dark', dark: 'auto'};
  function def(){ try { return localStorage.getItem('noc-theme-default') || root.getAttribute('data-theme-default') || 'auto'; } catch (e) { return 'auto'; } }
  function cur(){ return root.getAttribute('data-theme') || 'auto'; }
  function set(t){ if (t === 'light' || t === 'dark') root.setAttribute('data-theme', t); else root.removeAttribute('data-theme'); show(); }
  function show(){ var t = cur(); b.textContent = label[t]; b.title = <?= js(t('Clique para trocar (automático, claro, escuro)')) ?>; }
  b.addEventListener('click', function(){
    var t = next[cur()]; set(t);
    try { localStorage.setItem('noc-theme', t); } catch (e) {}
  });
  window.addEventListener('storage', function(e){
    if (e.key === 'noc-theme' || e.key === 'noc-theme-default') { var v = null; try { v = localStorage.getItem('noc-theme'); } catch (x) {} set(v || def()); }
  });
  show();
})();
</script>
<?php endif; ?>
<?php if ($execGen): ?>
<script>
/* "Gerar relatório executivo": roda o noc-toolkit executive-report no servidor e abre o resultado numa aba */
(function(){
  var dlg = document.getElementById('execdlg'), btn = document.getElementById('exec-btn'), msg = document.getElementById('execmsg');
  var go = document.getElementById('execgo'), days = document.getElementById('execdays'), mod = document.getElementById('execmod');
  if (!dlg || !btn) return;
  btn.addEventListener('click', function(){ msg.textContent = ''; go.disabled = false; dlg.showModal(); });
  document.getElementById('execcancel').addEventListener('click', function(){ dlg.close(); });
  document.getElementById('execform').addEventListener('submit', function(ev){
    ev.preventDefault();
    var win = window.open('about:blank', '_blank');           /* aberta no clique: não é barrada como pop-up */
    if (win) win.document.write('<p style="font:16px system-ui;padding:24px">' + <?= js(h(t('Gerando o relatório executivo…'))) ?> + '</p>');
    go.disabled = true; msg.textContent = <?= js(t('Gerando… (pode levar alguns segundos)')) ?>;
    var body = new URLSearchParams({days: days.value, module: mod.value});
    fetch('?execgen=1', {method: 'POST', headers: {'X-NOC-EXEC': '1'}, body: body, credentials: 'same-origin'})
      .then(function(r){
        return r.text().then(function(t){
          if (!r.ok) throw new Error(t || ('HTTP ' + r.status));
          var saved = r.headers.get('X-NOC-Report');
          if (saved) {
            if (win) win.location = '?view=' + encodeURIComponent(saved);
            dlg.close(); setTimeout(function(){ location.reload(); }, 800);
          } else {
            var url = URL.createObjectURL(new Blob([t], {type: 'text/html'}));
            if (win) win.location = url; else window.open(url, '_blank');
            dlg.close();
          }
        });
      })
      .catch(function(e){
        if (win) win.close();
        go.disabled = false; msg.textContent = e.message;
      });
  });
})();
</script>
<?php endif; ?>
<?php if ($pdfGen): ?>
<script>
/* "Gerar PDF": pop-up com o nome do arquivo (até 50 caracteres, sem caracteres inválidos no Windows/Linux) */
(function(){
  var dlg = document.getElementById('pdfdlg'), name = document.getElementById('pdfname'), msg = document.getElementById('pdfmsg');
  var count = document.getElementById('pdfcount'), only = document.getElementById('pdfonly'), go = document.getElementById('pdfgo');
  var MAX = <?= PDF_NAME_MAX ?>, BAD = /[<>:"\/\\|?*\x00-\x1f\x7f]/g, RES = /^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\..*)?$/i;
  var src = '';
  function clean(v){ return v.replace(BAD, '').replace(/\s+/g, ' '); }
  function final(v){ return clean(v).trim().slice(0, MAX).replace(/[. ]+$/, ''); }
  function check(){
    var raw = name.value, c = clean(raw);
    if (c !== raw) {
      var bad = Array.from(new Set((raw.match(BAD) || []).map(function(x){ return x < ' ' ? <?= js(t('controle')) ?> : x; })));
      var pos = name.selectionStart - (raw.length - c.length);
      name.value = c; name.setSelectionRange(Math.max(pos, 0), Math.max(pos, 0));
      msg.textContent = <?= js(t('Caractere não permitido em nome de arquivo: ')) ?> + bad.join(' ');
    } else msg.textContent = '';
    var f = final(name.value);
    count.textContent = name.value.length;
    if (f && RES.test(f)) msg.textContent = <?= js(t('"{name}" é um nome reservado do Windows.')) ?>.replace('{name}', f);
    else if (!f && name.value) msg.textContent = <?= js(t('O nome não pode ser só pontos ou espaços.')) ?>;
    go.disabled = !f || RES.test(f);
  }
  name.addEventListener('input', check);
  document.getElementById('pdfcancel').addEventListener('click', function(){ dlg.close(); });
  document.querySelectorAll('[data-pdfgen]').forEach(function(b){
    b.addEventListener('click', function(){
      src = b.getAttribute('data-pdfgen');
      document.getElementById('pdfsrc').textContent = src;
      name.value = src.replace(/\.html$/, '').slice(0, MAX);
      document.getElementById('pdfonlybox').hidden = b.getAttribute('data-mod') === 'executivo';
      only.checked = false; go.textContent = <?= js(t('Gerar PDF')) ?>; check();
      dlg.showModal(); name.select();
    });
  });
  document.getElementById('pdfform').addEventListener('submit', function(ev){
    ev.preventDefault();
    var f = final(name.value);
    if (!f || RES.test(f)) { check(); return; }
    go.disabled = true; go.textContent = <?= js(t('Gerando… (até 1 min)')) ?>; msg.textContent = '';
    var body = new URLSearchParams({name: f, only: only.checked && !document.getElementById('pdfonlybox').hidden ? '1' : '0'});
    fetch('?pdfgen=' + encodeURIComponent(src), {method: 'POST', headers: {'X-NOC-PDF': '1'}, body: body,
                                                  credentials: 'same-origin'})
      .then(function(r){
        if (r.ok) return r.blob();
        return r.text().then(function(t){
          throw new Error((t || '').trim() || ('HTTP ' + r.status + <?= js(t(' sem detalhes — veja o log do nginx/PHP-FPM (journalctl -u "php*-fpm" ou /var/log/nginx/error.log)')) ?>));
        });
      })
      .then(function(blob){
        var a = document.createElement('a'), url = URL.createObjectURL(blob);
        a.href = url; a.download = f + '.pdf'; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function(){ URL.revokeObjectURL(url); }, 10000);
        dlg.close();
      })
      .catch(function(e){ msg.textContent = e.message; })
      .finally(function(){ go.disabled = false; go.textContent = <?= js(t('Gerar PDF')) ?>; });
  });
})();
</script>
<?php endif; ?>
