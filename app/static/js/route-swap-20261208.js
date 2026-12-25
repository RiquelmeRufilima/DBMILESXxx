/*
 * Botão ⇄ para trocar Origem e Destino (TROCAR_TRECHO_20261208).
 * Aparece entre os campos de origem e destino de qualquer formulário de rota:
 *   - Dados da cotação / subcotação (name="origin" / name="destination")
 *   - Linhas do multitrecho (.segment-row)
 *   - Voos e conexões das cotações aceitas (#f_origin, data-k="origin" ...)
 * Lado a lado o botão fica no meio dos dois campos; empilhados (celular), ele
 * fica entre eles, à direita, girado na vertical.
 */
(function () {
  'use strict';
  var ICON = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 7h12l-4-4"/><path d="M17 17H5l4 4"/></svg>';
  var pairs = [];

  function visible(el) { return !!(el && !el.disabled && el.type !== 'hidden' && el.offsetParent !== null && el.getClientRects().length); }

  function counterpart(origin) {
    // Linha de multitrecho: 1º input = origem, 2º = destino.
    var row = origin.closest('.segment-row');
    if (row) { var ins = row.querySelectorAll('input'); return ins[0] === origin ? ins[1] : null; }
    var name = origin.getAttribute('name'), id = origin.id, k = origin.getAttribute('data-k');
    var sel = name === 'origin' ? 'input[name="destination"]'
      : (id && /origin$/.test(id)) ? '#' + CSS.escape(id.replace(/origin$/, 'destination'))
      : k === 'origin' ? 'input[data-k="destination"]' : null;
    if (!sel) return null;
    if (sel.charAt(0) === '#') return document.querySelector(sel);
    // O destino mais próximo: sobe alguns níveis até achar exatamente um.
    var node = origin.parentElement;
    for (var i = 0; node && i < 5; i++, node = node.parentElement) {
      var found = node.querySelectorAll(sel);
      if (found.length === 1) return found[0];
      if (found.length > 1) return null;
    }
    return null;
  }

  function refreshField(input) {
    if (input.classList.contains('multi-iata-input') && typeof window.validateMultiAirportInput === 'function') window.validateMultiAirportInput(input, false);
    else if (input.classList.contains('iata-search') && typeof window.validateAirportInput === 'function') window.validateAirportInput(input, false);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function swap(pair) {
    var a = pair.origin, b = pair.destination;
    var va = a.value, vb = b.value;
    a.value = vb; b.value = va;
    refreshField(a); refreshField(b);
    // A busca de aeroportos abre a lista ao receber "input": fecha logo depois.
    setTimeout(function () {
      [a, b].forEach(function (el) { var w = el.closest('.iata-search-wrapper'); var box = w && w.querySelector('.airport-search-results'); if (box) box.hidden = true; });
    }, 160);
    pair.button.classList.remove('is-spinning'); void pair.button.offsetWidth; pair.button.classList.add('is-spinning');
  }

  function host(a, b) {
    var n = a.parentElement;
    while (n && !n.contains(b)) n = n.parentElement;
    return n;
  }

  function place(pair) {
    var a = pair.origin, b = pair.destination, btn = pair.button;
    if (!document.contains(a) || !document.contains(b)) { btn.remove(); return false; }
    if (!visible(a) || !visible(b)) { btn.hidden = true; return true; }
    btn.hidden = false;
    var h = pair.host.getBoundingClientRect(), r1 = a.getBoundingClientRect(), r2 = b.getBoundingClientRect();
    var size = btn.offsetWidth || 34;
    var sameRow = Math.abs(r1.top - r2.top) < r1.height / 2;
    var x, y;
    if (sameRow) {
      x = (r1.right + r2.left) / 2 - size / 2;
      y = r1.top + r1.height / 2 - size / 2;
    } else {
      // Empilhados: à direita, na linha do rótulo "Destino" (espaço livre).
      x = r2.right - size - 4;
      y = r2.top - size - 3;
    }
    btn.classList.toggle('is-vertical', !sameRow);
    a.classList.toggle('dbm-swap-pad-right', sameRow);
    b.classList.toggle('dbm-swap-pad-left', sameRow);
    btn.style.left = Math.round(x - h.left + pair.host.scrollLeft) + 'px';
    btn.style.top = Math.round(y - h.top + pair.host.scrollTop) + 'px';
    return true;
  }

  function attach(origin) {
    if (!origin || origin.dataset.routeSwapReady === '1') return;
    var dest = counterpart(origin);
    if (!dest || dest === origin) return;
    origin.dataset.routeSwapReady = '1';
    var hostEl = host(origin, dest); if (!hostEl) return;
    if (getComputedStyle(hostEl).position === 'static') hostEl.style.position = 'relative';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dbm-route-swap';
    btn.title = 'Trocar origem e destino';
    btn.setAttribute('aria-label', 'Trocar origem e destino');
    btn.innerHTML = ICON;
    hostEl.appendChild(btn);
    var pair = { origin: origin, destination: dest, button: btn, host: hostEl };
    btn.addEventListener('click', function (e) { e.preventDefault(); swap(pair); });
    pairs.push(pair);
    place(pair);
  }

  function scan(root) {
    (root || document).querySelectorAll('input[name="origin"], input[id$="origin"], input[data-k="origin"], .segment-row input:first-of-type').forEach(function (el) {
      if (el.closest('.segment-row') && el !== el.closest('.segment-row').querySelector('input')) return;
      if (el.type === 'hidden' || el.closest('form[action*="/requests/"]')) return;
      // Campo de serviço (hotel/transfer) usa origem/retirada: também ganha o botão.
      attach(el);
    });
  }

  var raf = 0;
  function placeAll() {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(function () { pairs = pairs.filter(place); });
  }

  function init() {
    if (!window.CSS || !CSS.escape) return;
    var style = document.createElement('style');
    style.textContent = '.dbm-route-swap{position:absolute;z-index:6;width:34px;height:34px;display:grid;place-items:center;padding:0;border-radius:50%;border:1.5px solid var(--cyan,#22d3ee);background:var(--panel,#0b1a2b);color:var(--cyan,#22d3ee);cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.25);transition:transform .25s,background .2s,color .2s}' +
      '.dbm-route-swap:hover,.dbm-route-swap:focus-visible{background:var(--cyan,#22d3ee);color:#04202a;outline:none}' +
      '.dbm-route-swap.is-vertical svg{transform:rotate(90deg)}' +
      '.dbm-route-swap.is-spinning{animation:dbmRouteSwapSpin .35s ease}' +
      '@keyframes dbmRouteSwapSpin{from{transform:rotate(0)}to{transform:rotate(180deg)}}' +
      'html[data-theme="light"] .dbm-route-swap{background:#fff}' +
      'input.dbm-swap-pad-right{padding-right:24px!important}input.dbm-swap-pad-left{padding-left:24px!important}';
    document.head.appendChild(style);
    scan(document);
    window.addEventListener('resize', placeAll);
    document.addEventListener('change', placeAll, true);
    document.addEventListener('click', function () { setTimeout(placeAll, 30); }, true);
    if (window.ResizeObserver) new ResizeObserver(placeAll).observe(document.body);
    new MutationObserver(function (ms) {
      var added = false;
      ms.forEach(function (m) { m.addedNodes.forEach(function (n) { if (n.nodeType === 1 && !(n.classList && n.classList.contains('dbm-route-swap'))) added = true; }); });
      if (added) { scan(document); placeAll(); }
    }).observe(document.body, { childList: true, subtree: true });
    window.dbmRouteSwapRefresh = function () { scan(document); placeAll(); };
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
