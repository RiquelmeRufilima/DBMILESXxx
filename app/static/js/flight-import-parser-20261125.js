/*
 * DBMILESX - leitor de print/PDF de voo (parte que "entende" o texto).
 * Recebe o texto lido do print (OCR) ou do PDF e devolve datas, horários,
 * aeroportos, paradas, duração, nº do voo, milhas, taxas e tarifa.
 * Não grava nada: a tela mostra o resultado para o agente conferir.
 * Funciona no navegador (window.DBMFlightParser) e no Node (testes).
 */
(function (root) {
  'use strict';
  var AIRPORTS = [["AAX", "Araxá"], ["ADD", "Adis Abeba"], ["AEP", "Buenos Aires/Aeroparque"], ["AFL", "Alta Floresta"], ["AJU", "Aracaju"], ["AKL", "Auckland"], ["AMS", "Amsterdã/Schiphol"], ["AQA", "Araraquara"], ["ARN", "Estocolmo/Arlanda"], ["ARU", "Araçatuba"], ["ASU", "Assunção"], ["ATH", "Atenas"], ["ATL", "Atlanta/Hartsfield-Jackson"], ["ATM", "Altamira"], ["AUA", "Aruba"], ["AUH", "Abu Dhabi"], ["BCN", "Barcelona/El Prat"], ["BEL", "Belém"], ["BGC", "Bragança"], ["BGZ", "Braga"], ["BKK", "Bangkok/Suvarnabhumi"], ["BOG", "Bogotá/El Dorado"], ["BOM", "Mumbai"], ["BOS", "Boston/Logan"], ["BPG", "Barra do Garças"], ["BPS", "Porto Seguro"], ["BRA", "Barreiras"], ["BRU", "Bruxelas"], ["BSB", "Brasília"], ["BUD", "Budapeste"], ["BUE", "Buenos Aires (todos)"], ["BVB", "Boa Vista"], ["BVH", "Vilhena"], ["BYJ", "Beja/Alentejo"], ["BYO", "Bonito"], ["CAC", "Cascavel"], ["CAI", "Cairo"], ["CAN", "Guangzhou"], ["CAT", "Cascais/Tires"], ["CAU", "Caruaru"], ["CBP", "Coimbra/Bissaya Barreto"], ["CDG", "Paris/Charles de Gaulle"], ["CGB", "Cuiabá"], ["CGH", "São Paulo/Congonhas"], ["CGR", "Campo Grande"], ["CHV", "Chaves"], ["CKS", "Carajás/Parauapebas"], ["CLT", "Charlotte"], ["CLV", "Caldas Novas"], ["CMG", "Corumbá"], ["CMN", "Casablanca"], ["CNF", "Belo Horizonte/Confins"], ["COR", "Córdoba"], ["COV", "Covilhã"], ["CPH", "Copenhague"], ["CPT", "Cidade do Cabo"], ["CPV", "Campina Grande"], ["CTG", "Cartagena"], ["CUN", "Cancún"], ["CUR", "Curaçao"], ["CVU", "Corvo"], ["CWB", "Curitiba"], ["CXJ", "Caxias do Sul"], ["CZS", "Cruzeiro do Sul"], ["DCA", "Washington/Reagan"], ["DEL", "Nova Délhi"], ["DFW", "Dallas/Fort Worth"], ["DIQ", "Divinópolis"], ["DOH", "Doha/Hamad"], ["DOU", "Dourados"], ["DUB", "Dublin"], ["DXB", "Dubai"], ["EDI", "Edimburgo"], ["EWR", "Nova York/Newark"], ["EZE", "Buenos Aires/Ezeiza"], ["FAO", "Faro/Algarve"], ["FCO", "Roma/Fiumicino"], ["FEN", "Fernando de Noronha"], ["FLN", "Florianópolis"], ["FLR", "Florença"], ["FLW", "Flores"], ["FNC", "Madeira/Cristiano Ronaldo"], ["FOR", "Fortaleza"], ["FRA", "Frankfurt"], ["GEL", "Santo Ângelo"], ["GIG", "Rio de Janeiro/Galeão"], ["GNM", "Guanambi"], ["GRU", "São Paulo/Guarulhos"], ["GRW", "Graciosa"], ["GVA", "Genebra"], ["GVR", "Governador Valadares"], ["GYE", "Guayaquil"], ["GYN", "Goiânia"], ["HAV", "Havana"], ["HEL", "Helsinque"], ["HKG", "Hong Kong"], ["HND", "Tóquio/Haneda"], ["HOR", "Horta"], ["IAD", "Washington/Dulles"], ["IAH", "Houston/George Bush"], ["ICN", "Seul/Incheon"], ["IGU", "Foz do Iguaçu"], ["IMP", "Imperatriz"], ["IOS", "Ilhéus"], ["IPN", "Ipatinga"], ["IST", "Istambul"], ["ITB", "Itaituba"], ["IZA", "Juiz de Fora/Zona da Mata"], ["JDO", "Juazeiro do Norte"], ["JFK", "Nova York/JFK"], ["JJD", "Cruz/Jericoacoara"], ["JJG", "Jaguaruna"], ["JNB", "Joanesburgo"], ["JOI", "Joinville"], ["JPA", "João Pessoa"], ["JPR", "Ji-Paraná"], ["JTC", "Bauru/Arealva"], ["KEF", "Reiquiavique/Keflavík"], ["KUL", "Kuala Lumpur"], ["LAS", "Las Vegas"], ["LAX", "Los Angeles"], ["LBR", "Lábrea"], ["LDB", "Londrina"], ["LEC", "Lençóis"], ["LGA", "Nova York/LaGuardia"], ["LGW", "Londres/Gatwick"], ["LHR", "Londres/Heathrow"], ["LIM", "Lima/Jorge Chávez"], ["LIS", "Lisboa/Humberto Delgado"], ["MAB", "Marabá"], ["MAD", "Madri/Barajas"], ["MAN", "Manchester"], ["MAO", "Manaus"], ["MBZ", "Maués"], ["MCO", "Orlando"], ["MCP", "Macapá"], ["MCZ", "Maceió"], ["MDE", "Medellín"], ["MDZ", "Mendoza"], ["MEL", "Melbourne"], ["MEU", "Monte Dourado"], ["MEX", "Cidade do México"], ["MGF", "Maringá"], ["MIA", "Miami"], ["MII", "Marília"], ["MNL", "Manila"], ["MNX", "Manicoré"], ["MOC", "Montes Claros"], ["MUC", "Munique"], ["MVD", "Montevidéu"], ["MXP", "Milão/Malpensa"], ["MXQ", "Morro de São Paulo"], ["NAP", "Nápoles"], ["NAS", "Nassau"], ["NAT", "Natal"], ["NBO", "Nairóbi"], ["NRT", "Tóquio/Narita"], ["NVT", "Navegantes"], ["OAL", "Cacoal"], ["OPO", "Porto/Francisco Sá Carneiro"], ["OPS", "Sinop"], ["ORY", "Paris/Orly"], ["OSL", "Oslo"], ["PDL", "Ponta Delgada/João Paulo II"], ["PEK", "Pequim/Capital"], ["PER", "Perth"], ["PET", "Pelotas"], ["PFB", "Passo Fundo"], ["PHB", "Parnaíba"], ["PIN", "Parintins"], ["PIX", "Pico"], ["PMG", "Ponta Porã"], ["PMW", "Palmas"], ["PNZ", "Petrolina"], ["POA", "Porto Alegre"], ["POJ", "Patos de Minas"], ["PPB", "Presidente Prudente"], ["PRG", "Praga"], ["PRM", "Portimão"], ["PTO", "Pato Branco"], ["PTY", "Cidade do Panamá/Tocumen"], ["PUJ", "Punta Cana"], ["PVG", "Xangai/Pudong"], ["PVH", "Porto Velho"], ["PXO", "Porto Santo"], ["QLR", "Leiria/Gândara"], ["QPS", "Ponte de Sor"], ["RAK", "Marrakech"], ["RAO", "Ribeirão Preto"], ["RBB", "Borba"], ["RBR", "Rio Branco"], ["REC", "Recife"], ["RIA", "Santa Maria"], ["ROO", "Rondonópolis"], ["RRJ", "Rio de Janeiro/Jacarepaguá"], ["SAW", "Istambul/Sabiha Gökçen"], ["SCL", "Santiago do Chile"], ["SDQ", "Santo Domingo"], ["SDU", "Rio de Janeiro/Santos Dumont"], ["SET", "Serra Talhada"], ["SFO", "São Francisco"], ["SIE", "Sines"], ["SIN", "Singapura/Changi"], ["SJK", "São José dos Campos"], ["SJL", "São Gabriel da Cachoeira"], ["SJP", "São José do Rio Preto"], ["SJZ", "São Jorge"], ["SLZ", "São Luís"], ["SMA", "Santa Maria"], ["SMT", "Sorriso"], ["SSA", "Salvador"], ["STM", "Santarém"], ["SVO", "Moscou/Sheremetyevo"], ["SYD", "Sydney"], ["TBT", "Tabatinga"], ["TER", "Terceira/Lajes"], ["TFF", "Tefé"], ["THE", "Teresina"], ["TLV", "Tel Aviv/Ben Gurion"], ["UBA", "Uberaba"], ["UDI", "Uberlândia"], ["UIO", "Quito"], ["UMU", "Umuarama"], ["UNA", "Una/Comandatuba"], ["URG", "Uruguaiana"], ["VAG", "Varginha"], ["VCE", "Veneza"], ["VCP", "Campinas/Viracopos"], ["VDC", "Vitória da Conquista"], ["VIE", "Viena"], ["VIX", "Vitória"], ["VRL", "Vila Real"], ["VSE", "Viseu/Gonçalves Lobato"], ["WAW", "Varsóvia"], ["XAP", "Chapecó"], ["YUL", "Montreal/Trudeau"], ["YVR", "Vancouver"], ["YYZ", "Toronto/Pearson"], ["ZRH", "Zurique"], ["NYC", "Nova York (todos os aeroportos)"], ["RIO", "Rio de Janeiro (todos os aeroportos)"], ["SAO", "São Paulo (todos os aeroportos)"], ["LON", "Londres (todos os aeroportos)"], ["PAR", "Paris (todos os aeroportos)"], ["ROM", "Roma (todos os aeroportos)"], ["STN", "Londres/Stansted"], ["LTN", "Londres/Luton"], ["LCY", "Londres/London City"], ["SEN", "Londres/Southend"], ["BVA", "Paris/Beauvais"], ["CIA", "Roma/Ciampino"]];
  var CODES = {};
  AIRPORTS.forEach(function (a) { CODES[a[0]] = a[1]; });
  // Códigos de cidade e aeroportos comuns que podem faltar na lista.
  'SAO RIO NYC LON PAR ROM MIL BUE TYO CHI WAS YTO MOW STO BER OSL'.split(' ').forEach(function (c) { if (!CODES[c]) CODES[c] = c; });
  // Siglas em maiúsculas que aparecem em sites e NÃO são aeroportos.
  var NOT_AIRPORT = {};
  'BRL USD EUR CPF RG VOO IDA TAX TOP GOL AZUL LATAM PIX CVV MIN MAX AND DIA SEG TER QUA QUI SEX SAB DOM MON TUE WED THU FRI SAT SUN JAN FEV FEB MAR ABR APR MAI MAY JUN JUL AGO AUG SET SEP OUT OCT NOV DEZ DEC KG UTC GMT ECO PLUS SIM NAO'.split(' ').forEach(function (c) { NOT_AIRPORT[c] = true; });

  var MONTHS = {
    jan: 1, janeiro: 1, january: 1, ene: 1, enero: 1,
    fev: 2, fevereiro: 2, feb: 2, february: 2, febrero: 2,
    mar: 3, marco: 3, 'março': 3, march: 3, marzo: 3,
    abr: 4, abril: 4, apr: 4, april: 4,
    mai: 5, maio: 5, may: 5, mayo: 5,
    jun: 6, junho: 6, june: 6, junio: 6,
    jul: 7, julho: 7, july: 7, julio: 7,
    ago: 8, agosto: 8, aug: 8, august: 8,
    set: 9, setembro: 9, sep: 9, sept: 9, september: 9, septiembre: 9,
    out: 10, outubro: 10, oct: 10, october: 10, octubre: 10,
    nov: 11, novembro: 11, november: 11, noviembre: 11,
    dez: 12, dezembro: 12, dec: 12, december: 12, dic: 12, diciembre: 12
  };
  var MONTH_RE = '(jan(?:eiro|uary)?|fev(?:ereiro)?|feb(?:ruary)?|mar(?:[cç]o|ch)?|abr(?:il)?|apr(?:il)?|mai(?:o)?|may|jun(?:ho|e)?|jul(?:ho|y)?|ago(?:sto)?|aug(?:ust)?|set(?:embro)?|sept?(?:ember)?|out(?:ubro)?|oct(?:ober)?|nov(?:embro|ember)?|dez(?:embro)?|dec(?:ember)?)';
  var AIRLINE_CODES = 'LA|JJ|G3|AD|TP|AA|UA|DL|CM|AV|AR|H2|IB|AF|KL|LH|EK|QR|TK|ET|AM|LX|UX|BA|AZ|2Z|O6|AC|4M|P5|JA|DM|AT|SA|EY|MS|NH|JL|KE|CX|SQ|QF|NZ|B6|WN|NK|F9|AS|VS|EI|SK|AY|OS|SN|LO|A3|VY|FR|U2|W6|EW|DE|4O|Y4|VB|XL|WM';

  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function iso(y, m, d) { return y + '-' + pad(m) + '-' + pad(d); }
  function validDate(y, m, d) { var t = new Date(Date.UTC(y, m - 1, d)); return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d; }
  function addDays(isoDate, n) { var p = isoDate.split('-').map(Number); var t = new Date(Date.UTC(p[0], p[1] - 1, p[2] + n)); return iso(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate()); }
  function stripAccents(s) { return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, ''); }
  function monthNum(word) { var w = stripAccents(String(word).toLowerCase()).replace(/\.$/, ''); return MONTHS[w] || MONTHS[w.slice(0, 3)] || 0; }

  // Corrige trocas comuns do OCR dentro de números (O→0, l/I→1, S→5...).
  // LEITURA_MELHORADA_20261217: o OCR troca 0 por O e 1 por l/I/| em números
  // ("1O/O2/2027", "O9:l5", "lh35", "12.5OO", "R$ 45,9O"). Só mexe em pedaços
  // que já têm algarismo e são feitos só de dígitos, essas letras e separadores.
  function fixNumberWords(s) {
    return s.replace(/(^|[^A-Za-z0-9])((?:[0-9OoIl|]+[.,:\/h]?){1,6})(?=$|[^A-Za-z0-9])/g, function (all, pre, w) {
      if (!/\d/.test(w) || !/[OoIl|]/.test(w)) return all;
      var letters = (w.match(/[OoIl|]/g) || []).length, digits = (w.match(/\d/g) || []).length;
      if (letters > digits + 1) return all;                 // "Il", "lO" sozinhos: texto
      return pre + w.replace(/[Oo]/g, '0').replace(/[Il|]/g, '1');
    });
  }
  function fixDigits(s) {
    s = fixNumberWords(s);
    // Horários com letra O no lugar de zero: "O6:OO" -> "06:00"
    s = s.replace(/(^|[^A-Za-z0-9])([0-9Oo]{1,2}\s?:\s?[0-9Oo]{2})(?![A-Za-z0-9])/g, function (all, pre, t) {
      return /\d/.test(t) ? pre + t.replace(/[Oo]/g, '0') : all;
    });
    return s.replace(/(?<=\d)[Oo](?=\d)|(?<=\d)[Oo](?=[:h.]\d)|(?<=[:.]\d?)[Oo](?=\d?)/g, '0')
            .replace(/(?<=\d)[lI|](?=\d)/g, '1');
  }
  function normalize(text) {
    return fixDigits(String(text || '')
      .replace(/\r/g, '')
      .replace(/[–—−]/g, '-')
      .replace(/[→➔➜►▶⟶]/g, ' > ')
      .replace(/ /g, ' ')
      .replace(/[ \t]+/g, ' '));
  }

  function parseMoneyBR(raw) {
    var t = String(raw).replace(/\s/g, '');
    if (/^\d{1,3}(\.\d{3})+(,\d{1,2})?$/.test(t) || /,\d{1,2}$/.test(t)) t = t.replace(/\./g, '').replace(',', '.');
    else if (/^\d{1,3}(,\d{3})+(\.\d{1,2})?$/.test(t)) t = t.replace(/,/g, '');
    var n = Number(t); return isFinite(n) ? Math.round(n * 100) / 100 : null;
  }
  function parseMiles(raw, milSuffix) {
    var t = String(raw).replace(/\s/g, '');
    var n;
    if (milSuffix) n = Number(t.replace(',', '.')) * 1000;
    else n = Number(t.replace(/[.,]/g, ''));
    return isFinite(n) && n >= 500 && n <= 5000000 ? Math.round(n) : null;
  }

  // ---------------------------------------------------------------- tokens
  function findDates(text, todayIso) {
    var out = [];
    var today = todayIso || new Date().toISOString().slice(0, 10);
    var ty = Number(today.slice(0, 4));
    function push(index, y, m, d, len) {
      if (!m || !d) return;
      if (!y) {
        y = ty;
        if (validDate(y, m, d) && iso(y, m, d) < addDays(today, -3)) y += 1;
      } else if (y < 100) y += 2000;
      if (!validDate(y, m, d)) return;
      if (out.some(function (o) { return Math.abs(o.index - index) < 3; })) return;
      out.push({ index: index, end: index + len, value: iso(y, m, d) });
    }
    var re, m;
    re = /\b(\d{1,2})(?:\s*\/\s*|-)(\d{1,2})(?:(?:\s*\/\s*|-)(\d{2,4}))?\b/g;
    while ((m = re.exec(text))) {
      var before = text.slice(Math.max(0, m.index - 3), m.index);
      if (/\d[.,]$/.test(before)) continue;
      push(m.index, m[3] ? Number(m[3]) : 0, Number(m[2]), Number(m[1]), m[0].length);
    }
    re = /\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b/g;
    while ((m = re.exec(text))) push(m.index, Number(m[3]), Number(m[2]), Number(m[1]), m[0].length);
    re = new RegExp('(?:^|(?<=[^\\d]))(\\d{1,2})(?:º|°)?[ \\t]*(?:de[ \\t]+)?' + MONTH_RE + '\\.?(?![a-z])(?:[ \\t]*(?:de[ \\t]+|,[ \\t]*)?(\\d{4}))?', 'gi');
    while ((m = re.exec(text))) push(m.index, m[3] ? Number(m[3]) : 0, monthNum(m[2]), Number(m[1]), m[0].length);
    re = new RegExp('\\b' + MONTH_RE + '\\.?[ \\t]+(\\d{1,2})\\b(?![:h.]\\d)(?:,?[ \\t]*(\\d{4}))?', 'gi');
    while ((m = re.exec(text))) push(m.index, m[3] ? Number(m[3]) : 0, monthNum(m[1]), Number(m[2]), m[0].length);
    return out.sort(function (a, b) { return a.index - b.index; });
  }

  function findTimes(text) {
    var out = [], m;
    var re = /(^|[^\d:,.])([01]?\d|2[0-3])\s?([:hH.])\s?([0-5]\d)(?![\d,])(\s*(?:\+\s?(\d)|\(\s*\+\s?(\d)\s*\)))?/g;
    while ((m = re.exec(text))) {
      var sep = m[3], hour = m[2];
      var after = text.slice(re.lastIndex, re.lastIndex + 5);
      var idx = m.index + m[1].length;
      if (/^\s?(min|m\b|mins)/i.test(after)) continue;          // 3h20min = duração
      if (/[hH]/.test(sep) && hour.length < 2) continue;         // 3h20 = duração
      if (sep === '.' && /^\s?[.\/-]?\d/.test(after)) continue;   // 12.05.2027 = data
      var ctx = text.slice(Math.max(0, idx - 12), idx).toLowerCase();
      if (/dura[cç][aã]o|tempo|total\s*$/.test(ctx) && /[hH]/.test(sep)) continue;
      if (/r\$\s*$/i.test(text.slice(Math.max(0, idx - 4), idx))) continue;
      var h24 = Number(hour);
      var ampm = /^\s?([ap])\.?\s?m\.?(?![a-z])/i.exec(after);
      if (ampm) { if (/p/i.test(ampm[1]) && h24 < 12) h24 += 12; if (/a/i.test(ampm[1]) && h24 === 12) h24 = 0; }
      out.push({ index: idx, end: re.lastIndex, value: pad(h24) + ':' + m[4], plus: Number(m[6] || m[7] || 0) });
    }
    // "+1" ou "+1 dia" escrito um pouco depois do horário de chegada
    out.forEach(function (t) {
      if (t.plus) return;
      var tail = text.slice(t.end, t.end + 14);
      var p = /^\s*(?:\(|\[)?\s*\+\s?(\d)\s*(?:dia|day|d\b)?/i.exec(tail) || /^\s?[*“”"']\s?([12])(?!\d)/.exec(tail);
      if (p) t.plus = Number(p[1]);
    });
    return out;
  }

  function findAirports(text, extraCodes) {
    var out = [], m, re = /\b([A-Z]{3})\b/g;
    while ((m = re.exec(text))) {
      var c = m[1];
      if (NOT_AIRPORT[c]) continue;
      if (!CODES[c] && !(extraCodes && extraCodes[c])) continue;
      out.push({ index: m.index, end: re.lastIndex, value: c });
    }
    return out;
  }

  // Palavras que dizem se um tempo é a DURAÇÃO TOTAL ou a ESPERA numa conexão.
  var WAIT_WORDS = /(paradas?|conex(?:[õo]es|[ãa]o)|escalas?|esperas?|layovers?|stopovers?|aguard(?:o|ar|e|ando)|intervalo|troca\s+de\s+(?:avi[ãa]o|aeronave)|tempo\s+(?:de|da|na|em)\s+(?:parada|conex[ãa]o|escala|espera))/i;
  var TOTAL_WORDS = /(dura[cç][ãa]o|tempo\s+(?:total|de\s+voo|de\s+viagem)|total\s+(?:de\s+)?(?:viagem|voo)|travel\s+time|duration)/i;
  function durationKind(text, index, end) {
    var lineStart = text.lastIndexOf('\n', index - 1) + 1;
    var before = text.slice(Math.max(lineStart, index - 28), index);
    var lineEnd = text.indexOf('\n', end); if (lineEnd < 0) lineEnd = text.length;
    var after = text.slice(end, Math.min(lineEnd, end + 22));
    // A palavra mais PRÓXIMA antes do tempo decide ("1 parada · Duração 7h15" = total).
    var w = -1, t = -1, m, re;
    re = new RegExp(WAIT_WORDS.source, 'gi'); while ((m = re.exec(before))) w = m.index;
    re = new RegExp(TOTAL_WORDS.source, 'gi'); while ((m = re.exec(before))) t = m.index;
    if (w >= 0 && w > t) return 'wait';
    if (t >= 0) return 'total';
    // "1h30 de conexão em BSB" / "2h de espera"
    if (/^\s*(?:de\s+|of\s+)?(?:parada|conex|escala|espera|layover|stopover)/i.test(after)) return 'wait';
    if (/^\s*(?:de\s+)?(?:dura[cç][ãa]o|voo\b|viagem)/i.test(after)) return 'total';
    return 'unknown';
  }
  function findDurations(text) {
    var out = [], m;
    var re = /\b(\d{1,2})[ \t]?h(?:oras?|rs?)?[ \t]?(?:e[ \t])?(\d{1,2})?[ \t]?(?:min(?:utos)?|m)?\b/gi;
    while ((m = re.exec(text))) {
      var whole = m[0];
      var kind = durationKind(text, m.index, re.lastIndex);
      var hasMin = /\d\s?(min|m)\b/i.test(whole) || /h\s?$/i.test(whole) || kind !== 'unknown' || /tempo|total/i.test(text.slice(Math.max(0, m.index - 14), m.index));
      if (!hasMin && m[1].length === 2 && m[2]) continue;  // 07h15 = horário
      var h = Number(m[1]), mi = Number(m[2] || 0);
      if (h > 60 || mi > 59 || (h === 0 && mi === 0)) continue;
      out.push({ index: m.index, end: re.lastIndex, value: h + 'h' + pad(mi), minutes: h * 60 + mi, kind: kind, labeled: kind === 'total' });
    }
    // Só minutos ("espera de 50 min", "conexão: 45min") — conta apenas como espera.
    re = /\b(\d{1,3})[ \t]?(?:min(?:utos)?|mins)\b/gi;
    while ((m = re.exec(text))) {
      var idx = m.index;
      if (out.some(function (o) { return idx >= o.index && idx < o.end; })) continue;
      if (/\d[ \t]?h[ \t]?$/i.test(text.slice(Math.max(0, idx - 4), idx))) continue;
      var k2 = durationKind(text, idx, re.lastIndex);
      var mins = Number(m[1]);
      if (k2 !== 'wait' || mins < 5 || mins > 1440) continue;
      out.push({ index: idx, end: re.lastIndex, value: Math.floor(mins / 60) + 'h' + pad(mins % 60), minutes: mins, kind: 'wait', labeled: false });
    }
    return out.sort(function (a, b) { return a.index - b.index; });
  }

  function findStops(text) {
    var out = [], m;
    var re = /\b(voo\s+direto|direto|sem\s+(?:escalas?|paradas?|conex(?:[õo]es|[ãa]o))|non-?stop|nonstop|directo)\b/gi;
    while ((m = re.exec(text))) out.push({ index: m.index, end: re.lastIndex, value: 0 });
    re = /\b(\d)\s*(?:parada|paradas|escalas?|conex(?:[õo]es|[ãa]o)|stops?|paradas?)\b/gi;
    while ((m = re.exec(text))) out.push({ index: m.index, end: re.lastIndex, value: Number(m[1]) });
    re = /\b(uma|duas|tr[eê]s)\s+(?:parada|paradas|escalas?|conex(?:[õo]es|[ãa]o))\b/gi;
    while ((m = re.exec(text))) out.push({ index: m.index, end: re.lastIndex, value: { uma: 1, duas: 2, tres: 3, 'três': 3 }[m[1].toLowerCase()] || 1 });
    return out.sort(function (a, b) { return a.index - b.index; });
  }

  function findFlightNumbers(text) {
    var out = [], m, re = new RegExp('\\b(' + AIRLINE_CODES + ')\\s?-?\\s?(\\d{2,4})\\b', 'g');
    while ((m = re.exec(text))) {
      var after = text.slice(re.lastIndex, re.lastIndex + 3);
      if (/^\s?(kg|mil|x\b)/i.test(after)) continue;
      out.push({ index: m.index, end: re.lastIndex, value: m[1] + m[2] });
    }
    return out;
  }

  function findMiles(text) {
    var out = [], m;
    var re = /(\d{1,3}(?:[.,\s]\d{3})+|\d{3,7})\s*(mil\s+)?(milhas|miles|pontos|pts|points|avios)\b/gi;
    while ((m = re.exec(text))) {
      var v = parseMiles(m[1], false);
      if (v !== null) out.push({ index: m.index, end: re.lastIndex, value: v });
    }
    re = /(\d{1,4}(?:[.,]\d{1,3})?)\s*mil\s+(milhas|pontos|miles)\b/gi;
    while ((m = re.exec(text))) {
      var v2 = parseMiles(m[1], true);
      if (v2 !== null && !out.some(function (o) { return o.index === m.index; })) out.push({ index: m.index, end: re.lastIndex, value: v2 });
    }
    re = /\b(milhas|pontos|miles|points)\s*(?:por\s+(?:adulto|passageiro|pessoa))?\s*[:=]?\s*(\d{1,3}(?:[.,\s]\d{3})+|\d{3,7})\b/gi;
    while ((m = re.exec(text))) {
      var v3 = parseMiles(m[2], false);
      if (v3 !== null && !out.some(function (o) { return Math.abs(o.index - m.index) < 25; })) out.push({ index: m.index, end: re.lastIndex, value: v3 });
    }
    return out.sort(function (a, b) { return a.index - b.index; });
  }

  function findMoney(text) {
    var out = [], m;
    var re = /(R\$|BRL|US\$|USD|\$|€|EUR)\s?(\d{1,3}(?:\.\d{3})+(?:,\d{2})?(?![\d.,]?\d)|\d{1,3}(?:\.\d{3})*(?:,\d{2})|\d+(?:,\d{2})|\d{1,3}(?:,\d{3})*(?:\.\d{2})(?!\d)|\d+(?:\.\d{2})?(?!\d))/g;
    while ((m = re.exec(text))) {
      var lineStart = text.lastIndexOf('\n', m.index) + 1, lineEnd = text.indexOf('\n', m.index); if (lineEnd < 0) lineEnd = text.length;
      var prevLineStart = text.lastIndexOf('\n', Math.max(0, lineStart - 2)) + 1;
      var line = text.slice(lineStart, lineEnd);
      var near = text.slice(Math.max(lineStart, m.index - 40), Math.min(lineEnd, re.lastIndex + 30)).toLowerCase();
      var around = text.slice(prevLineStart, lineEnd).toLowerCase();
      var currency = /R\$|BRL/.test(m[1]) ? 'BRL' : (/€|EUR/.test(m[1]) ? 'EUR' : 'USD');
      out.push({
        index: m.index, end: re.lastIndex, value: parseMoneyBR(m[2]), currency: currency,
        taxWord: /taxa|taxas|embarque|\btax|impost|fee/.test(near),
        tax: /taxa|taxas|embarque|\btax|impost|fee/.test(near) || /(milhas|pontos|pts|miles)\s*\+\s*$/i.test(text.slice(Math.max(lineStart, m.index - 25), m.index)) || /^\s*\+/.test(text.slice(Math.max(lineStart, m.index - 3), m.index)),
        total: /total|valor\s+final|a\s+pagar|pre[cç]o\s+final/.test(around),
        perPax: /por\s+(adulto|passageiro|pessoa)|\/\s*(adulto|pessoa|pax)/.test(near),
        line: line
      });
    }
    return out;
  }

  // ---------------------------------------------------------------- blocos (ida / volta / trechos)
  var MARKER_RE = /(^|\n|\s)(voo\s+de\s+ida|voo\s+de\s+volta|selecione\s+(?:a|o|sua|seu)\s+(?:voo\s+de\s+)?(?:ida|volta)|ida|volta|retorno|partida|regresso|trecho\s*(\d)|outbound|return|departure|inbound|vuelta)\b(?!\s*(?:e|\/|&|-)\s*(?:volta|ida))/gi;
  function findMarkers(text) {
    var out = [], m;
    MARKER_RE.lastIndex = 0;
    while ((m = MARKER_RE.exec(text))) {
      var word = m[2].toLowerCase();
      var idx = m.index + m[1].length;
      var before = text.slice(Math.max(0, idx - 12), idx).toLowerCase();
      if (/(ida|volta)\s*(e|\/|&|-)\s*$/.test(before)) continue;   // "ida e volta"
      if (/(data|dia|hor[aá]rio)\s+(de|da)\s*$/.test(before) && !/^(ida|volta)$/.test(word)) continue;
      var kind = /volta|retorno|return|inbound|regresso|vuelta/.test(word) ? 'return' : (m[3] ? 'segment' : 'outbound');
      out.push({ index: idx, kind: kind, n: m[3] ? Number(m[3]) : null, word: m[2] });
    }
    // Só conta como divisão se ficar no começo de linha ou seguido de data/":".
    return out.filter(function (mk) {
      var lineStart = text.lastIndexOf('\n', mk.index - 1) + 1;
      var prefix = text.slice(lineStart, mk.index).trim();
      var tail = text.slice(mk.index, mk.index + 40);
      return prefix.length <= 4 || /^[^\n]{0,30}(\d{1,2}\s*[\/-]|\d{1,2}\s*(de\s+)?[a-z]{3}|:)/i.test(tail);
    });
  }

  function groupOf(code, ctx) {
    var c = String(code || '').toUpperCase();
    var set = {}; set[c] = true;
    (ctx.cityGroups || []).forEach(function (g) {
      var codes = [g.code].concat((g.airports || []).map(function (a) { return a.code; })).filter(Boolean);
      if (codes.indexOf(c) >= 0) codes.forEach(function (x) { set[x] = true; });
    });
    return set;
  }

  function splitBlocks(text, segs, tokens, ctx) {
    var S = Math.max(1, segs.length);
    var markers = findMarkers(text);
    var bounds = [];
    if (markers.length) {
      var lastSeg = -1;
      markers.forEach(function (mk) {
        var segIndex;
        if (mk.kind === 'return') segIndex = S - 1;
        else if (mk.kind === 'segment') segIndex = Math.min(S - 1, Math.max(0, mk.n - 1));
        else segIndex = 0;
        if (S > 2 && mk.kind === 'outbound' && lastSeg >= 0) segIndex = Math.min(S - 1, lastSeg + 1);
        // Marcador repetido do mesmo trecho (ex.: "Ida" no cabeçalho e no cartão): usa o último que tem horário depois.
        bounds = bounds.filter(function (b) { return b.seg !== segIndex; });
        bounds.push({ index: mk.index, seg: segIndex });
        lastSeg = segIndex;
      });
      bounds.sort(function (a, b) { return a.index - b.index; });
      // descarta marcador sem nenhum horário até o próximo marcador
      bounds = bounds.filter(function (b, i) {
        var end = i + 1 < bounds.length ? bounds[i + 1].index : text.length;
        return tokens.times.some(function (t) { return t.index >= b.index && t.index < end; });
      });
    }
    if (!bounds.length && S > 1) {
      // Sem marcadores: começa um bloco onde aparece a ORIGEM de cada trecho.
      var pos = 0, found = [];
      for (var k = 0; k < S; k++) {
        var grp = groupOf(segs[k].origin, ctx);
        var hit = tokens.airports.filter(function (a) { return a.index >= pos && grp[a.value]; })[0];
        if (!hit) { found = []; break; }
        var lineStart = text.lastIndexOf('\n', hit.index) + 1;
        found.push({ index: Math.max(lineStart, pos), seg: k });
        pos = hit.end + 1;
        var destGrp = groupOf(segs[k].destination, ctx);
        var destHit = tokens.airports.filter(function (a) { return a.index >= pos && destGrp[a.value]; })[0];
        if (destHit) pos = destHit.end;
      }
      if (found.length === S && tokens.times.filter(function (t) { return t.index >= found[1].index; }).length) {
        for (var f = 1; f < found.length; f++) {
          var prevEnd = found[f].index - 1, prevStart = text.lastIndexOf('\n', prevEnd - 1) + 1;
          var hasDate = tokens.dates.some(function (d) { return d.index >= prevStart && d.index < prevEnd; });
          var hasTime = tokens.times.some(function (t) { return t.index >= prevStart && t.index < prevEnd; });
          if (prevStart > found[f - 1].index && hasDate && !hasTime) found[f].index = prevStart;
        }
        bounds = found;
      }
    }
    if (!bounds.length && S > 1 && tokens.times.length >= 2 * S) {
      // Último recurso: divide os horários em pares, na ordem.
      var per = Math.floor(tokens.times.length / S);
      for (var j = 0; j < S; j++) {
        var t0 = tokens.times[j * per];
        var ls = text.lastIndexOf('\n', t0.index) + 1;
        bounds.push({ index: j === 0 ? 0 : ls, seg: j, guessed: true });
      }
    }
    if (!bounds.length) bounds = [{ index: 0, seg: 0 }];
    if (bounds[0].index > 0 && !markers.length) bounds[0].index = 0;
    return bounds.map(function (b, i) {
      return { seg: b.seg, start: b.index, end: i + 1 < bounds.length ? bounds[i + 1].index : text.length, guessed: !!b.guessed };
    });
  }

  function within(list, b) { return list.filter(function (t) { return t.index >= b.start && t.index < b.end; }); }

  function pickFare(text, fares) {
    var lower = stripAccents(text.toLowerCase());
    var best = null;
    (fares || []).forEach(function (f) {
      var key = stripAccents(String(f).toLowerCase()).trim();
      if (!key) return;
      var re = new RegExp('(^|[^a-z])' + key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+') + '([^a-z]|$)');
      if (re.test(lower) && (!best || key.length > stripAccents(best.toLowerCase()).length)) best = f;
    });
    if (best) return best;
    // Nomes diferentes no print: procura um apelido que exista nas opções desta cia
    var has = function (name) { return (fares || []).filter(function (f) { return stripAccents(String(f).toLowerCase()) === name; })[0] || null; };
    var ALIAS = [
      [/\b(basic|basica|basico|promo|economy\s+light|light)\b/, ['light', 'azul', 'sem bagagem']],
      [/\b(top|full\s+flex|flexivel|flexible)\b/, ['full', 'flex', 'azul super', 'com bagagem']],
      [/\b(classic|classica|standard|plus|smart|mais\s+azul)\b/, ['classic', 'standard', 'plus', 'mais azul', 'com bagagem']],
      [/\b(max|premium\s+economy|executiva|business)\b/, ['business', 'premium business', 'azul super', 'com bagagem']]
    ];
    for (var a = 0; a < ALIAS.length; a++) {
      if (!ALIAS[a][0].test(lower)) continue;
      for (var b = 0; b < ALIAS[a][1].length; b++) { var hit = has(ALIAS[a][1][b]); if (hit) return hit; }
    }
    // Só "Com/Sem bagagem": decide pelo que o print diz da mala despachada
    var com = has('com bagagem'), sem = has('sem bagagem');
    if (com || sem) {
      if (/(sem|nao\s+inclui|0)\s+(bagagem|mala)s?\s+despachada|bagagem\s+despachada\s*(:\s*)?(nao\s+inclu|0\b)|somente\s+(bagagem|mala)\s+de\s+mao|apenas\s+(bagagem|mala)\s+de\s+mao|sem\s+bagagem/.test(lower)) return sem;
      if (/([1-3]|uma|duas)\s+(bagagens?|malas?)\s+(despachadas?|de\s+23|ate\s+23)|bagagem\s+despachada\s+inclu|23\s?kg|com\s+bagagem/.test(lower)) return com;
    }
    return null;
  }
  function pickCabin(text) {
    var t = stripAccents(text.toLowerCase());
    if (/premium\s+econom/.test(t)) return 'Premium Economy';
    if (/primeira\s+classe|first\s+class/.test(t)) return 'Primeira classe';
    if (/executiva/.test(t)) return 'Executiva';
    if (/\bbusiness\s+class\b|classe\s+business/.test(t)) return 'Business';
    if (/econ[oô]mica|\beconomy\b|turista/.test(t)) return 'Econômica';
    return null;
  }
  function sumOrTotal(list, perBlock) {
    if (!list.length) return null;
    var totals = list.filter(function (x) { return x.total; });
    if (totals.length) return totals[totals.length - 1].value;
    if (perBlock.length > 1 && perBlock.every(function (v) { return v !== null; })) return Math.round(perBlock.reduce(function (a, b) { return a + b; }, 0) * 100) / 100;
    return list[0].value;
  }

  // ---------------------------------------------------------------- principal
  function parse(rawText, ctx) {
    ctx = ctx || {};
    var text = normalize(rawText);
    var segs = (ctx.segments && ctx.segments.length ? ctx.segments : [{ origin: '', destination: '' }]).map(function (s) {
      return { origin: String(s.origin || '').toUpperCase(), destination: String(s.destination || '').toUpperCase(), date: s.date || '' };
    });
    var extra = {};
    segs.forEach(function (s) { if (s.origin) extra[s.origin] = true; if (s.destination) extra[s.destination] = true; });
    (ctx.cityGroups || []).forEach(function (g) { if (g.code) extra[g.code] = true; (g.airports || []).forEach(function (a) { extra[a.code] = true; }); });

    var tokens = {
      dates: findDates(text, ctx.today),
      times: findTimes(text),
      airports: findAirports(text, extra),
      durations: findDurations(text),
      stops: findStops(text),
      flights: findFlightNumbers(text),
      miles: findMiles(text),
      money: findMoney(text)
    };
    tokens.times = tokens.times.filter(function (t) { return !tokens.dates.some(function (d) { return t.index >= d.index && t.index < d.end; }); });
    var blocks = splitBlocks(text, segs, tokens, ctx);
    var warnings = [];
    var headerDates = tokens.dates.filter(function (d) { return d.index < blocks[0].start; });
    var result = { segments: [], warnings: warnings, text: text };
    var milesPerBlock = [], taxPerBlock = [];

    blocks.forEach(function (b, bi) {
      var seg = segs[b.seg] || segs[0];
      var times = within(tokens.times, b);
      var dates = within(tokens.dates, b);
      var stops = within(tokens.stops, b);
      var durs = within(tokens.durations, b);
      var airports = within(tokens.airports, b);
      var flights = within(tokens.flights, b);
      var miles = within(tokens.miles, b);
      var taxes = within(tokens.money, b).filter(function (x) { return x.tax; });
      milesPerBlock.push(miles.length ? miles[0].value : null);
      taxPerBlock.push(taxes.length ? taxes[0].value : null);

      var out = { seg: b.seg, origin: seg.origin, destination: seg.destination };
      var dep = times[0] || null;
      var arr = times.length > 1 ? times[times.length - 1] : null;
      // Data: a primeira data antes do 1º horário do bloco; senão a do cabeçalho; senão a do trecho.
      var date = dates.filter(function (d) { return !dep || d.index <= dep.index + 2; })[0] || dates[0] || null;
      var dateValue = date ? date.value : (headerDates[b.seg] ? headerDates[b.seg].value : (headerDates.length === 1 && bi === 0 ? headerDates[0].value : (seg.date || '')));
      if (dep) out.departure_time = dep.value;
      if (dateValue) out.date = dateValue;
      if (arr) {
        out.arrival_time = arr.value;
        var plus = arr.plus;
        var arrDate = dates.filter(function (d) { return d.index > dep.index && d.index < arr.end + 30 && d.value !== dateValue; })[0];
        if (arrDate) out.arrival_date = arrDate.value;
        else if (dateValue) {
          if (!plus && arr.value < dep.value) plus = 1;
          out.arrival_date = plus ? addDays(dateValue, plus) : dateValue;
        }
      }
      // Paradas
      var origGrp = groupOf(seg.origin, ctx), destGrp = groupOf(seg.destination, ctx);
      var mid = [];
      airports.forEach(function (a) { if (!origGrp[a.value] && !destGrp[a.value] && mid.indexOf(a.value) < 0) mid.push(a.value); });
      var seenCodes = airports.map(function (a) { return a.value; });
      // Rota do print diferente da opção: o 1º/último aeroporto lido é origem/destino, não parada.
      if (seg.destination && seenCodes.length && !seenCodes.some(function (c) { return destGrp[c]; }) && mid.length) {
        var lastCode = seenCodes[seenCodes.length - 1];
        if (mid.indexOf(lastCode) >= 0) { mid.splice(mid.indexOf(lastCode), 1); warnings.push('O destino no print é ' + lastCode + ', mas o desta opção é ' + seg.destination + '. Confira se é o voo certo.'); out.found_destination = lastCode; }
      }
      if (seg.origin && seenCodes.length && !seenCodes.some(function (c) { return origGrp[c]; }) && mid.length) {
        var firstCode = seenCodes[0];
        if (mid.indexOf(firstCode) >= 0) { mid.splice(mid.indexOf(firstCode), 1); out.found_origin = firstCode; }
      }
      var count = null;
      var numbered = stops.filter(function (s) { return s.value > 0; });
      if (numbered.length) count = numbered[0].value;
      else if (stops.length) count = 0;
      if (count === null && mid.length && seg.origin) count = mid.length;
      if (count === null && times.length === 2 && seg.origin) count = 0;
      if (count !== null) out.stops = count;
      if (count && mid.length) out.stop_airports = mid.slice(0, count);
      var dur = durs.filter(function (d) { return d.kind === 'total'; })[0] || durs.filter(function (d) { return d.kind === 'unknown'; })[0];
      if (dur) out.duration = dur.value;
      // Espera em cada conexão ("parada de 1h30", "tempo de conexão 2h10", "espera de 50 min"...)
      var waits = durs.filter(function (d) { return d.kind === 'wait'; }).map(function (d) { return d.value; });
      if (waits.length) {
        if (out.stops === undefined || out.stops === null || out.stops < waits.length) {
          if (!(out.stops > 0)) out.stops = Math.max(waits.length, (out.stop_airports || []).length);
        }
        out.stop_waits = waits.slice(0, Math.max(out.stops || 0, 1));
        if (out.stops > 0 && !out.stop_airports && mid.length) out.stop_airports = mid.slice(0, out.stops);
      }
      if (flights.length) out.flight_numbers = flights.map(function (f) { return f.value; }).filter(function (v, i, a) { return a.indexOf(v) === i; });
      var codesSeen = airports.map(function (a) { return a.value; });
      if (seg.origin && codesSeen.length && !codesSeen.some(function (c) { return origGrp[c]; })) warnings.push('A origem no print é ' + (out.found_origin || codesSeen[0]) + ', mas a desta opção é ' + seg.origin + '. Confira se é o voo certo.');
      if (b.guessed) out.guessed = true;
      result.segments.push(out);
    });
    if (blocks.length < segs.length && segs.length > 1) warnings.push('O print parece ter ' + blocks.length + ' trecho(s), mas esta opção tem ' + segs.length + '. Os outros ficam como estão.');

    var allMiles = tokens.miles;
    var miles = allMiles.length ? (function () {
      var totals = allMiles.filter(function (m) { return /total/i.test(text.slice(Math.max(0, m.index - 30), m.end + 10)); });
      if (totals.length) return totals[totals.length - 1].value;
      var pb = milesPerBlock.filter(function (v) { return v !== null; });
      if (blocks.length > 1 && pb.length === blocks.length) return pb.reduce(function (a, c) { return a + c; }, 0);
      return allMiles[0].value;
    })() : null;
    if (miles !== null) result.miles = miles;
    // "18.900 pontos + R$ 320,00" e, em outra linha, "Taxas e impostos R$ 62,14":
    // o primeiro é o dinheiro (Azul Pontos + Dinheiro); a taxa é o que tem a palavra.
    var labeledTax = tokens.money.filter(function (x) { return x.taxWord && x.currency === 'BRL'; });
    if (labeledTax.length) tokens.money.forEach(function (x) { if (x.tax && !x.taxWord) { x.tax = false; x.cashPlus = true; } });
    var taxList = tokens.money.filter(function (x) { return x.tax && x.currency === 'BRL'; });
    var tax = sumOrTotal(taxList, taxPerBlock.length === blocks.length ? taxPerBlock : []);
    if (tax !== null) result.taxes = tax;
    var cash = tokens.money.filter(function (x) { return !x.tax && x.currency === 'BRL' && x.value > 0; });
    var plusCash = cash.filter(function (x) { return x.cashPlus; });
    if (plusCash.length) result.cash_with_points = plusCash.reduce(function (a, x) { return a + x.value; }, 0);
    if (cash.length) {
      var tot = cash.filter(function (x) { return x.total; });
      result.cash_price = (tot.length ? tot[tot.length - 1] : cash.reduce(function (a, b) { return b.value > a.value ? b : a; })).value;
    }
    var fare = pickFare(text, ctx.fares);
    if (fare) result.fare_brand = fare;
    var cabin = pickCabin(text);
    if (cabin) result.cabin = cabin;
    var pax = /(\d)\s*(adultos?|passageiros?|pessoas?)\b/i.exec(text);
    if (pax) result.passengers = Number(pax[1]);
    return result;
  }

  // Vários prints/PDFs de uma vez (ex.: um da ida, outro da volta, outro do preço).
  // Coloca cada texto na ordem dos trechos (pelos aeroportos e por "ida/volta")
  // e lê tudo junto, como se fosse um print só.
  function segmentOrder(text, ctx) {
    var t = normalize(text);
    var segs = ctx.segments || [];
    var codes = findAirports(t, null).concat(findAirports(t, (function () { var e = {}; segs.forEach(function (s) { e[String(s.origin || '').toUpperCase()] = 1; e[String(s.destination || '').toUpperCase()] = 1; }); return e; })()))
      .sort(function (a, b) { return a.index - b.index; });
    var mk = findMarkers(t);
    var hits = [];
    for (var k = 0; k < segs.length; k++) {
      var o = groupOf(segs[k].origin, ctx), d = groupOf(segs[k].destination, ctx);
      // ida e volta têm os mesmos aeroportos invertidos: vale o que aparece PRIMEIRO.
      var oi = codes.findIndex(function (c) { return o[c.value]; });
      var di = codes.findIndex(function (c, i) { return i > oi && d[c.value]; });
      if (oi >= 0 && di > oi) hits.push({ k: k, at: codes[oi].index });
    }
    hits.sort(function (a, b) { return a.at - b.at; });
    var firstAt = hits.length ? hits[0].at : -1;
    var single = hits.length >= 1 && !mk.length && hits.filter(function (h) { return h.at === firstAt; }).length >= 1;
    if (hits.length) return { k: hits[0].k, single: single && (hits.length === 1 || codes.filter(function (c) { return groupOf(segs[hits[0].k].origin, ctx)[c.value]; }).length === 1) };
    if (mk.length && mk[0].kind === 'return') return { k: Math.max(0, segs.length - 1), single: false };
    if (mk.length && mk[0].kind === 'segment') return { k: Math.max(0, (mk[0].n || 1) - 1), single: false };
    if (mk.length) return { k: 0, single: false };
    return { k: 999, single: false }; // sem trecho (ex.: só o resumo do preço): vai para o fim
  }
  function markerFor(k, S) { return S <= 1 ? '' : (S === 2 ? (k === 0 ? 'Ida:' : 'Volta:') : 'Trecho ' + (k + 1) + ':'); }
  function parseMany(texts, ctx) {
    ctx = ctx || {};
    var list = (texts || []).filter(function (x) { return String(x || '').trim(); });
    var S = (ctx.segments || []).length;
    var ordered = list.map(function (text, i) { var o = segmentOrder(text, ctx); return { text: text, i: i, k: o.k, single: o.single }; })
      .sort(function (a, b) { return a.k - b.k || a.i - b.i; });
    if (list.length > 1) ordered.forEach(function (o) { if (o.single && o.k < 999 && markerFor(o.k, S)) o.text = markerFor(o.k, S) + '\n' + o.text; });
    var result = parse(ordered.map(function (o) { return o.text; }).join('\n\n'), ctx);
    result.files_order = ordered.map(function (o) { return o.i; });
    return result;
  }

  var api = { parse: parse, parseMany: parseMany, _internals: { findMarkers: findMarkers, findDates: findDates, findTimes: findTimes, findMiles: findMiles, findMoney: findMoney, findStops: findStops, findDurations: findDurations, normalize: normalize, findAirports: findAirports, findFlightNumbers: findFlightNumbers, stripAccents: stripAccents, parseMoneyBR: parseMoneyBR, addDays: addDays, airportName: function (c) { return CODES[c] || ''; } } };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.DBMFlightParser = api;
})(typeof window !== 'undefined' ? window : globalThis);
