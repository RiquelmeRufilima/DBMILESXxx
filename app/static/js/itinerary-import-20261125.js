/*
 * DBMILESX - "Incluir via imagem" no Itinerário da reserva (aba Orçamento).
 * O agente cola (Ctrl+V), arrasta ou escolhe prints/PDFs do voo; o sistema lê
 * no próprio navegador, descobre os trechos (ida, volta ou multitrecho) e,
 * depois da conferência, inclui os voos no itinerário.
 * Os arquivos/imagens NÃO são enviados nem salvos: só os voos incluídos.
 */
(function () {
  'use strict';
  if (!window.DBMDocReader || !window.DBMServiceParser || !window.DBMServiceParser.parseItinerary) return;
  var esc = function (v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var today = function () { return new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
  var CONN = ['Direto', '1 Parada', '2 Paradas', '3 Paradas', 'Múltiplas paradas'];
  var dlg, st = { sources: [], busy: false, result: null };

  function build() {
    dlg = document.createElement('dialog');
    dlg.id = 'itinImportModal';
    dlg.className = 'dark-dialog large-dialog';
    dlg.innerHTML =
      '<div class="dialog-head"><h2>📸 Incluir voos via imagem ou PDF</h2><button type="button" data-close>×</button></div>' +
      '<div class="dialog-body"><section class="dbm-si">' +
      '<div class="dbm-si-drop" role="button" tabindex="0"><strong>Cole o print do voo (<kbd>Ctrl</kbd>+<kbd>V</kbd>), arraste ou clique</strong>' +
      '<span>Print da companhia, Smiles, consolidadora ou PDF do bilhete/reserva. Pode ser vários (ida e volta separados). Os arquivos não ficam salvos: só os voos que você incluir.</span></div>' +
      '<input type="file" accept="image/*,application/pdf,.pdf" multiple hidden>' +
      '<div class="dbm-si-files" hidden></div><div class="dbm-si-bar" hidden><span></span></div><p class="dbm-si-status" role="status" aria-live="polite"></p>' +
      '<div class="dbm-si-review" hidden></div></section></div>' +
      '<div class="dialog-actions"><button type="button" class="ghost-button" data-close>Cancelar</button><button type="button" class="primary-button" data-apply disabled>Incluir no itinerário</button></div>';
    document.body.appendChild(dlg);
    st.drop = dlg.querySelector('.dbm-si-drop'); st.input = dlg.querySelector('input[type=file]'); st.files = dlg.querySelector('.dbm-si-files');
    st.bar = dlg.querySelector('.dbm-si-bar'); st.status = dlg.querySelector('.dbm-si-status'); st.review = dlg.querySelector('.dbm-si-review'); st.applyBtn = dlg.querySelector('[data-apply]');
    dlg.querySelectorAll('[data-close]').forEach(function (b) { b.onclick = function () { reset(); dlg.close(); }; });
    dlg.addEventListener('close', reset);
    st.drop.addEventListener('click', function () { st.input.click(); });
    st.drop.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); st.input.click(); } });
    st.input.addEventListener('change', function () { if (st.input.files.length) handle(st.input.files); st.input.value = ''; });
    ['dragenter', 'dragover'].forEach(function (t) { st.drop.addEventListener(t, function (e) { e.preventDefault(); st.drop.classList.add('is-over'); }); });
    ['dragleave', 'drop'].forEach(function (t) { st.drop.addEventListener(t, function (e) { e.preventDefault(); st.drop.classList.remove('is-over'); }); });
    st.drop.addEventListener('drop', function (e) { if (e.dataTransfer && e.dataTransfer.files.length) handle(e.dataTransfer.files); });
    st.files.addEventListener('click', function (e) {
      var rm = e.target.closest('[data-rm]');
      if (rm) { st.sources.splice(Number(rm.dataset.rm), 1); reparse(); }
      if (e.target.closest('[data-clear]')) { st.sources = []; reparse(); }
    });
    st.applyBtn.onclick = apply;
  }
  function reset() { st.sources = []; st.result = null; if (!st.review) return; st.review.hidden = true; st.review.innerHTML = ''; st.files.hidden = true; st.files.innerHTML = ''; status(''); progress(null); st.applyBtn.disabled = true; }
  function status(t, kind) { st.status.textContent = t || ''; st.status.dataset.kind = kind || ''; }
  function progress(p) { st.bar.hidden = p === null; if (p !== null) st.bar.firstElementChild.style.width = Math.max(3, Math.round(p * 100)) + '%'; }

  async function handle(fileList) {
    if (st.busy) return;
    st.busy = true; dlg.querySelector('.dbm-si').classList.add('is-busy'); progress(0.03);
    try {
      var r = await window.DBMDocReader.read(fileList, { onStatus: status, onProgress: progress });
      r.items.forEach(function (x) { st.sources.push({ name: x.name === 'Print' || x.name === 'PDF' ? x.name + ' ' + (st.sources.length + 1) : x.name, text: x.text, pdf: x.pdf }); });
      progress(null); reparse();
      if (r.errors.length) status((st.status.textContent ? st.status.textContent + ' ' : '') + '⚠️ ' + r.errors.join(' • '), 'warn');
    } catch (e) { progress(null); status('Erro ao ler: ' + (e && e.message ? e.message : e), 'error'); }
    finally { st.busy = false; dlg.querySelector('.dbm-si').classList.remove('is-busy'); }
  }

  function field(i, k, label, v, type, extra) {
    return '<label class="dbm-si-field' + (v ? ' has-value' : '') + '"><span>' + esc(label) + '</span><input type="' + (type || 'text') + '" data-f="' + i + '" data-k="' + k + '" value="' + esc(v || '') + '"' + (extra || '') + '></label>';
  }
  function reparse() {
    st.files.hidden = !st.sources.length;
    st.files.innerHTML = st.sources.map(function (s, i) { return '<span class="dbm-si-chip">' + (s.pdf ? '📄 ' : '🖼️ ') + esc(s.name) + '<button type="button" data-rm="' + i + '" aria-label="Tirar">×</button></span>'; }).join('') +
      (st.sources.length ? '<button type="button" class="ghost-button tiny" data-clear>Limpar</button>' : '');
    if (!st.sources.length) { st.review.hidden = true; st.review.innerHTML = ''; status(''); st.applyBtn.disabled = true; return; }
    var res = window.DBMServiceParser.parseItinerary(st.sources.map(function (s) { return s.text; }), { today: today() });
    st.result = res;
    var fl = res.flights;
    status(fl.length ? 'Encontrei ' + fl.length + ' trecho(s). Confira e corrija antes de incluir.' : 'Li o texto, mas não identifiquei o voo. Veja o texto lido abaixo.', fl.length ? 'ok' : 'warn');
    st.review.innerHTML = fl.map(function (f, i) {
      var stopsTxt = f.stop_airports && f.stop_airports.length ? f.stop_airports.map(function (a, j) { return a + (f.stop_waits && f.stop_waits[j] ? ' (espera ' + f.stop_waits[j] + ')' : ''); }).join(', ') : '';
      return '<article class="dbm-it-card"><header><label><input type="checkbox" data-use="' + i + '" checked> <b>' + esc(f.label) + '</b></label>' +
        '<span>' + esc(f.origin) + ' → ' + esc(f.destination) + (stopsTxt ? ' • parada: ' + esc(stopsTxt) : '') + '</span></header><div class="dbm-si-grid">' +
        field(i, 'label', 'Nome do trecho', f.label) + field(i, 'airline', 'Companhia', f.airline) + field(i, 'flight_number', 'Nº do voo', f.flight_number) + field(i, 'locator', 'Localizador', f.locator) + field(i, 'purchase_number', 'Nº da compra', f.purchase_number) +
        field(i, 'origin', 'Origem', f.origin) + field(i, 'destination', 'Destino', f.destination) +
        field(i, 'departure_date', 'Data de embarque', f.departure_date, 'date') + field(i, 'departure_time', 'Hora de embarque', f.departure_time, 'time') +
        field(i, 'arrival_date', 'Data de chegada', f.arrival_date, 'date') + field(i, 'arrival_time', 'Hora de chegada', f.arrival_time, 'time') +
        field(i, 'duration', 'Duração', f.duration) + field(i, 'class', 'Classe', f.class) + field(i, 'fare', 'Tarifa', f.fare_brand) +
        '<label class="dbm-si-field has-value"><span>Conexões</span><select data-f="' + i + '" data-k="connections">' + CONN.map(function (c) { return '<option' + (c === f.connections ? ' selected' : '') + '>' + c + '</option>'; }).join('') + '</select></label>' +
        '</div></article>';
    }).join('') +
      (res.warnings.length ? '<p class="dbm-si-status" data-kind="warn">⚠️ ' + esc(res.warnings.join(' ')) + '</p>' : '') +
      '<details class="dbm-si-raw"><summary>Ver o texto lido (não é salvo)</summary><pre>' + esc(res.text) + '</pre></details>';
    st.review.hidden = false;
    st.applyBtn.disabled = !fl.length;
  }

  function apply() {
    if (!st.result || typeof flights === 'undefined') return;
    var n = 0;
    st.result.flights.forEach(function (f, i) {
      var cb = st.review.querySelector('[data-use="' + i + '"]'); if (!cb || !cb.checked) return;
      var v = {}; st.review.querySelectorAll('[data-f="' + i + '"]').forEach(function (el) { v[el.dataset.k] = el.value.trim(); });
      var base = typeof defaultFlight === 'function' ? defaultFlight(f.kind) : { bags_personal: 1, bags_carry: 1, bags_checked: 0, checkin_status: 'pendente', schedule_option_number: 1, selected_schedule: true };
      var origin = (v.origin || '').toUpperCase(), destination = (v.destination || '').toUpperCase();
      var legs = (f.stops || []).map(function (s, j, arr) {
        var c = Object.assign({}, s);
        if (j === 0) { c.origin = origin; c.departure_date = v.departure_date; c.departure_time = v.departure_time; c.airline = v.airline; }
        if (j === arr.length - 1) { c.destination = destination; c.arrival_date = v.arrival_date || v.departure_date; c.arrival_time = v.arrival_time; }
        c.airline = v.airline || c.airline; return c;
      });
      var locator = (v.locator || '').toUpperCase();
      var nf = Object.assign({}, base, {
        kind: f.kind, label: v.label || f.label, segment_key: f.segment_key, flight_number: (v.flight_number || '').toUpperCase(), airline: v.airline,
        date: v.departure_date, departure_date: v.departure_date, arrival_date: v.arrival_date || v.departure_date, origin: origin, destination: destination,
        departure_time: v.departure_time, arrival_time: v.arrival_time, duration: v.duration, locator: locator, purchase_number: v.purchase_number || '',
        class: v.class || 'Econômica', connections: v.connections || 'Direto', notes: (v.fare || f.fare_brand) ? 'Tarifa ' + (v.fare || f.fare_brand) : '', stops: legs, source: 'imagem'
      });
      var bg = f.bags || {};
      if (bg.personal != null) nf.bags_personal = bg.personal;
      if (bg.carry != null) nf.bags_carry = bg.carry;
      if (bg.checked != null) nf.bags_checked = bg.checked;
      nf.checkin_link = typeof checkinLinkForAirline === 'function' ? (checkinLinkForAirline(nf.airline, locator, nf.purchase_number) || '') : '';
      // Se já existe voo do mesmo trecho, este entra como nova opção de horário (a escolhida continua a mesma).
      var same = flights.filter(function (x) { return (typeof scheduleGroupKey === 'function' ? scheduleGroupKey(x) === scheduleGroupKey(nf) : false); });
      if (same.length) { nf.schedule_option_number = Math.max.apply(null, same.map(function (x) { return Number(x.schedule_option_number || 1); })) + 1; nf.selected_schedule = false; }
      flights.push(nf); n++;
    });
    reset(); dlg.close();
    if (typeof renderAll === 'function') renderAll();
    var box = document.getElementById('flightsList'); if (box) box.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (n && typeof window.showToast === 'function') window.showToast(n + ' voo(s) incluído(s). Confira e clique em Salvar.');
  }

  window.openItineraryImport = function () { if (!dlg) build(); reset(); dlg.showModal(); };
  document.addEventListener('paste', function (e) {
    if (!dlg || !dlg.open) return;
    var items = (e.clipboardData && e.clipboardData.items) || [];
    var files = Array.prototype.filter.call(items, function (it) { return it.kind === 'file' && (/^image\//.test(it.type) || it.type === 'application/pdf'); }).map(function (it) { return it.getAsFile(); });
    if (!files.length) return;
    e.preventDefault(); handle(files);
  });
})();
