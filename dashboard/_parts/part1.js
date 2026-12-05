/* Cocomu Console - dashboard monopage, aucune dependance externe. */
(() => {
  'use strict';

  const boot = window.DASHBOARD_BOOT || {};
  const bootUser = boot.user || {};
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const store = {
    get(key, fallback = '') {
      try { return window.localStorage.getItem(key) ?? fallback; } catch (_) { return fallback; }
    },
    set(key, value) {
      try { window.localStorage.setItem(key, value); } catch (_) { /* stockage indisponible */ }
    },
  };

  const state = {
    guilds: [],
    guildId: store.get('cocomu.guild', ''),
    data: null,
    status: null,
    page: 'overview',
    loading: true,
    error: '',
    busy: 0,
    paletteOpen: false,
  };

  /* ---------- utilitaires ---------- */

  function esc(value) {
    return String(value ?? '')
      .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;').replaceAll("'", '&#39;');
  }

  const escAttr = esc;

  function jsonAttr(value) {
    return escAttr(JSON.stringify(value ?? {}));
  }

  function parseAttr(value, fallback = {}) {
    if (!value) return fallback;
    try { return JSON.parse(value); } catch (_) { return fallback; }
  }

  function parseJsonText(value, fallback = null) {
    if (value == null) return fallback;
    if (typeof value === 'object') return value;
    try { return JSON.parse(String(value)); } catch (_) { return fallback; }
  }

  function jsonText(value, fallback = '{}') {
    const parsed = parseJsonText(value, null);
    if (parsed === null) return String(value ?? fallback);
    return JSON.stringify(parsed);
  }

  const numberFormat = new Intl.NumberFormat('fr-FR');
  const formatNumber = (value) => numberFormat.format(Number(value) || 0);

  function formatDate(value, withTime = true) {
    if (!value) return '-';
    const raw = Number(value);
    if (!Number.isFinite(raw)) return esc(value);
    const date = new Date(raw > 1e12 ? raw : raw * 1000);
    if (Number.isNaN(date.getTime())) return '-';
    const options = withTime
      ? { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }
      : { day: '2-digit', month: 'short', year: 'numeric' };
    return date.toLocaleString('fr-FR', options);
  }

  function relativeTime(value) {
    const raw = Number(value);
    if (!Number.isFinite(raw)) return '-';
    const ms = raw > 1e12 ? raw : raw * 1000;
    const diff = ms - Date.now();
    const abs = Math.abs(diff);
    const units = [
      [31536000000, 'an', 'ans'], [2592000000, 'mois', 'mois'], [604800000, 'semaine', 'semaines'],
      [86400000, 'jour', 'jours'], [3600000, 'heure', 'heures'], [60000, 'minute', 'minutes'],
    ];
    for (const [size, one, many] of units) {
      if (abs >= size) {
        const amount = Math.round(abs / size);
        const unit = amount > 1 ? many : one;
        return diff > 0 ? `dans ${amount} ${unit}` : `il y a ${amount} ${unit}`;
      }
    }
    return diff > 0 ? 'dans un instant' : "à l'instant";
  }

  function initials(name) {
    return String(name || '?').trim().split(/\s+/).slice(0, 2).map((part) => part[0] || '').join('').toUpperCase() || '?';
  }

  function truncate(value, max = 80) {
    const text = String(value ?? '');
    return text.length > max ? `${text.slice(0, max - 1)}…` : text;
  }

  /* ---------- icones ---------- */

  const ICONS = {
    overview: '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    shield: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
    shieldAlert: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    shieldCheck: '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
    ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
    scroll: '<path d="M15 12h-5"/><path d="M15 8h-5"/><path d="M19 17V5a2 2 0 0 0-2-2H4"/><path d="M8 21h12a2 2 0 0 0 2-2v-1a1 1 0 0 0-1-1H11a1 1 0 0 0-1 1v1a2 2 0 1 1-4 0V5a2 2 0 1 0-4 0v2a1 1 0 0 0 1 1h3"/>',
    flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/>',
    ticket: '<path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/><path d="M13 5v2"/><path d="M13 17v2"/><path d="M13 11v2"/>',
    gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13"/><path d="M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5A4.8 8 0 0 1 12 8a4.8 8 0 0 1 4.5-5 2.5 2.5 0 0 1 0 5"/>',
    sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>',
    chart: '<line x1="12" y1="20" x2="12" y2="10"/><line x1="18" y1="20" x2="18" y2="4"/><line x1="6" y1="20" x2="6" y2="16"/>',
    bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    radio: '<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9"/><path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"/><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"/><path d="M19.1 4.9C23 8.8 23 15.1 19.1 19"/>',
    brain: '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/>',
    network: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/>',
    settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    refresh: '<path d="M3 12a9 9 0 0 1 15-6.7L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-15 6.7L3 16"/><path d="M3 21v-5h5"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
    moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    chevronRight: '<path d="m9 18 6-6-6-6"/>',
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    hash: '<line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/><line x1="10" y1="3" x2="8" y2="21"/><line x1="16" y1="3" x2="14" y2="21"/>',
    mic: '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/>',
    crown: '<path d="M11.56 3.27a.5.5 0 0 1 .88 0l2.95 5.6a1 1 0 0 0 1.52.3l4.27-3.67a.5.5 0 0 1 .8.52l-2.84 10.25a1 1 0 0 1-.96.73H5.82a1 1 0 0 1-.96-.73L2.02 6.02a.5.5 0 0 1 .8-.52l4.27 3.67a1 1 0 0 0 1.52-.3z"/><path d="M5 21h14"/>',
    trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/>',
    edit: '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="1"/>',
    lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    unlock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    user: '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    server: '<rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/>',
    activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    menu: '<line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>',
    filter: '<polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/>',
    bot: '<rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8.01" y2="16"/><line x1="16" y1="16" x2="16.01" y2="16"/>',
    terminal: '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
    card: '<rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/>',
    list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
    key: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
    globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/>',
  };

  function icon(name, cls = '') {
    const body = ICONS[name] || ICONS.info;
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${cls ? ` class="${cls}"` : ''}>${body}</svg>`;
  }

  /* ---------- reseau ---------- */

  function busyStart() {
    state.busy += 1;
    const bar = $('#progress');
    if (bar) { bar.classList.remove('done'); bar.classList.add('on'); }
  }

  function busyEnd() {
    state.busy = Math.max(0, state.busy - 1);
    if (state.busy > 0) return;
    const bar = $('#progress');
    if (!bar) return;
    bar.classList.remove('on');
    bar.classList.add('done');
    setTimeout(() => bar.classList.remove('done'), 500);
  }

  async function api(path, options = {}) {
    busyStart();
    try {
      const headers = {
        'X-Panel-CSRF': boot.csrf || '',
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(options.headers || {}),
      };
      const response = await fetch(path, { credentials: 'same-origin', ...options, headers });
      let payload = {};
      try { payload = await response.json(); } catch (_) { payload = {}; }
      if (!response.ok) {
        if (response.status === 401) {
          window.location.href = '/';
          throw new Error('Session expirée');
        }
        const error = new Error(payload.error || `Erreur HTTP ${response.status}`);
        error.payload = payload;
        throw error;
      }
      return payload;
    } finally {
      busyEnd();
    }
  }

  async function postAction(name, payload = {}) {
    return api('/api/action', {
      method: 'POST',
      body: JSON.stringify({
        guild_id: state.guildId,
        channel_id: '',
        action: name,
        ...payload,
      }),
    });
  }

  async function runAction(name, payload = {}, successMessage = 'Action effectuée.') {
    try {
      const result = await postAction(name, payload);
      toast(successMessage, 'success');
      await loadGuild({ silent: true });
      return result;
    } catch (error) {
      toast(error.message || 'Action impossible.', 'error');
      return null;
    }
  }

  /* ---------- notifications ---------- */

  function toast(message, kind = 'info') {
    const host = $('#toasts');
    if (!host) return;
    const names = { success: 'check', error: 'alert', info: 'info' };
    const item = document.createElement('div');
    item.className = `toast ${kind}`;
    item.innerHTML = `${icon(names[kind] || 'info')}<span>${esc(message)}</span>`;
    host.appendChild(item);
    setTimeout(() => item.remove(), 6000);
  }

  /* ---------- modales ---------- */

  function mountDialog(html, className = 'modal') {
    const dialog = document.createElement('dialog');
    dialog.className = className;
    dialog.innerHTML = html;
    document.body.appendChild(dialog);
    dialog.addEventListener('close', () => dialog.remove());
    dialog.addEventListener('click', (event) => {
      if (event.target === dialog) dialog.close();
    });
    dialog.showModal();
    return dialog;
  }

  function confirmDialog(options = {}) {
    const {
      title = 'Confirmer', text = '', detail = '', confirmLabel = 'Confirmer',
      cancelLabel = 'Annuler', kind = 'danger', wide = false,
    } = options;
    return new Promise((resolve) => {
      const dialog = mountDialog(`
        <div class="modal-card">
          <div class="modal-head">
            <div>
              <div class="title">${esc(title)}</div>
              ${detail ? `<div class="desc">${esc(detail)}</div>` : ''}
            </div>
            <button class="icon-btn close" type="button" data-close aria-label="Fermer">${icon('x')}</button>
          </div>
          <div class="modal-body">
            <p class="modal-text">${esc(text)}</p>
            ${kind === 'danger' ? `<div class="notice danger">${icon('alert')}<div>Cette action est immédiate et ne peut pas être annulée.</div></div>` : ''}
          </div>
          <div class="modal-foot">
            <button class="btn" type="button" data-close>${esc(cancelLabel)}</button>
            <button class="btn ${kind}" type="button" id="confirmYes">${esc(confirmLabel)}</button>
          </div>
        </div>`, wide ? 'modal wide' : 'modal');
      let settled = false;
      const finish = (value) => {
        if (settled) return;
        settled = true;
        resolve(value);
        if (dialog.open) dialog.close();
      };
      dialog.querySelectorAll('[data-close]').forEach((button) => {
        button.addEventListener('click', () => finish(false));
      });
      dialog.addEventListener('close', () => finish(false));
      dialog.querySelector('#confirmYes').addEventListener('click', () => finish(true));
    });
  }

  /* ---------- formulaires ---------- */

  function normalizeOptions(options) {
    const source = typeof options === 'function' ? options() : (options || []);
    return source.map((item) => (typeof item === 'string' ? { value: item, label: item } : item));
  }

  function fieldControl(field, value) {
    const name = escAttr(field.name);
    const id = `field-${name}`;
    const disabled = field.readonly ? ' readonly' : '';
    if (field.type === 'hidden') {
      return `<input type="hidden" name="${name}" value="${escAttr(value)}">`;
    }
    if (field.type === 'select') {
      const options = normalizeOptions(field.options);
      const items = options.map((option) => `<option value="${escAttr(option.value)}"${String(option.value) === String(value) ? ' selected' : ''}>${esc(option.label)}</option>`).join('');
      return `<select class="select" id="${id}" name="${name}"${field.readonly ? ' disabled' : ''}${field.required ? ' required' : ''}>${items}</select>`;
    }
    if (field.type === 'textarea') {
      return `<textarea class="textarea" id="${id}" name="${name}" rows="${field.rows || 3}" placeholder="${escAttr(field.placeholder || '')}"${disabled}${field.required ? ' required' : ''}>${esc(value)}</textarea>`;
    }
    if (field.type === 'checkbox') {
      const checked = String(value) === 'true' ? ' checked' : '';
      return `<label class="row" style="gap:8px;min-height:34px"><input type="checkbox" id="${id}" name="${name}" value="true"${checked}> <span class="text-sm muted">${esc(field.checkboxLabel || 'Je confirme')}</span></label>`;
    }
    const type = field.type === 'number' ? 'number' : (field.type === 'password' ? 'password' : 'text');
    const min = field.min != null ? ` min="${field.min}"` : '';
    const max = field.max != null ? ` max="${field.max}"` : '';
    const inputMode = field.name.endsWith('_id') ? ' inputmode="numeric"' : '';
    return `<input class="input${field.mono ? ' mono' : ''}" id="${id}" type="${type}" name="${name}" value="${escAttr(value)}" placeholder="${escAttr(field.placeholder || '')}"${min}${max}${disabled}${field.required ? ' required' : ''}${inputMode}>`;
  }

  function renderFormField(field, value) {
    const required = field.required ? ' <span class="req">requis</span>' : '';
    const hint = field.hint ? `<span class="hint">${esc(field.hint)}</span>` : '';
    if (field.type === 'hidden') return fieldControl(field, value);
    return `<div class="field${field.full ? ' full' : ''}">
      <label for="field-${escAttr(field.name)}">${esc(field.label || field.name)}${required}</label>
      ${fieldControl(field, value)}
      ${hint}
    </div>`;
  }

  function openForm(key, prefill = {}) {
    const spec = typeof FORMS[key] === 'function' ? FORMS[key](prefill) : FORMS[key];
    if (!spec) { toast('Formulaire introuvable.', 'error'); return; }
    if (spec.admin && !can('admin')) { toast('Réservé aux administrateurs.', 'error'); return; }
    if (spec.mod && !can('mod')) { toast('Réservé aux modérateurs.', 'error'); return; }

    const values = {};
    spec.fields.forEach((field) => {
      values[field.name] = prefill[field.name] ?? field.value ?? '';
    });
    const fieldsHtml = spec.fields.map((field) => renderFormField(field, values[field.name])).join('');
    const dialog = mountDialog(`
      <form class="modal-card" novalidate>
        <div class="modal-head">
          <div>
            <div class="title">${esc(spec.title)}</div>
            ${spec.desc ? `<div class="desc">${esc(spec.desc)}</div>` : ''}
          </div>
          <button class="icon-btn close" type="button" data-close aria-label="Fermer">${icon('x')}</button>
        </div>
        <div class="modal-body">
          <div class="notice danger" data-form-error hidden>${icon('alert')}<div data-form-error-text></div></div>
          ${spec.intro || ''}
          <div class="form-grid">${fieldsHtml}</div>
        </div>
        <div class="modal-foot">
          <button class="btn" type="button" data-close>Annuler</button>
          <button class="btn ${spec.kind || 'primary'}" type="submit">${esc(spec.submit || 'Enregistrer')}</button>
        </div>
      </form>`, spec.wide ? 'modal wide' : 'modal');

    const form = dialog.querySelector('form');
    dialog.querySelectorAll('[data-close]').forEach((button) => {
      button.addEventListener('click', () => dialog.close());
    });

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const errorBox = dialog.querySelector('[data-form-error]');
      const errorText = dialog.querySelector('[data-form-error-text]');
      const submit = form.querySelector('button[type="submit"]');
      errorBox.hidden = true;

      if (!form.checkValidity()) {
        form.reportValidity();
        return;
      }

      const data = new FormData(form);
      const collected = {};
      spec.fields.forEach((field) => {
        if (field.type === 'checkbox') collected[field.name] = data.has(field.name) ? 'true' : 'false';
        else collected[field.name] = String(data.get(field.name) ?? '').trim();
      });

      let payload;
      try {
        payload = spec.build ? spec.build(collected) : collected;
      } catch (error) {
        errorText.textContent = error.message || 'Valeurs invalides.';
        errorBox.hidden = false;
        return;
      }

      submit.disabled = true;
      const label = submit.textContent;
      submit.textContent = 'Enregistrement…';
      try {
        if (spec.run) await spec.run(collected, payload);
        else await runAction(spec.action || key, payload, spec.success || 'Enregistré.');
        dialog.close();
      } catch (error) {
        errorText.textContent = error.message || 'Action impossible.';
        errorBox.hidden = false;
      } finally {
        submit.disabled = false;
        submit.textContent = label;
      }
    });
  }

  /* ---------- composants ---------- */

  function pageHead(title, subtitle, actions = '') {
    return `<div class="page-head">
      <div><h1>${esc(title)}</h1>${subtitle ? `<p>${esc(subtitle)}</p>` : ''}</div>
      ${actions ? `<div class="page-actions">${actions}</div>` : ''}
    </div>`;
  }

  function card(title, description, body, options = {}) {
    const head = title ? `<div class="card-head"><div><h2>${esc(title)}</h2>${description ? `<p>${esc(description)}</p>` : ''}</div>${options.actions || ''}</div>` : '';
    return `<section class="card${options.className ? ` ${options.className}` : ''}">
      ${head}
      <div class="card-body${options.flush ? ' flush' : ''}">${body}</div>
      ${options.foot ? `<div class="card-foot">${options.foot}</div>` : ''}
    </section>`;
  }

  function stat(label, value, hint = '', iconName = 'activity') {
    return `<div class="stat">
      <div class="label">${icon(iconName)}${esc(label)}</div>
      <div class="value">${esc(value)}</div>
      ${hint ? `<div class="hint">${hint}</div>` : ''}
    </div>`;
  }

  function badge(text, kind = '') {
    return `<span class="badge${kind ? ` ${kind}` : ''}"><span class="dot"></span>${esc(text)}</span>`;
  }

  function emptyState(title, description = '', iconName = 'info') {
    return `<div class="empty">${icon(iconName)}<div class="title">${esc(title)}</div>${description ? `<div class="desc">${esc(description)}</div>` : ''}</div>`;
  }

  function tableToolbar(target, options = {}) {
    const filters = options.filters || [];
    return `<div class="toolbar">
      ${options.search ? `<input class="input search" type="search" placeholder="${escAttr(options.search)}" data-table-search="${escAttr(target)}" aria-label="Rechercher">` : ''}
      ${filters.length ? `<div class="segmented" data-filter-target="${escAttr(target)}">${filters.map((filter, index) => `<button type="button" data-filter="${escAttr(filter.value)}"${index === 0 ? ' class="active"' : ''}>${esc(filter.label)}</button>`).join('')}</div>` : ''}
      ${options.extra || ''}
    </div>`;
  }

  function table(target, columns, rows, options = {}) {
    const body = rows.length
      ? rows.map((row) => `<tr data-row data-search="${escAttr(row.search || '')}" data-status="${escAttr(row.status || '')}">${row.cells.map((cell, index) => `<td${columns[index]?.num ? ' class="num"' : ''}${columns[index]?.className ? ` class="${columns[index].className}"` : ''}>${cell}</td>`).join('')}</tr>`).join('')
      : '';
    return `<div class="table-wrap"><table class="table" id="${escAttr(target)}">
      <thead><tr>${columns.map((column) => `<th${column.num ? ' class="num"' : ''}>${esc(column.label)}</th>`).join('')}</tr></thead>
      <tbody>${body}</tbody>
    </table></div>
    <div class="empty" data-table-empty${rows.length ? ' hidden' : ''}>${icon(options.icon || 'list')}<div class="title">${esc(options.empty || 'Aucune donnée.')}</div>${options.emptyDesc ? `<div class="desc">${esc(options.emptyDesc)}</div>` : ''}</div>`;
  }

  function accessibleSelect(name, options, value) {
    return `<select class="select" name="${escAttr(name)}">${normalizeOptions(options).map((option) => `<option value="${escAttr(option.value)}"${String(option.value) === String(value ?? '') ? ' selected' : ''}>${esc(option.label)}</option>`).join('')}</select>`;
  }

  const channelOptions = (includeEmpty = true) => [
    ...(includeEmpty ? [{ value: '', label: 'Choisir un salon' }] : []),
    ...((state.data?.channels || []).map((channel) => ({ value: channel.id, label: `#${channel.name}` }))),
  ];

  const voiceOptions = () => [
    { value: '', label: 'Choisir un salon vocal' },
    ...((state.data?.voice_channels || []).map((channel) => ({ value: channel.id, label: channel.name }))),
  ];

  const memberOptions = (includeEmpty = true) => [
    ...(includeEmpty ? [{ value: '', label: 'Choisir un membre' }] : []),
    ...((state.data?.members || []).map((member) => ({ value: member.id, label: `${member.name}${member.bot ? ' (bot)' : ''}` }))),
  ];

  const roleOptions = (includeEmpty = true) => [
    ...(includeEmpty ? [{ value: '', label: 'Aucun rôle' }] : []),
    ...((state.data?.roles || []).map((role) => ({ value: role.id, label: role.name }))),
  ];

  function memberName(id) {
    const key = String(id ?? '');
    const member = (state.data?.members || []).find((item) => String(item.id) === key);
    return member ? member.name : key || '-';
  }

  function channelName(id) {
    const key = String(id ?? '');
    const channel = (state.data?.channels || []).find((item) => String(item.id) === key);
    return channel ? `#${channel.name}` : (key || '-');
  }

  function memberCell(id) {
    const name = memberName(id);
    return `<div class="user-cell"><span class="avatar sm">${esc(initials(name))}</span><span class="who"><span class="name">${esc(name)}</span><span class="id">${esc(id || '-')}</span></span></div>`;
  }

  function statusBadge(status) {
    const map = {
      open: ['success', 'ouvert'], active: ['success', 'actif'], enabled: ['success', 'activé'],
      ended: ['accent', 'terminé'], resolved: ['success', 'résolu'], closed: ['', 'fermé'],
      cancelled: ['danger', 'annulé'], inactive: ['', 'inactif'], disabled: ['', 'désactivé'],
      in_progress: ['warn', 'en cours'], pending: ['warn', 'en attente'],
    };
    const [kind, label] = map[String(status)] || ['', String(status || '-')];
    return badge(label, kind);
  }

  function barChart(labels, values, options = {}) {
    const width = 640;
    const height = options.height || 190;
    const pad = { top: 12, right: 10, bottom: 26, left: 34 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const max = Math.max(1, ...values);
    const step = plotW / Math.max(1, values.length);
    const barW = Math.max(6, Math.min(34, step * 0.56));
    const bars = values.map((value, index) => {
      const barH = (value / max) * plotH;
      const x = pad.left + index * step + (step - barW) / 2;
      const y = pad.top + plotH - barH;
      return `<rect class="bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1, barH).toFixed(1)}" rx="2"><title>${esc(labels[index])} : ${formatNumber(value)}</title></rect>`;
    }).join('');
    const grid = [0, 0.25, 0.5, 0.75, 1].map((ratio) => {
      const y = pad.top + plotH - ratio * plotH;
      const value = Math.round(max * ratio);
      return `<line class="grid-line" x1="${pad.left}" y1="${y.toFixed(1)}" x2="${width - pad.right}" y2="${y.toFixed(1)}"/>
        <text class="axis" x="${pad.left - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end">${value >= 1000 ? `${Math.round(value / 1000)}k` : value}</text>`;
    }).join('');
    const axis = labels.map((label, index) => {
      if (labels.length > 8 && index % 2 !== 0) return '';
      const x = pad.left + index * step + step / 2;
      return `<text class="axis" x="${x.toFixed(1)}" y="${height - 8}" text-anchor="middle">${esc(truncate(label, 12))}</text>`;
    }).join('');
    return `<svg class="chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escAttr(options.ariaLabel || 'Graphique')}">${grid}${bars}${axis}</svg>`;
  }

  function progressBar(percent) {
    const value = Math.max(0, Math.min(100, percent));
    return `<div style="height:6px;background:var(--surface-3);border-radius:99px;overflow:hidden"><div style="width:${value}%;height:100%;background:var(--accent)"></div></div>`;
  }

  /* ---------- navigation ---------- */

  const SECTIONS = [
    { id: 'overview', label: "Vue d'ensemble", icon: 'overview', group: 'Général' },
    { id: 'messages', label: 'Messages & annonces', icon: 'message', group: 'Général' },
    { id: 'moderation', label: 'Modération', icon: 'shield', group: 'Sécurité', mod: true },
    { id: 'automod', label: 'Automodération', icon: 'shieldAlert', group: 'Sécurité', mod: true },
    { id: 'antiraid', label: 'Anti-raid', icon: 'ban', group: 'Sécurité', mod: true },
    { id: 'logs', label: 'Logs & audit', icon: 'scroll', group: 'Sécurité', mod: true },
    { id: 'reports', label: 'Signalements', icon: 'flag', group: 'Sécurité', mod: true },
    { id: 'tickets', label: 'Tickets', icon: 'ticket', group: 'Communauté', mod: true },
    { id: 'community', label: 'Suggestions & sondages', icon: 'layers', group: 'Communauté' },
    { id: 'giveaways', label: 'Giveaways', icon: 'gift', group: 'Communauté' },
    { id: 'xp', label: 'XP & quêtes', icon: 'sparkles', group: 'Communauté' },
    { id: 'ranking', label: 'Classements horaires', icon: 'chart', group: 'Communauté' },
    { id: 'bump', label: 'Bump', icon: 'crown', group: 'Communauté' },
    { id: 'reminders', label: 'Rappels & réactions', icon: 'bell', group: 'Outils', mod: true },
    { id: 'radio', label: 'Radio', icon: 'radio', group: 'Outils', mod: true },
    { id: 'ai', label: 'IA & mémoire', icon: 'brain', group: 'Outils', admin: true },
    { id: 'network', label: 'Réseau inter-serveur', icon: 'network', group: 'Outils', admin: true },
    { id: 'configuration', label: 'Configuration', icon: 'settings', group: 'Outils', admin: true },
  ];

  function permissions() {
    return state.data?.permissions || {};
  }

  function can(level) {
    const perms = permissions();
    if (level === 'admin') return !!perms.admin;
    if (level === 'mod') return !!(perms.moderator || perms.admin);
    return true;
  }

  function allowedSections() {
    return SECTIONS.filter((section) => {
      if (section.admin) return can('admin');
      if (section.mod) return can('mod');
      return true;
    });
  }

  function sectionById(id) {
    return SECTIONS.find((section) => section.id === id) || SECTIONS[0];
  }

  function counts() {
    const data = state.data || {};
    const giveaways = (data.giveaways || []).filter((g) => g.status === 'active');
    return {
      moderation: (data.mod_cases || []).length,
      reports: (data.reports || []).filter((r) => r.status === 'open').length,
      tickets: (data.tickets || []).filter((t) => t.status === 'open').length,
      giveaways: giveaways.length,
      automod: (data.automod_rules || []).filter((r) => r.enabled).length,
    };
  }

  function navMarkup() {
    const sections = allowedSections();
    const groups = [...new Set(sections.map((section) => section.group))];
    const tally = counts();
    return groups.map((group) => {
      const links = sections.filter((section) => section.group === group).map((section) => {
        const count = tally[section.id];
        return `<a class="nav-link${state.page === section.id ? ' active' : ''}" href="#/${section.id}" data-page="${section.id}">
          ${icon(section.icon)}<span>${esc(section.label)}</span>
          ${count ? `<span class="nav-count${section.id === 'reports' ? ' alert' : ''}">${count}</span>` : ''}
        </a>`;
      }).join('');
      return `<div class="nav-group"><div class="nav-label">${esc(group)}</div>${links}</div>`;
    }).join('');
  }

  function shellMarkup() {
    const name = bootUser.username || 'Utilisateur';
    return `<div class="app">
      <div class="scrim" id="scrim" hidden></div>
      <aside class="sidebar" id="sidebar">
        <div class="sidebar-head">
          <div class="brand">
            <span class="brand-mark">${icon('terminal')}</span>
            <span class="brand-name">Cocomu</span>
            <span class="brand-tag">Console</span>
          </div>
          <div class="guild-switch">
            <label for="guildSelect">Serveur</label>
            <select id="guildSelect" aria-label="Choisir un serveur"></select>
            <div class="guild-meta"><span class="dot off" id="guildDot"></span><span id="guildMeta">Chargement…</span></div>
          </div>
        </div>
        <nav class="nav" id="nav" aria-label="Navigation principale"></nav>
        <div class="sidebar-foot">
          <div class="bot-status" role="status">
            <span class="bot-avatar">${icon('bot')}</span>
            <span style="min-width:0"><span class="name" id="botName">Bot</span><span class="meta"><span class="status-dot off" id="botDot"></span><span id="botMeta">Connexion…</span></span></span>
          </div>
        </div>
      </aside>
      <div class="workspace">
        <header class="topbar">
          <button class="icon-btn nav-toggle" id="navToggle" type="button" aria-label="Ouvrir la navigation">${icon('menu')}</button>
          <div class="crumbs"><span class="server" id="crumbGuild">Serveur</span><span class="sep">/</span><span class="current" id="crumbPage">Vue d'ensemble</span></div>
          <div class="topbar-actions">
            <button class="search-trigger" id="paletteBtn" type="button">${icon('search')}<span>Rechercher</span><kbd>Ctrl K</kbd></button>
            <span class="conn" id="conn"></span>
            <button class="icon-btn" id="refreshBtn" type="button" title="Actualiser" aria-label="Actualiser">${icon('refresh')}</button>
            <button class="icon-btn" id="themeBtn" type="button" title="Changer de thème" aria-label="Changer de thème"></button>
            <details class="user-menu" id="userMenu">
              <summary>
                <span class="user-avatar">${esc(initials(name))}</span>
                <span class="user-name">${esc(name)}</span>
                ${icon('chevronDown', 'chev')}
              </summary>
              <div class="menu">
                <div class="menu-head"><strong>${esc(name)}</strong><span>${bootUser.owner ? 'Propriétaire' : (bootUser.local ? 'Session locale' : 'Compte Discord')}</span></div>
                <button class="menu-item" type="button" data-theme-toggle>${icon('sun')}<span>Changer de thème</span></button>
                <button class="menu-item danger" type="button" data-logout>${icon('logout')}<span>Se déconnecter</span></button>
              </div>
            </details>
          </div>
        </header>
        <main class="view" id="view" tabindex="-1"></main>
      </div>
    </div>
    <div class="progress" id="progress"></div>
    <div class="toasts" id="toasts" aria-live="polite"></div>`;
  }

  function syncShell() {
    const select = $('#guildSelect');
    if (select) {
      select.innerHTML = state.guilds.length
        ? state.guilds.map((guild) => `<option value="${escAttr(guild.id)}"${String(guild.id) === String(state.guildId) ? ' selected' : ''}>${esc(guild.name)}</option>`).join('')
        : '<option value="">Aucun serveur</option>';
      select.disabled = !state.guilds.length;
    }
    const nav = $('#nav');
    if (nav) nav.innerHTML = navMarkup();

    const section = sectionById(state.page);
    const crumbPage = $('#crumbPage');
    if (crumbPage) crumbPage.textContent = section.label;
    const crumbGuild = $('#crumbGuild');
    if (crumbGuild) crumbGuild.textContent = state.data?.guild?.name || 'Serveur';

    const ready = !!state.status?.ready;
    const botDot = $('#botDot');
    if (botDot) botDot.className = `status-dot${ready ? '' : ' off'}`;
    const botName = $('#botName');
    if (botName) botName.textContent = state.status?.bot_name || 'Bot';
    const botMeta = $('#botMeta');
    if (botMeta) botMeta.textContent = ready ? `En ligne · ${state.status?.latency ?? 0} ms` : 'Hors ligne';
    const guildDot = $('#guildDot');
    if (guildDot) guildDot.className = `dot${ready ? '' : ' off'}`;
    const guildMeta = $('#guildMeta');
    if (guildMeta) {
      if (!state.guilds.length) guildMeta.textContent = 'Aucun serveur disponible';
      else if (state.data) guildMeta.textContent = `${formatNumber(state.data.stats?.members ?? 0)} membres`;
      else guildMeta.textContent = `${state.guilds.length} serveur(s) accessible(s)`;
    }
    const conn = $('#conn');
    if (conn) conn.innerHTML = `<span class="status-dot${ready ? '' : ' off'}"></span><span>${ready ? 'En ligne' : 'Hors ligne'}</span>`;
    const themeIcon = $('#themeBtn');
    if (themeIcon) themeIcon.innerHTML = document.documentElement.dataset.theme === 'light' ? icon('moon') : icon('sun');
  }

  function renderView() {
    const view = $('#view');
    if (!view) return;
    view.innerHTML = viewMarkup();
  }

  function viewMarkup() {
    if (state.loading && !state.data) return skeletonMarkup();
    if (state.error && !state.data) {
      return `<div class="card"><div class="card-body" style="text-align:center;padding:44px 24px">
        ${icon('alert')}
        <h2 style="margin-top:8px">Chargement impossible</h2>
        <p class="muted text-sm" style="margin:6px 0 16px">${esc(state.error)}</p>
        <button class="btn primary" type="button" data-retry>Réessayer</button>
      </div></div>`;
    }
    if (!state.data) {
      return `<div class="card"><div class="card-body" style="padding:44px 24px">${emptyState('Aucun serveur sélectionné', 'Votre compte ne donne accès à aucun serveur pour le moment.', 'server')}</div></div>`;
    }
    const section = sectionById(state.page);
    if ((section.admin && !can('admin')) || (section.mod && !can('mod'))) {
      return `<div class="card"><div class="card-body" style="padding:44px 24px">${emptyState('Accès restreint', "Votre compte n'a pas les permissions nécessaires pour cette section.", 'lock')}</div></div>`;
    }
    const renderer = PAGES[state.page] || PAGES.overview;
    return renderer();
  }

  function skeletonMarkup() {
    const block = (height) => `<div class="skeleton" style="height:${height}px"></div>`;
    return `<div class="page-head"><div style="flex:1"><div class="skeleton" style="height:26px;width:220px"></div><div class="skeleton" style="height:14px;width:340px;margin-top:8px"></div></div></div>
      <div class="stat-grid">${'<div class="stat">' + block(13) + block(28) + '</div>'}</div>
      <div class="grid grid-2">
        <div class="card"><div class="card-body">${block(18)}<div style="height:12px"></div>${block(140)}</div></div>
        <div class="card"><div class="card-body">${block(18)}<div style="height:12px"></div>${block(140)}</div></div>
      </div>`;
  }

  function navigate(page) {
    if (!PAGES[page]) page = 'overview';
    state.page = page;
    if (window.location.hash !== `#/${page}`) {
      window.location.hash = `#/${page}`;
      return;
    }
    syncShell();
    renderView();
    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  function pageFromHash() {
    const value = window.location.hash.replace(/^#\/?/, '').split('?')[0];
    return PAGES[value] ? value : 'overview';
  }

  /* ---------- theme ---------- */

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme === 'light' ? 'light' : 'dark';
    store.set('cocomu.theme', theme);
    const themeIcon = $('#themeBtn');
    if (themeIcon) themeIcon.innerHTML = theme === 'light' ? icon('moon') : icon('sun');
  }

  function toggleTheme() {
    applyTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light');
  }
