/*
 * Bagagens da opção, proporcionais aos trechos que ela cobre:
 *   - Somente ida / Só ida / Trecho N .... 1 campo (bags_outbound)
 *   - Só volta ........................... 1 campo (bags_return)
 *   - Ida e volta ........................ 2 campos (bags_outbound + bags_return)
 *   - Todos os trechos (multitrecho) ..... 1 campo por trecho (bags_segment_1..N)
 * Mostra também o custo estimado (quantidade × valor por unidade).
 * O cálculo oficial continua no servidor.
 */
(function () {
  'use strict';
  var values = {};      // guarda o que foi digitado ao trocar de opção
  var lastKey = null;

  function $(id) { return document.getElementById(id); }
  function int(v) { return Math.max(0, Math.min(100, Math.floor(Number(v) || 0))); }
  function money(raw) {
    var t = String(raw || '').trim().replace(/\s|R\$/g, '');
    if (!t) return 0;
    if (t.indexOf(',') >= 0 && t.indexOf('.') >= 0) t = t.replace(/\./g, '').replace(',', '.');
    else t = t.replace(',', '.');
    var n = Number(t); return isFinite(n) && n > 0 ? n : 0;
  }
  function brl(n) { return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' }); }
  function route(seg) {
    if (!seg) return '';
    var o = String(seg.origin || '').trim().toUpperCase(), d = String(seg.destination || '').trim().toUpperCase();
    return (o || d) ? (o || '?') + ' → ' + (d || '?') : '';
  }
  function scopes() {
    try { return JSON.parse(($('routeScopesData') || {}).textContent || '[]') || []; } catch (e) { return []; }
  }
  function currentKey() {
    var input = $('scopeKeyInput');
    var active = document.querySelector('.calc-scope-card.active');
    return (input && input.value) || (active && active.dataset.scopeKey) || 'one_way';
  }

  function priceScope() {
    var r = document.querySelector('input[name="bag_price_scope"]:checked');
    return r ? r.value : 'all';
  }

  // "Só na ida": o valor vale apenas para o 1º trecho (ida). Os demais trechos
  // somem e vão zerados. Em "Só volta" não se aplica (a opção não tem ida).
  // "Só na volta": o valor vale apenas para o último trecho (volta). Em
  // "Só ida"/"Trecho N" não se aplica (a opção não tem volta).
  function hasReturn(key) { return key === 'round_trip' || key === 'multi_city' || key === 'return'; }
  function hasOutbound(key) { return key !== 'return'; }
  function effectiveScope(key) {
    var p = priceScope();
    if (p === 'outbound' && !hasOutbound(key)) return 'all';
    if (p === 'return' && !hasReturn(key)) return 'all';
    return p;
  }
  // Mostra só as escolhas que fazem sentido para a opção atual; se a escolhida
  // não se aplica, volta para "Todos os trechos".
  function syncScopeOptions(key) {
    var ok = { outbound: hasOutbound(key) && key !== 'one_way' && !/^segment_\d+$/.test(key), 'return': hasReturn(key) && key !== 'return' };
    Object.keys(ok).forEach(function (name) {
      var label = document.querySelector('[data-bag-scope-option="' + name + '"]');
      if (!label) return;
      label.hidden = !ok[name];
      var input = label.querySelector('input');
      if (input && input.checked && !ok[name]) {
        input.checked = false;
        var all = document.querySelector('input[name="bag_price_scope"][value="all"]');
        if (all) all.checked = true;
      }
    });
  }
  function legsFor(key) {
    var all = allLegsFor(key);
    var scope = effectiveScope(key);
    if (scope === 'outbound' && all.length > 1) {
      var first = all[0];
      first.sub = first.sub + ' • valor só na ida';
      return [first];
    }
    if (scope === 'return' && all.length > 1) {
      var last = all[all.length - 1];
      last.sub = last.sub + ' • valor só na volta';
      return [last];
    }
    return all;
  }

  function allLegsFor(key) {
    var scope = scopes().filter(function (s) { return s && s.key === key; })[0] || {};
    var segs = Array.isArray(scope.segments) ? scope.segments : [];
    if (key === 'round_trip') return [
      { name: 'bags_outbound', title: 'Bagagens na IDA', sub: route(segs[0]) || 'Somente no percurso de ida', icon: '🛫', short: 'na ida' },
      { name: 'bags_return', title: 'Bagagens na VOLTA', sub: route(segs[1]) || 'Somente no percurso de volta', icon: '🛬', short: 'na volta' },
    ];
    if (key === 'return') return [
      { name: 'bags_return', title: 'Bagagens na VOLTA', sub: route(segs[0]) || 'Somente no percurso de volta', icon: '🛬', short: 'na volta' },
    ];
    if (key === 'multi_city') {
      if (!segs.length) segs = [{}];
      return segs.map(function (seg, i) {
        return { name: 'bags_segment_' + (i + 1), title: 'Bagagens no TRECHO ' + (i + 1), sub: route(seg) || 'Somente neste trecho', icon: '✈️', short: 'no trecho ' + (i + 1), index: i };
      });
    }
    var m = /^segment_(\d+)$/.exec(key);
    if (m) return [{ name: 'bags_outbound', title: 'Bagagens no TRECHO ' + m[1], sub: route(segs[0]) || 'Somente neste trecho', icon: '✈️', short: 'no trecho ' + m[1] }];
    return [{ name: 'bags_outbound', title: 'Bagagens na IDA', sub: route(segs[0]) || 'Somente no percurso de ida', icon: '🛫', short: 'na ida' }];
  }

  function remember() {
    var box = $('dbmLegBaggageCards'); if (!box) return;
    box.querySelectorAll('input[type=number]').forEach(function (i) { values[String(lastKey || '').split(':')[0] + '|' + i.name] = i.value; values[i.name] = i.value; });
  }

  function initialValue(leg, key) {
    if (values[key + '|' + leg.name] !== undefined) return values[key + '|' + leg.name];
    if (leg.index !== undefined) {
      var saved = []; try { saved = JSON.parse(($('dbmSavedBagSegments') || {}).textContent || '[]'); } catch (e) { saved = []; }
      if (Array.isArray(saved) && saved[leg.index] !== undefined) return saved[leg.index];
      if (leg.index === 0 && values.bags_outbound !== undefined) return values.bags_outbound;
      return 0;
    }
    return values[leg.name] !== undefined ? values[leg.name] : 0;
  }

  function render() {
    var box = $('dbmLegBaggageCards'); if (!box) return;
    syncScopeOptions(currentKey());
    var key = currentKey() + ':' + effectiveScope(currentKey());
    if (key === lastKey && box.dataset.ready === '1') return update();
    remember();
    var scopeKey = currentKey();
    var legs = legsFor(scopeKey);
    box.replaceChildren();
    box.dataset.count = String(legs.length);
    box.style.gridTemplateColumns = legs.length === 1 ? 'minmax(0,1fr)' : '';
    legs.forEach(function (leg) {
      var label = document.createElement('label');
      label.className = 'dbm-leg-bag-card';
      label.innerHTML = '<span class="dbm-leg-bag-top"><span class="dbm-leg-bag-icon"></span><span><strong></strong><small></small></span></span>' +
        '<input type="number" min="0" max="100" step="1">';
      label.querySelector('.dbm-leg-bag-icon').textContent = leg.icon;
      label.querySelector('strong').textContent = leg.title;
      label.querySelector('small').textContent = leg.sub;
      var input = label.querySelector('input');
      input.name = leg.name;
      input.dataset.short = leg.short;
      input.setAttribute('aria-label', 'Quantidade de bagagens adicionais ' + leg.short);
      input.value = String(int(initialValue(leg, scopeKey)));
      box.appendChild(label);
    });
    // Sentido/trecho que não existe (ou não é cobrado) nesta opção vai zerado.
    var zero = ['bags_outbound', 'bags_return'];
    allLegsFor(scopeKey).forEach(function (l) { if (zero.indexOf(l.name) < 0) zero.push(l.name); });
    zero.forEach(function (name) {
      if (!legs.some(function (l) { return l.name === name; })) {
        var h = document.createElement('input'); h.type = 'hidden'; h.name = name; h.value = '0'; box.appendChild(h);
      }
    });
    var section = box.closest('.baggage-section');
    var off = !!(section && section.hidden);
    box.querySelectorAll('input').forEach(function (i) { i.disabled = off; });
    var note = $('dbmBagLegNote');
    var sc = effectiveScope(scopeKey), multi = allLegsFor(scopeKey).length > 1;
    if (note && multi && sc === 'return') note.textContent = 'Bagagem só na volta: a ida (e os trechos intermediários) vai sem bagagem adicional. Conexões não multiplicam bagagens.';
    else if (note && multi && sc === 'outbound') note.textContent = 'Bagagem só na ida: a volta (e os demais trechos) vai sem bagagem adicional. Conexões não multiplicam bagagens.';
    else if (note) note.textContent = legs.length > 2
      ? 'Informe as bagagens de cada trecho separadamente. Cada unidade é cobrada uma vez só, no trecho em que foi informada; conexões não multiplicam bagagens.'
      : legs.length === 1
        ? 'Esta opção tem um único trecho: informe aqui as bagagens adicionais dele. Conexões não multiplicam bagagens.'
        : 'Cada quantidade pertence apenas ao trecho escolhido. Conexões não multiplicam bagagens.';
    lastKey = key; box.dataset.ready = '1';
    update();
  }

  function update() {
    var box = $('dbmLegBaggageCards'), summary = $('dbmBagLegSummary'); if (!box || !summary) return;
    var inputs = Array.prototype.slice.call(box.querySelectorAll('input[type=number]'));
    var total = 0; var parts = [];
    inputs.forEach(function (i) { var n = int(i.value); total += n; parts.push('<strong>' + n + '</strong> ' + (i.dataset.short || '')); });
    var unitInput = document.querySelector('[data-bag-unit-price]');
    var unit = unitInput ? money(unitInput.value) : 0;
    var html = '🧳 ' + parts.join(' <span>+</span> ');
    if (inputs.length > 1) html += ' <span>=</span> <strong>' + total + '</strong> no total';
    else html += ' — bagagens adicionais';
    if (total > 0 && unit > 0) html += ' <span>•</span> <strong>' + brl(total * unit) + '</strong> <span>(' + total + ' × ' + brl(unit) + ')</span>';
    else if (total > 0 && !unit) html += ' <span>• informe o valor por unidade acima</span>';
    summary.innerHTML = html;
  }

  function init() {
    render();
    document.addEventListener('click', function (e) {
      if (e.target && e.target.closest && e.target.closest('.calc-scope-card')) setTimeout(render, 0);
    });
    var key = $('scopeKeyInput'); if (key) key.addEventListener('change', render);
    document.addEventListener('change', function (e) {
      if (e.target && e.target.name === 'bag_price_scope') render();
    });
    document.addEventListener('input', function (e) {
      var t = e.target; if (!t) return;
      if ((t.name && /^bags_/.test(t.name)) || t.hasAttribute('data-bag-unit-price')) update();
    });
    document.addEventListener('change', function (e) {
      var t = e.target; if (t && t.name && /^bags_/.test(t.name)) update();
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
