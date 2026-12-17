/*
 * DBMILESX - "Preencher por print ou PDF" nos modais de PACOTE e de SERVIÇO
 * (hospedagem, transporte, cruzeiro, experiência, seguro, adicionais).
 * O agente cola (Ctrl+V), arrasta ou escolhe um ou vários prints/PDFs; o
 * sistema lê no próprio navegador, mostra o que achou e, ao aplicar, preenche
 * os campos — e a mensagem de venda é montada a partir deles.
 * Os arquivos/imagens NÃO são enviados nem salvos: só os dados aplicados.
 */
(function () {
  'use strict';
  if (!window.DBMDocReader || !window.DBMServiceParser) return;
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var money = function (n) { return typeof window.brMoney === 'function' ? window.brMoney(n) : 'R$ ' + Number(n).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  var today = function () { return new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
  var KIND_LABEL = { package: 'pacote', hotel: 'hospedagem', transport: 'transporte', cruise: 'cruzeiro', experiences: 'experiência', insurance: 'seguro', additional: 'serviço' };

  // ------------------------------------------------------------ o que cada campo lido preenche
  function serviceDefs(kind) {
    var hotel = kind === 'hotel', ins = kind === 'insurance', route = ['transport', 'cruise', 'package', 'additional'].indexOf(kind) >= 0;
    return [
      ['name', ins ? 'Nome do seguro' : (hotel ? 'Nome do hotel' : 'Nome / serviço'), 'svc_name'],
      ['address', hotel ? 'Endereço' : 'Endereço / local', 'svc_address'],
      route ? ['origin', kind === 'cruise' ? 'Porto de embarque' : 'Origem / retirada', 'svc_origin'] : null,
      route ? ['destination', kind === 'cruise' ? 'Porto de desembarque' : 'Destino / devolução', 'svc_destination'] : null,
      ins ? ['destination', 'Destino da viagem', null] : null,
      ['start_date', hotel ? 'Check-in' : (ins ? 'Início da cobertura' : 'Entrada / início'), 'svc_start_date', 'date'],
      ['start_time', hotel ? 'Hora do check-in' : 'Hora de início', 'svc_start_time', 'time'],
      ['end_date', hotel ? 'Check-out' : (ins ? 'Fim da cobertura' : 'Saída / término'), 'svc_end_date', 'date'],
      ['end_time', hotel ? 'Hora do check-out' : 'Hora de término', 'svc_end_time', 'time'],
      kind === 'cruise' ? ['nights', 'Noites', 'svc_nights', 'number'] : null,
      hotel ? ['rooms', 'Quartos', 'svc_rooms', 'number'] : null,
      ['type', hotel ? 'Tipo de quarto' : (kind === 'cruise' ? 'Cabine' : (kind === 'transport' ? 'Veículo / tipo' : 'Tipo')), 'svc_type'],
      hotel ? ['stars', 'Estrelas', 'svc_stars', 'number'] : null,
      ['guests', hotel ? 'Hóspedes' : 'Pessoas', 'svc_guests', 'number'],
      ['price', 'Valor de venda ao cliente', hotel ? 'svc_cm_sale' : 'svc_sale_value', 'money'],
      ['reservation_number', ins ? 'Nº do voucher / apólice' : 'Nº da reserva', 'svc_reservation_number'],
      ['link', 'Link', 'svc_link'],
      ins ? ['insurer', 'Seguradora', '@insurer'] : null,
      ins ? ['plan', 'Plano / cobertura', '@plan'] : null,
      hotel ? ['amenities', 'Comodidades', '@amenities'] : null
    ].filter(Boolean);
  }
  function packageDefs() {
    return [
      ['name', 'Nome do pacote', 'pkg_name'], ['destination', 'Destino', 'pkg_destination'],
      ['start_date', 'Início da viagem', 'pkg_start_date', 'date'], ['end_date', 'Fim da viagem', 'pkg_end_date', 'date'],
      ['guests', 'Passageiros', 'pkg_guests', 'number'], ['reservation_number', 'Nº da reserva / localizador', 'pkg_reservation'], ['link', 'Link', 'pkg_link'],
      ['price', 'Valor do pacote (venda)', 'pkg_cm_sale', 'money'], ['commission_pct', '% de comissão', 'pkg_cm_pct', 'number'],
      ['includes', 'O pacote inclui', '@includes'],
      ['flight.airline', '✈ Companhia', 'pkg_fl_airline'], ['flight.origin', '✈ Origem', 'pkg_fl_origin'], ['flight.destination', '✈ Destino', 'pkg_fl_destination'], ['flight.locator', '✈ Localizador do voo', 'pkg_fl_locator'],
      ['flight.out_date', '✈ Ida: data', 'pkg_fl_out_date', 'date'], ['flight.out_time', '✈ Ida: saída', 'pkg_fl_out_time', 'time'], ['flight.out_arrival', '✈ Ida: chegada', 'pkg_fl_out_arrival', 'time'], ['flight.out_number', '✈ Ida: nº do voo', 'pkg_fl_out_number'], ['flight.out_stops', '✈ Ida: conexão', 'pkg_fl_out_stops'],
      ['flight.back_date', '✈ Volta: data', 'pkg_fl_back_date', 'date'], ['flight.back_time', '✈ Volta: saída', 'pkg_fl_back_time', 'time'], ['flight.back_arrival', '✈ Volta: chegada', 'pkg_fl_back_arrival', 'time'], ['flight.back_number', '✈ Volta: nº do voo', 'pkg_fl_back_number'], ['flight.back_stops', '✈ Volta: conexão', 'pkg_fl_back_stops'],
      ['hotel.name', '🏨 Hotel', 'pkg_ht_name'], ['hotel.address', '🏨 Endereço', 'pkg_ht_address'], ['hotel.type', '🏨 Regime / quarto', 'pkg_ht_type'],
      ['hotel.checkin', '🏨 Check-in', 'pkg_ht_in', 'date'], ['hotel.checkout', '🏨 Check-out', 'pkg_ht_out', 'date'], ['hotel.rooms', '🏨 Quartos', 'pkg_ht_rooms', 'number'], ['hotel.stars', '🏨 Estrelas', 'pkg_ht_stars', 'number'],
      ['transfer.name', '🚐 Transfer', 'pkg_tr_name'], ['insurance.insurer', '🛡 Seguradora', '@pkg_insurer'], ['insurance.plan', '🛡 Plano', 'pkg_ins_plan'], ['tours', '🎟 Passeios', 'pkg_tours']
    ];
  }
  function pick(obj, path) { return path.split('.').reduce(function (o, k) { return o == null ? o : o[k]; }, obj); }
  function shown(def, v) {
    if (v == null || v === '' || (Array.isArray(v) && !v.length)) return '';
    if (def[3] === 'money') return money(v);
    if (def[0] === 'includes') return v.map(function (x) { return { flight: 'Voo', hotel: 'Hospedagem', transfer: 'Transfer', insurance: 'Seguro', tours: 'Passeios' }[x] || x; }).join(', ');
    return String(v);
  }

  // ------------------------------------------------------------ caixa de leitura em cada modal
  function mount(dialog, getKind) {
    var body = dialog.querySelector('.dialog-body'); if (!body) return null;
    var box = document.createElement('section');
    box.className = 'dbm-si';
    box.innerHTML =
      '<div class="dbm-si-drop" role="button" tabindex="0"><strong>📸 Preencher por print ou PDF</strong><span>Cole (<kbd>Ctrl</kbd>+<kbd>V</kbd>), arraste ou clique — pode ser vários de uma vez. Os arquivos não ficam salvos: só os dados que você aplicar.</span></div>' +
      '<input type="file" accept="image/*,application/pdf,.pdf" multiple hidden>' +
      '<div class="dbm-si-files" hidden></div><div class="dbm-si-bar" hidden><span></span></div><p class="dbm-si-status" role="status" aria-live="polite"></p><div class="dbm-si-review" hidden></div>';
    var intro = body.querySelector('.pkg-intro');
    if (intro) intro.after(box); else body.prepend(box);
    var st = { box: box, dialog: dialog, getKind: getKind, sources: [], busy: false,
      drop: box.querySelector('.dbm-si-drop'), input: box.querySelector('input[type=file]'), files: box.querySelector('.dbm-si-files'),
      bar: box.querySelector('.dbm-si-bar'), status: box.querySelector('.dbm-si-status'), review: box.querySelector('.dbm-si-review'), result: null };
    st.drop.addEventListener('click', function () { st.input.click(); });
    st.drop.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); st.input.click(); } });
    st.input.addEventListener('change', function () { if (st.input.files.length) handle(st, st.input.files); st.input.value = ''; });
    ['dragenter', 'dragover'].forEach(function (t) { st.drop.addEventListener(t, function (e) { e.preventDefault(); st.drop.classList.add('is-over'); }); });
    ['dragleave', 'drop'].forEach(function (t) { st.drop.addEventListener(t, function (e) { e.preventDefault(); st.drop.classList.remove('is-over'); }); });
    st.drop.addEventListener('drop', function (e) { if (e.dataTransfer && e.dataTransfer.files.length) handle(st, e.dataTransfer.files); });
    st.files.addEventListener('click', function (e) {
      var rm = e.target.closest('[data-rm]');
      if (rm) { st.sources.splice(Number(rm.dataset.rm), 1); reparse(st); }
      if (e.target.closest('[data-clear]')) { st.sources = []; reparse(st); }
    });
    // Ao abrir o modal de novo, começa do zero (nada do arquivo anterior fica guardado).
    new MutationObserver(function () { if (dialog.open) reset(st); }).observe(dialog, { attributes: true, attributeFilter: ['open'] });
    return st;
  }
  function reset(st) { st.sources = []; st.result = null; st.review.hidden = true; st.review.innerHTML = ''; st.files.hidden = true; st.files.innerHTML = ''; status(st, ''); progress(st, null); }
  function status(st, t, kind) { st.status.textContent = t || ''; st.status.dataset.kind = kind || ''; }
  function progress(st, p) { st.bar.hidden = p === null; if (p !== null) st.bar.firstElementChild.style.width = Math.max(3, Math.round(p * 100)) + '%'; }

  async function handle(st, fileList) {
    if (st.busy) return;
    st.busy = true; st.box.classList.add('is-busy'); progress(st, 0.03);
    try {
      var r = await window.DBMDocReader.read(fileList, { onStatus: function (t) { status(st, t); }, onProgress: function (p) { progress(st, p); } });
      r.items.forEach(function (x) { st.sources.push({ name: x.name === 'Print' || x.name === 'PDF' ? x.name + ' ' + (st.sources.length + 1) : x.name, text: x.text, pdf: x.pdf }); });
      progress(st, null);
      reparse(st);
      if (r.errors.length) status(st, (st.status.textContent ? st.status.textContent + ' ' : '') + '⚠️ ' + r.errors.join(' • '), 'warn');
    } catch (e) { progress(st, null); status(st, 'Erro ao ler: ' + (e && e.message ? e.message : e), 'error'); }
    finally { st.busy = false; st.box.classList.remove('is-busy'); }
  }

  function reparse(st) {
    st.files.hidden = !st.sources.length;
    st.files.innerHTML = st.sources.map(function (s, i) { return '<span class="dbm-si-chip">' + (s.pdf ? '📄 ' : '🖼️ ') + esc(s.name) + '<button type="button" data-rm="' + i + '" aria-label="Tirar">×</button></span>'; }).join('') +
      (st.sources.length ? '<button type="button" class="ghost-button tiny" data-clear>Limpar</button>' : '');
    if (!st.sources.length) { st.review.hidden = true; st.review.innerHTML = ''; status(st, ''); return; }
    var kind = st.getKind();
    var res = window.DBMServiceParser.parseMany(st.sources.map(function (s) { return s.text; }), { kind: kind, today: today() });
    st.result = res;
    var defs = kind === 'package' ? packageDefs() : serviceDefs(kind);
    var rows = defs.map(function (d) { return { def: d, value: shown(d, pick(res.fields, d[0])) }; });
    var found = rows.filter(function (r) { return r.value; }).length;
    status(st, found ? 'Encontrei ' + found + ' informação(ões) de ' + (KIND_LABEL[kind] || 'serviço') + '. Confira abaixo.' : 'Li o texto, mas não identifiquei os dados. Veja o texto lido abaixo.', found ? 'ok' : 'warn');
    st.review.innerHTML = '<div class="dbm-si-grid">' + rows.filter(function (r) { return r.value || ['name', 'start_date', 'end_date', 'price'].indexOf(r.def[0]) >= 0; }).map(function (r) {
      var d = r.def, type = d[3] === 'date' ? 'date' : (d[3] === 'time' ? 'time' : 'text'), ro = d[2] && d[2].charAt(0) === '@' && d[0] !== 'insurer' && d[0] !== 'plan' && d[0] !== 'insurance.insurer';
      var val = d[3] === 'date' || d[3] === 'time' ? (pick(res.fields, d[0]) || '') : r.value;
      return '<label class="dbm-si-field' + (r.value ? ' has-value' : '') + '"><span><input type="checkbox" data-use="' + esc(d[0]) + '"' + (r.value ? ' checked' : '') + '> ' + esc(d[1]) + '</span>' +
        '<input type="' + type + '" data-val="' + esc(d[0]) + '" value="' + esc(val) + '"' + (ro ? ' readonly' : '') + '></label>';
    }).join('') + '</div>' +
      '<details class="dbm-si-raw"><summary>Ver o texto lido (não é salvo)</summary><pre>' + esc(res.text) + '</pre></details>' +
      '<div class="dbm-si-actions"><button type="button" class="primary-button" data-apply>✅ Aplicar no formulário</button><button type="button" class="ghost-button" data-cancel>Descartar</button></div>';
    st.review.hidden = false;
    st.review.oninput = function (e) { var k = e.target.dataset && e.target.dataset.val; if (k) { var cb = st.review.querySelector('[data-use="' + k + '"]'); if (cb) cb.checked = !!e.target.value; } };
    st.review.querySelector('[data-cancel]').onclick = function () { reset(st); };
    st.review.querySelector('[data-apply]').onclick = function () { apply(st, kind, defs); };
  }

  // ------------------------------------------------------------ aplicar
  function fire(el) { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }
  function setField(id, value, type) {
    var el = $(id); if (!el || value === '' || value == null) return false;
    if (el.tagName === 'SELECT') {
      var opt = Array.prototype.find.call(el.options, function (o) { return o.value === String(value); });
      if (!opt) return false; el.value = opt.value;
    } else el.value = type === 'money' ? money(typeof value === 'number' ? value : parseBR(value)) : String(value);
    fire(el); if (type === 'money') el.dispatchEvent(new Event('blur'));
    el.classList.add('dbm-si-filled'); setTimeout(function () { el.classList.remove('dbm-si-filled'); }, 4000);
    return true;
  }
  function parseBR(v) { var t = String(v).replace(/[^\d,.-]/g, ''); if (t.indexOf(',') >= 0) t = t.replace(/\./g, '').replace(',', '.'); return Number(t) || 0; }
  function chooseInsurer(scope, otherId, name) {
    if (!name) return false;
    var cards = Array.prototype.slice.call(document.querySelectorAll(scope + ' .ins-card'));
    var hit = cards.find(function (c) { return c.dataset.insurer && c.dataset.insurer.toLowerCase() === name.toLowerCase(); });
    var other = cards.find(function (c) { return !c.dataset.insurer; });
    if (hit) { hit.click(); return true; }
    if (other) { other.click(); return setField(otherId, name); }
    return false;
  }

  function apply(st, kind, defs) {
    var res = st.result, n = 0;
    function chosen(key) {
      var cb = st.review.querySelector('[data-use="' + key + '"]'), inp = st.review.querySelector('[data-val="' + key + '"]');
      return cb && cb.checked && inp && inp.value.trim() ? inp.value.trim() : null;
    }
    if (kind === 'package') {
      var inc = chosen('includes') ? (res.fields.includes || []) : [];
      inc.forEach(function (v) { var cb = document.querySelector('#packageModal .pkg-inc[value="' + v + '"]'); if (cb && !cb.checked) { cb.checked = true; fire(cb); n++; } });
    }
    defs.forEach(function (d) {
      var key = d[0], target = d[2], v = chosen(key);
      if (v == null || !target || key === 'includes') return;
      if (target === '@amenities') {
        var list = res.fields.amenities || [], other = (res.fields.amenities_other || []).slice();
        if (res.fields.regime && other.indexOf(res.fields.regime) < 0 && !list.some(function (a) { return a.indexOf(res.fields.regime) >= 0; })) other.push(res.fields.regime);
        list.forEach(function (a) { var cb = Array.prototype.find.call(document.querySelectorAll('#serviceModal .svc-amenity'), function (c) { return c.value === a; }); if (cb && !cb.checked) { cb.checked = true; n++; } });
        var o = $('svc_amenities_other');
        if (o && other.length) { var cur = o.value.split(',').map(function (x) { return x.trim(); }).filter(Boolean); other.forEach(function (x) { if (cur.indexOf(x) < 0) cur.push(x); }); o.value = cur.join(', '); fire(o); n++; }
        return;
      }
      if (target === '@insurer') { if (chooseInsurer('#insurerPicker', 'svc_insurer_other', v)) n++; return; }
      if (target === '@pkg_insurer') { if (chooseInsurer('#packageModal .pkg-insurer', 'pkg_ins_other', v)) n++; return; }
      if (target === '@plan') { var ds = $('svc_description'); if (ds && ds.value.indexOf(v) < 0) { ds.value = (ds.value.trim() ? ds.value.trim() + '\n' : '') + 'Plano / cobertura: ' + v; fire(ds); n++; } return; }
      if (d[3] === 'number' && key === 'commission_pct') { if (setField(target, String(v).replace('.', ','))) n++; return; }
      if (setField(target, d[3] === 'money' ? parseBR(v) : v, d[3])) n++;
    });
    if (kind === 'insurance') { var dest = chosen('destination'); var ds2 = $('svc_description'); if (dest && ds2 && ds2.value.indexOf(dest) < 0) { ds2.value = (ds2.value.trim() ? ds2.value.trim() + '\n' : '') + 'Destino: ' + dest; fire(ds2); } }
    if (typeof window.updateStayDuration === 'function') window.updateStayDuration();
    if (typeof window.updateHotelStars === 'function') window.updateHotelStars();
    st.sources = []; st.files.hidden = true; st.files.innerHTML = ''; st.review.hidden = true; st.review.innerHTML = ''; st.result = null;
    status(st, n ? '✅ Preenchi ' + n + ' campo(s) — destacados em verde. Confira e clique em Salvar. O arquivo lido foi descartado.' : 'Nenhum campo foi preenchido.', n ? 'ok' : 'warn');
  }

  // ------------------------------------------------------------ montar e colar (Ctrl+V)
  var boxes = [];
  function init() {
    var svc = $('serviceModal'), pkg = $('packageModal');
    if (svc) { var a = mount(svc, function () { return ($('svc_key') || {}).value || 'additional'; }); if (a) boxes.push(a); }
    if (pkg) { var b = mount(pkg, function () { return 'package'; }); if (b) boxes.push(b); }
    document.addEventListener('paste', function (e) {
      var st = boxes.find(function (x) { return x.dialog.open; }); if (!st) return;
      var items = (e.clipboardData && e.clipboardData.items) || [];
      var files = Array.prototype.filter.call(items, function (it) { return it.kind === 'file' && (/^image\//.test(it.type) || it.type === 'application/pdf'); }).map(function (it) { return it.getAsFile(); });
      if (!files.length) return;
      e.preventDefault(); st.box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      handle(st, files);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
