/*
 * Taxas adicionais da opção: várias linhas "Nome da taxa" + "Valor".
 * Os campos se chamam extra_fee_name_N / extra_fee_value_N (N = 1, 2, 3...).
 * O servidor soma todas ao custo e guarda a lista com os nomes.
 */
(function () {
  'use strict';
  var MAX = 20;
  function $(id) { return document.getElementById(id); }
  function money(raw) {
    var t = String(raw || '').trim().replace(/\s|R\$/g, '');
    if (!t) return 0;
    if (t.indexOf(',') >= 0 && t.indexOf('.') >= 0) t = t.replace(/\./g, '').replace(',', '.');
    else t = t.replace(',', '.');
    var n = Number(t); return isFinite(n) && n > 0 ? n : 0;
  }
  function brl(n) { return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' }); }

  function renumber() {
    var rows = $('dbmExtraFeeRows'); if (!rows) return;
    Array.prototype.forEach.call(rows.querySelectorAll('.dbm-extra-fee-row'), function (row, i) {
      row.querySelector('input[name^="extra_fee_name_"]').name = 'extra_fee_name_' + (i + 1);
      row.querySelector('input[name^="extra_fee_value_"]').name = 'extra_fee_value_' + (i + 1);
    });
    var add = $('dbmAddExtraFee');
    if (add) add.disabled = rows.querySelectorAll('.dbm-extra-fee-row').length >= MAX;
    total();
  }

  function total() {
    var rows = $('dbmExtraFeeRows'), out = $('dbmExtraFeeTotal'); if (!rows || !out) return;
    var sum = 0, count = 0;
    rows.querySelectorAll('input[name^="extra_fee_value_"]').forEach(function (i) { var v = money(i.value); if (v > 0) { sum += v; count++; } });
    out.textContent = count ? (count + (count === 1 ? ' taxa' : ' taxas') + ' • total ' + brl(sum)) : '';
  }

  function addRow(focus) {
    var rows = $('dbmExtraFeeRows'); if (!rows) return;
    if (rows.querySelectorAll('.dbm-extra-fee-row').length >= MAX) return;
    var base = rows.querySelector('.dbm-extra-fee-row');
    var row = base.cloneNode(true);
    row.querySelectorAll('input').forEach(function (i) { i.value = ''; i.disabled = false; });
    rows.appendChild(row);
    renumber();
    if (focus) row.querySelector('input').focus();
  }

  function init() {
    var box = $('dbmExtraFees'); if (!box) return;
    var add = $('dbmAddExtraFee');
    if (add) add.addEventListener('click', function () { addRow(true); });
    box.addEventListener('click', function (e) {
      var btn = e.target.closest && e.target.closest('.dbm-extra-fee-remove'); if (!btn) return;
      var rows = $('dbmExtraFeeRows');
      var row = btn.closest('.dbm-extra-fee-row');
      if (rows.querySelectorAll('.dbm-extra-fee-row').length <= 1) {
        row.querySelectorAll('input').forEach(function (i) { i.value = ''; });
      } else row.remove();
      renumber();
    });
    box.addEventListener('input', total);
    renumber();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
