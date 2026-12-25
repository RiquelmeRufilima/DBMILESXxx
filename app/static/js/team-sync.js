/*
 * DBMILESX - histórico sincronizado com a equipe.
 *
 * Consulta /api/equipe/versao a cada poucos segundos. Quando outro membro da
 * empresa cria, edita, calcula ou lança uma cotação, aparece um aviso com o
 * botão "Atualizar". Se a pessoa não estiver mexendo na tela (nada digitado,
 * nenhum item marcado, nenhuma janela aberta), a lista atualiza sozinha.
 */
(() => {
  "use strict";

  const LIST_PAGES = [
    /^\/calculations\/history\/?$/,
    /^\/historico-cotacoes\/?$/,
    /^\/cadastros\/cotacoes(-feitas|-aceitas)?\/?$/,
    /^\/cadastros\/voos\/?$/,
    /^\/cadastros\/fluxo-calculo\/?$/,
    /^\/dashboard\/?$/,
  ];
  if (!LIST_PAGES.some((re) => re.test(location.pathname))) return;

  const POLL_MS = 30000; // 30 s: menos acessos ao Vercel/Neon
  const IDLE_MS = 25000;
  const SCROLL_KEY = "dbm-team-sync-scroll";
  let known = null;
  let knownActivity = 0;
  let pending = false;
  let busy = false;
  let lastInteraction = Date.now();
  let banner = null;

  // Volta para o mesmo ponto da lista depois de atualizar.
  try {
    const saved = JSON.parse(sessionStorage.getItem(SCROLL_KEY) || "null");
    sessionStorage.removeItem(SCROLL_KEY);
    if (saved && saved.path === location.pathname + location.search) {
      window.addEventListener("load", () => window.scrollTo(0, saved.y || 0), { once: true });
    }
  } catch (_) {}

  ["pointerdown", "keydown", "input", "wheel", "touchstart"].forEach((name) =>
    window.addEventListener(name, () => { lastInteraction = Date.now(); }, { passive: true, capture: true })
  );

  function userIsWorking() {
    const active = document.activeElement;
    if (active && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)) return true;
    if (active && active.isContentEditable) return true;
    if (document.querySelector("dialog[open], .modal.is-open, .modal.show, [aria-modal='true']:not([hidden])")) return true;
    if (document.querySelector("input[type=checkbox][name*='ids']:checked, input[type=checkbox][data-bulk]:checked, .bulk-check:checked")) return true;
    const selection = window.getSelection && window.getSelection();
    if (selection && String(selection).trim()) return true;
    return Date.now() - lastInteraction < IDLE_MS;
  }

  function reload() {
    try {
      sessionStorage.setItem(SCROLL_KEY, JSON.stringify({ path: location.pathname + location.search, y: window.scrollY }));
    } catch (_) {}
    location.reload();
  }

  function showBanner(author) {
    if (!banner) {
      banner = document.createElement("div");
      banner.className = "dbm-team-sync-banner";
      banner.setAttribute("role", "status");
      banner.innerHTML =
        '<span class="dbm-team-sync-dot" aria-hidden="true"></span>' +
        '<span class="dbm-team-sync-text"></span>' +
        '<button type="button" class="dbm-team-sync-btn">Atualizar</button>' +
        '<button type="button" class="dbm-team-sync-close" aria-label="Fechar">×</button>';
      banner.querySelector(".dbm-team-sync-btn").addEventListener("click", reload);
      banner.querySelector(".dbm-team-sync-close").addEventListener("click", () => { banner.hidden = true; });
      document.body.appendChild(banner);
    }
    banner.querySelector(".dbm-team-sync-text").textContent = author
      ? `${author} atualizou o histórico da equipe.`
      : "O histórico da equipe foi atualizado.";
    banner.hidden = false;
  }

  const key = "dbm.version.3." + document.body.dataset.currentUserId + "." + document.body.dataset.companyId;
  async function getVersion() {
    const read = async () => {
      try {
        const entry = JSON.parse(localStorage.getItem(key));
        if (entry && Date.now() - entry.time < 10000 && entry.time <= Date.now()) return entry.data;
      } catch {}
      const response = await fetch("/api/equipe/versao", { credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(15000) });
      if (!response.ok) return null;
      const data = await response.json();
      if (data.ok) {
        try { localStorage.setItem(key, JSON.stringify({time:Date.now(),data:{ok:true,v:data.v,atividade:data.atividade,minha:data.minha}})); } catch {}
      }
      return data;
    };
    return navigator.locks ? navigator.locks.request(key, read) : read();
  }
  async function poll() {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const data = await getVersion();
      if (!data || !data.ok) return;
      if (known === null) {
        known = data.v;
        knownActivity = data.atividade || 0;
        return;
      }
      if (data.v !== known) {
        const newActivity = (data.atividade || 0) !== knownActivity;
        const ownChange = data.minha && newActivity;
        known = data.v;
        knownActivity = data.atividade || 0;
        // Alteração feita por esta própria pessoa (ex.: salvar sem sair da tela):
        // a tela dela já está certa, não precisa avisar.
        if (!ownChange) {
          pending = true;
          showBanner(newActivity ? data.ultimo_autor : null);
        }
      }
      if (pending && !userIsWorking()) reload();
    } catch (_) {
      // Rede instável: tenta de novo no próximo ciclo.
    } finally {
      busy = false;
    }
  }

  poll();
  let next = Date.now() + POLL_MS;
  setInterval(() => {
    const now = Date.now();
    const idle = now - lastInteraction;
    if (document.hidden || now < next || idle > 300000) return;
    next = now + (idle > 60000 ? 90000 : POLL_MS);
    poll();
  }, 5000);
  function resume() {
    if (Date.now() >= next) { next = Date.now() + POLL_MS; poll(); }
  }
  ["pointerdown","keydown","wheel","touchstart"].forEach(name => window.addEventListener(name, resume, {passive:true}));
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
  window.addEventListener("focus", poll);
})();
