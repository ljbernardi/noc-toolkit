"""Tabelas das respostas do chat com IA: baixar em CSV e desenhar como imagem (canvas), no navegador.

Roda dentro do script do chat (chat_js.py) e usa ``el`` e ``_t`` de lá. A IA só manda o estilo do desenho, num bloco
``quadro`` em JSON; os dados são os da tabela já mostrada. Assim nenhum texto da imagem passa por um gerador de imagens,
que erra letras e números.
"""

TABLE_JS = r"""
  var DRAW_ROWS = 400, LOOK = null;                             // LOOK: modelo de imagem guardado
  function logos() { return Array.prototype.slice.call(document.querySelectorAll('header.top img.logo')); }   // o do topo do painel, claro e escuro
  function light(hex) {                                         // claridade de #rgb ou #rrggbb, de 0 a 1
    var h = hex.slice(1); if (h.length === 3) { h = h.replace(/./g, '$&$&'); }
    return (parseInt(h.slice(0, 2), 16) * 0.299 + parseInt(h.slice(2, 4), 16) * 0.587 + parseInt(h.slice(4, 6), 16) * 0.114) / 255;
  }
  function pickLogo(back) {                                     // fundo escuro: a versão para o modo escuro; sem ela, o normal sobre branco, como no topo
    var ls = logos().filter(function (i) { return i.complete && i.naturalWidth && i.naturalHeight; }), dark = light(back) < 0.5;
    var alt = ls.filter(function (i) { return i.classList.contains('lg-dark'); })[0], img = ls.filter(function (i) { return i !== alt; })[0];
    if (dark && alt) { img = alt; }
    if (!img) { return null; }
    var k = Math.min(44 / img.naturalHeight, 180 / img.naturalWidth), p = dark && img !== alt ? 6 : 0;
    return {img: img, w: img.naturalWidth * k, h: img.naturalHeight * k, pad: p, W: img.naturalWidth * k + 2 * p, H: img.naturalHeight * k + 2 * p};
  }
  function dressed(spec) {                                      // desenho sem estilo próprio usa o do modelo guardado
    var out = {}; Object.keys(spec).forEach(function (k) { out[k] = spec[k]; });
    if (!LOOK || (spec.style && typeof spec.style === 'object' && Object.keys(spec.style).length)) { return out; }
    out.style = LOOK.style; if (spec.logo === undefined) { out.logo = LOOK.logo; }
    if (!Array.isArray(spec.rules) || !spec.rules.length) { out.rules = LOOK.rules; }
    if (Array.isArray(spec.cards) && LOOK.cards.length) {
      out.cards = spec.cards.map(function (c, i) {
        var d = LOOK.cards[i % LOOK.cards.length]; c = c && typeof c === 'object' ? c : {};
        return {label: c.label, value: c.value, background: c.background || d.background, text: c.text || d.text};
      });
    }
    return out;
  }
  function grid(table) {
    return Array.prototype.map.call(table.rows, function (r) {
      return Array.prototype.map.call(r.cells, function (c) { return c.textContent.trim(); });
    });
  }
  function download(blob, ext) {
    var a = el('a'), d = new Date(), p = function (n) { return ('0' + n).slice(-2); };
    a.href = URL.createObjectURL(blob);
    a.download = _t('tabela_ia') + '_' + d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '_' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds()) + '.' + ext;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 60000);
  }
  function csvCell(v) {                                         // a mesma regra de core/utils.csv_cell: nada vira fórmula na planilha
    if (/^[=+\-@\t\r]/.test(v) && v !== '-' && v !== '+' && !/^[-+]?\d+(?:[.,]\d+)?$/.test(v)) { v = "'" + v; }
    return /[";,\r\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  }
  function toCsv(rows) {
    var sep = /^pt/i.test(document.documentElement.lang) ? ';' : ',';
    return '\ufeff' + rows.map(function (r) { return r.map(csvCell).join(sep); }).join('\r\n') + '\r\n';
  }
  function color(v, other) { return typeof v === 'string' && /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(v.trim()) ? v.trim() : other; }
  function str(v, max) { return v === undefined || v === null || typeof v === 'object' ? '' : String(v).slice(0, max || 300); }

  function wrapText(ctx, text, width) {                         // quebra por palavra; palavra maior que a coluna quebra no meio
    var out = [], line = '';
    text.split(/\s+/).forEach(function (w) {
      var t = line ? line + ' ' + w : w;
      if (ctx.measureText(t).width <= width) { line = t; return; }
      if (line) { out.push(line); line = ''; }
      while (w.length > 1 && ctx.measureText(w).width > width) {
        var n = w.length - 1; while (n > 1 && ctx.measureText(w.slice(0, n)).width > width) { n--; }
        out.push(w.slice(0, n)); w = w.slice(n);
      }
      line = w;
    });
    out.push(line); return out;
  }

  function drawBoard(rows, spec, bare) {                              // devolve o canvas, ou null se não cabe numa imagem
    spec = spec && typeof spec === 'object' ? spec : {};
    var st = spec.style && typeof spec.style === 'object' ? spec.style : {}, list = function (v, n) { return Array.isArray(v) ? v.slice(0, n) : []; };
    var bg = color(st.background, '#f3f4f2'), text = color(st.text, '#15181a'), line = color(st.border, '#a7aba8');
    var C = {title: color(st.title, text), titleBg: color(st.title_background, ''), hbg: color(st.header_background, '#15181a'), hfg: color(st.header_text, '#ffffff'),
             row: color(st.row_background, bg), alt: color(st.row_alternate, color(st.row_background, bg))};
    var FONT = {serif: 'Georgia, "Times New Roman", serif', mono: '"DejaVu Sans Mono", Consolas, monospace'}[st.font] || getComputedStyle(document.body).fontFamily;
    var radius = Math.max(0, Math.min(24, Number(st.radius) || 0)), full = st.grid === 'full', none = st.grid === 'none', mid = st.title_align === 'center';
    var upper = st.header_uppercase === true, cards = list(spec.cards, 8), rules = list(spec.rules, 20);
    var cv = document.createElement('canvas'), ctx = cv.getContext('2d'), PAD = 28, CX = 12, LH = 20;
    var f = function (size, bold) { return (bold ? '600 ' : '') + size + 'px ' + FONT; };
    var head = (rows[0] || []).map(function (h) { return upper ? h.toUpperCase() : h; }), body = rows.slice(1);
    if (!head.length || body.length > DRAW_ROWS) { return null; }
    var widths = head.map(function (h, c) {
      ctx.font = f(14, true); var w = ctx.measureText(h).width;
      ctx.font = f(14, false); body.forEach(function (r) { w = Math.max(w, ctx.measureText(r[c] || '').width); });
      return Math.ceil(Math.min(380, Math.max(40, w))) + 2 * CX + 1;
    });
    var W = widths.reduce(function (a, b) { return a + b; }, 0), least = Math.max(520, cards.length * 150);
    if (W < least) { var more = (least - W) / widths.length; widths = widths.map(function (w) { return w + more; }); W = least; }
    var logo = bare || spec.logo === false ? null : pickLogo(C.titleBg || bg), side = logo && !mid ? logo.W + 20 : 0;
    var cells = function (r, bold) { ctx.font = f(14, bold); return widths.map(function (w, c) { return wrapText(ctx, r[c] || '', w - 2 * CX); }); };
    var tall = function (ls) { return Math.max.apply(null, ls.map(function (x) { return x.length; })) * LH + 16; };
    var H = cells(head, true), B = body.map(function (r) { return cells(r, false); });
    ctx.font = f(26, true); var title = str(spec.title) ? wrapText(ctx, str(spec.title), W - side) : [];
    ctx.font = f(15, false); var sub = str(spec.subtitle) ? wrapText(ctx, str(spec.subtitle), W - side) : [];
    ctx.font = f(12, false); var foot = str(spec.footer, 600) ? wrapText(ctx, str(spec.footer, 600), W) : [];
    var textH = title.length * 33 + sub.length * 21, logoH = logo ? logo.H : 0;     // logotipo à direita do título; título no centro, acima dele
    var topH = mid ? textH + (logo ? logoH + (textH ? 10 : 0) : 0) : Math.max(textH, logoH), tableH = tall(H) + B.reduce(function (a, r) { return a + tall(r); }, 0);
    var height = PAD + (topH ? topH + 18 : 0) + (cards.length ? 84 + 18 : 0) + tableH + (foot.length ? 14 + foot.length * 17 : 0) + PAD, width = W + 2 * PAD;
    var k = Math.min(2, 16000 / height, 16000 / width, Math.sqrt(6e7 / (width * height)));
    if (k < 0.8) { return null; }
    cv.width = Math.round(width * k); cv.height = Math.round(height * k); ctx = cv.getContext('2d'); ctx.scale(k, k); ctx.textBaseline = 'middle';
    var box = function (x, y, w, h, fill, r) { ctx.fillStyle = fill; ctx.beginPath(); if (r && ctx.roundRect) { ctx.roundRect(x, y, w, h, r); } else { ctx.rect(x, y, w, h); } ctx.fill(); };
    box(0, 0, width, height, bg);
    if (C.titleBg && topH) { box(0, 0, width, PAD + topH + 9, C.titleBg); }
    var y = PAD, put = function (ls, size, bold, fill, lh) {
      ctx.font = f(size, bold); ctx.fillStyle = fill; ctx.textAlign = mid ? 'center' : 'left';
      ls.forEach(function (t) { ctx.fillText(t, mid ? width / 2 : PAD, y + lh / 2); y += lh; });
    };
    if (logo) {
      var lx = mid ? (width - logo.W) / 2 : width - PAD - logo.W, ly = mid ? PAD : PAD + (topH - logoH) / 2;
      if (logo.pad) { box(lx, ly, logo.W, logo.H, '#ffffff', 6); }
      ctx.drawImage(logo.img, lx + logo.pad, ly + logo.pad, logo.w, logo.h);
      try { ctx.getImageData(0, 0, 1, 1); } catch (e) { return drawBoard(rows, spec, true); }     // SVG que o navegador não deixa exportar
    }
    y = mid ? PAD + topH - textH : PAD + (topH - textH) / 2;
    put(title, 26, true, C.title, 33); put(sub, 15, false, C.title, 21); y = PAD + (topH ? topH + 18 : 0);
    if (cards.length) {
      var gap = 12, cw = (W - gap * (cards.length - 1)) / cards.length;
      cards.forEach(function (c, i) {
        c = c && typeof c === 'object' ? c : {}; var x = PAD + i * (cw + gap), fg = color(c.text, C.hfg);
        box(x, y, cw, 84, color(c.background, C.hbg), radius || 6); ctx.fillStyle = fg; ctx.textAlign = 'left';
        ctx.font = f(28, true); ctx.fillText(str(c.value, 40), x + 14, y + 32, cw - 28); ctx.font = f(13, false); ctx.fillText(str(c.label, 80), x + 14, y + 62, cw - 28);
      });
      y += 84 + 18;
    }
    var top = y, row = function (ls, fill, fg, bold, raw) {
      var h = tall(ls), x = PAD; box(PAD, y, W, h, fill);
      ls.forEach(function (t, c) {
        var ink = fg;
        if (raw) {
          rules.forEach(function (q) {
            if (!q || typeof q !== 'object' || !str(q.contains)) { return; }
            var col = str(q.column).toLowerCase(), has = (raw[c] || '').toLowerCase().indexOf(str(q.contains).toLowerCase()) >= 0;
            if (has && (!col || col === rows[0][c].toLowerCase())) { if (color(q.background)) { box(x, y, widths[c], h, color(q.background)); } ink = color(q.text, ink); }
          });
        }
        ctx.font = f(14, bold); ctx.fillStyle = ink; ctx.textAlign = 'left';
        t.forEach(function (s, i) { ctx.fillText(s, x + CX, y + 8 + LH * i + LH / 2 + 1); });
        x += widths[c];
      });
      y += h;
      if (!none) { ctx.fillStyle = line; ctx.fillRect(PAD, y - 1, W, 1); }
    };
    ctx.save(); ctx.beginPath(); if (radius && ctx.roundRect) { ctx.roundRect(PAD, top, W, tableH, radius); } else { ctx.rect(PAD, top, W, tableH); } ctx.clip();
    row(H, C.hbg, C.hfg, true, null);
    B.forEach(function (r, i) { row(r, i % 2 ? C.alt : C.row, text, false, body[i]); });
    if (full) { var gx = PAD; ctx.fillStyle = line; widths.forEach(function (w) { ctx.fillRect(gx, top, 1, tableH); gx += w; }); ctx.fillRect(PAD + W - 1, top, 1, tableH); }
    ctx.restore();
    if (foot.length) { y += 14; put(foot, 12, false, text, 17); }
    return cv;
  }

  function action(text, run) { var b = el('button', 'link', text); b.type = 'button'; b.addEventListener('click', run); return b; }
  function savePng(cv) { cv.toBlob(function (b) { if (b) { download(b, 'png'); } }, 'image/png'); }
  function tableActions(table) {                                // botões embaixo da tabela pronta
    var d = el('div', 'ai-ta');
    d.appendChild(action(_t('Baixar CSV'), function () { download(new Blob([toCsv(grid(table))], {type: 'text/csv;charset=utf-8'}), 'csv'); }));
    d.appendChild(action(_t('Baixar imagem'), function () {
      var cv = drawBoard(grid(table), dressed({})); if (cv) { savePng(cv); } else { d.appendChild(el('span', 'small', _t('Tabela grande demais para uma imagem. Baixe em CSV.'))); }
    }));
    table.parentNode.parentNode.insertBefore(d, table.parentNode.nextSibling);
  }
  function boardInto(holder, raw, table, again) {                      // bloco "quadro": a imagem no estilo pedido, com os dados da tabela
    var spec = null, cv = null;
    try { spec = JSON.parse(raw); } catch (e) { spec = null; }
    holder.textContent = '';
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) { holder.appendChild(el('span', 'small', _t('A IA mandou o desenho num formato inválido. Peça a imagem de novo.'))); return; }
    if (!table) { holder.appendChild(el('span', 'small', _t('A IA não mandou a tabela com os dados da imagem. Peça de novo.'))); return; }
    spec = dressed(spec);
    try { cv = drawBoard(grid(table), spec); } catch (e) { cv = null; }
    if (!cv) { holder.appendChild(el('span', 'small', _t('Tabela grande demais para uma imagem. Baixe em CSV.'))); return; }
    cv.setAttribute('role', 'img'); cv.setAttribute('aria-label', _t('Imagem da tabela') + (str(spec.title) ? ': ' + str(spec.title) : ''));
    holder.appendChild(cv);
    if (!again) {                                               // tela recém-aberta: desenha de novo quando o logotipo carregar
      logos().forEach(function (i) { if (!i.complete) { i.addEventListener('load', function () { boardInto(holder, raw, table, true); }, {once: true}); } });
    }
    var d = el('div', 'ai-ta'); d.appendChild(action(_t('Baixar imagem'), function () { savePng(cv); })); holder.appendChild(d);
    if (!box.getAttribute('data-model') || !spec.style || typeof spec.style !== 'object') { return; }
    [['own', _t('Guardar como meu modelo')], ['system', _t('Guardar como modelo do sistema')]].forEach(function (w) {
      d.appendChild(action(w[1], function () { keepLook(w[0], spec, grid(table)[0], this); }));
    });
  }
  function keepLook(scope, spec, columns, b) {                  // só o visual vai para o painel; a imagem não é guardada
    var look = {columns: columns, logo: spec.logo !== false}, say = function (t, err) { b.disabled = false; var o = b.parentNode.querySelector('.ai-ok'); if (o) { o.remove(); } o = el('span', 'ai-ok' + (err ? ' err' : ''), t); o.setAttribute('role', 'status'); b.parentNode.appendChild(o); };
    ['title', 'subtitle', 'footer', 'cards', 'style', 'rules'].forEach(function (k) { look[k] = spec[k]; });
    b.disabled = true;
    post(box.getAttribute('data-model'), {scope: scope, look: JSON.stringify(look)}).then(function (r) {
      if (!r.ok) { return failure(r).then(function (t) { say(t, true); }); }
      return r.json().then(function (j) { LOOK = j.look; say(scope === 'own' ? _t('Guardado como seu modelo.') : _t('Guardado como modelo do sistema.')); });
    }).catch(function () { say(_t('Sem conexão com o painel.'), true); });
  }
"""
