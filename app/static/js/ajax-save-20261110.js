/* Salvar sem recarregar: formulários com data-ajax-save="1" são enviados em
 * segundo plano e mostram um aviso rápido. Selects com data-ajax-autosave
 * salvam assim que a opção muda. Sem JavaScript, o formulário funciona como antes. */
(() => {
  if (window.dbmToast) return;

  const box = document.createElement('div');
  box.className = 'dbm-toast-stack';
  box.setAttribute('role', 'status');
  box.setAttribute('aria-live', 'polite');
  document.body.append(box);
  const style = document.createElement('style');
  style.textContent = `
  .dbm-toast-stack{position:fixed;right:16px;bottom:16px;z-index:10000;display:grid;gap:8px;max-width:min(380px,calc(100vw - 32px))}
  .dbm-toast{padding:12px 16px;border-radius:12px;font-weight:600;font-size:.9rem;box-shadow:0 12px 30px rgba(0,0,0,.3);background:#0f5132;color:#eafff3;border:1px solid #1f8a57;animation:dbmToastIn .18s ease-out}
  .dbm-toast.is-error{background:#5c1515;color:#ffecec;border-color:#b42323}
  @keyframes dbmToastIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
  form[data-ajax-save].is-saving{opacity:.6;pointer-events:none}
  form[data-ajax-save].is-saved select{outline:2px solid #22c55e;outline-offset:1px;transition:outline-color .6s}
  `;
  document.head.append(style);

  window.dbmToast = (message, type = 'success') => {
    const el = document.createElement('div');
    el.className = 'dbm-toast' + (type === 'error' ? ' is-error' : '');
    el.textContent = message;
    box.append(el);
    setTimeout(() => el.remove(), type === 'error' ? 6000 : 3000);
  };

  async function save(form) {
    if (form.classList.contains('is-saving')) return;
    form.classList.add('is-saving');
    try {
      const res = await fetch(form.action, {
        method: 'POST',
        body: new FormData(form),
        credentials: 'same-origin',
        headers: {'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'},
      });
      let data = {};
      try { data = await res.json(); } catch (_) { data = {}; }
      if (!res.ok || data.ok === false) throw new Error(data.message || 'Não foi possível salvar.');
      window.dbmToast(data.message || 'Salvo.');
      form.classList.add('is-saved');
      setTimeout(() => form.classList.remove('is-saved'), 1200);
      form.dispatchEvent(new CustomEvent('dbm:ajax-saved', {bubbles: true, detail: data}));
    } catch (err) {
      window.dbmToast(err.message || 'Não foi possível salvar. Tente de novo.', 'error');
    } finally {
      form.classList.remove('is-saving');
    }
  }

  // Captura: roda antes dos avisos globais de carregamento.
  document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.dataset.ajaxSave !== '1') return;
    event.preventDefault();
    event.stopImmediatePropagation();
    save(form);
  }, true);

  document.addEventListener('change', (event) => {
    const field = event.target;
    const form = field?.form;
    if (!form || form.dataset.ajaxSave !== '1' || !field.matches('[data-ajax-autosave]')) return;
    save(form);
  });
})();
