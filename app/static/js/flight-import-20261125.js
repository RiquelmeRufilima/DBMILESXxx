/*
 * DBMILESX - "Preencher por print ou PDF".
 * O agente cola (Ctrl+V), arrasta ou escolhe um print/PDF do voo. O sistema lê
 * o texto NO PRÓPRIO NAVEGADOR (sem internet, sem chave de IA), mostra o que
 * encontrou para conferir e, ao clicar em "Aplicar", preenche:
 *   datas e horários de cada trecho (etapa 6), paradas/conexões, duração,
 *   milhas, taxas, tarifa, classe e nº do voo (na observação).
 * Nada é salvo sozinho: o agente confere e clica em "Calcular e salvar".
 */
(function () {
  'use strict';
  var BASE = '/static/vendor/leitor-voo/';
  var card = document.getElementById('dbmFlightImport');
  if (!card || !window.DBMFlightParser) return;
  var drop = card.querySelector('[data-fi-drop]');
  var fileInput = card.querySelector('[data-fi-file]');
  var status = card.querySelector('[data-fi-status]');
  var bar = card.querySelector('[data-fi-bar]');
  var review = card.querySelector('[data-fi-review]');
  var busy = false;
  var sources = [];   // [{name, text}] — prints/PDFs lidos nesta conferência
  var tesseractLoading = null, pdfLoading = null, ocrWorker = null;

  function $(id) { return document.getElementById(id); }
  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function readJSON(id, fb) { try { var el = $(id); return el ? JSON.parse(el.textContent || '') : fb; } catch (e) { return fb; } }
  function setStatus(text, kind) { status.textContent = text || ''; status.dataset.kind = kind || ''; }
  function setProgress(p) { bar.hidden = p === null; if (p !== null) bar.firstElementChild.style.width = Math.max(3, Math.min(100, Math.round(p * 100))) + '%'; }
  function brl(n) { return Number(n).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function intBR(n) { return Number(n).toLocaleString('pt-BR'); }
  function brDate(iso) { return iso ? iso.split('-').reverse().join('/') : ''; }

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script'); s.src = src; s.onload = resolve; s.onerror = function () { reject(new Error('Não consegui carregar ' + src)); };
      document.head.appendChild(s);
    });
  }
  function getTesseract() {
    if (!tesseractLoading) tesseractLoading = (window.Tesseract ? Promise.resolve() : loadScript(BASE + 'tesseract.min.js')).then(function () { return window.Tesseract; });
    return tesseractLoading;
  }
  function getPdfjs() {
    if (!pdfLoading) pdfLoading = import(BASE + 'pdf.min.js').then(function (lib) { lib.GlobalWorkerOptions.workerSrc = BASE + 'pdf.worker.min.js'; return lib; });
    return pdfLoading;
  }

  // Imagem pequena ou colorida: aumenta e passa para tons de cinza (OCR acerta mais).
  function prepareImage(blob) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(blob);
      var img = new Image();
      img.onload = function () {
        var scale = img.width > 3200 ? 3200 / img.width : Math.max(1, Math.min(2.5, 2800 / img.width));
        var c = document.createElement('canvas');
        c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
        var g = c.getContext('2d');
        g.imageSmoothingQuality = 'high';
        g.drawImage(img, 0, 0, c.width, c.height);
        var data = g.getImageData(0, 0, c.width, c.height), d = data.data, dark = 0;
        for (var i = 0; i < d.length; i += 4) { var y = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2]; if (y < 110) dark++; d[i] = d[i + 1] = d[i + 2] = y; }
        // Tema escuro (texto claro em fundo escuro): inverte para o OCR.
        if (dark > (d.length / 4) * 0.5) for (var j = 0; j < d.length; j += 4) { d[j] = d[j + 1] = d[j + 2] = 255 - d[j]; }
        g.putImageData(data, 0, 0);
        URL.revokeObjectURL(url);
        resolve(c);
      };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('Imagem inválida ou formato não suportado.')); };
      img.src = url;
    });
  }

  async function ocr(canvasOrBlob, label) {
    var T = await getTesseract();
    if (!ocrWorker) {
      setStatus('Preparando o leitor (só na primeira vez)…');
      ocrWorker = await T.createWorker(['por', 'eng'], 1, {
        workerPath: BASE + 'worker.min.js', corePath: BASE + 'core/', langPath: BASE + 'lang/', gzip: false,
        logger: function (m) { if (m.status === 'recognizing text') { setProgress(m.progress); setStatus((label || 'Lendo o print') + '… ' + Math.round(m.progress * 100) + '%'); } }
      });
      // Modo 4 = uma coluna com linhas de tamanhos variados: mantém cada linha do
      // print (horário, aeroporto e duração juntos) e lê melhor textos pequenos.
      await ocrWorker.setParameters({ tessedit_pageseg_mode: '4', preserve_interword_spaces: '1', user_defined_dpi: '300' });
    }
    setStatus((label || 'Lendo o print') + '…');
    var res = await ocrWorker.recognize(canvasOrBlob);
    return res.data.text || '';
  }

  async function pdfText(file) {
    var lib = await getPdfjs();
    var doc = await lib.getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
    var pages = Math.min(doc.numPages, 6), all = [];
    for (var p = 1; p <= pages; p++) {
      setStatus('Lendo o PDF… página ' + p + ' de ' + pages); setProgress(p / pages);
      var page = await doc.getPage(p);
      var content = await page.getTextContent();
      // Junta os pedaços por linha (mesma altura) e da esquerda para a direita.
      var rows = [];
      content.items.forEach(function (it) {
        if (!it.str || !it.str.trim()) return;
        var y = Math.round(it.transform[5]), x = it.transform[4];
        var row = rows.find(function (r) { return Math.abs(r.y - y) <= 3; });
        if (!row) { row = { y: y, parts: [] }; rows.push(row); }
        row.parts.push({ x: x, s: it.str });
      });
      rows.sort(function (a, b) { return b.y - a.y; });
      var text = rows.map(function (r) { return r.parts.sort(function (a, b) { return a.x - b.x; }).map(function (q) { return q.s; }).join(' '); }).join('\n');
      if (text.replace(/\s/g, '').length < 40) {
        // PDF escaneado (é só imagem): desenha a página e passa no OCR.
        var vp = page.getViewport({ scale: 2.2 });
        var c = document.createElement('canvas'); c.width = vp.width; c.height = vp.height;
        await page.render({ canvasContext: c.getContext('2d'), viewport: vp }).promise;
        text = await ocr(c, 'Lendo a página ' + p + ' do PDF');
      }
      all.push(text);
    }
    return all.join('\n\n');
  }

  // ------------------------------------------------------------ contexto da opção
  function context() {
    var scopes = readJSON('routeScopesData', []);
    var key = ($('scopeKeyInput') || {}).value || (scopes[0] || {}).key;
    var scope = scopes.find(function (s) { return s && s.key === key; }) || scopes[0] || {};
    var segs = (Array.isArray(scope.segments) ? scope.segments : []).map(function (s) {
      return { origin: String(s.origin || '').split(/[\/,\s]/)[0], destination: String(s.destination || '').split(/[\/,\s]/)[0], date: String(s.date || s.departure_date || '').slice(0, 10) };
    });
    var fareSel = document.querySelector('select[name="fare_brand"]');
    return {
      segments: segs, scopeKey: key, scopeLabel: scope.label || '',
      cityGroups: readJSON('iataCityGroups', []),
      fares: fareSel ? Array.prototype.map.call(fareSel.options, function (o) { return o.value; }).filter(Boolean) : [],
      today: new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)
    };
  }
  function segLabel(i, n, key) {
    if (key === 'return') return 'Volta';
    if (n === 1) return 'Ida';
    if (n === 2 && key === 'round_trip') return i === 0 ? 'Ida' : 'Volta';
    return 'Trecho ' + (i + 1);
  }

  // LEITURA_REAL_20261221: o print traz a taxa de resgate TOTAL; o campo é por passageiro e trecho.
  function resgatePerUnit(result) {
    var tre = document.querySelector('#quoteForm [name="field_numero_trechos"]');
    var div = Math.max(1, Number(result.passengers) || 1) * Math.max(1, Number(tre && tre.value) || 1);
    return Math.round(Number(result.redemption_fee || 0) / div * 100) / 100;
  }
  function calcField(kind) {
    // ABA_PAGANTE_20261217: na aba Pagante o leitor preenche só o valor cheio.
    var mode = document.getElementById('calcModeInput');
    if (mode && mode.value === 'pagante') return kind === 'cash' ? document.getElementById('paganteValorCheio') : null;
    var inputs = Array.prototype.slice.call(document.querySelectorAll('#quoteForm [name^="field_"]')).filter(function (i) { return i.type !== 'hidden' && !i.disabled && i.name !== 'field_bagagem_unitaria'; });
    function key(i) { return i.name.slice(6).toLowerCase(); }
    function label(i) { return String((i.closest('label') || {}).textContent || '').toLowerCase(); }
    if (kind === 'miles') return inputs.find(function (i) { return /^(milhas?|pontos?|avios)$/.test(key(i)); }) || inputs.find(function (i) { return /milha|ponto/.test(key(i) + ' ' + label(i)) && !/valor|taxa|pre[cç]o|milheiro|custo/.test(key(i) + ' ' + label(i)); });
    if (kind === 'tax') return inputs.find(function (i) { return /^(taxa|taxas|taxa_embarque)$/.test(key(i)); }) || inputs.find(function (i) { return /taxa/.test(key(i) + ' ' + label(i)) && !/comiss|servi|cart|resgate/.test(key(i) + ' ' + label(i)); });
    if (kind === 'resgate') return inputs.find(function (i) { return /resgate/.test(key(i)); }) || null;
    // LEITURA_MELHORADA_20261217: Azul Pontos + Dinheiro (dinheiro junto com os pontos),
    // GOL Deságio (só o valor cheio da tarifa; o % é o agente que coloca) e valor cheio informativo.
    if (kind === 'cashPlus') return inputs.find(function (i) { return /^(valor_dinheiro|dinheiro)$/.test(key(i)); }) || null;
    if (kind === 'full') return document.querySelector('#quoteForm [name="valor_cheio_cia"]');
    if (kind === 'cash') {
      var c = inputs.filter(function (i) { return /^(valor|valor_site|valor_gol|tarifa|preco|valor_tarifa|valor_passagem|valor_bilhete)$/.test(key(i)); });
      return c.length === 1 ? c[0] : null;
    }
    return null;
  }

  // ------------------------------------------------------------ revisão
  var lastResult = null;
  function row(label, name, value, type, extra) {
    var has = value !== undefined && value !== null && value !== '';
    return '<label class="dbm-fi-field' + (has ? ' has-value' : '') + '"><span><input type="checkbox" data-fi-use="' + name + '"' + (has ? ' checked' : '') + '> ' + esc(label) + '</span>' +
      '<input type="' + (type || 'text') + '" data-fi-name="' + name + '" value="' + esc(has ? value : '') + '"' + (extra || '') + '></label>';
  }
  function showReview(result, ctx, sourceName) {
    lastResult = result;
    var n = Math.max(ctx.segments.length, 1);
    var html = '<div class="dbm-fi-review-head"><strong>Encontrei ' + esc(sourceName) + ':</strong><small>Confira e corrija antes de aplicar. Só os itens marcados entram no formulário.</small></div>';
    for (var i = 0; i < n; i++) {
      var s = result.segments.find(function (x) { return x.seg === i; }) || {};
      var seg = ctx.segments[i] || {};
      var was = currentDate(i, n);
      var dateNote = s.date && was && was !== s.date
        ? '<p class="dbm-fi-datechange">📅 Data diferente da cotação: <s>' + esc(brDate(was)) + '</s> → <b>' + esc(brDate(s.date)) + '</b>. Ao aplicar, a data desta opção muda para a do print.</p>' : '';
      html += '<fieldset class="dbm-fi-seg"><legend>✈️ ' + segLabel(i, n, ctx.scopeKey) + (seg.origin ? ' • ' + esc(seg.origin) + ' → ' + esc(seg.destination) : '') + (s.guessed ? ' <em>(divisão estimada)</em>' : '') + '</legend>' + dateNote + '<div class="dbm-fi-grid">' +
        row('Data de embarque', 's' + i + '_date', s.date, 'date') +
        row('Hora de saída', 's' + i + '_dep', s.departure_time, 'time') +
        row('Data de chegada', 's' + i + '_arrdate', s.arrival_date, 'date') +
        row('Hora de chegada', 's' + i + '_arr', s.arrival_time, 'time') +
        row('Paradas (0 = direto)', 's' + i + '_stops', s.stops, 'number', ' min="0" max="4"') +
        row('Aeroportos de conexão', 's' + i + '_via', (s.stop_airports || []).join(', '), 'text', ' placeholder="Ex.: BSB, GRU"') +
        row('Duração total', 's' + i + '_dur', s.duration, 'text', ' placeholder="Ex.: 7h52"') +
        row('Espera na(s) conexão(ões)', 's' + i + '_waits', (s.stop_waits || []).join(', '), 'text', ' placeholder="Ex.: 1h30, 0h50"') +
        row('Nº do voo', 's' + i + '_flt', (s.flight_numbers || []).join(' / '), 'text') +
        '</div></fieldset>';
    }
    html += '<fieldset class="dbm-fi-seg"><legend>💰 Valores e tarifa</legend><div class="dbm-fi-grid">' +
      (calcField('miles') ? row('Milhas', 'miles', result.miles != null ? intBR(result.miles) : '', 'text', ' inputmode="numeric"') : '') +
      (calcField('tax') ? row('Taxas (R$)', 'taxes', result.taxes != null ? brl(result.taxes) : '', 'text', ' inputmode="decimal"') : '') +
      (calcField('resgate') && result.redemption_fee != null ? row('Taxa de resgate por passageiro e trecho (R$)', 'resgate', brl(resgatePerUnit(result)), 'text', ' inputmode="decimal"') : '') +
      (calcField('cashPlus') ? row('Dinheiro junto com os pontos (R$)', 'cashPlus', result.cash_with_points != null ? brl(result.cash_with_points) : '', 'text', ' inputmode="decimal"') : '') +
      (calcField('full') ? row('Valor cheio na companhia (R$) — só resumo interno', 'full', result.cash_price != null && result.miles == null && !calcField('cash') ? brl(result.cash_price) : '', 'text', ' inputmode="decimal"') : '') +
      (calcField('cash') ? row(/valor_gol|pagante_valor_cheio/.test((calcField('cash') || {}).name || '') ? 'Valor cheio na companhia (R$)' : 'Valor da passagem (R$)', 'cash', result.cash_price != null && result.miles == null ? brl(result.cash_price) : '', 'text', ' inputmode="decimal"') : '') +
      row('Tarifa', 'fare', result.fare_brand || '', 'text') +
      row('Classe', 'cabin', result.cabin || '', 'text') +
      '</div>' + (!calcField('miles') && result.miles != null ? '<p class="dbm-fi-note">Milhas lidas: ' + intBR(result.miles) + ' (este tipo de cálculo não tem campo de milhas).</p>' : '') +
      (!calcField('cash') && !calcField('full') && result.cash_price != null && result.miles == null ? '<p class="dbm-fi-note">Valor lido: R$ ' + brl(result.cash_price) + ' — preencha no campo de valor do cálculo.</p>' : '') + '</fieldset>';
    if (result.warnings && result.warnings.length) html += '<ul class="dbm-fi-warn">' + result.warnings.map(function (w) { return '<li>⚠️ ' + esc(w) + '</li>'; }).join('') + '</ul>';
    html += '<details class="dbm-fi-raw"><summary>Ver o texto que o sistema leu</summary><pre>' + esc(result.text) + '</pre></details>' +
      '<div class="dbm-fi-actions"><button type="button" class="primary-button" data-fi-apply>✅ Aplicar no formulário</button><button type="button" class="ghost-button" data-fi-cancel>Descartar</button></div>';
    review.innerHTML = html;
    review.hidden = false;
    review.addEventListener('input', function (e) { var n = e.target.dataset && e.target.dataset.fiName; if (n) { var cb = review.querySelector('[data-fi-use="' + n + '"]'); if (cb) cb.checked = !!e.target.value; } });
    review.querySelector('[data-fi-cancel]').addEventListener('click', function () { sources = []; renderChips(); review.hidden = true; review.innerHTML = ''; setStatus(''); });
    review.querySelector('[data-fi-apply]').addEventListener('click', function () { apply(ctx); });
  }

  // ------------------------------------------------------------ aplicar no formulário
  function fire(el, type) { el.dispatchEvent(new Event(type, { bubbles: true })); }
  function setVal(el, value) {
    if (!el || value === undefined || value === null) return false;
    if (el.tagName === 'SELECT') {
      var want = String(value).toLowerCase();
      var opt = Array.prototype.find.call(el.options, function (o) { return o.value.toLowerCase() === want || o.textContent.trim().toLowerCase() === want; });
      if (!opt) return false;
      el.value = opt.value;
    } else el.value = value;
    fire(el, 'input'); fire(el, 'change');
    el.classList.add('dbm-fi-filled');
    setTimeout(function () { el.classList.remove('dbm-fi-filled'); }, 4000);
    return true;
  }
  function picked(name) {
    var cb = review.querySelector('[data-fi-use="' + name + '"]'), inp = review.querySelector('[data-fi-name="' + name + '"]');
    return cb && cb.checked && inp && String(inp.value).trim() !== '' ? String(inp.value).trim() : null;
  }
  function currentDate(i, n) {
    var row = mainRows()[i];
    var v = row && row.querySelector('[data-detail-field="departure_date"]') ? row.querySelector('[data-detail-field="departure_date"]').value : '';
    if (!v && i === 0 && $('optionDepartureDate')) v = $('optionDepartureDate').value;
    if (!v && i > 0 && i === n - 1 && $('optionReturnDate')) v = $('optionReturnDate').value;
    return v || '';
  }
  function mainRows() { return Array.prototype.slice.call(document.querySelectorAll('#mainFlightRows [data-main-row]')); }

  function apply(ctx) {
    var filled = 0;
    var mainCard = $('mainFlightCard'); if (mainCard) mainCard.open = true;
    var n = Math.max(ctx.segments.length, 1);
    var flights = [];
    for (var i = 0; i < n; i++) {
      var r = mainRows()[i];
      var fl = picked('s' + i + '_flt'); if (fl) flights.push(segLabel(i, n, ctx.scopeKey) + ' ' + fl);
      if (!r) continue;
      var q = function (f) { return mainRows()[i] && mainRows()[i].querySelector('[data-detail-field="' + f + '"]'); };
      var v;
      if ((v = picked('s' + i + '_date')) && setVal(q('departure_date'), v)) filled++;
      if ((v = picked('s' + i + '_dep')) && setVal(q('departure_time'), v)) filled++;
      if ((v = picked('s' + i + '_arrdate')) && setVal(q('arrival_date'), v)) filled++;
      if ((v = picked('s' + i + '_arr')) && setVal(q('arrival_time'), v)) filled++;
      var stops = picked('s' + i + '_stops');
      if (stops !== null && setVal(q('stop_count'), String(Math.max(0, Math.min(4, Number(stops) || 0))))) filled++;
      var via = picked('s' + i + '_via');
      if (via) {
        var codes = via.toUpperCase().split(/[^A-Z]+/).filter(function (c) { return c.length === 3; });
        var row2 = mainRows()[i];
        codes.forEach(function (c, k) { var el = row2 && row2.querySelector('[data-stop-index="' + k + '"]'); if (el && setVal(el, c)) filled++; });
      }
      if (fl && setVal(q('flight_number'), fl.toUpperCase())) filled++;
      var waits = picked('s' + i + '_waits');
      if (waits) {
        var row3 = mainRows()[i];
        waits.split(/[,;]+/).map(function (w) { return w.trim(); }).filter(Boolean).forEach(function (w, k) {
          var el = row3 && row3.querySelector('[data-stop-wait-index="' + k + '"]'); if (el && setVal(el, w)) filled++;
        });
      }
      var dur = picked('s' + i + '_dur');
      if (dur) { var d = q('duration_manual'); if (d) { d.dataset.manual = '1'; if (setVal(d, dur)) filled++; } }
    }
    // Data da opção = data do print (ida e volta/último trecho), mesmo que a etapa 6 não exista.
    var d0 = picked('s0_date'), dl = n > 1 ? picked('s' + (n - 1) + '_date') : null;
    var changedDates = false;
    if (d0 && $('optionDepartureDate') && $('optionDepartureDate').value !== d0) { setVal($('optionDepartureDate'), d0); changedDates = true; }
    if (dl && $('optionReturnDate') && $('optionReturnDate').value !== dl) { setVal($('optionReturnDate'), dl); changedDates = true; }
    if ((d0 || dl) && $('optionDatesTouched')) $('optionDatesTouched').value = '1';
    var miles = picked('miles'); if (miles && setVal(calcField('miles'), miles)) filled++;
    var tax = picked('taxes'); if (tax && setVal(calcField('tax'), tax)) filled++;
    var cash = picked('cash'); if (cash && setVal(calcField('cash'), cash)) filled++;
    var cashPlus = picked('cashPlus'); if (cashPlus && setVal(calcField('cashPlus'), cashPlus)) filled++;
    var resg = picked('resgate'); if (resg && setVal(calcField('resgate'), resg)) filled++;
    var full = picked('full'); if (full && setVal(calcField('full'), full)) filled++;
    var fare = picked('fare'); if (fare && setVal(document.querySelector('select[name="fare_brand"]'), fare)) filled++;
    var cabin = picked('cabin'); if (cabin && setVal(document.querySelector('select[name="cabin_class"]'), cabin)) filled++;
    if (flights.length && !document.querySelector('#mainFlightRows [data-detail-field="flight_number"]')) {
      var desc = document.querySelector('textarea[name="option_description"]');
      var line = 'Voo: ' + flights.join(' • ');
      if (desc && desc.value.indexOf(line) < 0) { desc.value = (desc.value.trim() ? desc.value.trim() + '\n' : '') + line; fire(desc, 'input'); desc.classList.add('dbm-fi-filled'); filled++; }
    }
    review.hidden = true;
    sources = []; renderChips();
    if (changedDates) setStatus('');
    setStatus(filled ? '✅ Preenchi ' + filled + ' campo(s) — destacados em verde.' + (changedDates ? ' 📅 A data da opção foi trocada pela do print.' : '') + ' Confira e clique em "Calcular e salvar".' : 'Nenhum campo foi preenchido (nada marcado ou campos não encontrados nesta opção).', filled ? 'ok' : 'warn');
    var first = document.querySelector('.dbm-fi-filled'); if (first) first.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  // ------------------------------------------------------------ entrada de arquivos (um ou vários)
  var chips = card.querySelector('[data-fi-files]');
  function renderChips() {
    if (!chips) return;
    chips.hidden = !sources.length;
    chips.innerHTML = sources.map(function (src, i) { return '<span class="dbm-fi-chip">' + (src.pdf ? '📄 ' : '🖼️ ') + esc(src.name) + '<button type="button" data-fi-remove="' + i + '" aria-label="Tirar ' + esc(src.name) + '">×</button></span>'; }).join('') +
      (sources.length ? '<button type="button" class="ghost-button tiny-button" data-fi-clear>Limpar tudo</button><small>Pode colar ou arrastar mais prints: eles entram na mesma leitura.</small>' : '');
  }
  function missingKey(r) {
    var s0 = (r && r.segments && r.segments[0]) || {};
    return !s0.departure_time || !s0.arrival_time || (r.miles == null && r.cash_price == null);
  }
  function mergeResults(main, extra) {
    if (!extra) return main;
    (main.segments || []).forEach(function (seg, i) {
      var o = (extra.segments || [])[i] || {};
      Object.keys(o).forEach(function (k) { if (seg[k] == null || (Array.isArray(seg[k]) && !seg[k].length)) seg[k] = o[k]; });
    });
    ['miles', 'taxes', 'cash_price', 'cash_with_points', 'redemption_fee', 'fare_brand', 'cabin', 'passengers'].forEach(function (k) { if (main[k] == null && extra[k] != null) main[k] = extra[k]; });
    return main;
  }
  function reparse() {
    renderChips();
    if (!sources.length) { review.hidden = true; review.innerHTML = ''; setStatus(''); return; }
    var ctx = context();
    var result = window.DBMFlightParser.parseMany(sources.map(function (x) { return x.text; }), ctx);
    if (sources.some(function (x) { return x.alt; }) && missingKey(result)) {
      result = mergeResults(result, window.DBMFlightParser.parseMany(sources.map(function (x) { return x.alt || x.text; }), ctx));
    }
    var found = result.segments.filter(function (s) { return s.departure_time || s.date; }).length + (result.miles != null ? 1 : 0) + (result.taxes != null ? 1 : 0);
    setStatus(found ? 'Pronto! Confira abaixo.' : 'Li o texto, mas não identifiquei datas/horários/valores. Veja o texto lido abaixo.', found ? 'ok' : 'warn');
    showReview(result, ctx, sources.length === 1 ? (sources[0].pdf ? 'no PDF' : 'no print') : 'em ' + sources.length + ' arquivos');
  }
  async function readOne(file, n, total) {
    var isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name || '');
    var isImg = /^image\//.test(file.type) || /\.(png|jpe?g|webp|bmp|gif)$/i.test(file.name || '');
    if (!isPdf && !isImg) throw new Error((file.name || 'Arquivo') + ': envie imagem (print) ou PDF.');
    if (file.size > 25 * 1024 * 1024) throw new Error((file.name || 'Arquivo') + ': muito grande (máx. 25 MB).');
    var label = total > 1 ? 'Lendo arquivo ' + n + ' de ' + total : (isPdf ? 'Lendo o PDF' : 'Lendo o print');
    var text = isPdf ? await pdfText(file) : (window.DBMOcrPrep
          ? await window.DBMOcrPrep.recognize(await window.DBMOcrPrep.fromBlob(file), function (c, i) { return ocr(c, i ? (label || 'Lendo o print') + ' (parte ' + (i + 1) + ')' : label); })
          : await ocr(await prepareImage(file), label));
    var name = file.name && file.name !== 'image.png' ? file.name : (isPdf ? 'PDF' : 'Print') + ' ' + (sources.length + 1);
    // LEITURA_DUPLA_20261221: se a 1ª leitura não achou horário ou valor, lê de novo em
    // "texto solto" (pega números grandes em cards e colunas) e completa o que faltou.
    var alt = '';
    if (!isPdf && window.DBMOcrPrep && missingKey(window.DBMFlightParser.parse(text, context()))) {
      try {
        await ocrWorker.setParameters({ tessedit_pageseg_mode: '11' });
        alt = await window.DBMOcrPrep.recognize(await window.DBMOcrPrep.fromBlob(file), function (c) { return ocr(c, 'Conferindo o print'); });
      } catch (_) { alt = ''; }
      finally { try { await ocrWorker.setParameters({ tessedit_pageseg_mode: '4' }); } catch (_) {} }
    }
    return { name: name, text: text, alt: alt, pdf: isPdf };
  }
  async function handle(fileList) {
    var files = Array.prototype.filter.call(fileList && fileList.length !== undefined ? fileList : [fileList], Boolean).slice(0, 10);
    if (!files.length || busy) return;
    busy = true; card.classList.add('is-busy'); setProgress(0.02);
    var errors = [];
    try {
      for (var i = 0; i < files.length; i++) {
        try { var src = await readOne(files[i], i + 1, files.length); if (src.text.trim()) sources.push(src); else errors.push(src.name + ': nenhum texto encontrado (print muito pequeno ou borrado?)'); }
        catch (e) { errors.push(e && e.message ? e.message : String(e)); }
      }
      setProgress(null);
      reparse();
      if (errors.length) setStatus((status.textContent ? status.textContent + ' ' : '') + '⚠️ ' + errors.join(' • '), 'warn');
    } finally { busy = false; card.classList.remove('is-busy'); setProgress(null); }
  }

  drop.addEventListener('click', function () { fileInput.click(); });
  drop.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); } });
  fileInput.addEventListener('change', function () { if (fileInput.files.length) handle(fileInput.files); fileInput.value = ''; });
  ['dragenter', 'dragover'].forEach(function (t) { drop.addEventListener(t, function (e) { e.preventDefault(); drop.classList.add('is-over'); }); });
  ['dragleave', 'drop'].forEach(function (t) { drop.addEventListener(t, function (e) { e.preventDefault(); drop.classList.remove('is-over'); }); });
  drop.addEventListener('drop', function (e) { if (e.dataTransfer && e.dataTransfer.files.length) handle(e.dataTransfer.files); });
  if (chips) chips.addEventListener('click', function (e) {
    var rm = e.target.closest('[data-fi-remove]');
    if (rm) { sources.splice(Number(rm.dataset.fiRemove), 1); reparse(); return; }
    if (e.target.closest('[data-fi-clear]')) { sources = []; reparse(); }
  });
  // Ctrl+V em qualquer lugar da página (desde que não esteja colando texto num campo).
  document.addEventListener('paste', function (e) {
    var items = (e.clipboardData && e.clipboardData.items) || [];
    var files = Array.prototype.filter.call(items, function (it) { return it.kind === 'file' && (/^image\//.test(it.type) || it.type === 'application/pdf'); }).map(function (it) { return it.getAsFile(); });
    if (!files.length) return;
    e.preventDefault();
    card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    handle(files);
  });
  window.DBMFlightImport = { handle: handle };
})();
