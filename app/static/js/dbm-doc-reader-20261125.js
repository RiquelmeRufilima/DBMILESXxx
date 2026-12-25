/*
 * DBMILESX - leitura de prints e PDFs NO PRÓPRIO NAVEGADOR.
 * Devolve só o TEXTO de cada arquivo. O arquivo/imagem não é enviado ao
 * servidor nem guardado: depois da leitura nada fica salvo, nem a imagem.
 *   DBMDocReader.read(files, { onStatus, onProgress }) -> [{ name, text, pdf }]
 */
(function () {
  'use strict';
  var BASE = '/static/vendor/leitor-voo/';
  var tLoading = null, pLoading = null, worker = null, onLog = null;

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script'); s.src = src; s.onload = resolve;
      s.onerror = function () { reject(new Error('Não consegui carregar o leitor (' + src + ').')); };
      document.head.appendChild(s);
    });
  }
  function tesseract() { if (!tLoading) tLoading = (window.Tesseract ? Promise.resolve() : loadScript(BASE + 'tesseract.min.js')).then(function () { return window.Tesseract; }); return tLoading; }
  function pdfjs() { if (!pLoading) pLoading = import(BASE + 'pdf.min.js').then(function (lib) { lib.GlobalWorkerOptions.workerSrc = BASE + 'pdf.worker.min.js'; return lib; }); return pLoading; }

  function prepareImage(blob) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(blob), img = new Image();
      img.onload = function () {
        var scale = img.width > 3200 ? 3200 / img.width : Math.max(1, Math.min(2.5, 2800 / img.width));
        var c = document.createElement('canvas'); c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
        var g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(img, 0, 0, c.width, c.height);
        var data = g.getImageData(0, 0, c.width, c.height), d = data.data, dark = 0;
        for (var i = 0; i < d.length; i += 4) { var y = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2]; if (y < 110) dark++; d[i] = d[i + 1] = d[i + 2] = y; }
        if (dark > (d.length / 4) * 0.5) for (var j = 0; j < d.length; j += 4) { d[j] = d[j + 1] = d[j + 2] = 255 - d[j]; }
        g.putImageData(data, 0, 0);
        URL.revokeObjectURL(url); img.src = '';
        resolve(c);
      };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('Imagem inválida ou formato não suportado.')); };
      img.src = url;
    });
  }
  async function ocr(canvas, label, cb) {
    var T = await tesseract();
    if (!worker) {
      cb.onStatus && cb.onStatus('Preparando o leitor (só na primeira vez)…');
      worker = await T.createWorker(['por', 'eng'], 1, {
        workerPath: BASE + 'worker.min.js', corePath: BASE + 'core/', langPath: BASE + 'lang/', gzip: false,
        logger: function (m) { if (m.status === 'recognizing text' && onLog) onLog(m.progress); }
      });
      await worker.setParameters({ tessedit_pageseg_mode: '4', preserve_interword_spaces: '1', user_defined_dpi: '300' });
    }
    onLog = function (p) { cb.onProgress && cb.onProgress(p); cb.onStatus && cb.onStatus(label + '… ' + Math.round(p * 100) + '%'); };
    cb.onStatus && cb.onStatus(label + '…');
    var res = await worker.recognize(canvas);
    canvas.width = canvas.height = 0; // libera a imagem da memória
    return res.data.text || '';
  }
  async function pdfText(file, label, cb) {
    var lib = await pdfjs();
    var doc = await lib.getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
    var pages = Math.min(doc.numPages, 8), all = [];
    for (var p = 1; p <= pages; p++) {
      cb.onStatus && cb.onStatus(label + ' — página ' + p + ' de ' + pages); cb.onProgress && cb.onProgress(p / pages);
      var page = await doc.getPage(p), content = await page.getTextContent(), rows = [];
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
        var vp = page.getViewport({ scale: 2.2 }), c = document.createElement('canvas'); c.width = vp.width; c.height = vp.height;
        await page.render({ canvasContext: c.getContext('2d'), viewport: vp }).promise;
        text = await ocr(c, label + ' — página ' + p, cb);
      }
      all.push(text);
    }
    await doc.destroy();
    return all.join('\n\n');
  }

  async function read(fileList, cb) {
    cb = cb || {};
    var files = Array.prototype.filter.call(fileList || [], Boolean).slice(0, 10), out = [], errors = [];
    for (var i = 0; i < files.length; i++) {
      var f = files[i];
      var isPdf = f.type === 'application/pdf' || /\.pdf$/i.test(f.name || '');
      var isImg = /^image\//.test(f.type) || /\.(png|jpe?g|webp|bmp|gif)$/i.test(f.name || '');
      var name = f.name && f.name !== 'image.png' ? f.name : (isPdf ? 'PDF' : 'Print');
      if (!isPdf && !isImg) { errors.push(name + ': envie imagem (print) ou PDF.'); continue; }
      if (f.size > 25 * 1024 * 1024) { errors.push(name + ': muito grande (máx. 25 MB).'); continue; }
      var label = files.length > 1 ? 'Lendo arquivo ' + (i + 1) + ' de ' + files.length : (isPdf ? 'Lendo o PDF' : 'Lendo o print');
      try {
        var text = isPdf ? await pdfText(f, label, cb) : (window.DBMOcrPrep
          ? await window.DBMOcrPrep.recognize(await window.DBMOcrPrep.fromBlob(f), function (c, i) { return ocr(c, i ? label + ' (parte ' + (i + 1) + ')' : label, cb); })
          : await ocr(await prepareImage(f), label, cb));
        if (text.trim()) out.push({ name: name, text: text, pdf: isPdf }); else errors.push(name + ': nenhum texto encontrado (print muito pequeno ou borrado?).');
      } catch (e) { errors.push(name + ': ' + (e && e.message ? e.message : e)); }
    }
    return { items: out, errors: errors };
  }
  window.DBMDocReader = { read: read };
})();
