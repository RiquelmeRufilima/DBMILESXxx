/*
 * DBMILESX - leitor de print/PDF de HOSPEDAGEM, PACOTE e outros acompanhamentos
 * (transporte, cruzeiro, experiência, seguro, adicionais).
 * Recebe o texto lido do print/PDF e devolve os campos do formulário.
 * Usa as funções de data/hora/valor do leitor de voo (DBMFlightParser).
 * Não grava nada: a tela mostra o resultado para o agente conferir.
 */
(function (root) {
  'use strict';
  var FP = root.DBMFlightParser || (typeof require === 'function' ? require('./flight-import-parser-20261125.js') : null);
  var I = FP._internals;

  var AIRLINES = { LA: 'LATAM', JJ: 'LATAM', G3: 'GOL', AD: 'Azul', TP: 'TAP', AA: 'American Airlines', UA: 'United', DL: 'Delta', CM: 'Copa Airlines', AV: 'Avianca', AR: 'Aerolíneas Argentinas', IB: 'Iberia', AF: 'Air France', KL: 'KLM', LH: 'Lufthansa', EK: 'Emirates', QR: 'Qatar Airways', TK: 'Turkish Airlines', ET: 'Ethiopian', AM: 'Aeroméxico', UX: 'Air Europa', BA: 'British Airways', AZ: 'ITA Airways', H2: 'Sky Airline', JA: 'JetSMART', '2Z': 'Voepass', O6: 'Avianca Brasil', LX: 'Swiss', AC: 'Air Canada', B6: 'JetBlue' };
  var INSURERS = ['Universal Assistance', 'Assist Card', 'GTA', 'Affinity', 'Travel Ace', 'Coris', 'Intermac', 'Vital Card', 'April', 'Allianz', 'Porto Seguro', 'Mondial', 'SulAmérica', 'Real Seguro', 'Next Seguro', 'Seguros Promo', 'Assistência 24h'];
  var AMENITIES = [
    [/caf[eé]\s+da\s+manh[aã]|breakfast|caf[eé]\s+incluso/i, /sem\s+caf[eé]|caf[eé]\s+da\s+manh[aã]\s+(n[aã]o\s+inclu|por\s+R\$|opcional|cobrado)|breakfast\s+not/i, '☕ Café da manhã incluso'],
    [/\bwi-?\s?fi\b|internet\s+(gr[aá]tis|inclu)/i, null, '📶 Wi-Fi'],
    [/cancelamento\s+(gr[aá]tis|gratuito|sem\s+custo)|free\s+cancell?ation|\breembols[aá]vel\b/i, /n[aã]o[\s-]+reembols[aá]vel|non-?refundable/i, '🔄 Cancelamento grátis'],
    [/estacionamento|parking|garagem/i, /sem\s+estacionamento/i, '🅿️ Estacionamento'],
    [/piscina|\bpool\b/i, null, '🏊 Piscina'],
    [/ar[\s-]condicionado|air\s+condition/i, null, '❄️ Ar-condicionado'],
    [/\btransfer\b|traslado/i, /sem\s+transfer/i, '🚐 Transfer incluso'],
    [/pens[aã]o\s+completa|full\s+board/i, null, '🍽️ Pensão completa']
  ];
  var OTHER_AMENITIES = [
    [/all[\s-]inclusive|tudo\s+inclu[ií]do/i, 'All inclusive'], [/meia[\s-]pens[aã]o|half\s+board/i, 'Meia pensão'],
    [/academia|fitness|\bgym\b/i, 'Academia'], [/vista\s+(para\s+o\s+)?mar|ocean\s*view|sea\s*view/i, 'Vista para o mar'],
    [/\bspa\b/i, 'Spa'], [/aceita\s+(animais|pets?)|pet\s+friendly/i, 'Aceita pets'], [/p[eé]\s+na\s+areia|beira[\s-]mar|frente\s+(para\s+o\s+)?mar/i, 'Pé na areia'],
    [/cozinha|kitchenette/i, 'Cozinha'], [/jacuzzi|hidromassagem|banheira/i, 'Hidromassagem']
  ];

  // Prints com colunas lado a lado ("Check-in      Check-out" e, embaixo, as datas)
  // viram "Check-in: <valores da coluna 1>" e "Check-out: <valores da coluna 2>".
  function splitColumns(text) {
    var ls = text.split('\n'), out = [];
    for (var i = 0; i < ls.length; i++) {
      var head = ls[i].trim().split(/\s{3,}/);
      var isHeader = head.length >= 2 && head.length <= 4 && head.every(function (c) { return c.length <= 30 && !/\d{2}/.test(c) && /[A-Za-zÀ-ú]/.test(c); });
      if (!isHeader) { out.push(ls[i]); continue; }
      var cols = head.map(function () { return []; }), j = i + 1;
      while (j < ls.length && !ls[j].trim() && j <= i + 2) j++;
      var firstVal = j;
      while (j < ls.length && j <= firstVal + 2) {
        var cells = ls[j].trim().split(/\s{3,}/);
        if (cells.length !== head.length) break;
        cells.forEach(function (c, k) { cols[k].push(c); }); j++;
      }
      if (j === firstVal) { out.push(ls[i]); continue; }
      head.forEach(function (h, k) { out.push(h + ': ' + cols[k].join(' ')); });
      i = j - 1;
    }
    return out.join('\n');
  }
  function lines(text) { return text.split('\n').map(function (l) { return l.trim(); }); }
  function clean(v) { return String(v || '').replace(/^[\s:#\-–•·|>]+|[\s:#\-–•·|]+$/g, '').replace(/\s{2,}/g, ' ').trim(); }
  function title(v) {
    var t = clean(v).replace(/[★☆⭐]+/g, '').replace(/\(\s*\)/g, '').trim();
    // lixo do OCR no fim: tokens com símbolos (#*%«»•) ou 1–2 letras soltas
    t = t.replace(/(?:\s+(?:\S*[#*%«»•~^|=_<>]\S*|[a-z]{1,2}|\d{1,2}%?))+\s*$/, '').trim();
    return clean(t);
  }
  var SECTION_ONLY = /^(hotel|hot[eé]is|hospedagem|a[eé]reo|voos?|transfer|seguro|passeios?|pacote|resumo|detalhes|reserva)\s*:?$/i;
  function lineOf(text, index) { var a = text.lastIndexOf('\n', index - 1) + 1, b = text.indexOf('\n', index); return { start: a, end: b < 0 ? text.length : b, text: text.slice(a, b < 0 ? text.length : b) }; }

  // Valor escrito depois de um rótulo ("Hotel: Xyz", "Endereço  Rua ...") na mesma linha ou na seguinte.
  function labeled(text, labelRe, opts) {
    opts = opts || {};
    var ls = lines(text);
    for (var i = 0; i < ls.length; i++) {
      var m = new RegExp('^(?:[^\\w]{0,3})(?:' + labelRe.source + ')\\s*(?:[:\\-–]|\\s{2,}|$)\\s*(.*)$', 'i').exec(ls[i]);
      if (!m) continue;
      var v = clean(m[m.length - 1]);
      if (!v) { var k = i + 1; while (k < ls.length && !ls[k]) k++; if (k < ls.length && k <= i + 2) v = clean(ls[k]); }
      if (v && (!opts.max || v.length <= opts.max)) return v;
    }
    return '';
  }

  function datesOf(text, today) { return I.findDates(text, today); }
  // Data mais perto de um rótulo (mesma linha ou linha seguinte).
  function dateNear(text, dates, labelRe) {
    var re = new RegExp(labelRe.source, 'gi'), m;
    while ((m = re.exec(text))) {
      var ln = lineOf(text, m.index), next = lineOf(text, ln.end + 1);
      var d = dates.filter(function (x) { return x.index >= m.index && x.index < ln.end; })[0] ||
              dates.filter(function (x) { return x.index >= next.start && x.index < next.end; })[0];
      if (d) return d.value;
    }
    return '';
  }
  // Horário perto de um rótulo: "Check-in a partir das 14h", "Check-out: até 12:00".
  function timeNear(text, labelRe) {
    var re = new RegExp(labelRe.source, 'gi'), m;
    while ((m = re.exec(text))) {
      var ln = lineOf(text, m.index);
      var from = m.index + m[0].length, win = text.slice(from, Math.min(ln.end, from + 70));
      var tr = /(^|[^\d\/.,])([01]?\d|2[0-3])\s?(?::\s?([0-5]\d)|h\s?([0-5]\d)|\s?h(?:rs?|oras)?\b|hs\b)/gi, t;
      if ((t = tr.exec(win))) return (t[2].length < 2 ? '0' : '') + t[2] + ':' + (t[3] || t[4] || '00');
    }
    return '';
  }
  function rangeDates(text, today) {
    var ds = datesOf(text, today);
    for (var i = 0; i + 1 < ds.length; i++) {
      var between = text.slice(ds[i].end, ds[i + 1].index);
      if (/^\s*(?:a|at[eé]|-|–|>|to|→|ao|e|\/|até\s+o\s+dia)\s*(?:\w{3}\.?,?\s*)?$/i.test(between) && ds[i + 1].value > ds[i].value) return [ds[i].value, ds[i + 1].value];
    }
    return null;
  }

  function totalPrice(text) {
    var all = I.findMoney(text).filter(function (x) { return x.currency === 'BRL' && x.value > 0; });
    if (!all.length) return null;
    var perNight = function (x) { return /(por|\/)\s*(noite|di[aá]ria|night|pessoa|adulto|pax|dia)|di[aá]ria\s+m[eé]dia|parcela|\d+\s*x\s*(de\s*)?R?\$?/i.test(x.line.slice(0, 120)) && !/total/i.test(x.line); };
    var totals = all.filter(function (x) { return /total|valor\s+(final|do\s+pacote|da\s+reserva|da\s+hospedagem)|a\s+pagar|pre[cç]o\s+final|valor\s+a\s+vista/i.test(x.line) && !perNight(x); });
    if (totals.length) return totals[totals.length - 1].value;
    var rest = all.filter(function (x) { return !perNight(x) && !x.tax; });
    if (!rest.length) rest = all;
    return rest.reduce(function (a, b) { return b.value > a.value ? b : a; }).value;
  }
  function reservation(text) {
    var m = /(?:n[ºo°]?\.?\s*(?:da\s+)?reserva|reserva\s*(?:n[ºo°.]*)?|localizador|c[oó]digo(?:\s+da\s+reserva|\s+de\s+confirma[cç][aã]o)?|confirma[cç][aã]o(?:\s+n[ºo°.]*)?|voucher(?:\s+n[ºo°.]*)?|booking\s*(?:id|number|ref(?:erence)?)?|n[ºo°]\.?\s*do\s+pedido|pedido\s*(?:n[ºo°.]*)?|ap[oó]lice\s*(?:n[ºo°.]*)?)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-.]{3,24})/i.exec(text);
    if (!m || !/\d/.test(m[1])) return '';
    return m[1].replace(/[.\-]+$/, '');
  }
  function link(text) { var m = /\bhttps?:\/\/[^\s<>"')]+/i.exec(text); return m ? m[0].replace(/[.,;]+$/, '') : ''; }
  function guests(text) {
    var a = /(\d{1,2})\s*(?:adultos?|adults?)/i.exec(text), c = /(\d{1,2})\s*(?:crian[cç]as?|children|child|menores?)/i.exec(text), b = /(\d{1,2})\s*(?:beb[eê]s?|infants?)/i.exec(text);
    if (a) return Number(a[1]) + (c ? Number(c[1]) : 0) + (b ? Number(b[1]) : 0);
    var g = /(\d{1,2})\s*(?:h[oó]spedes|pessoas|passageiros|viajantes|segurados|pax|guests|travell?ers|people)\b/i.exec(text);
    if (g) return Number(g[1]);
    var l = /\b(?:h[oó]spedes|pessoas|passageiros|viajantes|segurados|benefici[aá]rios|pax|adultos|guests)\s*[:\-]\s*(\d{1,2})\b/i.exec(text);
    return l ? Number(l[1]) : null;
  }
  function count(text, re) { var m = re.exec(text); return m ? Number(m[1]) : null; }
  function stars(text) {
    var m = /([★⭐]{1,5})/.exec(text); if (m) return Array.from(m[1]).length;
    // OCR costuma trocar ★ por *, x, k: "Pousada X *k**", "Hotel Y kk **", "x * xx"
    var ls = lines(text);
    for (var i = 0; i < ls.length; i++) {
      if (!HOTEL_WORD.test(ls[i]) && !/[★*]/.test(ls[i])) continue;
      var t = /[A-Za-zÀ-ú]{3,}((?:\s+[*★xXkK%#»]{1,5}){1,4})\s*$/.exec(ls[i]);
      if (t && /[*★]/.test(t[1])) { var c = t[1].replace(/[^*★xXkK]/g, '').length; if (c >= 2 && c <= 5) return c; }
    }
    var n = /\b([1-5])\s*(?:estrelas?|stars?|\*)/i.exec(text); return n ? Number(n[1]) : null;
  }
  function amenities(text) {
    var out = [], other = [];
    AMENITIES.forEach(function (a) { if (a[0].test(text) && !(a[1] && a[1].test(text))) out.push(a[2]); });
    OTHER_AMENITIES.forEach(function (a) { if (a[0].test(text)) other.push(a[1]); });
    if (/n[aã]o[\s-]+reembols[aá]vel|non-?refundable/i.test(text)) other.push('Não reembolsável');
    return { list: out, other: other };
  }

  var HOTEL_WORD = /\b(hotel|pousada|resort|inn|su[ií]tes?|flat|hostel|apart[\s-]?hotel|residence|lodge|palace|plaza|grand|beach\s+park|eco\s*resort|boutique|apartamento\s+inteiro|casa\s+inteira)\b/i;
  var NOT_NAME = /check|reserva|quarto\s+(duplo|standard|casal|single|triplo)|tipo\s+de|endere[cç]o|R\$|total|di[aá]ria|noites?|h[oó]spedes|cancelamento|caf[eé]|pagamento|avalia[cç]|coment[aá]rio|localiza[cç][aã]o|pol[ií]tica|www\.|https?:/i;
  function hotelName(text) {
    var v = labeled(text, /hotel|hospedagem|propriedade|acomoda[cç][aã]o|estabelecimento|property|nome\s+do\s+hotel/, { max: 80 });
    if (v && !/^(\d|R\$)/.test(v) && !SECTION_ONLY.test(v) && !/quarto|su[ií]te\s+(standard|luxo|master)|duplo|casal/i.test(v)) return title(v);
    var cands = lines(text).filter(function (l) { return l.length >= 4 && l.length <= 80 && HOTEL_WORD.test(l) && !NOT_NAME.test(l) && !SECTION_ONLY.test(l) && !/^(transfer|seguro)\b/i.test(l); });
    return cands.length ? title(cands[0].replace(/^(hospedagem|hotel)\s*[:\-]\s*/i, '')) : '';
  }
  function address(text) {
    var v = labeled(text, /endere[cç]o|localiza[cç][aã]o|address|local/, { max: 140 });
    if (v && /\d|rua|av|r\.|centro|bairro|praia/i.test(v)) return v;
    var m = lines(text).filter(function (l) {
      return l.length <= 140 && (/\b(rua|r\.|av\.?|avenida|alameda|al\.|rodovia|rod\.|estrada|travessa|tv\.|pra[cç]a|largo|calle|street|st\.|blvd|boulevard|quadra|setor)\s/i.test(l) && /\d/.test(l) || /\b\d{5}-\d{3}\b/.test(l)) && !/R\$/.test(l);
    });
    return m.length ? clean(m[0].replace(/^(endere[cç]o|localiza[cç][aã]o)\s*[:\-]?\s*/i, '')) : '';
  }
  // Palavra de quarto seguida de uma descrição ("Quarto Duplo Superior"), não "1 quarto - ...".
  var ROOM_RE = /\b(quarto|su[ií]te|apartamento|apto\.?|room|bangal[oô]|chal[eé]|studio|est[uú]dio|cabana|villa)\s+(?![-–•·|\d])[A-Za-zÀ-ú][^\n]{0,60}/i;
  function roomType(text) {
    var v = labeled(text, /tipo\s+de\s+quarto|quarto|acomoda[cç][aã]o|apartamento|room\s+type|categoria\s+do\s+quarto|unidade/, { max: 80 });
    if (v && !/^\d+$/.test(v) && !/^\d+\s*(quartos?|unidades?)/i.test(v)) return title(v);
    var m = ROOM_RE.exec(text.split('\n').filter(function (l) { return !NOT_NAME.test(l.replace(/quarto\s+(duplo|standard|casal|single|triplo)/i, '')) || /quarto|su[ií]te/i.test(l); }).join('\n'));
    if (!m) return '';
    var t = title(m[0]).replace(/\s*[,•·|].*$/, '');
    return /^(quartos?|room)$/i.test(t) ? '' : t;
  }
  function regime(text) {
    if (/all[\s-]inclusive|tudo\s+inclu[ií]do/i.test(text)) return 'All inclusive';
    if (/pens[aã]o\s+completa|full\s+board/i.test(text)) return 'Pensão completa';
    if (/meia[\s-]pens[aã]o|half\s+board/i.test(text)) return 'Meia pensão';
    if (/caf[eé]\s+da\s+manh[aã]|desayuno|breakfast/i.test(text) && !/sem\s+caf[eé]/i.test(text)) return 'Café da manhã';
    return '';
  }

  // --------------------------------------------------------------- por tipo
  function stay(text, today) {
    var ds = datesOf(text, today);
    var start = dateNear(text, ds, /check[\s-]?in|entrada|chegada|in[ií]cio|data\s+de\s+chegada|arrival/);
    var end = dateNear(text, ds, /check[\s-]?out|sa[ií]da|partida|t[eé]rmino|data\s+de\s+sa[ií]da|departure/);
    if (!start || !end || end <= start) {
      var r = rangeDates(text, today);
      if (r) { start = start && start < r[1] ? start : r[0]; end = r[1]; }
    }
    if ((!start || !end) && ds.length >= 2) {
      var uniq = ds.map(function (d) { return d.value; }).filter(function (v, i, a) { return a.indexOf(v) === i; }).sort();
      if (!start) start = uniq[0];
      if (!end) end = uniq.filter(function (v) { return v > start; })[0] || '';
    }
    if (!start && ds.length === 1) start = ds[0].value;
    return {
      start_date: start || '', end_date: end && end > start ? end : '',
      start_time: timeNear(text, /check[\s-]?in|entrada/), end_time: timeNear(text, /check[\s-]?out|sa[ií]da/)
    };
  }

  function parseHotel(text, today) {
    var st = stay(text, today), am = amenities(text);
    return {
      name: hotelName(text), address: address(text), start_date: st.start_date, end_date: st.end_date, start_time: st.start_time, end_time: st.end_time,
      nights: count(text, /(\d{1,2})\s*(?:noites?|di[aá]rias?|nights?)\b/i), rooms: count(text, /(\d{1,2})\s*(?:quartos?|apartamentos?|unidades?|rooms?)\b/i),
      type: roomType(text), stars: stars(text), guests: guests(text), price: totalPrice(text), reservation_number: reservation(text), link: link(text),
      amenities: am.list, amenities_other: am.other, regime: regime(text)
    };
  }

  function placeFromTo(text) {
    var o = labeled(text, /origem|de|retirada|local\s+de\s+retirada|partida|sa[ií]da\s+de|embarque|from|pick-?\s?up|busca\s+em/, { max: 90 });
    var d = labeled(text, /destino|para|devolu[cç][aã]o|local\s+de\s+devolu[cç][aã]o|chegada\s+em|desembarque|to|drop-?\s?off|deixar\s+em/, { max: 90 });
    if (!o || !d) {
      var m = /([A-ZÀ-Ú][\wÀ-ú .'()\/-]{2,50}?)\s*(?:→|>|⇄|-+>|\bpara\b|\bat[eé]\b|\bx\b)\s*([A-ZÀ-Ú][\wÀ-ú .'()\/-]{2,50})/.exec(text);
      if (m) { o = o || clean(m[1]); d = d || clean(m[2]); }
    }
    return { origin: o, destination: d };
  }
  function parseTransport(text, today) {
    var ds = datesOf(text, today), times = I.findTimes(text);
    var start = dateNear(text, ds, /retirada|in[ií]cio|data|partida|embarque|pick-?up|ida/) || (ds[0] ? ds[0].value : '');
    var end = dateNear(text, ds, /devolu[cç][aã]o|t[eé]rmino|volta|retorno|drop-?off|fim/);
    var ft = placeFromTo(text);
    var vehicle = /\b(sed[aã]n|van|micro-?[oô]nibus|[oô]nibus|suv|minivan|executivo|privativo|privado|compartilhado|regular|grupo\s+[A-Z]{1,2}\b|econ[oô]mico|intermedi[aá]rio|compacto|categoria\s+[\wÀ-ú]+|blindado|helic[oó]ptero|lancha)\b[^\n]{0,40}/i.exec(text);
    var company = /\b(localiza|movida|unidas|hertz|avis|budget|europcar|sixt|enterprise|foco|alamo|national|rentcars|transfer\s*[\wÀ-ú]*|traslado\s*[\wÀ-ú]*|uber|99)\b[^\n]{0,30}/i.exec(text);
    return {
      name: company ? title(company[0]).slice(0, 60) : (/transfer|traslado/i.test(text) ? 'Transfer' : (/loca[cç][aã]o|aluguel\s+de\s+carro|rent/i.test(text) ? 'Locação de carro' : '')),
      origin: ft.origin, destination: ft.destination, start_date: start, end_date: end && end >= start ? end : '',
      start_time: timeNear(text, /retirada|partida|sa[ií]da|embarque|pick-?up|hor[aá]rio|busca/) || (times[0] ? times[0].value : ''),
      end_time: timeNear(text, /devolu[cç][aã]o|chegada|drop-?off/) || (end && times[1] ? times[1].value : ''),
      type: vehicle ? title(vehicle[0]).slice(0, 60) : '', guests: guests(text), price: totalPrice(text), reservation_number: reservation(text), link: link(text)
    };
  }
  function parseCruise(text, today) {
    var ds = datesOf(text, today);
    var ship = /\b(MSC|Costa|Royal\s+Caribbean|Norwegian|NCL|Carnival|Celebrity|Disney|Princess|Holland\s+America|Oceania|Silversea|Explora)\s+[A-ZÀ-Ú][\wÀ-ú]+(?:\s+[A-ZÀ-Ú][\wÀ-ú]+)?/.exec(text);
    var r = rangeDates(text, today);
    var start = dateNear(text, ds, /embarque|partida|sa[ií]da|in[ií]cio/) || (r ? r[0] : (ds[0] ? ds[0].value : ''));
    var end = dateNear(text, ds, /desembarque|chegada|retorno|t[eé]rmino|fim/) || (r ? r[1] : '');
    var cabin = /\bcabine\s+[\wÀ-ú]+(?:\s+(?:com\s+)?[\wÀ-ú]+)?|\b(?:interna|externa|com\s+varanda|varanda|balc[aã]o|su[ií]te|oceanview|balcony|inside|yacht\s+club|aurea|fantastica|bella)\b[^\n]{0,25}/i.exec(text);
    return {
      name: ship ? clean(ship[0]) : labeled(text, /navio|cruzeiro|ship/, { max: 60 }),
      origin: labeled(text, /porto\s+de\s+embarque|embarque\s+em|embarque|sa[ií]da\s+de|partida\s+de/, { max: 60 }).replace(/\d{1,2}\/\d{1,2}(\/\d{2,4})?.*$/, '').replace(/[\s\-–,·•]+$/, '').trim(),
      destination: labeled(text, /porto\s+de\s+desembarque|desembarque\s+em|desembarque|chegada\s+em/, { max: 60 }).replace(/\d{1,2}\/\d{1,2}(\/\d{2,4})?.*$/, '').replace(/[\s\-–,·•]+$/, '').trim(),
      start_date: start, end_date: end && end > start ? end : '', nights: count(text, /(\d{1,2})\s*(?:noites?|nights?)\b/i),
      type: cabin ? title(cabin[0]).slice(0, 60) : '', guests: guests(text), price: totalPrice(text), reservation_number: reservation(text), link: link(text)
    };
  }
  function parseExperience(text, today) {
    var ds = datesOf(text, today), times = I.findTimes(text);
    var name = labeled(text, /passeio|atividade|experi[eê]ncia|ingresso|tour|excurs[aã]o|evento|produto/, { max: 80 });
    if (!name) { var first = lines(text).filter(function (l) { return l.length >= 5 && l.length <= 80 && !/R\$|\d{1,2}\/\d{1,2}|^\d/.test(l); })[0]; name = first ? title(first) : ''; }
    return {
      name: name, start_date: ds[0] ? ds[0].value : '', start_time: timeNear(text, /hor[aá]rio|sa[ií]da|in[ií]cio|encontro|check-?in/) || (times[0] ? times[0].value : ''),
      end_date: ds[1] && ds[1].value > ds[0].value ? ds[1].value : '', address: address(text) || labeled(text, /ponto\s+de\s+encontro|local\s+de\s+encontro|endere[cç]o/, { max: 120 }),
      guests: guests(text), price: totalPrice(text), reservation_number: reservation(text), link: link(text)
    };
  }
  function insurerOf(text) {
    var lower = I.stripAccents(text.toLowerCase());
    for (var i = 0; i < INSURERS.length; i++) if (lower.indexOf(I.stripAccents(INSURERS[i].toLowerCase())) >= 0) return INSURERS[i];
    return labeled(text, /seguradora|operadora\s+do\s+seguro|insurer/, { max: 40 });
  }
  function parseInsurance(text, today) {
    var ds = datesOf(text, today), r = rangeDates(text, today);
    var start = dateNear(text, ds, /in[ií]cio|vig[eê]ncia|de\b|partida|ida|embarque|from/) || (r ? r[0] : (ds[0] ? ds[0].value : ''));
    var end = dateNear(text, ds, /fim|t[eé]rmino|at[eé]|retorno|volta|to\b/) || (r ? r[1] : '');
    if (end && end <= start) end = r && r[1] > start ? r[1] : '';
    var plan = labeled(text, /plano|produto|cobertura\s+m[eé]dica|cobertura/, { max: 60 });
    var cov = /(USD|US\$|U\$|EUR|€|R\$)\s?([\d.]+(?:,\d+)?)\s*(mil)?/i.exec(text.split('\n').filter(function (l) { return /cobertura|plano|despesas\s+m[eé]dicas|DMH/i.test(l); }).join('\n'));
    var insurer = insurerOf(text);
    return {
      insurer: insurer, plan: plan || (cov ? clean(cov[0]) : ''), name: insurer ? ('Seguro ' + insurer + (plan ? ' — ' + plan : '')) : (plan ? 'Seguro ' + plan : ''),
      start_date: start, end_date: end, destination: labeled(text, /destino|regi[aã]o|abrang[eê]ncia/, { max: 60 }),
      guests: guests(text) || count(text, /(\d{1,2})\s*(?:segurados?|benefici[aá]rios?)/i), price: totalPrice(text), reservation_number: reservation(text), link: link(text)
    };
  }

  function flightPart(text, today) {
    if (I.findTimes(text).length < 2) return null;
    var it = parseItinerary([text], { today: today });
    var fl = it.flights.filter(function (f) { return f.departure_time || f.departure_date; });
    if (!fl.length) return null;
    var out = fl[0], back = fl.length > 1 ? fl[fl.length - 1] : {};
    var stopTxt = function (f) {
      if (!f || !f.connections) return '';
      if (f.connections === 'Direto') return 'Voo direto';
      var n = Number((/(\d)/.exec(f.connections) || [])[1] || 0) || (f.stop_airports || []).length || 1;
      return n + (n === 1 ? ' conexão' : ' conexões') + ((f.stop_airports || []).length ? ' - ' + f.stop_airports.join(', ') : '');
    };
    return {
      airline: out.airline || '', origin: out.origin || '', destination: out.destination || '', locator: out.locator || '',
      out_date: out.departure_date || '', out_time: out.departure_time || '', out_arrival: out.arrival_time || '', out_number: out.flight_number || '', out_stops: stopTxt(out), out_duration: out.duration || '',
      back_date: back.departure_date || '', back_time: back.departure_time || '', back_arrival: back.arrival_time || '', back_number: back.flight_number || '', back_stops: stopTxt(back), back_duration: back.duration || ''
    };
  }
  function parsePackage(text, today) {
    var h = parseHotel(text, today);
    var fl = flightPart(text, today);
    var r = rangeDates(text, today), ds = datesOf(text, today);
    var start = dateNear(text, ds, /in[ií]cio|ida|partida|sa[ií]da|embarque|data\s+da\s+viagem/) || (r ? r[0] : (fl && fl.out_date) || h.start_date);
    var end = dateNear(text, ds, /fim|volta|retorno|regresso/) || (r ? r[1] : (fl && fl.back_date) || h.end_date);
    var dest = labeled(text, /destino|cidade\s+de\s+destino|destination/, { max: 60 });
    var pkgLine = /pacote\s+(?:para\s+|de\s+|em\s+)?([A-ZÀ-Ú][\wÀ-ú .,'-]{2,50})/i.exec(text);
    if (!pkgLine) pkgLine = /(?:viagem|pacote|f[eé]rias|roteiro)\s+(?:para|a|em)\s+([A-ZÀ-Ú][\wÀ-ú .'-]{2,40}?)(?=\s{2,}|\s+R\$|\s*$|\n)/m.exec(text);
    var transferLine = /[^\n]*(?:transfer|traslado)[^\n]*/i.exec(text);
    var insurer = insurerOf(text);
    var tours = lines(text).filter(function (l) { return /passeio|city\s*tour|ingresso|excurs[aã]o|\btour\b/i.test(l) && l.length <= 90; }).map(function (l) { return clean(l.replace(/^(passeios?|ingressos?)\s*(inclu[ií]dos?)?\s*[:\-]?\s*/i, '')); }).filter(Boolean);
    var hotelInPkg = !!(h.name || /hospedagem|hotel|resort|pousada|di[aá]rias|noites/i.test(text));
    var includes = [];
    if (fl) includes.push('flight');
    if (hotelInPkg) includes.push('hotel');
    if (transferLine && !/sem\s+transfer|transfer\s+n[aã]o\s+inclu/i.test(text)) includes.push('transfer');
    if (insurer || /seguro\s+viagem/i.test(text)) includes.push('insurance');
    if (tours.length) includes.push('tours');
    var pct = /comiss[aã]o[^\n%]{0,20}?(\d{1,2}(?:[.,]\d{1,2})?)\s*%/i.exec(text);
    return {
      name: pkgLine ? clean('Pacote ' + pkgLine[1].replace(/\s+(com|c\/|\+|-|–).*$/i, '')) : '',
      destination: dest || (pkgLine ? clean(pkgLine[1].replace(/\s+(com|c\/|\+|-|–|\d).*$/i, '')) : '') || (fl ? (I.airportName(fl.destination) || '') : ''),
      start_date: start || '', end_date: end && end > start ? end : '', guests: h.guests, price: h.price, reservation_number: h.reservation_number, link: h.link,
      commission_pct: pct ? Number(pct[1].replace(',', '.')) : null,
      includes: includes, flight: fl,
      hotel: hotelInPkg ? { name: h.name, address: h.address, type: h.regime && h.type.toLowerCase().indexOf(h.regime.toLowerCase()) >= 0 ? h.type : [h.type, h.regime].filter(Boolean).join(' — '), checkin: h.start_date, checkout: h.end_date, rooms: h.rooms, stars: h.stars } : null,
      transfer: transferLine ? { name: clean(transferLine[0]).slice(0, 80), details: '' } : null,
      insurance: insurer || /seguro\s+viagem/i.test(text) ? { insurer: insurer, plan: parseInsurance(text, today).plan } : null,
      tours: tours.join(', ').slice(0, 200)
    };
  }

  function parse(rawText, ctx) {
    ctx = ctx || {};
    var text = I.normalize(splitColumns(String(rawText || '').replace(/\r/g, '').replace(/\t/g, '    ')));
    var today = ctx.today || new Date().toISOString().slice(0, 10);
    var kind = ctx.kind || 'hotel';
    var fields;
    if (kind === 'package') fields = parsePackage(text, today);
    else if (kind === 'hotel') fields = parseHotel(text, today);
    else if (kind === 'transport') fields = parseTransport(text, today);
    else if (kind === 'cruise') fields = parseCruise(text, today);
    else if (kind === 'insurance') fields = parseInsurance(text, today);
    else fields = parseExperience(text, today);
    return { kind: kind, fields: fields, text: text };
  }
  function parseMany(texts, ctx) { return parse((texts || []).filter(Boolean).join('\n\n'), ctx); }


  // ================================================================ ITINERÁRIO (aba Orçamento → "Incluir via imagem")
  // Descobre sozinho os trechos (só ida, ida e volta ou multitrecho) e devolve
  // um voo por trecho, no formato do itinerário da reserva.
  var STOP_WORD = /(paradas?|conex[aã]o|conex[õo]es|escalas?|\bvia\b|troca\s+de\s+avi[aã]o|layover|stops?|espera)/gi;
  // O aeroporto vem logo depois de "parada/conexão/escala/via" (sem outro aeroporto ou horário no meio)?
  function isStopAirport(text, a) {
    var ls = text.lastIndexOf('\n', a.index - 1) + 1, before = text.slice(Math.max(ls, a.index - 45), a.index), m, last = -1;
    STOP_WORD.lastIndex = 0; while ((m = STOP_WORD.exec(before))) last = STOP_WORD.lastIndex;
    if (last < 0) return false;
    return !/\b[A-Z]{3}\b|\d{1,2}:\d{2}/.test(before.slice(last));
  }
  function hhmm(v) { var m = /(\d{1,2})h(\d{2})/.exec(v || ''); return m ? (m[1].length < 2 ? '0' : '') + m[1] + ':' + m[2] : (v || ''); }
  function airlineOf(text, nums) {
    var m = /\b(LATAM|GOL|Azul|TAP(?:\s+Air\s+Portugal)?|American Airlines|United|Delta|Copa(?:\s+Airlines)?|Avianca|Iberia|Air France|KLM|Lufthansa|Emirates|Qatar(?:\s+Airways)?|Turkish(?:\s+Airlines)?|Aerom[eé]xico|Air Europa|British Airways|ITA Airways|JetSMART|Sky Airline|Aerol[ií]neas Argentinas|Ethiopian|Swiss|Air Canada|JetBlue|Voepass)\b/i.exec(text);
    if (m) { var n = m[1].toLowerCase(); for (var k in AIRLINES) if (AIRLINES[k].toLowerCase() === n || AIRLINES[k].toLowerCase().indexOf(n) === 0) return AIRLINES[k]; return m[1].toUpperCase() === m[1] ? m[1] : m[1].charAt(0).toUpperCase() + m[1].slice(1); }
    return nums && nums[0] ? (AIRLINES[nums[0].slice(0, 2)] || '') : '';
  }
  function itineraryRoute(text, today) {
    var all = I.findAirports(text, null);
    var ends = all.filter(function (a) { return !isStopAirport(text, a); }).map(function (a) { return a.value; });
    var route = ends.filter(function (c, i) { return i === 0 || c !== ends[i - 1]; });
    if (route.length < 2) return [];
    var mk = I.findMarkers(text), hasBack = mk.some(function (m) { return m.kind === 'return'; });
    var nSeg = mk.reduce(function (a, m) { return m.kind === 'segment' ? Math.max(a, m.n || 0) : a; }, 0);
    var dated = {}; I.findDates(text, today).forEach(function (d) { dated[d.value] = 1; });
    var nDates = Object.keys(dated).length;
    var pairs = route.length - 1;
    var S = nSeg >= 2 ? nSeg : (hasBack ? 2 : Math.max(1, Math.min(pairs, nDates || 1)));
    if (S === pairs) return route.slice(0, -1).map(function (c, i) { return { origin: c, destination: route[i + 1] }; });
    var O = route[0];
    if (S === 1) return [{ origin: O, destination: route[route.length - 1] === O ? route[1] : route[route.length - 1] }];
    if (S === 2) {
      var freq = {}; all.forEach(function (a) { if (a.value !== O) freq[a.value] = (freq[a.value] || 0) + 1; });
      var best = Object.keys(freq).sort(function (a, b) { return freq[b] - freq[a] || route.indexOf(b) - route.indexOf(a); })[0];
      var back = route[route.length - 1] === O || hasBack;
      return back ? [{ origin: O, destination: best }, { origin: best, destination: O }] : [{ origin: O, destination: best }, { origin: best, destination: route[route.length - 1] }];
    }
    return route.slice(0, -1).slice(0, S).map(function (c, i) { return { origin: c, destination: route[i + 1] }; });
  }
  // ---------------------------------------------------------------- localizador e nº da compra
  // Palavras que aparecem perto de "reserva"/"localizador" e NÃO são código ("Acesse sua reserva").
  var NOT_CODE = /^(ACESSE|ACESSAR|RESERVA|RESERVAS|CODIGO|CÓDIGO|NUMERO|NÚMERO|COMPRA|PEDIDO|STATUS|CONFIRMADA?|EMITIDA?|PAGAMENTO|DETALHES|VOOS?|BILHETES?|PASSAGEM|PASSAGENS|AEREA|AÉREA|DADOS|CLIQUE|AQUI|GERENCIAR|SUA|SEU|MINHA|VOCE|VOCÊ|LOCALIZADOR|CONSULTE|VEJA|ABAIXO|ACIMA|TOTAL|VALOR|IDA|VOLTA|TRECHO|CHECKIN|BAGAGEM|TARIFA|LATAM|AZUL|AVIANCA|IBERIA|UNITED|DELTA|SMILES|VOEGOL|TUDOAZUL|EMIRATES|QATAR|TURKISH|COPA|JETSMART|PASSAGEIRO|PASSAGEIROS|ITINERARIO|ITINERÁRIO|ADULTO|ADULTOS|FALE|CONOSCO|GENTE|LTDA|VIAGENS|ECONOMICA|ECONÔMICA|PREMIUM|BUSINESS|LIGHT|FULL|PLUS|STANDARD|CLASSIC|FLEX|DIRETO|ESCALA|PARADA|SAIDA|SAÍDA|CHEGADA|ORIGEM|DESTINO|QUARTA|QUINTA|SEXTA|SABADO|SÁBADO|DOMINGO|SEGUNDA|TERCA|TERÇA)$/i;
  // Rótulo e o valor: na mesma linha ("Localizador: ABC123") ou na linha de baixo.
  function afterLabel(text, labelRe, tokenRe, ok, prefer) {
    var re = new RegExp(labelRe.source, 'gi'), m;
    while ((m = re.exec(text))) {
      var ls = text.lastIndexOf('\n', m.index - 1) + 1;
      var rest = text.slice(re.lastIndex), le = rest.indexOf('\n');
      var same = (le < 0 ? rest : rest.slice(0, le)).slice(0, 40);
      var nexts = le < 0 ? [] : rest.slice(le + 1).split('\n').filter(function (x) { return x.trim(); }).slice(0, 3);
      var toks = function (str) { var tk = new RegExp(tokenRe.source, 'g'), t, out = []; while ((t = tk.exec(str))) out.push(t[1] || t[0]); return out; };
      var a = toks(same).filter(ok); if (a.length && (!prefer || prefer(a[0]))) return a[0];
      // valor na linha de baixo; se o rótulo é a 2ª coluna ("Código de reserva  Número da compra"), pega o 2º valor
      var col = text.slice(ls, m.index).trim() ? 1 : 0;
      var found = [];
      for (var q = 0; q < nexts.length; q++) {
        var b = toks(nexts[q].slice(0, 120)).filter(function (t) { return !NOT_CODE.test(t) && ok(t); });
        if (b.length) found.push(b.length > col ? b[col] : b[b.length - 1]);
      }
      found = a.concat(found);
      if (found.length) { var pref = found.filter(function (t) { return prefer && prefer(t); }); return (pref.length ? pref : found)[0]; }
    }
    return '';
  }
  function isLocator(t) { return /^[A-Z0-9]{5,8}$/.test(t) && /[A-Z]/.test(t) && !NOT_CODE.test(t) && !/^[A-Z]{2}\d{3,5}$/.test(t) && !(I.findAirports(t, null).length && t.length === 3); }
  function locatorOf(text) {
    var strong = /(?:localizador(?:\s+(?:do\s+voo|a[eé]reo|da\s+reserva|cia))?|c[oó]digo\s+(?:da\s+|de\s+)?(?:reserva|localizador|confirma[cç][aã]o)|record\s+locator|booking\s+(?:reference|code)|\bPNR\b|loc\.?)\s*(?:n[º°o.]*)?\s*[:#\-–]?/;
    var six = function (t) { return t.length === 6; };
    var v = afterLabel(text, strong, /\b([A-Z0-9]{5,8})\b/, isLocator, six);
    if (v) return v;
    v = afterLabel(text, /reserva\s*(?:n[º°o.]*)?\s*[:#\-–]/, /\b([A-Z0-9]{5,8})\b/, isLocator, six);
    return v;
  }
  function purchaseOf(text, locator) {
    var lab = /(?:n[º°o.]*\s*(?:da|de|do)\s+(?:compra|pedido)|n[uú]mero\s+(?:da|de|do)\s+(?:compra|pedido)|c[oó]digo\s+(?:da|de|do)\s+(?:compra|pedido)|id\s+(?:da|de|do)\s+(?:compra|pedido)|compra\s*(?:n[º°o.]*)?|pedido\s*(?:n[º°o.]*)?|order\s*(?:number|id|n[ºo.]*)?)\s*[:#\-–]?/;
    return afterLabel(text, lab, /\b([A-Z0-9][A-Z0-9\-]{3,24})\b/, function (t) { return /\d/.test(t) && t !== locator && !/^\d{1,2}$/.test(t) && !/^\d{1,2}[\/\-]\d/.test(t); });
  }
  function cabinOf(t) {
    if (/premium\s+econom|econ[oô]mica\s+premium|premium\s+economy/i.test(t)) return 'Premium Economy';
    if (/primeira\s+classe|first\s+class/i.test(t)) return 'Primeira classe';
    if (/executiva|business\s+class|classe\s+business|premium\s+business/i.test(t)) return 'Executiva';
    return '';
  }
  function fareOf(t) { var m = /tarifa\s*[:\-]?\s*(light|basic|b[aá]sica|standard|plus|full|top|classic|cl[aá]ssica|flex|max|premium(?:\s+business)?(?:\s+full)?|executiva|econ[oô]mica|promo|smart|azul|mais\s+azul|azul\s+super)\b/i.exec(t); return m ? m[1].replace(/\b\w/g, function (c) { return c.toUpperCase(); }) : ''; }
  function bagsOf(t) {
    var n = function (re) { var m = re.exec(t); return m ? Number(m[1]) : null; };
    return {
      personal: n(/(\d)\s*x?\s*(?:item\s+pessoal|bolsa|mochila|artigo\s+pessoal|personal\s+item)/i),
      carry: n(/(\d)\s*x?\s*(?:bagagem\s+de\s+m[aã]o|mala\s+de\s+m[aã]o|mala\s+pequena|carry[\s-]?on)/i),
      checked: /sem\s+bagagem\s+despachada|bagagem\s+despachada\s*:?\s*n[aã]o/i.test(t) ? 0 : n(/(\d)\s*x?\s*(?:bagage(?:m|ns)\s+despachada|malas?\s+despachadas?|malas?\s+de\s+23|checked\s+bag)/i)
    };
  }
  function parseItinerary(texts, ctx) {
    ctx = ctx || {};
    var today = ctx.today || new Date().toISOString().slice(0, 10);
    var list = (Array.isArray(texts) ? texts : [texts]).map(function (t) { return I.normalize(splitColumns(String(t || '').replace(/\r/g, '').replace(/\t/g, '    '))); }).filter(function (t) { return t.trim(); });
    // vários prints: põe na ordem da data do voo (o da ida antes do da volta)
    list = list.map(function (t, i) { var d = I.findDates(t, today)[0]; return { t: t, i: i, d: d ? d.value : '9999' }; })
      .sort(function (a, b) { return a.d < b.d ? -1 : a.d > b.d ? 1 : a.i - b.i; }).map(function (x) { return x.t; });
    var text = list.join('\n\n');
    var segs = itineraryRoute(text, today);
    if (list.length > 1) {
      // um print por trecho: cada arquivo diz a sua própria rota
      var per = list.map(function (t) { return itineraryRoute(t, today); });
      if (per.every(function (p) { return p.length === 1; })) segs = per.map(function (p) { return p[0]; });
    }
    var out = { flights: [], text: text, warnings: [] };
    if (!segs.length) { out.warnings.push('Não achei os aeroportos (ex.: GRU, FOR) no print.'); return out; }
    if (list.length > 1 && segs.length === list.length) {
      var markers = segs.length === 2 ? ['Ida:', 'Volta:'] : segs.map(function (_, i) { return 'Trecho ' + (i + 1) + ':'; });
      if (!I.findMarkers(text).length) text = list.map(function (t, i) { return markers[i] + '\n' + t; }).join('\n\n');
    }
    var r = FP.parse(text, { today: today, segments: segs });
    out.warnings = (r.warnings || []).filter(function (w) { return !/desta op[cç][aã]o/.test(w); });
    var nums = I.findFlightNumbers(text).map(function (f) { return f.value; });
    var airline = airlineOf(text, nums);
    var locator = locatorOf(text), purchase = purchaseOf(text, locator);
    var round = segs.length === 2 && segs[1].destination === segs[0].origin;
    segs.forEach(function (sg, k) {
      var s = r.segments.filter(function (x) { return x.seg === k; })[0] || {};
      var origin = s.found_origin || sg.origin, destination = s.found_destination || sg.destination;
      var fn = s.flight_numbers || [];
      // OCR comeu um dígito do horário ("1:35" em vez de "11:35"): confere com chegada - duração
      (function fixTime() {
        var tm = function (x) { var m = /^(\d{1,2}):(\d{2})$/.exec(x || ''); return m ? +m[1] * 60 + +m[2] : null; };
        var du = /(\d{1,2})h(\d{2})/.exec(s.duration || ''), dep = tm(s.departure_time), arr = tm(s.arrival_time);
        if (!du || dep === null || arr === null) return;
        var d = +du[1] * 60 + +du[2], plusDay = s.arrival_date && s.date && s.arrival_date > s.date ? 1440 : 0;
        var want = arr + plusDay - d, wantArr = dep + d - plusDay;
        var fmt = function (m) { m = ((m % 1440) + 1440) % 1440; var h = Math.floor(m / 60), mi = m % 60; return (h < 10 ? '0' : '') + h + ':' + (mi < 10 ? '0' : '') + mi; };
        var dropped = function (bad, good) { var b = Math.floor(bad / 60), g = Math.floor(((good % 1440) + 1440) % 1440 / 60); return bad % 60 === ((good % 60) + 60) % 60 && b !== g && g >= 10 && String(g).indexOf(String(b)) >= 0; };
        if (want !== dep && dropped(dep, want)) s.departure_time = fmt(want);
        else if (wantArr !== arr && dropped(arr, wantArr)) s.arrival_time = fmt(wantArr);
      })();
      var stops = s.stops > 0 ? s.stops : 0, airports = (s.stop_airports || []).slice(0, stops), waits = s.stop_waits || [];
      var kind = k === 0 ? 'ida' : (round ? 'volta' : 'ida');
      var label = segs.length === 1 ? 'Voo de Ida' : round ? (k === 0 ? 'Voo de Ida' : 'Voo de Volta') : 'Trecho ' + (k + 1);
      var legs = [];
      if (stops && airports.length === stops) {
        var pts = [origin].concat(airports, [destination]);
        for (var j = 0; j < pts.length - 1; j++) legs.push({
          origin: pts[j], destination: pts[j + 1], airline: airline, flight_number: fn[j] || '',
          departure_date: j === 0 ? (s.date || '') : '', departure_time: j === 0 ? (s.departure_time || '') : '',
          arrival_date: j === pts.length - 2 ? (s.arrival_date || s.date || '') : '', arrival_time: j === pts.length - 2 ? (s.arrival_time || '') : '',
          duration: '', layover: j < pts.length - 2 ? hhmm(waits[j] || '') : ''
        });
      }
      out.flights.push({
        kind: kind, label: label, segment_key: kind === 'volta' ? 'return' : (k === 0 ? 'outbound' : 'segment_' + (k + 1)),
        airline: airline, flight_number: fn.join(' / '), origin: origin, destination: destination,
        departure_date: s.date || '', departure_time: s.departure_time || '', arrival_date: s.arrival_date || s.date || '', arrival_time: s.arrival_time || '',
        duration: hhmm(s.duration || ''), connections: stops === 0 ? 'Direto' : stops <= 3 ? stops + (stops === 1 ? ' Parada' : ' Paradas') : 'Múltiplas paradas',
        stop_airports: airports, stop_waits: waits.map(hhmm), stops: legs, locator: locator, purchase_number: purchase, class: cabinOf(text) || r.cabin || 'Econômica', fare_brand: r.fare_brand || fareOf(text), bags: bagsOf(text)
      });
    });
    return out;
  }

  var api = { parse: parse, parseMany: parseMany, parseItinerary: parseItinerary };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.DBMServiceParser = api;
})(typeof window !== 'undefined' ? window : globalThis);
