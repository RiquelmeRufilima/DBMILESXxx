/*
 * DBMILESX - Mensagens de venda (WhatsApp) no padrão ISI Viagens para
 * pacote, hospedagem, transporte, cruzeiro, experiência, seguro e adicionais.
 * Também acrescenta nos modais:
 *   - "💳 Pagamento": valor à vista/Pix, nº de parcelas e valor da parcela;
 *   - no voo do pacote: conexão da ida/volta e companhia da volta.
 */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var v = function (id) { var el = $(id); return el ? String(el.value || '').trim() : ''; };
  var money = function (n) { return typeof brMoney === 'function' ? brMoney(n) : 'R$ ' + Number(n || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  var pm = function (t) { return typeof parseMoney === 'function' ? parseMoney(t) : Number(String(t || '').replace(/[^\d,]/g, '').replace(',', '.')) || 0; };
  var map = function () { try { return typeof AIRPORT_MAP !== 'undefined' ? AIRPORT_MAP : {}; } catch (_) { return {}; } };
  var BRAND = ['⚠️ Valores sujeitos a alteração até a confirmação da reserva.', '', '✈️ *ISI VIAGENS*', '_Cuidando de cada detalhe da sua viagem._'];

  // ------------------------------------------------------------ formatação
  function ymd(d) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || '')); return m ? { y: m[1], m: m[2], d: m[3] } : null; }
  function dm(d) { var x = ymd(d); return x ? x.d + '/' + x.m : ''; }
  function dmy(d) { var x = ymd(d); return x ? x.d + '/' + x.m + '/' + x.y : ''; }
  function wd(d) { var x = ymd(d); if (!x) return ''; return ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'][new Date(Date.UTC(+x.y, +x.m - 1, +x.d)).getUTCDay()] + ', ' + dmy(d); }
  function period(a, b) {
    var x = ymd(a), y = ymd(b);
    if (x && y) {
      if (x.y === y.y && x.m === y.m) return x.d + ' a ' + y.d + '/' + y.m + '/' + y.y;
      if (x.y === y.y) return x.d + '/' + x.m + ' a ' + y.d + '/' + y.m + '/' + y.y;
      return dmy(a) + ' a ' + dmy(b);
    }
    return dmy(a) || dmy(b);
  }
  function days(a, b) { var x = Date.parse(a), y = Date.parse(b); return isFinite(x) && isFinite(y) && y > x ? Math.round((y - x) / 86400000) : 0; }
  function hh(t) { var m = /^(\d{1,2}):(\d{2})/.exec(String(t || '')); return m ? (m[1].length < 2 ? '0' : '') + m[1] + 'h' + m[2] : ''; }
  function clock(t) {
    var m = /^(\d{1,2}):(\d{2})/.exec(String(t || '')); if (!m) return '🕐';
    var h = (+m[1]) % 12 || 12, half = +m[2] >= 30;
    return String.fromCodePoint((half ? 0x1F55C : 0x1F550) + h - 1);
  }
  function place(code) { var c = String(code || '').toUpperCase().trim(); if (!/^[A-Z]{3}$/.test(c)) return code || ''; var city = (map()[c] || '').split('/')[0].trim(); return city ? city + ' (' + c + ')' : c; }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  function people(n) { return n ? plural(n, 'adulto', 'adultos') : ''; }
  function starsOf(n) { n = Number(n || 0); return n >= 1 && n <= 5 ? ' ' + '⭐'.repeat(n) : ''; }
  function up(t) { return String(t || '').toLocaleUpperCase('pt-BR'); }
  function paxCount(s) { var g = Number(s && s.guests || 0); if (g) return g; try { return Array.isArray(passengers) ? passengers.length : 0; } catch (_) { return 0; } }
  function hasBreakfast(t) { return /caf[eé]\s+da\s+manh[aã]|breakfast|desayuno/i.test(t || ''); }
  function regimeLine(t) {
    if (!t) return '';
    if (/all[\s-]?inclusive|tudo\s+inclu/i.test(t)) return '🍹 Regime all inclusive';
    if (/pens[aã]o\s+completa/i.test(t)) return '🍽️ Pensão completa';
    if (/meia[\s-]pens[aã]o/i.test(t)) return '🍽️ Meia pensão';
    if (hasBreakfast(t)) return '☕ Café da manhã incluso';
    return '';
  }
  function roomText(t) { return String(t || '').replace(/\s*[—–-]?\s*(caf[eé]\s+da\s+manh[aã](\s+inclu[ií]do)?|all[\s-]?inclusive|meia[\s-]pens[aã]o|pens[aã]o\s+completa)\s*/ig, ' ').replace(/^[\s—–-]+|[\s—–-]+$/g, '').trim(); }
  function joinList(a) { a = a.filter(Boolean); return a.length <= 1 ? (a[0] || '') : a.slice(0, -1).join(', ') + ' e ' + a[a.length - 1]; }

  // ------------------------------------------------------------ blocos comuns
  function investment(lines, total, pay, note) {
    pay = pay || {};
    var pct = Number(pay.pix_pct || 0), cash = Number(pay.cash || 0), n = Number(pay.installments || 0), inst = Number(pay.installment_value || 0);
    if (!cash && pct && total) cash = Math.round(total * (1 - pct / 100) * 100) / 100;
    if (!total && !cash) return;
    var base = total || cash;
    if (n > 1 && !inst) inst = Math.round(base / n * 100) / 100;
    lines.push('', '💰 *INVESTIMENTO TOTAL*', '');
    if (cash && total && cash < total - 0.009) {
      var off = pct || Math.round((1 - cash / total) * 10000) / 100;
      lines.push('💵 Valor TOTAL no Pix: *' + money(cash) + '*' + (off ? ' (' + String(off).replace('.', ',') + '% de desconto)' : ''));
      if (n > 1) lines.push('ou 💳 ' + n + 'x de ' + money(inst) + ' no cartão (total ' + money(total) + ')');
      else lines.push('ou 💳 ' + money(total) + ' no cartão');
    } else {
      lines.push('💵 Valor TOTAL: *' + money(base) + '*');
      if (n > 1) lines.push('ou 💳 ' + n + 'x de ' + money(inst) + ' no cartão');
    }
    if (note) lines.push('', '✅ ' + note);
  }
  function linkBlock(lines, link) { if (link) lines.push('', '🔗 Confira os detalhes da cotação:', link); }
  function finish(lines, s) {
    var extra = String(s.description || '').split('\n').map(function (x) { return x.trim(); }).filter(function (x) { return x && !/^Inclu[ií]do no pacote/i.test(x); });
    if (extra.length) lines.push('', '📝 ' + extra.join('\n📝 '));
    linkBlock(lines, s.link);
    lines.push('');
    return lines.concat(BRAND).join('\n');
  }
  function price(s) { return Number(s.sale_value || 0) || Number(s.value || 0); }

  // ------------------------------------------------------------ PACOTE
  function flightLeg(kind, date, airline, from, to, dep, arr, stops, number) {
    var out = [(kind === 'ida' ? '🛫 Ida' : '🛬 Volta') + (date ? ' – ' + dm(date) : '') + (airline ? ' | ' + airline : '')];
    if (from || to) out.push(place(from) + ' → ' + place(to));
    var t = [dep && arr ? hh(dep) + ' → ' + hh(arr) : hh(dep || arr), stops || '', number ? 'Voo ' + number : ''].filter(Boolean);
    if (t.length) out.push(clock(dep || arr) + ' ' + t.join(' | '));
    return out;
  }
  function packageMessage(p) {
    var c = p.components || {}, fl = c.flight || {}, h = c.hotel || {}, inc = Array.isArray(p.includes) ? p.includes : [];
    var dest = p.destination || String(p.name || '').replace(/^pacote\s+(de\s+viagem\s+)?(para\s+|-\s*)?/i, '') || (fl.destination ? place(fl.destination).replace(/\s*\(.*$/, '') : '');
    var pax = paxCount(p);
    var hasFlight = inc.indexOf('flight') >= 0 && (fl.origin || fl.out_date);
    var hasHotel = inc.indexOf('hotel') >= 0 && (h.name || h.checkin);
    var nights = hasHotel ? days(h.checkin || p.start_date, h.checkout || p.end_date) : 0;
    var L = [(hasFlight ? '✈️' : '🌴') + ' *PACOTE DE VIAGEM' + (dest ? ' – ' + up(dest) : '') + '* 🌴☀️', ''];
    var per = period(p.start_date || fl.out_date || h.checkin, p.end_date || fl.back_date || h.checkout);
    if (per) L.push('📅 Período: ' + per);
    if (pax) L.push('👥 Passageiros: ' + people(pax));
    if (nights) L.push('🌙 Hospedagem: ' + plural(nights, 'noite', 'noites'));
    if (hasFlight) {
      L.push('', '✈️ *PASSAGENS AÉREAS*', '');
      L.push.apply(L, flightLeg('ida', fl.out_date, fl.airline, fl.origin, fl.destination, fl.out_time, fl.out_arrival, fl.out_stops, fl.out_number));
      if (fl.back_date) { L.push(''); L.push.apply(L, flightLeg('volta', fl.back_date, fl.back_airline || fl.airline, fl.destination, fl.origin, fl.back_time, fl.back_arrival, fl.back_stops, fl.back_number)); }
    }
    if (hasHotel) {
      L.push('', '🏨 *HOSPEDAGEM*', '', '🏡 ' + (h.name || 'Hospedagem') + starsOf(h.stars));
      if (h.address) L.push('📍 ' + h.address);
      var rooms = Number(h.rooms || 0), room = roomText(h.type);
      if (room || rooms > 1) L.push('🛏️ ' + [rooms > 1 ? plural(rooms, 'quarto', 'quartos') : '', room].filter(Boolean).join(' – '));
      if (pax) L.push('👥 Hospedagem para ' + people(pax));
      var rg = regimeLine(h.type); if (rg) L.push(rg);
      if (nights) L.push('🌙 ' + plural(nights, 'noite', 'noites') + ' de hospedagem');
    }
    if (inc.indexOf('transfer') >= 0) { var tr = c.transfer || {}; L.push('', '🚐 *TRASLADO*', '', '🚐 ' + (tr.name || 'Transfer aeroporto ⇄ hotel')); if (tr.details) L.push('ℹ️ ' + tr.details); }
    if (inc.indexOf('insurance') >= 0) { var ins = c.insurance || {}; L.push('', '🛡️ *SEGURO VIAGEM*', '', '🛡️ ' + [ins.insurer || 'Seguro viagem', ins.plan].filter(Boolean).join(' – ')); }
    if (inc.indexOf('tours') >= 0) {
      var tl = String((c.tours || {}).list || '').split(',').map(function (x) { return x.trim(); }).filter(Boolean);
      L.push('', '🎟️ *PASSEIOS*', ''); (tl.length ? tl : ['Passeios inclusos no pacote']).forEach(function (t) { L.push('🎟️ ' + t); });
    }
    var what = [
      hasFlight ? (fl.back_date ? 'passagens aéreas de ida e volta' : 'passagem aérea') : '',
      hasHotel ? 'hospedagem' + (regimeLine(h.type) ? ' com ' + regimeLine(h.type).replace(/^\S+\s+/, '').replace(/\s+incluso$/i, '').toLowerCase() : '') : '',
      inc.indexOf('transfer') >= 0 ? 'traslados' : '', inc.indexOf('insurance') >= 0 ? 'seguro viagem' : '', inc.indexOf('tours') >= 0 ? 'passeios' : ''
    ];
    var note = 'Valor total' + (pax ? ' para ' + people(pax) : '') + (joinList(what) ? ', incluindo ' + joinList(what) : '') + '.';
    investment(L, price(p), p.payment, note);
    return finish(L, p);
  }

  // ------------------------------------------------------------ SERVIÇOS
  var TITLES = { hotel: ['🏨', 'HOSPEDAGEM'], transport: ['🚐', 'TRANSPORTE'], cruise: ['🚢', 'CRUZEIRO'], experiences: ['🎟️', 'EXPERIÊNCIA'], insurance: ['🛡️', 'SEGURO VIAGEM'], additional: ['⭐', 'SERVIÇO'] };
  function when(d, t, prefix) { return d ? (prefix || '') + wd(d) + (t ? ' às ' + hh(t) : '') : ''; }
  function serviceMessage(key, s) {
    var T = TITLES[key] || TITLES.additional, pax = paxCount(s), L = [], total = price(s), note = '';
    var name = s.name || (typeof serviceLabels !== 'undefined' && serviceLabels[key]) || 'Serviço';
    if (key === 'hotel') {
      var nights = Number(s.nights || 0) || days(s.start_date, s.end_date);
      L.push(T[0] + ' *' + T[1] + ' – ' + up(name) + '*', '');
      if (s.start_date || s.end_date) L.push('📅 Período: ' + period(s.start_date, s.end_date));
      if (pax) L.push('👥 Hóspedes: ' + people(pax));
      if (nights) L.push('🌙 Estadia: ' + plural(nights, 'noite', 'noites'));
      L.push('', '🏨 *HOSPEDAGEM*', '', '🏡 ' + name + starsOf(s.stars));
      if (s.address) L.push('📍 ' + s.address);
      if (s.start_date) L.push('🛎️ Check-in: ' + wd(s.start_date) + (s.start_time ? ' a partir das ' + hh(s.start_time) : ''));
      if (s.end_date) L.push('🧳 Check-out: ' + wd(s.end_date) + (s.end_time ? ' até as ' + hh(s.end_time) : ''));
      var rooms = Number(s.rooms || 0), room = roomText(s.type);
      if (room || rooms) L.push('🛏️ ' + [rooms ? plural(rooms, 'quarto', 'quartos') : '', room].filter(Boolean).join(' – '));
      var am = (Array.isArray(s.amenities) ? s.amenities : []).filter(Boolean);
      var rg = regimeLine(s.type + ' ' + am.join(' '));
      if (rg && !am.some(function (a) { return hasBreakfast(a) && /☕/.test(a); })) L.push(rg);
      if (am.length) { L.push('', '✨ *COMODIDADES*', ''); am.forEach(function (a) { L.push(/^\p{Extended_Pictographic}/u.test(a) ? a : '✔️ ' + a); }); }
      note = 'Valor total da hospedagem' + (pax ? ' para ' + people(pax) : '') + (nights ? ' (' + plural(nights, 'noite', 'noites') + ')' : '') + '.';
    } else if (key === 'transport') {
      L.push(T[0] + ' *' + T[1] + ' – ' + up(name) + '*', '');
      if (s.origin || s.destination) L.push('📍 ' + (s.origin || '?') + ' → ' + (s.destination || '?'));
      if (s.start_date) L.push(when(s.start_date, s.start_time, '📅 Saída / retirada: '));
      if (s.end_date) L.push(when(s.end_date, s.end_time, '📅 Retorno / devolução: '));
      if (s.type) L.push('🚗 Veículo / tipo: ' + s.type);
      if (pax) L.push('👥 Passageiros: ' + people(pax));
      note = 'Valor total do transporte' + (pax ? ' para ' + people(pax) : '') + '.';
    } else if (key === 'cruise') {
      var cn = Number(s.nights || 0) || days(s.start_date, s.end_date);
      L.push(T[0] + ' *' + T[1] + ' – ' + up(name) + '* 🌊', '');
      if (s.start_date || s.end_date) L.push('📅 Período: ' + period(s.start_date, s.end_date));
      if (cn) L.push('🌙 Duração: ' + plural(cn, 'noite', 'noites'));
      if (pax) L.push('👥 Passageiros: ' + people(pax));
      L.push('', '🚢 *ROTEIRO*', '');
      if (s.origin || s.start_date) L.push('⚓ Embarque: ' + [s.origin, when(s.start_date, s.start_time)].filter(Boolean).join(' – '));
      if (s.destination || s.end_date) L.push('⚓ Desembarque: ' + [s.destination, when(s.end_date, s.end_time)].filter(Boolean).join(' – '));
      if (s.type) L.push('🛏️ Cabine: ' + s.type);
      note = 'Valor total do cruzeiro' + (pax ? ' para ' + people(pax) : '') + '.';
    } else if (key === 'experiences') {
      L.push(T[0] + ' *' + T[1] + ' – ' + up(name) + '*', '');
      var local = s.address || s.destination || s.origin; if (local) L.push('📍 ' + local);
      if (s.start_date) L.push(when(s.start_date, s.start_time, '📅 '));
      if (s.end_date && s.end_date !== s.start_date) L.push(when(s.end_date, s.end_time, '🏁 Até: ')); else if (s.end_time) L.push('🏁 Término: ' + hh(s.end_time));
      if (s.type) L.push('🎫 Tipo: ' + s.type);
      if (pax) L.push('👥 Participantes: ' + people(pax));
      note = 'Valor total da experiência' + (pax ? ' para ' + people(pax) : '') + '.';
    } else if (key === 'insurance') {
      var d = days(s.start_date, s.end_date) + (s.start_date && s.end_date ? 1 : 0);
      L.push(T[0] + ' *' + T[1] + (s.insurer ? ' – ' + up(s.insurer) : '') + '*', '');
      if (s.start_date || s.end_date) L.push('📅 Cobertura: ' + period(s.start_date, s.end_date) + (d ? ' (' + plural(d, 'dia', 'dias') + ')' : ''));
      if (s.destination) L.push('🌍 Destino: ' + s.destination);
      if (pax) L.push('👥 Segurados: ' + people(pax));
      L.push('', '🛡️ *PROTEÇÃO*', '', '🛡️ ' + [s.insurer && name.indexOf(s.insurer) < 0 ? s.insurer : '', name].filter(Boolean).join(' – '));
      if (s.type) L.push('📋 Plano / cobertura: ' + s.type);
      note = 'Valor total do seguro' + (pax ? ' para ' + people(pax) : '') + '.';
    } else {
      L.push(T[0] + ' *' + up(name) + '*', '');
      if (s.origin || s.destination) L.push('📍 ' + [s.origin, s.destination].filter(Boolean).join(' → '));
      if (s.address) L.push('📍 ' + s.address);
      if (s.start_date || s.end_date) L.push('📅 ' + (s.end_date && s.end_date !== s.start_date ? period(s.start_date, s.end_date) : when(s.start_date, s.start_time)));
      if (s.type) L.push('ℹ️ ' + s.type);
      if (pax) L.push('👥 ' + people(pax));
      note = 'Valor total do serviço' + (pax ? ' para ' + people(pax) : '') + '.';
    }
    if (s.package_ref) { L.push('', '✅ Incluído no pacote.'); return finish(L, s); }
    investment(L, total, s.payment, note);
    return finish(L, s);
  }
  function salesMessage(key, s) { s = s || {}; return key === 'package' ? packageMessage(s) : serviceMessage(key, s); }
  window.serviceSalesMessage = salesMessage;
  window.DBMSalesMessage = { build: salesMessage, _: { period: period, clock: clock, place: place } };

  // ------------------------------------------------------------ campos extras nos modais
  // Valor de venda do item que está aberto (quadro de comissão ou campo "Valor de venda")
  function saleOf(prefix) {
    if (prefix === 'pkg') return pm(v('pkg_cm_sale'));
    var wrap = $('svcCommissionWrap');
    if (wrap && !wrap.hidden && pm(v('svc_cm_sale'))) return pm(v('svc_cm_sale'));
    return pm(v('svc_sale_value')) || pm(v('svc_value'));
  }
  function pctTxt(n) { return n ? String(Math.round(n * 100) / 100).replace('.', ',') : ''; }
  function payBox(prefix) {
    var sec = document.createElement('div');
    sec.className = 'dbm-pay'; sec.dataset.pay = prefix;
    sec.innerHTML = '<div class="dbm-pay-head"><b>💳 Pagamento do cliente</b><span>aparece na mensagem · valor de venda: <strong data-pay-sale>R$ 0,00</strong></span></div>' +
      '<div class="dbm-pay-grid">' +
      '<label>% desconto no Pix<input id="' + prefix + '_pay_pct" inputmode="decimal" placeholder="Ex.: 3"></label>' +
      '<label>Valor no Pix / à vista<input id="' + prefix + '_pay_cash" inputmode="decimal" placeholder="Vazio = sem desconto"></label>' +
      '<label>Parcelas no cartão<input id="' + prefix + '_pay_n" type="number" min="1" max="24" placeholder="Ex.: 10"></label>' +
      '<label>Valor da parcela<input id="' + prefix + '_pay_inst" inputmode="decimal" placeholder="Automático"></label></div>' +
      '<p class="dbm-pay-preview" data-pay-preview></p>';
    var q = function (k) { return sec.querySelector('#' + prefix + '_pay_' + k); };
    var autoInst = true;
    function refresh(from) {
      var sale = saleOf(prefix), pct = Number(String(q('pct').value).replace(',', '.')) || 0, n = Number(q('n').value || 0);
      sec.querySelector('[data-pay-sale]').textContent = money(sale);
      if (from === 'pct') q('cash').value = sale && pct ? money(Math.round(sale * (1 - pct / 100) * 100) / 100) : '';
      if (from === 'cash') { var c = pm(q('cash').value); q('pct').value = sale && c && c < sale ? pctTxt((1 - c / sale) * 100) : ''; }
      if (from === 'inst') autoInst = !q('inst').value.trim();
      if (autoInst || from === 'sale' || from === 'n') { if (autoInst) q('inst').value = sale && n > 1 ? money(Math.round(sale / n * 100) / 100) : ''; }
      if (from === 'sale' && pct) q('cash').value = sale ? money(Math.round(sale * (1 - pct / 100) * 100) / 100) : '';
      var cash = pm(q('cash').value), inst = pm(q('inst').value), parts = [];
      if (cash) parts.push('Pix: ' + money(cash) + (pct ? ' (' + pctTxt(pct) + '% off)' : ''));
      if (n > 1) parts.push('Cartão: ' + n + 'x de ' + money(inst || (sale / n)));
      sec.querySelector('[data-pay-preview]').textContent = parts.length ? '→ ' + parts.join('  •  ') : '';
    }
    q('pct').addEventListener('input', function () { refresh('pct'); });
    q('cash').addEventListener('input', function () { refresh('cash'); });
    q('n').addEventListener('input', function () { refresh('n'); });
    q('inst').addEventListener('input', function () { refresh('inst'); });
    ['cash', 'inst'].forEach(function (k) { q(k).addEventListener('blur', function () { if (q(k).value.trim()) q(k).value = money(pm(q(k).value)); }); });
    sec.refresh = function () { refresh('sale'); };
    sec.setAuto = function (on) { autoInst = on; };
    return sec;
  }
  function readPay(prefix) {
    var p = { pix_pct: Number(v(prefix + '_pay_pct').replace(',', '.')) || 0, cash: pm(v(prefix + '_pay_cash')) || 0, installments: Number(v(prefix + '_pay_n') || 0) || 0, installment_value: pm(v(prefix + '_pay_inst')) || 0 };
    return p.cash || p.installments || p.pix_pct ? p : null;
  }
  function fillPay(prefix, p) {
    p = p || {};
    [['_pay_pct', p.pix_pct ? pctTxt(p.pix_pct) : ''], ['_pay_cash', p.cash ? money(p.cash) : ''], ['_pay_n', p.installments || ''], ['_pay_inst', p.installment_value ? money(p.installment_value) : '']].forEach(function (x) { var el = $(prefix + x[0]); if (el) el.value = x[1]; });
    var box = document.querySelector('[data-pay="' + prefix + '"]');
    if (box) { box.setAuto(!p.installment_value); box.refresh(); }
  }
  function flightExtras() {
    var grid = document.createElement('div');
    grid.className = 'form-grid cols-3 dbm-pkg-conn';
    grid.innerHTML = '<label>Conexão na ida<input id="pkg_fl_out_stops" placeholder="Ex.: Voo direto / 1 conexão - GRU"></label>' +
      '<label>Conexão na volta<input id="pkg_fl_back_stops" placeholder="Ex.: 1 conexão - REC"></label>' +
      '<label>Companhia da volta<input id="pkg_fl_back_airline" list="airlineSuggestions" placeholder="Se for diferente da ida"></label>';
    return grid;
  }

  function init() {
    var pkg = $('packageModal'), svc = $('serviceModal');
    var watchSale = function (prefix, ids) { ids.forEach(function (id) { var el = $(id); if (el) el.addEventListener('input', function () { var b = document.querySelector('[data-pay="' + prefix + '"]'); if (b) b.refresh(); }); }); };
    if (pkg && !$('pkg_pay_cash')) {
      var cmPkg = pkg.querySelector('[data-commission-box="pkg"]');
      if (cmPkg) cmPkg.appendChild(payBox('pkg')); else (pkg.querySelector('.dialog-body') || pkg).appendChild(payBox('pkg'));
      watchSale('pkg', ['pkg_cm_sale']);
      var back = $('pkg_fl_back_arrival'); var row = back && back.closest('.form-grid');
      if (row) row.after(flightExtras());
    }
    var svcPay = null;
    if (svc && !$('svc_pay_cash')) { svcPay = payBox('svc'); (svc.querySelector('.dialog-body') || svc).appendChild(svcPay); watchSale('svc', ['svc_cm_sale', 'svc_sale_value', 'svc_value']); }
    // No serviço: dentro do quadro de comissão (hospedagem) ou logo abaixo do "Valor de venda" (demais)
    function placeSvcPay() {
      if (!svcPay) return;
      var wrap = $('svcCommissionWrap'), cm = wrap && wrap.querySelector('[data-commission-box="svc"]');
      if (wrap && !wrap.hidden && cm) cm.appendChild(svcPay);
      else { var sv = $('svc_sale_value'), row = sv && sv.closest('.form-grid'); if (row) row.after(svcPay); }
    }

    // abrir/salvar PACOTE
    var lastPkg = null;
    if (typeof window.openPackageModal === 'function') {
      var openPkg = window.openPackageModal;
      window.openPackageModal = function (index) {
        lastPkg = index == null ? null : index;
        var r = openPkg.apply(this, arguments);
        var p = index != null && Array.isArray(services.package) ? (services.package[index] || {}) : {};
        var fl = (p.components || {}).flight || {};
        setTimeout(function () { fillPay('pkg', p.payment); }, 0);
        [['pkg_fl_out_stops', fl.out_stops], ['pkg_fl_back_stops', fl.back_stops], ['pkg_fl_back_airline', fl.back_airline]].forEach(function (x) { var el = $(x[0]); if (el) el.value = x[1] || ''; });
        return r;
      };
    }
    if (typeof window.savePackageFromModal === 'function') {
      var savePkg = window.savePackageFromModal;
      window.savePackageFromModal = function () {
        var pay = readPay('pkg'), extra = { out_stops: v('pkg_fl_out_stops'), back_stops: v('pkg_fl_back_stops'), back_airline: v('pkg_fl_back_airline') };
        var before = Array.isArray(services.package) ? services.package.length : 0;
        var r = savePkg.apply(this, arguments);
        if (pkg && pkg.open) return r; // não salvou (faltou campo)
        var list = services.package || [];
        var p = lastPkg != null ? list[lastPkg] : (list.length > before ? list[list.length - 1] : null);
        if (p) {
          if (pay) p.payment = pay; else delete p.payment;
          p.components = p.components || {}; p.components.flight = Object.assign(p.components.flight || {}, extra);
          // conexão também nos voos do itinerário criados pelo pacote
          try { (flights || []).forEach(function (f) { if (f.package_ref === p.id) { var st = f.kind === 'volta' ? extra.back_stops : extra.out_stops; if (st) f.connections = /direto/i.test(st) ? 'Direto' : (/(\d)/.exec(st) ? (/(\d)/.exec(st)[1] === '1' ? '1 Parada' : /(\d)/.exec(st)[1] + ' Paradas') : f.connections); if (f.kind === 'volta' && extra.back_airline) f.airline = extra.back_airline; } }); } catch (_) {}
          if (typeof renderAll === 'function') renderAll();
        }
        lastPkg = null;
        return r;
      };
    }
    // abrir/salvar SERVIÇO
    if (typeof window.openServiceModal === 'function') {
      var openSvc = window.openServiceModal;
      window.openServiceModal = function (key, index) {
        var r = openSvc.apply(this, arguments);
        var s = index != null && services[key] ? (services[key][index] || {}) : {};
        placeSvcPay(); fillPay('svc', s.payment);
        return r;
      };
    }
    var prevHook = window.dbmServiceModalSave;
    window.dbmServiceModalSave = function (key, s, prev) {
      var r = typeof prevHook === 'function' ? prevHook(key, s, prev) : undefined;
      if (r === false) return false;
      var pay = readPay('svc'); if (pay) s.payment = pay; else delete s.payment;
      return r;
    };
    if (typeof renderAll === 'function') try { renderAll(); } catch (_) {}
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
