/*
 * DBMILESX - preparo da imagem para o OCR (roda no navegador; nada é salvo).
 * - amplia prints pequenos/largos e passa para tons de cinza;
 * - inverte só as ÁREAS escuras (cabeçalho colorido, botões, tema escuro);
 * - recorta as faixas escuras (ex.: cabeçalho com localizador em texto branco)
 *   e prepara uma versão com fundo clareado, lida à parte.
 *   DBMOcrPrep.fromBlob(blob) -> Promise<{ main: canvas, bands: [{canvas, top}] }>
 *   DBMOcrPrep.recognize(prep, recognizeFn) -> Promise<texto>
 */
(function () {
  'use strict';
  function luminance(c) {
    var g = c.getContext('2d'), d = g.getImageData(0, 0, c.width, c.height).data, Y = new Float32Array(c.width * c.height);
    for (var i = 0, p = 0; i < d.length; i += 4, p++) Y[p] = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
    return Y;
  }
  function toCanvas(Y, W, H) {
    var c = document.createElement('canvas'); c.width = W; c.height = H;
    var g = c.getContext('2d'), img = g.createImageData(W, H), d = img.data;
    for (var i = 0, p = 0; p < Y.length; i += 4, p++) { var v = Y[p] < 0 ? 0 : Y[p] > 255 ? 255 : Y[p]; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; }
    g.putImageData(img, 0, 0); return c;
  }
  function prepare(img) {
    var scale = img.width > 3200 ? 3200 / img.width : Math.max(1, Math.min(2.5, 2800 / img.width));
    var W = Math.round(img.width * scale), H = Math.round(img.height * scale);
    var c = document.createElement('canvas'); c.width = W; c.height = H;
    var g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(img, 0, 0, W, H);
    var Y = luminance(c); c.width = c.height = 0;
    var T = Math.max(48, Math.round(26 * scale)), cols = Math.ceil(W / T), rows = Math.ceil(H / T);
    var med = new Uint8Array(cols * rows), hist = new Uint32Array(256), darkTiles = 0;
    for (var ty = 0; ty < rows; ty++) for (var tx = 0; tx < cols; tx++) {
      hist.fill(0); var n = 0, y1 = Math.min(H, (ty + 1) * T), x1 = Math.min(W, (tx + 1) * T);
      for (var y = ty * T; y < y1; y += 2) for (var x = tx * T; x < x1; x += 2) { hist[Y[y * W + x] | 0]++; n++; }
      var acc = 0, m = 0; for (var k = 0; k < 256; k++) { acc += hist[k]; if (acc >= n / 2) { m = k; break; } }
      med[ty * cols + tx] = m; if (m < 120) darkTiles++;
    }
    var allDark = darkTiles > cols * rows * 0.5;
    // Um bloco só conta como "fundo escuro" se a vizinhança também for escura
    // (texto grande em negrito sobre fundo branco não pode ser invertido).
    var raw = med.slice();
    for (ty = 0; ty < rows; ty++) for (tx = 0; tx < cols; tx++) {
      var vals = [];
      for (var dy = -1; dy <= 1; dy++) for (var dx = -1; dx <= 1; dx++) { var yy = ty + dy, xx = tx + dx; if (yy >= 0 && yy < rows && xx >= 0 && xx < cols) vals.push(raw[yy * cols + xx]); }
      vals.sort(function (a, b) { return a - b; });
      if (raw[ty * cols + tx] < 120 && vals[Math.floor(vals.length / 2)] >= 120) med[ty * cols + tx] = 255 - raw[ty * cols + tx] > 128 ? 200 : raw[ty * cols + tx] + 120;
    }
    // 1) imagem principal: tema escuro inteiro -> inverte tudo; senão inverte só os blocos escuros
    var main = new Float32Array(Y.length);
    for (ty = 0; ty < rows; ty++) for (tx = 0; tx < cols; tx++) {
      var inv = allDark || med[ty * cols + tx] < 120; y1 = Math.min(H, (ty + 1) * T); x1 = Math.min(W, (tx + 1) * T);
      for (y = ty * T; y < y1; y++) for (x = tx * T; x < x1; x++) { var p = y * W + x; main[p] = inv ? 255 - Y[p] : Y[p]; }
    }
    // 2) faixas escuras (linhas de blocos com muito fundo escuro), lidas à parte com fundo clareado
    var bands = [];
    if (!allDark) {
      var start = -1;
      for (ty = 0; ty <= rows; ty++) {
        var dk = 0; if (ty < rows) for (tx = 0; tx < cols; tx++) if (med[ty * cols + tx] < 120) dk++;
        var isBand = ty < rows && dk >= cols * 0.35;
        if (isBand && start < 0) start = ty;
        if (!isBand && start >= 0) {
          var top = Math.max(0, start * T - Math.round(T / 3)), bot = Math.min(H, ty * T + Math.round(T / 3));
          if (bot - top < H * 0.6 && bands.length < 4) {
            var bh = bot - top, B = new Float32Array(W * bh);
            for (var by = 0; by < bh; by++) for (x = 0; x < W; x++) {
              var tyy = Math.floor((top + by) / T), txx = Math.floor(x / T), mm = med[Math.min(rows - 1, tyy) * cols + txx];
              var dark = mm < 120, bg = Math.max(40, dark ? 255 - mm : mm), v = Y[(top + by) * W + x];
              v = (dark ? 255 - v : v) * 255 / bg; B[by * W + x] = v > 255 ? 255 : v;
            }
            bands.push({ canvas: toCanvas(B, W, bh), top: top / H });
          }
          start = -1;
        }
      }
    }
    return { main: toCanvas(main, W, H), bands: bands };
  }
  function fromBlob(blob) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(blob), img = new Image();
      img.onload = function () { try { var r = prepare(img); URL.revokeObjectURL(url); img.src = ''; resolve(r); } catch (e) { URL.revokeObjectURL(url); reject(e); } };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('Imagem inválida ou formato não suportado.')); };
      img.src = url;
    });
  }
  // Lê a imagem principal e as faixas escuras; o texto das faixas entra na posição delas (topo/fim).
  async function recognize(prep, rec) {
    var main = await rec(prep.main, 0);
    var before = [], after = [];
    for (var i = 0; i < prep.bands.length; i++) {
      var t = await rec(prep.bands[i].canvas, i + 1);
      if (t && t.trim()) (prep.bands[i].top < 0.5 ? before : after).push(t.trim());
      prep.bands[i].canvas.width = prep.bands[i].canvas.height = 0;
    }
    prep.main.width = prep.main.height = 0;
    return before.concat([main]).concat(after).join('\n\n');
  }
  window.DBMOcrPrep = { fromBlob: fromBlob, recognize: recognize };
})();
