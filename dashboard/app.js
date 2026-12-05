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

  /* ---------- registre des formulaires ---------- */

  function field(name, label, type = 'text', extra = {}) {
    return { name, label, type, ...extra };
  }

  function selectField(name, label, options, extra = {}) {
    return { name, label, type: 'select', options, ...extra };
  }

  function textField(name, label, extra = {}) {
    return { name, label, type: 'text', ...extra };
  }

  function areaField(name, label, extra = {}) {
    return { name, label, type: 'textarea', ...extra };
  }

  function numberField(name, label, extra = {}) {
    return { name, label, type: 'number', ...extra };
  }

  function confirmField(name = 'confirmed') {
    return { name, type: 'checkbox', checkboxLabel: 'Je confirme cette action', full: true };
  }

  const yesNo = (yes = 'Oui', no = 'Non') => [{ value: 'true', label: yes }, { value: 'false', label: no }];

  const logEventOptions = () => Object.entries(boot.logEvents || {})
    .map(([value, labelText]) => ({ value, label: `${value} · ${labelText}` }));

  function splitIds(value) {
    return String(value || '').split(/[\s,]+/).map((item) => item.trim()).filter(Boolean);
  }

  function resultDialog(title, rows) {
    const body = rows.length
      ? `<div class="table-wrap"><table class="table"><thead><tr><th>Règle</th><th>Action</th><th>Détail</th></tr></thead><tbody>${rows.map((row) => `<tr><td>${esc(row.rule_type || row.type || 'règle')}</td><td>${esc(row.action || '-')}</td><td>${esc(truncate(JSON.stringify(row), 120))}</td></tr>`).join('')}</tbody></table></div>`
      : emptyState('Aucune règle déclenchée', "Le message n'a déclenché aucune règle d'automodération.");
    const dialog = mountDialog(`<div class="modal-card">
      <div class="modal-head"><div><div class="title">${esc(title)}</div></div><button class="icon-btn close" type="button" data-close aria-label="Fermer">${icon('x')}</button></div>
      <div class="modal-body">${body}</div>
      <div class="modal-foot"><button class="btn primary" type="button" data-close>Fermer</button></div>
    </div>`, 'modal wide');
    dialog.querySelectorAll('[data-close]').forEach((button) => button.addEventListener('click', () => dialog.close()));
  }

  const FORMS = {
    /* --- messages --- */
    message_send: {
      title: 'Envoyer un message', desc: 'Publication immédiate dans un salon textuel.',
      action: 'send_message', success: 'Message envoyé.', submit: 'Envoyer', mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        areaField('content', 'Contenu', { full: true, rows: 5, required: true, placeholder: 'Votre message…' }),
        textField('mention_ids', 'Mentionner des membres', { full: true, hint: 'IDs séparés par des virgules. Laisser vide pour ne mentionner personne.' }),
      ],
      build(values) {
        const payload = { channel_id: values.channel_id, content: values.content };
        const ids = splitIds(values.mention_ids);
        if (ids.length) payload.mention_ids = ids;
        return payload;
      },
    },
    message_embed: {
      title: 'Publier un embed', desc: 'Message enrichi avec titre, description et champs.',
      action: 'embed', success: 'Embed publié.', submit: "Publier l'embed", wide: true, mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        textField('content', 'Contenu au-dessus'),
        textField('embed_title', 'Titre'),
        areaField('embed_description', 'Description', { full: true, rows: 4 }),
        textField('embed_color', 'Couleur hex', { placeholder: '5865F2' }),
        textField('embed_footer', 'Pied de page'),
        textField('embed_image', 'Image (URL)'),
        textField('embed_thumbnail', 'Miniature (URL)'),
        areaField('embed_fields', 'Champs JSON', { full: true, rows: 3, value: '[]', mono: true, hint: '[{"name":"Titre","value":"Valeur","inline":false}]' }),
      ],
      build(values) {
        const payload = { channel_id: values.channel_id, content: values.content || '' };
        ['embed_title', 'embed_description', 'embed_color', 'embed_footer', 'embed_image', 'embed_thumbnail'].forEach((key) => {
          if (values[key]) payload[key] = values[key];
        });
        try { payload.embed_fields = JSON.parse(values.embed_fields || '[]'); } catch (_) { throw new Error('Champs JSON invalides.'); }
        return payload;
      },
    },
    message_announce: {
      title: 'Publier une annonce', desc: 'Message important, sans mention automatique.',
      action: 'announcement', success: 'Annonce publiée.', submit: "Publier l'annonce", kind: 'warn', mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        areaField('content', 'Contenu', { full: true, rows: 5, required: true }),
      ],
      build: (values) => ({ channel_id: values.channel_id, content: values.content }),
    },
    message_broadcast: {
      title: 'Annonce globale', desc: 'Diffusion sur tous les serveurs du bot. Réservé au propriétaire.',
      success: 'Annonce diffusée.', submit: 'Diffuser', kind: 'danger', wide: true,
      intro: `<div class="notice warn">${icon('alert')}<div>Le message part immédiatement sur chaque serveur. Vérifiez le contenu avant de confirmer.</div></div>`,
      fields: [areaField('content', 'Contenu', { full: true, rows: 5, required: true })],
      async run(values) {
        await api('/api/broadcast', { method: 'POST', body: JSON.stringify({ content: values.content }) });
        toast('Annonce globale diffusée.', 'success');
        await loadGuild({ silent: true });
      },
    },

    /* --- moderation --- */
    mod_warn: {
      title: 'Avertir un membre', desc: "L'avertissement est enregistré dans l'historique.",
      action: 'warn', success: 'Avertissement enregistré.', submit: 'Avertir', kind: 'warn', mod: true,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        areaField('reason', 'Motif', { full: true, rows: 3, required: true }),
      ],
    },
    mod_unwarn: {
      title: "Retirer un avertissement", action: 'unwarn', success: 'Avertissement retiré.', mod: true,
      fields: [numberField('warning_id', "ID de l'avertissement", { required: true, min: 1 })],
    },
    mod_clearwarnings: {
      title: 'Réinitialiser les avertissements', desc: 'Tous les avertissements du membre seront supprimés.',
      action: 'clearwarnings', success: 'Avertissements effacés.', kind: 'danger', mod: true,
      fields: [selectField('member_id', 'Membre', () => memberOptions(), { required: true })],
    },
    mod_timeout: {
      title: 'Mettre en timeout', action: 'timeout', success: 'Membre mis en timeout.', kind: 'warn', mod: true,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        textField('duration', 'Durée', { value: '10m', placeholder: '10m, 2h, 1d', required: true }),
        textField('reason', 'Motif'),
      ],
    },
    mod_untimeout: {
      title: 'Lever le timeout', action: 'untimeout', success: 'Timeout levé.', kind: 'success', mod: true,
      fields: [selectField('member_id', 'Membre', () => memberOptions(), { required: true })],
    },
    mod_ban: {
      title: 'Bannir un membre', action: 'ban', success: 'Membre banni.', kind: 'danger', mod: true,
      intro: `<div class="notice danger">${icon('alert')}<div>Le membre sera exclu du serveur et ne pourra plus revenir sans débannissement.</div></div>`,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        textField('reason', 'Motif'),
        numberField('delete_message_days', 'Jours de messages à supprimer', { value: 0, min: 0, max: 7 }),
      ],
    },
    mod_unban: {
      title: 'Débannir un membre', action: 'unban', success: 'Membre débanni.', kind: 'success', mod: true,
      fields: [textField('member_id', 'ID du membre', { required: true, mono: true })],
    },
    mod_lock: {
      title: 'Verrouiller un salon', action: 'lock', success: 'Salon verrouillé.', mod: true,
      fields: [selectField('channel_id', 'Salon', () => channelOptions(), { required: true })],
    },
    mod_unlock: {
      title: 'Déverrouiller un salon', action: 'unlock', success: 'Salon déverrouillé.', kind: 'success', mod: true,
      fields: [selectField('channel_id', 'Salon', () => channelOptions(), { required: true })],
    },
    mod_slowmode: {
      title: 'Appliquer un mode lent', action: 'slowmode', success: 'Mode lent appliqué.', mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        numberField('seconds', 'Intervalle (secondes)', { value: 0, min: 0, max: 21600 }),
      ],
    },
    mod_nickname: {
      title: 'Changer un pseudo', action: 'nickname', success: 'Pseudo mis à jour.', mod: true,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        textField('nickname', 'Nouveau pseudo', { hint: 'Laisser vide pour retirer le pseudo.' }),
      ],
    },
    mod_clear: {
      title: 'Nettoyer un salon', desc: 'Supprime les derniers messages du salon sélectionné.',
      action: 'clear', success: 'Messages supprimés.', kind: 'danger', mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        numberField('amount', 'Nombre de messages', { min: 1, max: 100, hint: 'Vide = purge de masse limitée par Discord.' }),
        confirmField(),
      ],
      build(values) {
        if (values.confirmed !== 'true') throw new Error('Cochez la case de confirmation.');
        return { channel_id: values.channel_id, amount: values.amount || null, confirmed: true };
      },
    },
    mod_purge: {
      title: 'Purge filtrée', desc: 'Supprime les messages récents qui correspondent aux filtres.',
      action: 'purge', success: 'Purge terminée.', kind: 'danger', wide: true, mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        textField('contains', 'Contient le texte'),
        selectField('member_id', 'Membre (optionnel)', () => memberOptions()),
        numberField('amount', 'Nombre maximum', { value: 50, min: 1, max: 100 }),
        confirmField(),
      ],
      build(values) {
        if (values.confirmed !== 'true') throw new Error('Cochez la case de confirmation.');
        const payload = { channel_id: values.channel_id, amount: values.amount || 50, confirmed: true };
        if (values.contains) payload.contains = values.contains;
        if (values.member_id) payload.member_id = values.member_id;
        return payload;
      },
    },
    mod_case_reason: {
      title: "Modifier le motif d'un cas", action: 'set_case_reason', success: 'Motif mis à jour.', mod: true,
      fields: [
        numberField('case_id', 'ID du cas', { required: true, min: 1 }),
        textField('reason', 'Nouveau motif', { required: true }),
      ],
    },

    /* --- automod --- */
    automod_add: {
      title: 'Créer une règle', desc: "Ajoute une règle d'automodération au serveur.",
      action: 'automod_rule_add', success: 'Règle créée.', submit: 'Créer la règle', admin: true,
      fields: [
        selectField('rule_type', 'Type', () => boot.automodRuleTypes || [], { required: true }),
        selectField('action', 'Action', () => boot.automodActions || [], { required: true }),
        numberField('threshold', 'Seuil', { value: 3, min: 1, max: 1000 }),
        selectField('enabled', 'État', yesNo('Active', 'Inactive'), { value: 'true' }),
        areaField('config', 'Configuration JSON', { full: true, rows: 2, value: '{}', mono: true, hint: 'Exemple : {"words": ["mot1", "mot2"]}' }),
      ],
      build(values) {
        try { return { ...values, config: JSON.parse(values.config || '{}') }; } catch (_) { throw new Error('Configuration JSON invalide.'); }
      },
    },
    automod_edit: {
      title: 'Modifier une règle', action: 'automod_rule_update', success: 'Règle mise à jour.', admin: true,
      fields: [
        numberField('rule_id', 'ID de la règle', { required: true, min: 1 }),
        selectField('enabled', 'État', yesNo('Active', 'Inactive')),
        selectField('action', 'Action', () => boot.automodActions || []),
        numberField('threshold', 'Seuil', { min: 1, max: 1000 }),
        areaField('config', 'Configuration JSON', { full: true, rows: 3, mono: true }),
      ],
      build(values) {
        const payload = { rule_id: values.rule_id };
        if (values.enabled) payload.enabled = values.enabled;
        if (values.action) payload.action = values.action;
        if (values.threshold) payload.threshold = values.threshold;
        if (values.config.trim()) {
          try { payload.config = JSON.parse(values.config); } catch (_) { throw new Error('Configuration JSON invalide.'); }
        }
        return payload;
      },
    },
    automod_exemption: {
      title: 'Ajouter une exemption', desc: "La cible ignorera les règles d'automodération indiquées.",
      action: 'automod_exemption_add', success: 'Exemption ajoutée.', admin: true,
      fields: [
        selectField('target_type', 'Type de cible', ['user', 'channel', 'role'], { required: true }),
        textField('target_id', 'ID de la cible', { required: true, mono: true }),
        textField('rule_types', 'Règles', { value: 'all', hint: '« all » ou liste séparée par des virgules.' }),
      ],
    },
    automod_test: {
      title: 'Tester un message', desc: "Vérifie quelles règles se déclenchent sur un contenu.",
      success: '', submit: 'Lancer le test', wide: true, mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        areaField('content', 'Contenu', { full: true, rows: 4, required: true }),
      ],
      async run(values) {
        const result = await postAction('automod_test', { channel_id: values.channel_id, content: values.content });
        const rows = result.results || [];
        resultDialog('Résultat du test', rows);
        toast(rows.length ? `${rows.length} règle(s) déclenchée(s).` : 'Aucune règle déclenchée.', rows.length ? 'error' : 'success');
      },
    },

    /* --- antiraid --- */
    antiraid_config: {
      title: "Configurer l'anti-raid", action: 'antiraid_set', success: 'Anti-raid configuré.', wide: true, admin: true,
      fields: [
        selectField('enabled', 'Protection', yesNo('Activée', 'Désactivée'), { value: 'true' }),
        numberField('join_threshold', 'Arrivées avant déclenchement', { value: 10, min: 1, max: 1000 }),
        numberField('join_window', 'Fenêtre (secondes)', { value: 60, min: 5, max: 3600 }),
        selectField('action', 'Action', ['lockdown', 'verify', 'kick_new'], { value: 'lockdown' }),
        numberField('account_age', 'Âge minimum du compte (jours)', { value: 7, min: 0, max: 365 }),
        selectField('alert_channel', "Salon d'alertes", () => channelOptions()),
      ],
    },

    /* --- logs --- */
    log_set: {
      title: 'Configurer un salon de logs', action: 'log_set', success: 'Salon de logs configuré.', admin: true,
      fields: [
        selectField('event_type', "Type d'événement", logEventOptions, { required: true }),
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        selectField('enabled', 'État', yesNo('Activé', 'Désactivé'), { value: 'true' }),
      ],
    },
    log_test: {
      title: 'Envoyer un log de test', action: 'log_test', success: 'Log de test envoyé.', mod: true,
      fields: [selectField('event_type', 'Type à tester', logEventOptions, { required: true })],
    },

    /* --- reports --- */
    report_update: {
      title: 'Traiter un signalement', action: 'report_update', success: 'Signalement mis à jour.', mod: true,
      fields: [
        numberField('report_id', 'ID du signalement', { required: true, min: 1 }),
        selectField('status', 'Statut', ['open', 'in_progress', 'resolved', 'closed'], { required: true }),
        selectField('assigned_to', 'Assigné à', () => memberOptions()),
        areaField('notes', 'Notes internes', { full: true, rows: 3 }),
      ],
    },
    report_create: {
      title: 'Créer un signalement', action: 'report_create', success: 'Signalement créé.', kind: 'warn', mod: true,
      fields: [
        selectField('reported_id', 'Membre signalé', () => memberOptions(), { required: true }),
        areaField('reason', 'Motif', { full: true, rows: 3, required: true }),
      ],
    },

    /* --- tickets --- */
    ticket_config: {
      title: 'Publier le panneau tickets', desc: 'Envoie le panneau de création de tickets dans un salon.',
      action: 'ticket_config', success: 'Panneau publié.', admin: true,
      fields: [
        selectField('channel_id', 'Salon du panneau', () => channelOptions(), { required: true }),
        selectField('category_id', 'Catégorie des tickets', () => (state.data?.categories || []).map((item) => ({ value: item.id, label: item.name })), { required: true }),
      ],
    },
    ticket_add: {
      title: 'Ajouter un membre à un ticket', action: 'ticket_add', success: 'Membre ajouté au ticket.', mod: true,
      fields: [
        selectField('channel_id', 'Salon du ticket', () => channelOptions(), { required: true }),
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
      ],
    },

    /* --- communaute --- */
    welcome_set: {
      title: 'Message de bienvenue', action: 'welcome_set', success: 'Bienvenue configurée.', admin: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        areaField('message', 'Message', { full: true, rows: 4, required: true, hint: 'Variables : {member}, {server}, {count}' }),
      ],
    },
    suggestion_config: {
      title: 'Salon des suggestions', action: 'suggestion_config', success: 'Salon des suggestions défini.', admin: true,
      fields: [selectField('channel_id', 'Salon', () => channelOptions(), { required: true })],
    },
    suggestion_create: {
      title: 'Publier une suggestion', action: 'suggestion_create', success: 'Suggestion publiée.',
      fields: [areaField('content', 'Suggestion', { full: true, rows: 4, required: true })],
    },
    suggestion_vote: {
      title: 'Voter sur une suggestion', action: 'suggestion_vote', success: 'Vote enregistré.',
      fields: [
        numberField('message_id', 'ID du message', { required: true, min: 1 }),
        selectField('upvote', 'Vote', [{ value: 'true', label: 'Pour' }, { value: 'false', label: 'Contre' }], { required: true }),
      ],
    },
    poll_create: {
      title: 'Créer un sondage', desc: 'Entre 2 et 8 choix, séparés par le caractère |.',
      action: 'poll_create', success: 'Sondage créé.', mod: true,
      fields: [
        textField('question', 'Question', { full: true, required: true }),
        areaField('choices', 'Choix', { full: true, rows: 3, required: true, placeholder: 'Choix A | Choix B | Choix C' }),
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
      ],
    },
    poll_vote: {
      title: 'Voter sur un sondage', action: 'poll_vote', success: 'Vote enregistré.',
      fields: [
        numberField('message_id', 'ID du message', { required: true, min: 1 }),
        numberField('choice_idx', 'Index du choix (0 = premier)', { required: true, min: 0 }),
      ],
    },
    role_add: {
      title: 'Ajouter un rôle', action: 'role_add', success: 'Rôle ajouté.', mod: true,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        selectField('role_id', 'Rôle', () => roleOptions(false), { required: true }),
      ],
    },
    role_remove: {
      title: 'Retirer un rôle', action: 'role_remove', success: 'Rôle retiré.', kind: 'warn', mod: true,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        selectField('role_id', 'Rôle', () => roleOptions(false), { required: true }),
      ],
    },

    /* --- giveaways --- */
    giveaway_create: {
      title: 'Créer un giveaway', action: 'giveaway_create', success: 'Giveaway lancé.', submit: 'Lancer le giveaway', mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        textField('prize', 'Lot', { required: true }),
        numberField('winners', 'Nombre de gagnants', { value: 1, min: 1, max: 50 }),
        textField('duration', 'Durée', { value: '1h', required: true, hint: 'Exemples : 30m, 1h, 2d, 1h30m' }),
      ],
    },
    giveaway_edit: (prefill) => {
      const running = (state.data?.giveaways || []).filter((g) => g.status === 'active');
      return {
        title: 'Modifier un giveaway', action: 'giveaway_edit', success: 'Giveaway mis à jour.', kind: 'warn', mod: true, wide: true,
        fields: [
          selectField('giveaway_id', 'Giveaway', running.map((g) => ({ value: g.id, label: `#${g.id} · ${g.prize}` })), { required: true, value: prefill.giveaway_id || '' }),
          textField('prize', 'Nouveau lot', { hint: 'Laisser vide pour ne pas modifier.' }),
          numberField('winners', 'Nouveaux gagnants', { min: 1, max: 50 }),
          textField('duration', 'Prolonger depuis maintenant', { placeholder: '1h' }),
          selectField('status', 'Statut', [{ value: '', label: 'Inchangé' }, { value: 'active', label: 'Actif' }, { value: 'ended', label: 'Terminé' }, { value: 'cancelled', label: 'Annulé' }]),
        ],
        build(values) {
          const payload = { giveaway_id: values.giveaway_id };
          if (!payload.giveaway_id) throw new Error('Sélectionnez un giveaway.');
          if (values.prize) payload.prize = values.prize;
          if (values.winners) payload.winners = values.winners;
          if (values.duration) payload.duration = values.duration;
          if (values.status) payload.status = values.status;
          if (Object.keys(payload).length === 1) throw new Error('Aucune modification fournie.');
          return payload;
        },
      };
    },

    /* --- xp / ranking --- */
    quest_create: {
      title: 'Attribuer une quête', action: 'quest_create', success: 'Quête attribuée.', admin: true, wide: true,
      fields: [
        selectField('member_id', 'Membre', () => memberOptions(), { required: true }),
        textField('title', 'Titre', { full: true, required: true }),
        areaField('description', 'Description', { full: true, rows: 2 }),
        numberField('xp_reward', 'Récompense XP', { value: 100, min: 1, max: 10000 }),
        selectField('role_id', 'Rôle de récompense', () => roleOptions()),
      ],
    },
    level_role: {
      title: 'Associer un rôle de niveau', action: 'xp_set_level_role', success: 'Rôle de niveau associé.', admin: true,
      fields: [
        numberField('level', 'Niveau', { value: 1, min: 1, max: 100, required: true }),
        selectField('role_id', 'Rôle', () => roleOptions(false), { required: true }),
        textField('rarity', 'Rareté (optionnel)'),
      ],
    },
    ranking_config: {
      title: 'Classement horaire automatique', action: 'hourly_ranking_config', success: 'Classement horaire configuré.', admin: true,
      fields: [
        selectField('enabled', 'Envoi automatique', yesNo('Activé', 'Désactivé')),
        selectField('channel_id', 'Salon de destination', () => channelOptions()),
      ],
    },

    /* --- bump --- */
    bump_config: {
      title: 'Configurer le bump', action: 'bump_config', success: 'Bump configuré.', admin: true, wide: true,
      fields: [
        selectField('channel_id', 'Salon de bump', () => channelOptions(), { required: true }),
        textField('invite_url', "URL d'invitation", { full: true }),
        textField('description', 'Description', { full: true }),
        selectField('reminders', 'Rappels', yesNo('Activés', 'Désactivés'), { value: 'true' }),
        areaField('bump_message', 'Message personnalisé', { full: true, rows: 2 }),
        selectField('bump_mention_role_id', 'Rôle à mentionner', () => roleOptions()),
      ],
    },
    bump_count: {
      title: 'Définir le total de bumps', action: 'bump_set_count', success: 'Total mis à jour.', admin: true,
      fields: [numberField('count', 'Nouveau total', { min: 0, required: true })],
    },

    /* --- rappels --- */
    remind_create: {
      title: 'Programmer un rappel', action: 'remind_create', success: 'Rappel programmé.', mod: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        areaField('message', 'Message', { full: true, rows: 3, required: true }),
        numberField('seconds', 'Dans (secondes)', { value: 3600, min: 30, required: true }),
      ],
    },
    recurring_set: {
      title: 'Rappel périodique', desc: 'Le bot répète ce message à intervalle régulier.',
      action: 'remind_recurring_set', success: 'Rappel périodique configuré.', admin: true,
      fields: [
        selectField('channel_id', 'Salon', () => channelOptions(), { required: true }),
        areaField('message', 'Message', { full: true, rows: 3, required: true }),
        numberField('interval_minutes', 'Intervalle (minutes)', { value: 60, min: 5, max: 10080 }),
      ],
    },
    autoreact_add: {
      title: 'Ajouter une auto-réaction', action: 'auto_react_add', success: 'Auto-réaction ajoutée.', admin: true,
      fields: [
        selectField('trigger_type', 'Type de déclencheur', ['keyword', 'contains', 'regex', 'user', 'channel'], { required: true }),
        textField('trigger_value', 'Déclencheur', { required: true }),
        textField('reaction', 'Réaction', { required: true, placeholder: 'Emoji ou nom personnalisé' }),
      ],
    },

    /* --- radio --- */
    radio_start: {
      title: 'Lancer la radio', action: 'radio_play', success: 'Radio lancée.', mod: true,
      fields: [
        selectField('channel_id', 'Salon vocal', () => voiceOptions(), { required: true }),
        selectField('radio', 'Station', () => boot.radios || [], { required: true }),
      ],
    },

    /* --- ia --- */
    ai_backend: {
      title: 'Changer de backend IA', action: 'ai_backend', success: 'Backend IA mis à jour.', admin: true,
      fields: [
        selectField('backend', 'Backend', () => {
          const rows = state.data?.ai_backends || [];
          const options = rows
            .map((row) => ({ value: String(row?.backend || ''), label: `${String(row?.label || row?.backend || '')}${row?.configured ? '' : ' · non configuré'}` }))
            .filter((option) => option.value);
          return [{ value: 'auto', label: 'Automatique' }, ...options];
        }, { required: true, value: String(state.data?.ai_backend || 'auto') }),
      ],
    },
    ai_memory_add: {
      title: 'Ajouter à la mémoire', desc: 'Information que le bot retiendra pour ce serveur.',
      action: 'ai_memory_add', success: 'Information mémorisée.', admin: true,
      fields: [areaField('info', 'Information', { full: true, rows: 3, required: true })],
    },

    /* --- reseau --- */
    network_create: {
      title: 'Créer ou régénérer un code', action: 'network_create', success: 'Code réseau enregistré.', admin: true,
      fields: [textField('code', 'Nouveau code', { full: true, hint: 'Laisser vide pour générer un code aléatoire.', mono: true })],
    },
    network_join: {
      title: 'Rejoindre un réseau', action: 'network_join', success: 'Réseau rejoint.', admin: true,
      fields: [textField('code', 'Code du réseau', { full: true, required: true, mono: true })],
    },

    /* --- configuration --- */
    config_set(prefill) {
      const key = String(prefill.key || '');
      const meta = (boot.configFields || {})[key] || {};
      const type = meta.type || 'text';
      let control;
      if (type === 'bool') {
        control = selectField('value', meta.label || key, yesNo('Activé', 'Désactivé'), { value: String(prefill.value ?? 'false') });
      } else if (type === 'channel') {
        control = selectField('value', meta.label || key, () => channelOptions(), { value: String(prefill.value ?? '') });
      } else if (type === 'role') {
        control = selectField('value', meta.label || key, () => roleOptions(), { value: String(prefill.value ?? '') });
      } else if (type === 'textarea') {
        control = areaField('value', meta.label || key, { full: true, rows: 3, value: String(prefill.value ?? '') });
      } else if (type === 'number') {
        control = numberField('value', meta.label || key, { value: String(prefill.value ?? '') });
      } else {
        control = textField('value', meta.label || key, { value: String(prefill.value ?? ''), full: true });
      }
      return {
        title: meta.label || key,
        desc: `Clé de configuration : ${key}`,
        action: 'set_config',
        success: `« ${key} » enregistré.`,
        admin: true,
        fields: [
          { name: 'key', type: 'hidden', value: key },
          control,
        ],
        build: (values) => ({ key: values.key, value: values.value }),
      };
    },
  };


  /* ---------- boutons ---------- */

  function openButton(key, label, options = {}) {
    const classes = ['btn', options.kind, options.small ? 'sm' : ''].filter(Boolean).join(' ');
    return `<button class="${classes}" type="button" data-open="${escAttr(key)}"${options.prefill ? ` data-prefill="${jsonAttr(options.prefill)}"` : ''}>${options.icon ? icon(options.icon) : ''}${esc(label)}</button>`;
  }

  function actionButton(action, label, payload = {}, options = {}) {
    const classes = ['btn', options.kind, options.small ? 'sm' : ''].filter(Boolean).join(' ');
    const confirm = options.confirm
      ? ` data-confirm="${escAttr(options.confirm)}" data-confirm-title="${escAttr(options.confirmTitle || 'Confirmer')}" data-confirm-ok="${escAttr(options.confirmOk || 'Confirmer')}"`
      : '';
    return `<button class="${classes}" type="button" data-act="${escAttr(action)}" data-payload="${jsonAttr(payload)}"${confirm}>${options.icon ? icon(options.icon) : ''}${esc(label)}</button>`;
  }

  function pageLink(page, label, options = {}) {
    return `<a class="btn${options.kind ? ` ${options.kind}` : ''}${options.small ? ' sm' : ''}" href="#/${escAttr(page)}" data-page="${escAttr(page)}">${options.icon ? icon(options.icon) : ''}${esc(label)}</a>`;
  }

  /* ---------- pages : general et securite ---------- */

  const PAGES = {};

  PAGES.overview = () => {
    const data = state.data || {};
    const stats = data.stats || {};
    const me = data.me || {};
    const ranking = data.hourly_ranking || {};
    const messages = (ranking.messages || []).slice(0, 6);
    const cases = (data.mod_cases || []).slice(0, 6);
    const reports = (data.reports || []).filter((row) => row.status === 'open');
    const tickets = (data.tickets || []).filter((row) => row.status === 'open');
    const activeCases = (data.mod_cases || []).filter((row) => Number(row.active));
    const moderator = can('mod');

    const labels = messages.map((row) => memberName(row.user_id));
    const values = messages.map((row) => Number(row.messages || 0));
    const activity = values.some((value) => value > 0)
      ? `${barChart(labels, values, { ariaLabel: 'Messages par membre sur la dernière heure' })}<div class="legend" style="margin-top:8px"><span class="item"><span class="swatch"></span>Messages envoyés</span></div>`
      : emptyState('Pas encore d’activité', 'Les statistiques apparaissent après quelques messages sur le serveur.', 'activity');

    const quickActions = [
      openButton('message_send', 'Envoyer un message', { icon: 'message' }),
      moderator ? openButton('mod_warn', 'Avertir un membre', { icon: 'shield' }) : '',
      moderator ? openButton('giveaway_create', 'Lancer un giveaway', { icon: 'gift' }) : '',
      pageLink('bump', 'Bump du serveur', { icon: 'crown' }),
      can('admin') ? pageLink('configuration', 'Configuration', { icon: 'settings' }) : '',
    ].filter(Boolean).join('');

    const attention = [
      { label: 'Signalements ouverts', value: reports.length, page: 'reports', icon: 'flag' },
      { label: 'Tickets ouverts', value: tickets.length, page: 'tickets', icon: 'ticket' },
      { label: 'Sanctions actives', value: activeCases.length, page: 'moderation', icon: 'shieldAlert' },
      { label: 'Giveaways en cours', value: (data.giveaways || []).filter((g) => g.status === 'active').length, page: 'giveaways', icon: 'gift' },
    ];

    return pageHead(
      data.guild?.name || 'Vue d’ensemble',
      'État du serveur, activité récente et raccourcis vers les actions courantes.',
      moderator ? openButton('message_send', 'Nouveau message', { kind: 'primary', icon: 'plus' }) : '',
    ) + `
      <div class="stat-grid">
        ${stat('Membres', formatNumber(stats.members), `sur ${formatNumber(data.guild?.member_count ?? stats.members)} au total`, 'users')}
        ${stat('Salons textuels', formatNumber(stats.channels), `${formatNumber(stats.roles)} rôles configurés`, 'hash')}
        ${stat('Membres classés', formatNumber((data.leaderboard || []).length), 'classement XP du serveur', 'sparkles')}
        ${stat('Vos avertissements', formatNumber(me.warnings), `niveau ${formatNumber(me.level)} · ${formatNumber(me.xp)} XP`, 'shieldCheck')}
      </div>
      <div class="grid grid-2">
        ${card('Activité de la dernière heure', 'Messages envoyés par les membres les plus actifs.', activity)}
        ${card('Votre profil', 'Votre progression et vos badges sur ce serveur.', `
          <div class="user-cell" style="margin-bottom:14px">
            <span class="avatar lg">${esc(initials(me.name || bootUser.username))}</span>
            <span class="who"><span class="name">${esc(me.name || bootUser.username || 'Utilisateur')}</span><span class="id">${esc(me.id || bootUser.id || '')}</span></span>
          </div>
          <dl class="kv">
            <div class="kv-row"><dt>Niveau</dt><dd>${formatNumber(me.level)}</dd></div>
            <div class="kv-row"><dt>XP total</dt><dd>${formatNumber(me.xp)}</dd></div>
            <div class="kv-row"><dt>Badges</dt><dd>${(me.badges || []).length ? (me.badges || []).map((value) => badge(value)).join(' ') : '<span class="muted">Aucun</span>'}</dd></div>
            <div class="kv-row"><dt>Quêtes en cours</dt><dd>${formatNumber((data.my_quests || []).length)}</dd></div>
            <div class="kv-row"><dt>Rôle</dt><dd>${permissions().admin ? 'Administrateur' : (permissions().moderator ? 'Modérateur' : 'Membre')}</dd></div>
          </dl>`,
        { actions: pageLink('xp', 'Voir le classement', { small: true }) })}
      </div>
      <div class="grid grid-2 mt-14">
        ${card('Actions rapides', 'Les opérations les plus utilisées, sans détour.', `<div class="row">${quickActions}</div>
          <div class="notice mt-14">${icon('info')}<div>Les actions sensibles demandent une confirmation et vérifient vos permissions Discord.</div></div>`)}
        ${moderator
          ? card('À traiter', 'Éléments qui demandent l’attention de l’équipe.', `<div class="list">${attention.map((item) => `
              <a class="list-item" href="#/${item.page}" data-page="${item.page}">
                <span class="icon-wrap">${icon(item.icon)}</span>
                <span class="body"><span class="title">${esc(item.label)}</span><span class="meta">Ouvrir la section</span></span>
                <span class="badge${item.value ? ' warn' : ''}">${formatNumber(item.value)}</span>
              </a>`).join('')}</div>`)
          : card('État du bot', 'Connexion et performances en temps réel.', `<dl class="kv">
              <div class="kv-row"><dt>Bot</dt><dd>${esc(state.status?.bot_name || 'Bot')}</dd></div>
              <div class="kv-row"><dt>Connexion</dt><dd>${state.status?.ready ? badge('En ligne', 'success') : badge('Hors ligne', 'danger')}</dd></div>
              <div class="kv-row"><dt>Latence</dt><dd>${formatNumber(state.status?.latency ?? 0)} ms</dd></div>
              <div class="kv-row"><dt>Serveurs</dt><dd>${formatNumber(state.status?.guilds ?? 0)}</dd></div>
            </dl>`)}
      </div>
      ${moderator ? `<div class="mt-14">${card('Sanctions récentes', 'Les derniers cas de modération enregistrés.', table('ov-cases', [
        { label: 'ID', num: true }, { label: 'Type' }, { label: 'Membre' }, { label: 'Motif', className: 'wrap' }, { label: 'État' }, { label: '', num: true },
      ], cases.map((row) => ({
        search: `${row.id} ${row.case_type} ${memberName(row.user_id)} ${row.reason || ''}`,
        status: String(row.case_type || ''),
        cells: [
          `<span class="mono">#${esc(row.id)}</span>`,
          badge(row.case_type || '-'),
          memberCell(row.user_id),
          esc(truncate(row.reason, 80)),
          Number(row.active) ? badge('active', 'warn') : badge('clôturée', ''),
          `<div class="actions">${openButton('mod_case_reason', 'Motif', { small: true, prefill: { case_id: row.id } })}</div>`,
        ],
      })), { empty: 'Aucune sanction enregistrée.', icon: 'shield' }))}</div>` : ''}
    `;
  };

  PAGES.messages = () => {
    const data = state.data || {};
    const templates = data.meme_templates || [];
    const moderator = can('mod');
    return pageHead('Messages & annonces', 'Composez et publiez du contenu dans les salons du serveur.', moderator
      ? `<div class="page-actions">${openButton('message_send', 'Nouveau message', { kind: 'primary', icon: 'plus' })}${openButton('message_embed', 'Embed', { icon: 'layers' })}${openButton('message_announce', 'Annonce', { kind: 'warn', icon: 'bell' })}</div>`
      : '') + `
      <div class="grid grid-2">
        ${card('Canaux de publication', 'Choisissez le format adapté à votre message.', `<div class="list">
          ${[
            { key: 'message_send', title: 'Message simple', meta: 'Texte, mentions et publication immédiate', icon: 'message' },
            { key: 'message_embed', title: 'Embed', meta: 'Titre, description, image et champs structurés', icon: 'layers' },
            { key: 'message_announce', title: 'Annonce', meta: 'Message important sans mention automatique', icon: 'bell' },
          ].map((item) => `<div class="list-item">
            <span class="icon-wrap">${icon(item.icon)}</span>
            <span class="body"><span class="title">${esc(item.title)}</span><span class="meta">${esc(item.meta)}</span></span>
            ${openButton(item.key, 'Ouvrir', { small: true })}
          </div>`).join('')}
        </div>`)}
        ${card('Modèles de mèmes', 'Modèles enregistrés disponibles pour le serveur.', templates.length ? table('meme-templates', [
          { label: 'Nom' }, { label: 'Prompt', className: 'wrap' }, { label: 'Image' },
        ], templates.map((item) => ({
          search: `${item.name || ''} ${item.prompt || ''} ${item.image_url || ''}`,
          cells: [
            esc(item.name || item.id || '-'),
            esc(truncate(item.prompt || '—', 90)),
            item.image_url ? `<a class="mono text-sm" href="${escAttr(item.image_url)}" target="_blank" rel="noopener noreferrer">ouvrir</a>` : '<span class="muted">—</span>',
          ],
        })), { empty: 'Aucun modèle enregistré.', icon: 'layers' }) : emptyState('Aucun modèle', 'Les modèles de mèmes configurés par le bot apparaîtront ici.', 'layers'))}
      </div>
      ${bootUser.owner ? `<div class="mt-14">${card('Annonce globale', 'Diffusion immédiate sur tous les serveurs du bot.', `
        <div class="row-between">
          <p class="text-sm muted" style="max-width:560px">Le message est envoyé dans le salon global configuré, ou dans le premier salon accessible de chaque serveur.</p>
          ${openButton('message_broadcast', 'Rédiger l’annonce', { kind: 'danger', icon: 'globe' })}
        </div>`, { className: 'danger-zone' })}</div>` : ''}
    `;
  };

  PAGES.moderation = () => {
    const data = state.data || {};
    const cases = data.mod_cases || [];
    const bans = data.bans || [];
    const types = [...new Set(cases.map((row) => String(row.case_type || '')).filter(Boolean))];
    const activeCount = cases.filter((row) => Number(row.active)).length;
    const reportCount = (data.reports || []).filter((row) => row.status === 'open').length;
    const ticketCount = (data.tickets || []).filter((row) => row.status === 'open').length;

    const caseRows = cases.map((row) => ({
      search: `${row.id} ${row.case_type} ${memberName(row.user_id)} ${row.reason || ''}`,
      status: String(row.case_type || ''),
      cells: [
        `<span class="mono">#${esc(row.id)}</span>`,
        badge(row.case_type || '-'),
        memberCell(row.user_id),
        `<span class="wrap">${esc(truncate(row.reason || '-', 100))}</span>`,
        Number(row.active) ? badge('active', 'warn') : badge('clôturée', ''),
        esc(formatDate(row.created_at)),
        `<div class="actions">${openButton('mod_case_reason', 'Motif', { small: true, prefill: { case_id: row.id } })}</div>`,
      ],
    }));

    return pageHead('Modération', 'Sanctions, salons et historique, avec vérification des permissions Discord.', `
      <div class="page-actions">
        ${openButton('mod_warn', 'Avertir', { kind: 'primary', icon: 'shield' })}
        ${openButton('mod_timeout', 'Timeout', { kind: 'warn', icon: 'clock' })}
        ${openButton('mod_ban', 'Bannir', { kind: 'danger', icon: 'ban' })}
      </div>`) + `
      <div class="stat-grid">
        ${stat('Sanctions enregistrées', formatNumber(cases.length), `${formatNumber(activeCount)} actives`, 'shield')}
        ${stat('Bannissements', formatNumber(bans.length), 'comptes actuellement bannis', 'ban')}
        ${stat('Signalements ouverts', formatNumber(reportCount), 'à traiter par l’équipe', 'flag')}
        ${stat('Tickets ouverts', formatNumber(ticketCount), 'demandes en cours', 'ticket')}
      </div>
      <div class="grid grid-3">
        ${card('Sanctions', 'Avertissements et exclusions.', `<div class="stack" style="gap:8px">
          ${openButton('mod_warn', 'Avertir un membre', { icon: 'shield', kind: 'warn' })}
          ${openButton('mod_unwarn', 'Retirer un avertissement', { icon: 'shieldCheck' })}
          ${openButton('mod_clearwarnings', 'Réinitialiser les avertissements', { icon: 'trash', kind: 'danger' })}
          ${openButton('mod_timeout', 'Mettre en timeout', { icon: 'clock' })}
          ${openButton('mod_untimeout', 'Lever le timeout', { icon: 'unlock' })}
          ${openButton('mod_ban', 'Bannir', { icon: 'ban', kind: 'danger' })}
          ${openButton('mod_unban', 'Débannir', { icon: 'check' })}
        </div>`)}
        ${card('Salons & pseudos', 'Contrôle des salons et des membres.', `<div class="stack" style="gap:8px">
          ${openButton('mod_lock', 'Verrouiller un salon', { icon: 'lock' })}
          ${openButton('mod_unlock', 'Déverrouiller un salon', { icon: 'unlock' })}
          ${openButton('mod_slowmode', 'Appliquer un mode lent', { icon: 'clock' })}
          ${openButton('mod_nickname', 'Changer un pseudo', { icon: 'user' })}
        </div>`)}
        ${card('Nettoyage', 'Suppression de messages, avec confirmation.', `<div class="stack" style="gap:8px">
          ${openButton('mod_clear', 'Nettoyer un salon', { icon: 'trash', kind: 'danger' })}
          ${openButton('mod_purge', 'Purge filtrée', { icon: 'filter', kind: 'danger' })}
        </div>`)}
      </div>
      <div class="mt-14">${card('Historique des sanctions', 'Recherchez par membre, motif ou type de sanction.', `
        ${tableToolbar('mod-cases', {
          search: 'Rechercher un membre, un motif, un ID…',
          filters: [{ value: '', label: 'Toutes' }, ...types.map((type) => ({ value: type, label: type }))],
        })}
        ${table('mod-cases', [
          { label: 'ID', num: true }, { label: 'Type' }, { label: 'Membre' }, { label: 'Motif', className: 'wrap' },
          { label: 'État' }, { label: 'Date' }, { label: '', num: true },
        ], caseRows, { empty: 'Aucune sanction enregistrée.', emptyDesc: 'Les actions de modération apparaîtront ici.', icon: 'shield' })}`,
        { flush: true })}</div>
      ${bans.length ? `<div class="mt-14">${card('Bannissements actifs', 'Comptes bannis sur ce serveur.', table('mod-bans', [
        { label: 'Membre' }, { label: 'Motif', className: 'wrap' }, { label: 'Depuis' }, { label: '', num: true },
      ], bans.map((row) => ({
        search: `${memberName(row.user_id)} ${row.reason || ''}`,
        cells: [
          memberCell(row.user_id),
          esc(truncate(row.reason || '-', 100)),
          esc(formatDate(row.created_at, false)),
          `<div class="actions">${openButton('mod_unban', 'Débannir', { small: true, prefill: { member_id: row.user_id } })}</div>`,
        ],
      })), { empty: 'Aucun bannissement actif.', icon: 'ban' }))}</div>` : ''}
    `;
  };

  PAGES.automod = () => {
    const data = state.data || {};
    const rules = data.automod_rules || [];
    const exemptions = data.automod_exemptions || [];
    const active = rules.filter((row) => row.enabled).length;
    const admin = can('admin');

    const ruleRows = rules.map((row) => {
      const configText = jsonText(row.config);
      return {
        search: `${row.id} ${row.rule_type} ${row.action} ${configText}`,
        status: row.enabled ? 'active' : 'inactive',
        cells: [
          `<span class="mono">#${esc(row.id)}</span>`,
          badge(row.rule_type || '-'),
          esc(row.action || '-'),
          esc(row.threshold ?? '-'),
          row.enabled ? badge('active', 'success') : badge('inactive'),
          `<span class="mono">${esc(truncate(configText, 40))}</span>`,
          admin ? `<div class="actions">
            ${openButton('automod_edit', 'Modifier', { small: true, prefill: {
              rule_id: row.id, enabled: String(!!row.enabled), action: row.action, threshold: row.threshold,
              config: jsonText(row.config),
            } })}
            ${actionButton('automod_rule_delete', 'Supprimer', { rule_id: row.id }, {
              small: true, kind: 'danger', confirm: 'Supprimer définitivement cette règle ?', confirmTitle: 'Supprimer la règle',
            })}
          </div>` : '',
        ],
      };
    });

    const exemptionRows = exemptions.map((row) => ({
      search: `${row.id} ${row.target_type} ${row.target_id} ${row.rule_types || ''}`,
      cells: [
        `<span class="mono">#${esc(row.id)}</span>`, esc(row.target_type || '-'), esc(row.target_id || '-'),
        `<span class="mono">${esc(row.rule_types || 'all')}</span>`,
        admin ? `<div class="actions">${actionButton('automod_exemption_remove', 'Retirer', { exemption_id: row.id }, {
          small: true, kind: 'danger', confirm: 'Retirer cette exemption ?', confirmTitle: 'Retirer l’exemption',
        })}</div>` : '',
      ],
    }));

    return pageHead('Automodération', 'Règles automatiques, exemptions et test de contenu en direct.', admin
      ? `<div class="page-actions">${openButton('automod_add', 'Nouvelle règle', { kind: 'primary', icon: 'plus' })}${openButton('automod_exemption', 'Exemption', { icon: 'shieldCheck' })}${openButton('automod_test', 'Tester', { icon: 'activity' })}</div>`
      : `<div class="page-actions">${openButton('automod_test', 'Tester un message', { icon: 'activity' })}</div>`) + `
      <div class="stat-grid">
        ${stat('Règles actives', formatNumber(active), `${formatNumber(rules.length)} au total`, 'shieldCheck')}
        ${stat('Exemptions', formatNumber(exemptions.length), 'membres, salons ou rôles', 'users')}
        ${stat('Types de règles', formatNumber(new Set(rules.map((row) => row.rule_type)).size), 'détections configurées', 'layers')}
        ${stat('Actions disponibles', formatNumber((boot.automodActions || []).length), 'sanctions automatiques', 'shieldAlert')}
      </div>
      <div class="grid grid-2">
        ${card('Règles', 'Détection et réaction automatique aux messages.', tableToolbar('automod-rules', {
          search: 'Rechercher une règle…',
          filters: [{ value: '', label: 'Toutes' }, { value: 'active', label: 'Actives' }, { value: 'inactive', label: 'Inactives' }],
        }) + table('automod-rules', [
          { label: 'ID', num: true }, { label: 'Type' }, { label: 'Action' }, { label: 'Seuil', num: true },
          { label: 'État' }, { label: 'Configuration' }, { label: '', num: true },
        ], ruleRows, { empty: 'Aucune règle configurée.', icon: 'shieldCheck' }), { flush: true })}
        ${card('Exemptions', 'Cibles qui ignorent certaines ou toutes les règles.', exemptions.length ? table('automod-exemptions', [
          { label: 'ID', num: true }, { label: 'Type' }, { label: 'Cible' }, { label: 'Règles' }, { label: '', num: true },
        ], exemptionRows, { empty: 'Aucune exemption.', icon: 'shield' }) : emptyState('Aucune exemption', 'Ajoutez une exemption pour épargner un membre, un salon ou un rôle.', 'shield'), admin ? { actions: openButton('automod_exemption', 'Ajouter', { small: true, icon: 'plus' }) } : {})}
      </div>
      ${!admin ? `<div class="notice mt-14">${icon('info')}<div>La création et la modification des règles nécessitent les permissions administrateur. Vous pouvez tester un message et consulter les règles existantes.</div></div>` : ''}
    `;
  };

  PAGES.antiraid = () => {
    const data = state.data || {};
    const config = data.antiraid || {};
    const thresholds = data.warning_thresholds || [];
    const admin = can('admin');
    const antiraidPrefill = () => ({
      enabled: config.enabled ? 'true' : 'false',
      join_threshold: config.join_threshold ?? 10,
      join_window: config.join_window ?? 60,
      action: config.action || 'lockdown',
      account_age: config.account_age ?? 7,
      alert_channel: config.alert_channel ? String(config.alert_channel) : '',
    });
    return pageHead('Anti-raid', 'Détection des vagues d’arrivées et verrouillage d’urgence.', admin
      ? `<div class="page-actions">${openButton('antiraid_config', 'Configurer', { kind: 'primary', icon: 'settings', prefill: antiraidPrefill() })}</div>`
      : '') + `
      <div class="stat-grid">
        ${stat('Protection', config.enabled ? 'Activée' : 'Désactivée', config.enabled ? 'surveillance en cours' : 'aucune surveillance', 'shieldCheck')}
        ${stat('Seuil d’arrivées', formatNumber(config.join_threshold ?? 10), `en ${formatNumber(config.join_window ?? 60)} secondes`, 'users')}
        ${stat('Action', String(config.action || 'lockdown'), 'déclenchement automatique', 'lock')}
        ${stat('Âge minimum', `${formatNumber(config.account_age ?? 7)} j`, 'ancienneté du compte', 'clock')}
      </div>
      <div class="grid grid-2">
        ${card('Configuration actuelle', 'Paramètres appliqués à la protection anti-raid.', `<dl class="kv">
          <div class="kv-row"><dt>Protection</dt><dd>${config.enabled ? badge('Activée', 'success') : badge('Désactivée')}</dd></div>
          <div class="kv-row"><dt>Arrivées autorisées</dt><dd>${formatNumber(config.join_threshold ?? 10)}</dd></div>
          <div class="kv-row"><dt>Fenêtre de détection</dt><dd>${formatNumber(config.join_window ?? 60)} s</dd></div>
          <div class="kv-row"><dt>Action</dt><dd>${esc(config.action || 'lockdown')}</dd></div>
          <div class="kv-row"><dt>Âge minimum du compte</dt><dd>${formatNumber(config.account_age ?? 7)} jours</dd></div>
          <div class="kv-row"><dt>Salon d’alertes</dt><dd>${esc(config.alert_channel ? channelName(config.alert_channel) : 'Non configuré')}</dd></div>
        </dl>`, { actions: admin ? openButton('antiraid_config', 'Modifier', { small: true, prefill: antiraidPrefill() }) : '' })}
        ${card('Verrouillage d’urgence', 'Bloque ou rétablit l’envoi de messages dans tous les salons textuels.', `
          <div class="notice warn">${icon('alert')}<div>Le verrouillage affecte tous les salons textuels accessibles au bot. Utilisez-le uniquement en cas d’attaque confirmée.</div></div>
          <div class="row mt-14">
            ${admin ? actionButton('antiraid_lockdown', 'Verrouiller le serveur', {}, { kind: 'danger', icon: 'lock', confirm: 'Verrouiller tous les salons textuels du serveur ?', confirmTitle: 'Verrouillage d’urgence', confirmOk: 'Verrouiller' }) : ''}
            ${admin ? actionButton('antiraid_unlockdown', 'Déverrouiller', {}, { kind: 'success', icon: 'unlock' }) : ''}
          </div>
          ${!admin ? '<p class="text-sm muted mt-14">Le verrouillage nécessite les permissions administrateur.</p>' : ''}`, { className: 'danger-zone' })}
      </div>
      <div class="mt-14">${card('Seuils d’avertissement', 'Actions appliquées automatiquement selon le nombre d’avertissements.', table('warning-thresholds', [
        { label: 'Seuil', num: true }, { label: 'Action' },
      ], thresholds.map((row) => ({
        search: `${row.threshold} ${row.action}`,
        cells: [`<span class="strong">${formatNumber(row.threshold)}</span>`, badge(row.action || '-', 'warn')],
      })), { empty: 'Aucun seuil configuré.', icon: 'shieldAlert' }))}</div>
    `;
  };

  PAGES.logs = () => {
    const data = state.data || {};
    const channels = data.log_channels || [];
    const logs = data.audit_logs || [];
    const admin = can('admin');
    const active = channels.filter((row) => row.enabled).length;

    const channelRows = channels.map((row) => ({
      search: `${row.event_type} ${channelName(row.channel_id)} ${row.channel_id}`,
      status: row.enabled ? 'active' : 'inactive',
      cells: [
        badge(row.event_type || '-'),
        `<span class="mono">${esc(channelName(row.channel_id))}</span>`,
        row.enabled ? badge('actif', 'success') : badge('inactif'),
        admin ? `<div class="actions">
          ${openButton('log_set', 'Modifier', { small: true, prefill: { event_type: row.event_type, channel_id: row.channel_id, enabled: String(!!row.enabled) } })}
          ${actionButton('log_remove', 'Retirer', { event_type: row.event_type }, { small: true, kind: 'danger', confirm: 'Retirer ce salon de logs ?', confirmTitle: 'Retirer le salon' })}
        </div>` : '',
      ],
    }));

    const logRows = logs.map((row) => {
      const details = jsonText(row.details);
      return {
        search: `${row.event_type} ${row.target_id || ''} ${details}`,
        status: String(row.event_type || ''),
        cells: [
          `<span class="nowrap">${esc(formatDate(row.created_at))}</span>`,
          badge(row.event_type || '-'),
          `<span class="mono">${esc(row.target_id || '-')}</span>`,
          `<span class="mono wrap">${esc(truncate(details, 110))}</span>`,
        ],
      };
    });

    return pageHead('Logs & audit', 'Salons de journalisation et historique détaillé des événements.', `
      <div class="page-actions">
        ${admin ? openButton('log_set', 'Configurer un salon', { kind: 'primary', icon: 'plus' }) : ''}
        ${openButton('log_test', 'Envoyer un test', { icon: 'activity' })}
      </div>`) + `
      <div class="stat-grid">
        ${stat('Salons configurés', formatNumber(channels.length), `${formatNumber(active)} actifs`, 'hash')}
        ${stat('Événements suivis', formatNumber((boot.logEvents ? Object.keys(boot.logEvents).length : 0)), 'types disponibles', 'list')}
        ${stat('Entrées d’audit', formatNumber(logs.length), 'derniers événements', 'scroll')}
        ${stat('Types dans l’audit', formatNumber(new Set(logs.map((row) => row.event_type)).size), 'catégories enregistrées', 'layers')}
      </div>
      ${card('Salons de logs', 'Chaque type d’événement peut être envoyé dans un salon dédié.', channels.length ? table('log-channels', [
        { label: 'Événement' }, { label: 'Salon' }, { label: 'État' }, { label: '', num: true },
      ], channelRows, { empty: 'Aucun salon configuré.', icon: 'hash' }) : emptyState('Aucun salon de logs', 'Ajoutez un salon pour journaliser les événements du serveur.', 'scroll'), { flush: true })}
      <div class="mt-14">${card('Journal d’audit', 'Dernières actions enregistrées par le bot.', `
        ${tableToolbar('audit-logs', { search: 'Rechercher un événement, une cible, un détail…' })}
        ${table('audit-logs', [
          { label: 'Date' }, { label: 'Type' }, { label: 'Cible' }, { label: 'Détails', className: 'wrap' },
        ], logRows, { empty: 'Aucune entrée d’audit.', icon: 'scroll' })}`, { flush: true })}</div>
    `;
  };

  PAGES.reports = () => {
    const data = state.data || {};
    const reports = data.reports || [];
    const open = reports.filter((row) => row.status === 'open').length;
    const progress = reports.filter((row) => row.status === 'in_progress').length;
    const resolved = reports.filter((row) => row.status === 'resolved').length;
    const rows = reports.map((row) => ({
      search: `${row.id} ${memberName(row.reporter_id)} ${memberName(row.reported_id)} ${row.reason || ''} ${row.notes || ''}`,
      status: String(row.status || ''),
      cells: [
        `<span class="mono">#${esc(row.id)}</span>`,
        memberCell(row.reporter_id),
        memberCell(row.reported_id),
        `<span class="wrap">${esc(truncate(row.reason, 100))}${row.notes ? `<span class="sub">${esc(truncate(row.notes, 80))}</span>` : ''}</span>`,
        statusBadge(row.status),
        esc(formatDate(row.created_at)),
        `<div class="actions">${openButton('report_update', 'Traiter', { small: true, prefill: { report_id: row.id, status: row.status === 'open' ? 'in_progress' : row.status, assigned_to: row.assigned_to || '', notes: row.notes || '' } })}</div>`,
      ],
    }));
    return pageHead('Signalements', 'Suivi et traitement des signalements envoyés par les membres.', `
      <div class="page-actions">
        ${openButton('report_create', 'Nouveau signalement', { kind: 'warn', icon: 'plus' })}
        ${openButton('report_update', 'Traiter…', { icon: 'edit' })}
      </div>`) + `
      <div class="stat-grid">
        ${stat('Ouverts', formatNumber(open), 'à prendre en charge', 'flag')}
        ${stat('En cours', formatNumber(progress), 'en cours de traitement', 'clock')}
        ${stat('Résolus', formatNumber(resolved), 'traitement terminé', 'check')}
        ${stat('Total', formatNumber(reports.length), 'signalements enregistrés', 'list')}
      </div>
      ${card('Tous les signalements', 'Recherchez par membre, motif ou statut.', `
        ${tableToolbar('reports', {
          search: 'Rechercher un signalement…',
          filters: [
            { value: '', label: 'Tous' }, { value: 'open', label: 'Ouverts' },
            { value: 'in_progress', label: 'En cours' }, { value: 'resolved', label: 'Résolus' },
            { value: 'closed', label: 'Fermés' },
          ],
        })}
        ${table('reports', [
          { label: 'ID', num: true }, { label: 'Signaleur' }, { label: 'Signalé' }, { label: 'Motif', className: 'wrap' },
          { label: 'Statut' }, { label: 'Date' }, { label: '', num: true },
        ], rows, { empty: 'Aucun signalement.', emptyDesc: 'Les signalements des membres apparaîtront ici.', icon: 'flag' })}`, { flush: true })}
    `;
  };

  PAGES.tickets = () => {
    const data = state.data || {};
    const tickets = data.tickets || [];
    const categories = data.ticket_categories || [];
    const blacklist = data.ticket_blacklist || [];
    const open = tickets.filter((row) => row.status === 'open').length;
    const closed = tickets.length - open;
    const admin = can('admin');
    const rows = tickets.map((row) => ({
      search: `${row.id} ${channelName(row.channel_id)} ${memberName(row.user_id)} ${row.status}`,
      status: String(row.status || ''),
      cells: [
        `<span class="mono">#${esc(row.id)}</span>`,
        `<span class="mono">${esc(channelName(row.channel_id))}</span>`,
        memberCell(row.user_id),
        statusBadge(row.status),
        esc(formatDate(row.created_at)),
        `<div class="actions">
          ${actionButton(row.status === 'open' ? 'ticket_close' : 'ticket_reopen', row.status === 'open' ? 'Fermer' : 'Rouvrir', { channel_id: row.channel_id }, {
            small: true, kind: row.status === 'open' ? 'danger' : 'success',
            confirm: row.status === 'open' ? 'Fermer ce ticket ?' : null,
            confirmTitle: 'Fermer le ticket',
          })}
        </div>`,
      ],
    }));
    return pageHead('Tickets', 'Panneau de support, catégories et suivi des demandes ouvertes.', `
      <div class="page-actions">
        ${admin ? openButton('ticket_config', 'Publier le panneau', { kind: 'primary', icon: 'plus' }) : ''}
        ${openButton('ticket_add', 'Ajouter un membre', { icon: 'users' })}
      </div>`) + `
      <div class="stat-grid">
        ${stat('Tickets ouverts', formatNumber(open), 'demandes actives', 'ticket')}
        ${stat('Tickets fermés', formatNumber(closed), 'historique', 'check')}
        ${stat('Catégories', formatNumber(categories.length), 'types de demandes', 'layers')}
        ${stat('Liste noire', formatNumber(blacklist.length), 'comptes bloqués', 'ban')}
      </div>
      ${card('Tickets récents', 'Recherchez et changez l’état des tickets.', `
        ${tableToolbar('tickets', {
          search: 'Rechercher un ticket, un membre, un salon…',
          filters: [{ value: '', label: 'Tous' }, { value: 'open', label: 'Ouverts' }, { value: 'closed', label: 'Fermés' }],
        })}
        ${table('tickets', [
          { label: 'ID', num: true }, { label: 'Salon' }, { label: 'Créateur' }, { label: 'Statut' }, { label: 'Ouvert le' }, { label: '', num: true },
        ], rows, { empty: 'Aucun ticket.', emptyDesc: 'Publiez le panneau pour permettre aux membres d’ouvrir un ticket.', icon: 'ticket' })}`, { flush: true })}
      ${(categories.length || blacklist.length) ? `<div class="grid grid-2 mt-14">
        ${categories.length ? card('Catégories de tickets', 'Types de demandes configurés.', table('ticket-categories', [
          { label: 'Nom' }, { label: 'Priorité' }, { label: 'État' },
        ], categories.map((row) => ({
          search: `${row.name} ${row.description || ''}`,
          cells: [esc(row.name || '-'), badge(row.priority || 'normale'), row.enabled ? badge('active', 'success') : badge('inactive')],
        })), { empty: 'Aucune catégorie.', icon: 'layers' })) : ''}
        ${blacklist.length ? card('Liste noire', 'Comptes interdits de ticket.', table('ticket-blacklist', [
          { label: 'Membre' }, { label: 'Motif', className: 'wrap' }, { label: 'Depuis' },
        ], blacklist.map((row) => ({
          search: `${memberName(row.user_id)} ${row.reason || ''}`,
          cells: [memberCell(row.user_id), esc(truncate(row.reason || '-', 80)), esc(formatDate(row.created_at, false))],
        })), { empty: 'Liste noire vide.', icon: 'ban' })) : ''}
      </div>` : ''}
    `;
  };

  /* ---------- pages : communaute, outils, configuration ---------- */

  function roleName(id) {
    const key = String(id ?? '');
    const role = (state.data?.roles || []).find((item) => String(item.id) === key);
    return role ? role.name : (key || '-');
  }

  PAGES.community = () => {
    const admin = can('admin');
    const moderator = can('mod');
    return pageHead('Suggestions & sondages', 'Animez la communauté : suggestions, votes, sondages et rôles.', `
      <div class="page-actions">
        ${openButton('suggestion_create', 'Suggérer', { kind: 'primary', icon: 'plus' })}
        ${moderator ? openButton('poll_create', 'Créer un sondage', { icon: 'chart' }) : ''}
      </div>`) + `
      <div class="grid grid-2">
        ${card('Suggestions', 'Les membres proposent, la communauté vote.', `<div class="stack" style="gap:8px">
          ${openButton('suggestion_create', 'Publier une suggestion', { icon: 'message', kind: 'primary' })}
          ${openButton('suggestion_vote', 'Voter sur une suggestion', { icon: 'check' })}
        </div>
        ${admin ? `<div class="card-foot" style="margin:14px -16px -16px;border-radius:0"><div class="row">
          ${openButton('suggestion_config', 'Salon des suggestions', { small: true, icon: 'hash' })}
          ${openButton('welcome_set', 'Message de bienvenue', { small: true, icon: 'users' })}
        </div></div>` : ''}`)}
        ${card('Sondages', 'Créez des votes rapides et recueillez les choix.', moderator ? `<div class="stack" style="gap:8px">
          ${openButton('poll_create', 'Créer un sondage', { icon: 'chart', kind: 'primary' })}
          ${openButton('poll_vote', 'Voter sur un sondage', { icon: 'check' })}
        </div>
        <div class="notice mt-14">${icon('info')}<div>Les sondages acceptent entre 2 et 8 choix, séparés par le caractère |.</div></div>` : emptyState('Accès modérateur requis', 'La création et le vote sur les sondages nécessitent des permissions de modération.', 'lock'))}
      </div>
      <div class="grid grid-2 mt-14">
        ${card('Gestion des rôles', 'Ajoutez ou retirez un rôle à un membre.', moderator ? `<div class="stack" style="gap:8px">
          ${openButton('role_add', 'Ajouter un rôle', { icon: 'plus' })}
          ${openButton('role_remove', 'Retirer un rôle', { icon: 'trash', kind: 'warn' })}
        </div>` : emptyState('Accès modérateur requis', 'La gestion des rôles nécessite des permissions de modération.', 'lock'))}
        ${card('Bonnes pratiques', 'Quelques repères pour animer sans saturer les salons.', `<dl class="kv">
          <div class="kv-row"><dt>Suggestions</dt><dd>Un salon dédié, un sujet par message</dd></div>
          <div class="kv-row"><dt>Sondages</dt><dd>Question courte, choix explicites</dd></div>
          <div class="kv-row"><dt>Bienvenue</dt><dd>Message personnalisé avec {member} et {server}</dd></div>
          <div class="kv-row"><dt>Rôles</dt><dd>Vérifiez la hiérarchie avant d’agir</dd></div>
        </dl>`)}
      </div>
    `;
  };

  PAGES.giveaways = () => {
    const data = state.data || {};
    const list = data.giveaways || [];
    const moderator = can('mod');
    const now = Date.now() / 1000;
    const ids = (value) => String(value || '').split(',').map((item) => item.trim()).filter((item) => /^\d+$/.test(item));
    const isActive = (row) => row.status === 'active' && Number(row.end_at) > now;
    const running = list.filter(isActive);
    const expired = list.filter((row) => row.status === 'active' && !isActive(row));
    const ended = list.filter((row) => row.status === 'ended');
    const cancelled = list.filter((row) => row.status === 'cancelled');
    const totalParticipants = list.reduce((sum, row) => sum + ids(row.participants).length, 0);

    const rows = list.map((row) => {
      const participants = ids(row.participants);
      const winners = ids(row.winner_ids);
      const active = isActive(row);
      const status = active ? 'running' : (row.status === 'active' ? 'expired' : (row.status || 'ended'));
      const actions = [];
      if (active) actions.push(actionButton('giveaway_join', 'Participer', { message_id: row.message_id }, { small: true }));
      if (moderator) actions.push(openButton('giveaway_edit', 'Modifier', { small: true, prefill: { giveaway_id: row.id } }));
      if (active && moderator) {
        actions.push(actionButton('giveaway_end', 'Terminer', { message_id: row.message_id }, {
          small: true, kind: 'warn', confirm: 'Terminer ce giveaway et tirer les gagnants maintenant ?', confirmTitle: 'Terminer le giveaway', confirmOk: 'Terminer',
        }));
        actions.push(actionButton('giveaway_cancel', 'Annuler', { giveaway_id: row.id }, {
          small: true, kind: 'danger', confirm: 'Annuler ce giveaway ? Les participants seront informés.', confirmTitle: 'Annuler le giveaway', confirmOk: 'Annuler le giveaway',
        }));
      }
      if (row.status === 'ended' && moderator) {
        actions.push(actionButton('giveaway_reroll', 'Re-tirer', { giveaway_id: row.id }, {
          small: true, confirm: 'Effectuer un nouveau tirage parmi les participants ?', confirmTitle: 'Nouveau tirage',
        }));
      }
      const participantsHtml = participants.length
        ? `<details class="details"><summary>${icon('chevronRight')}${participants.length} participant(s)</summary><div class="details-body"><div class="participants">${participants.map((userId) => `<div class="participant">
            <span class="avatar sm">${esc(initials(memberName(userId)))}</span><span>${esc(memberName(userId))}</span><span class="spacer"></span>
            ${moderator && active ? actionButton('giveaway_remove_participant', 'Retirer', { message_id: row.message_id, user_id: userId }, { small: true, kind: 'danger' }) : ''}
          </div>`).join('')}</div></div></details>`
        : '<span class="muted text-xs">Aucun participant</span>';
      return {
        search: `${row.id} ${row.prize} ${memberName(row.host_id || '')}`,
        status,
        cells: [
          `<span class="mono">#${esc(row.id)}</span>`,
          `<span class="strong">${esc(row.prize || '-')}</span>`,
          `<span class="nowrap">${esc(formatDate(row.end_at))}</span>`,
          participantsHtml,
          statusBadge(status === 'running' ? 'active' : (status === 'expired' ? 'in_progress' : status)),
          winners.length ? `<div class="chips">${winners.map((userId) => `<span class="chip">${esc(memberName(userId))}</span>`).join('')}</div>` : '<span class="muted">—</span>',
          `<div class="actions">${actions.join('')}</div>`,
        ],
      };
    });

    return pageHead('Giveaways', 'Créez, suivez et terminez vos concours.', moderator
      ? `<div class="page-actions">${openButton('giveaway_create', 'Nouveau giveaway', { kind: 'primary', icon: 'plus' })}${openButton('giveaway_edit', 'Modifier…', { icon: 'edit' })}</div>`
      : '') + `
      <div class="stat-grid">
        ${stat('En cours', formatNumber(running.length), 'participations ouvertes', 'gift')}
        ${stat('Participants', formatNumber(totalParticipants), 'sur tous les giveaways', 'users')}
        ${stat('Terminés', formatNumber(ended.length), 'gagnants tirés', 'check')}
        ${stat('Annulés', formatNumber(cancelled.length), `${formatNumber(expired.length)} expirés`, 'ban')}
      </div>
      ${card('Tous les giveaways', 'Recherchez, filtrez et gérez les participations.', `
        ${tableToolbar('giveaways', {
          search: 'Rechercher un lot, un ID…',
          filters: [
            { value: '', label: `Tous (${list.length})` },
            { value: 'running', label: `En cours (${running.length})` },
            { value: 'expired', label: `Expirés (${expired.length})` },
            { value: 'ended', label: `Terminés (${ended.length})` },
            { value: 'cancelled', label: `Annulés (${cancelled.length})` },
          ],
        })}
        ${table('giveaways', [
          { label: 'ID', num: true }, { label: 'Lot' }, { label: 'Fin' }, { label: 'Participants' },
          { label: 'Statut' }, { label: 'Gagnants' }, { label: '', num: true },
        ], rows, { empty: 'Aucun giveaway.', emptyDesc: moderator ? 'Lancez un premier concours pour animer le serveur.' : 'Les giveaways en cours apparaîtront ici.', icon: 'gift' })}`, { flush: true })}
      ${!moderator ? `<div class="notice mt-14">${icon('info')}<div>La création et la gestion des giveaways nécessitent des permissions de modération. Vous pouvez participer aux concours en cours.</div></div>` : ''}
    `;
  };

  PAGES.xp = () => {
    const data = state.data || {};
    const leaderboard = data.leaderboard || [];
    const bumpers = data.bump_leaderboard || [];
    const quests = data.my_quests || [];
    const pending = data.pending_quests || [];
    const admin = can('admin');
    const top = leaderboard[0];

    return pageHead('XP & quêtes', 'Classements, quêtes attribuées et récompenses de niveau.', admin
      ? `<div class="page-actions">${openButton('quest_create', 'Attribuer une quête', { kind: 'primary', icon: 'plus' })}${openButton('level_role', 'Rôle de niveau', { icon: 'sparkles' })}</div>`
      : '') + `
      <div class="stat-grid">
        ${stat('Meilleur niveau', top ? `Niv. ${formatNumber(top.level)}` : '—', top ? memberName(top.user_id) : 'aucun classement', 'crown')}
        ${stat('Votre progression', `Niv. ${formatNumber(data.me?.level)}`, `${formatNumber(data.me?.xp)} XP`, 'sparkles')}
        ${stat('Vos quêtes', formatNumber(quests.length), 'en cours', 'list')}
        ${stat('En attente', formatNumber(pending.length), 'approbations requises', 'clock')}
      </div>
      <div class="grid grid-2">
        ${card('Classement XP', 'Les membres les plus actifs du serveur.', table('xp-leaderboard', [
          { label: '#', num: true }, { label: 'Membre' }, { label: 'Niveau', num: true }, { label: 'XP', num: true },
        ], leaderboard.map((row, index) => ({
          search: memberName(row.user_id),
          cells: [
            `<span class="rank${index < 3 ? ' top' : ''}">${index + 1}</span>`,
            memberCell(row.user_id),
            `<span class="strong">${formatNumber(row.level)}</span>`,
            `<span class="mono">${formatNumber(row.total_xp ?? row.xp)}</span>`,
          ],
        })), { empty: 'Aucun membre classé.', icon: 'sparkles' }))}
        ${card('Top bumpers', 'Les membres qui font remonter le serveur.', table('xp-bumpers', [
          { label: '#', num: true }, { label: 'Membre' }, { label: 'Bumps', num: true },
        ], bumpers.map((row, index) => ({
          search: memberName(row.user_id),
          cells: [
            `<span class="rank${index < 3 ? ' top' : ''}">${index + 1}</span>`,
            memberCell(row.user_id),
            `<span class="strong">${formatNumber(row.bump_count ?? row.count)}</span>`,
          ],
        })), { empty: 'Aucun bump enregistré.', icon: 'crown' }))}
      </div>
      <div class="grid grid-2 mt-14">
        ${card('Mes quêtes', 'Vos quêtes en cours et demandes de validation.', table('my-quests', [
          { label: 'Titre' }, { label: 'XP', num: true }, { label: '', num: true },
        ], quests.map((row) => ({
          search: row.title || '',
          cells: [
            `<span class="strong">${esc(row.title || '-')}</span><span class="sub">${esc(truncate(row.description || '', 80))}</span>`,
            formatNumber(row.xp_reward),
            `<div class="actions">${actionButton('quest_request', 'Demander validation', { quest_id: row.id }, { small: true })}</div>`,
          ],
        })), { empty: 'Aucune quête en cours.', icon: 'list' }))}
        ${admin ? card('Quêtes en attente', 'Demandes à approuver par l’équipe.', table('pending-quests', [
          { label: 'Membre' }, { label: 'Titre' }, { label: 'XP', num: true }, { label: '', num: true },
        ], pending.map((row) => ({
          search: `${memberName(row.user_id)} ${row.title || ''}`,
          cells: [
            memberCell(row.user_id),
            esc(row.title || '-'),
            formatNumber(row.xp_reward),
            `<div class="actions">${actionButton('quest_approve', 'Approuver', { quest_id: row.id }, { small: true, kind: 'success' })}</div>`,
          ],
        })), { empty: 'Aucune quête en attente.', icon: 'clock' })) : card('Comment gagner de l’XP', 'Le bot récompense l’activité et les quêtes.', `<dl class="kv">
          <div class="kv-row"><dt>Messages</dt><dd>XP à chaque message utile</dd></div>
          <div class="kv-row"><dt>Quêtes</dt><dd>Récompenses attribuées par l’équipe</dd></div>
          <div class="kv-row"><dt>Niveaux</dt><dd>Rôles débloqués selon le niveau</dd></div>
          <div class="kv-row"><dt>Classement</dt><dd>Visible dans la section XP</dd></div>
        </dl>`)}
      </div>
    `;
  };

  PAGES.ranking = () => {
    const data = state.data || {};
    const ranking = data.hourly_ranking || {};
    const admin = can('admin');
    const config = data.configuration || {};
    const lists = [
      { key: 'active', title: 'Les plus actifs', desc: 'Score combiné des messages et du temps de jeu.', score: (row) => `${formatNumber(row.score)} pts`, detail: (row) => `${formatNumber(row.messages)} messages · ${formatNumber(row.game_minutes)} min`, icon: 'activity' },
      { key: 'games', title: 'Temps de jeu', desc: 'Minutes passées sur une activité Discord.', score: (row) => `${formatNumber(row.game_minutes)} min`, detail: (row) => (row.games || []).join(', ') || 'Jeu Discord', icon: 'play' },
      { key: 'messages', title: 'Messages', desc: 'Volume de messages sur la dernière heure.', score: (row) => formatNumber(row.messages), detail: (row) => `${formatNumber(row.game_minutes)} min de jeu`, icon: 'message' },
    ];
    const totalMessages = (ranking.messages || []).reduce((sum, row) => sum + Number(row.messages || 0), 0);
    const totalMinutes = (ranking.games || []).reduce((sum, row) => sum + Number(row.game_minutes || 0), 0);
    const top = (ranking.active || [])[0];

    return pageHead('Classements horaires', 'Les tops de la dernière heure : activité, jeux et messages.', admin
      ? `<div class="page-actions">${openButton('ranking_config', 'Envoi automatique', { kind: 'primary', icon: 'settings' })}</div>`
      : '') + `
      <div class="stat-grid">
        ${stat('Meilleur score', top ? formatNumber(top.score) : '—', top ? memberName(top.user_id) : 'aucune activité', 'crown')}
        ${stat('Messages', formatNumber(totalMessages), 'sur la dernière heure', 'message')}
        ${stat('Temps de jeu', `${formatNumber(totalMinutes)} min`, 'activités Discord', 'play')}
        ${stat('Envoi auto', String(config.hourly_ranking_enabled) === 'true' ? 'Activé' : 'Désactivé', config.hourly_ranking_channel_id ? channelName(config.hourly_ranking_channel_id) : 'aucun salon', 'bell')}
      </div>
      <div class="grid grid-3">
        ${lists.map((list) => card(list.title, list.desc, table(`ranking-${list.key}`, [
          { label: '#', num: true }, { label: 'Membre' }, { label: 'Score', num: true }, { label: 'Détails', className: 'wrap' },
        ], (ranking[list.key] || []).map((row, index) => ({
          search: memberName(row.user_id),
          cells: [
            `<span class="rank${index < 3 ? ' top' : ''}">${index + 1}</span>`,
            memberCell(row.user_id),
            `<span class="strong">${list.score(row)}</span>`,
            `<span class="text-sm muted">${esc(list.detail(row))}</span>`,
          ],
        })), { empty: 'Aucune donnée pour cette heure.', icon: list.icon }))).join('')}
      </div>
      <div class="notice mt-14">${icon('info')}<div>Le score d’activité additionne les messages et les minutes passées sur un statut « En train de jouer ». Les données portent sur l’heure précédente.</div></div>
    `;
  };

  PAGES.bump = () => {
    const data = state.data || {};
    const bump = data.bump_data || {};
    const bumpers = data.bump_leaderboard || [];
    const admin = can('admin');
    const top = bumpers[0];
    return pageHead('Bump', 'Faites remonter le serveur et suivez les contributions.', `
      <div class="page-actions">
        ${actionButton('bump', 'Bumper maintenant', {}, { kind: 'primary', icon: 'crown' })}
        ${admin ? openButton('bump_config', 'Configurer', { icon: 'settings' }) : ''}
      </div>`) + `
      <div class="stat-grid">
        ${stat('Total de bumps', formatNumber(bump.bump_count ?? 0), 'depuis la configuration', 'crown')}
        ${stat('Salon de bump', bump.channel_id ? channelName(bump.channel_id) : 'Non configuré', bump.channel_id ? 'publication autorisée' : 'configurez un salon', 'hash')}
        ${stat('Meilleur bumper', top ? memberName(top.user_id) : '—', top ? `${formatNumber(top.bump_count ?? top.count)} bumps` : 'aucun classement', 'user')}
        ${stat('Membres classés', formatNumber(bumpers.length), 'contributeurs', 'users')}
      </div>
      <div class="grid grid-2">
        ${card('Bumper le serveur', 'Envoie un bump dans le salon configuré.', `
          <p class="text-sm muted">Chaque bump aide le serveur à gagner en visibilité. Un délai de récupération peut s’appliquer entre deux bumps.</p>
          <div class="row mt-14">${actionButton('bump', 'Envoyer un bump', {}, { kind: 'primary', icon: 'crown' })}</div>
          ${bump.invite_url ? `<div class="kv mt-14"><div class="kv-row"><dt>Invitation</dt><dd><a href="${escAttr(bump.invite_url)}" target="_blank" rel="noopener noreferrer">${esc(truncate(bump.invite_url, 48))}</a></dd></div>
          <div class="kv-row"><dt>Description</dt><dd>${esc(bump.description || '—')}</dd></div></div>` : ''}
        `)}
        ${card('Classement des bumpers', 'Membres ayant le plus contribué.', table('bump-leaderboard', [
          { label: '#', num: true }, { label: 'Membre' }, { label: 'Bumps', num: true },
        ], bumpers.map((row, index) => ({
          search: memberName(row.user_id),
          cells: [
            `<span class="rank${index < 3 ? ' top' : ''}">${index + 1}</span>`,
            memberCell(row.user_id),
            `<span class="strong">${formatNumber(row.bump_count ?? row.count)}</span>`,
          ],
        })), { empty: 'Aucun bump enregistré.', icon: 'crown' }))}
      </div>
      ${admin ? `<div class="mt-14">${card('Administration du bump', 'Opérations réservées aux administrateurs.', `<div class="row">
        ${openButton('bump_count', 'Définir le total', { icon: 'edit' })}
        ${actionButton('bump_reset', 'Réinitialiser globalement', {}, {
          kind: 'danger', icon: 'trash', confirm: 'Réinitialiser TOUT le système de bump ? Les compteurs et classements seront effacés.', confirmTitle: 'Réinitialisation complète', confirmOk: 'Tout réinitialiser',
        })}
        ${actionButton('bump_disable', 'Désactiver le bump', {}, {
          kind: 'warn', icon: 'ban', confirm: 'Désactiver le salon de bump pour ce serveur ?', confirmTitle: 'Désactiver le bump',
        })}
      </div>`, { className: 'danger-zone' })}</div>` : ''}
    `;
  };

  PAGES.reminders = () => {
    const data = state.data || {};
    const reminders = data.reminders || [];
    const recurring = data.recurring_reminder || {};
    const reactions = data.auto_reactions || [];
    const admin = can('admin');
    const next = reminders.reduce((min, row) => {
      const value = Number(row.end_at);
      return value && (!min || value < min) ? value : min;
    }, 0);

    return pageHead('Rappels & réactions', 'Rappels ponctuels, messages périodiques et réactions automatiques.', `
      <div class="page-actions">
        ${openButton('remind_create', 'Programmer un rappel', { kind: 'primary', icon: 'plus' })}
        ${admin ? openButton('recurring_set', 'Rappel périodique', { icon: 'clock' }) : ''}
        ${admin ? openButton('autoreact_add', 'Auto-réaction', { icon: 'sparkles' }) : ''}
      </div>`) + `
      <div class="stat-grid">
        ${stat('Rappels programmés', formatNumber(reminders.length), next ? relativeTime(next) : 'aucun à venir', 'bell')}
        ${stat('Rappel périodique', recurring.interval_minutes ? 'Actif' : 'Inactif', recurring.interval_minutes ? `toutes les ${formatNumber(recurring.interval_minutes)} min` : 'non configuré', 'clock')}
        ${stat('Auto-réactions', formatNumber(reactions.length), `${formatNumber(reactions.filter((row) => row.enabled).length)} actives`, 'sparkles')}
        ${stat('Salon périodique', recurring.channel_id ? channelName(recurring.channel_id) : '—', recurring.message ? truncate(recurring.message, 32) : 'aucun message', 'hash')}
      </div>
      <div class="grid grid-2">
        ${card('Rappels à venir', 'Messages programmés pour ce serveur.', table('reminders', [
          { label: 'ID', num: true }, { label: 'Salon' }, { label: 'Message', className: 'wrap' }, { label: 'Dans' },
        ], reminders.map((row) => ({
          search: `${row.id} ${channelName(row.channel_id)} ${row.message || ''}`,
          cells: [
            `<span class="mono">#${esc(row.id)}</span>`,
            `<span class="mono">${esc(channelName(row.channel_id))}</span>`,
            esc(truncate(row.message || '-', 90)),
            `<span class="nowrap">${esc(formatDate(row.end_at))}</span>`,
          ],
        })), { empty: 'Aucun rappel programmé.', icon: 'bell' }))}
        ${card('Rappel périodique', 'Message répété automatiquement.', `<dl class="kv">
          <div class="kv-row"><dt>État</dt><dd>${recurring.interval_minutes ? badge('Actif', 'success') : badge('Inactif')}</dd></div>
          <div class="kv-row"><dt>Salon</dt><dd>${esc(recurring.channel_id ? channelName(recurring.channel_id) : '—')}</dd></div>
          <div class="kv-row"><dt>Intervalle</dt><dd>${recurring.interval_minutes ? `${formatNumber(recurring.interval_minutes)} minutes` : '—'}</dd></div>
          <div class="kv-row"><dt>Message</dt><dd style="text-align:right">${esc(truncate(recurring.message || '—', 80))}</dd></div>
        </dl>
        <div class="row mt-14">
          ${admin ? openButton('recurring_set', 'Configurer', { small: true, icon: 'edit', prefill: { channel_id: recurring.channel_id || '', message: recurring.message || '', interval_minutes: recurring.interval_minutes || 60 } }) : ''}
          ${admin && recurring.interval_minutes ? actionButton('remind_recurring_stop', 'Arrêter', {}, { small: true, kind: 'danger', confirm: 'Arrêter le rappel périodique ?', confirmTitle: 'Arrêter le rappel' }) : ''}
        </div>`)}
      </div>
      <div class="mt-14">${card('Auto-réactions', 'Le bot réagit automatiquement aux messages correspondants.', `
        ${tableToolbar('auto-reactions', { search: 'Rechercher un déclencheur, une réaction…' })}
        ${table('auto-reactions', [
          { label: 'ID', num: true }, { label: 'Type' }, { label: 'Déclencheur' }, { label: 'Réaction' }, { label: 'État' }, { label: '', num: true },
        ], reactions.map((row) => ({
          search: `${row.id} ${row.trigger_type} ${row.trigger_value} ${row.reaction}`,
          status: row.enabled ? 'active' : 'inactive',
          cells: [
            `<span class="mono">#${esc(row.id)}</span>`,
            badge(row.trigger_type || '-'),
            `<span class="mono">${esc(row.trigger_value || '-')}</span>`,
            `<span class="strong">${esc(row.reaction || '-')}</span>`,
            row.enabled ? badge('active', 'success') : badge('inactive'),
            admin ? `<div class="actions">
              ${actionButton('auto_react_toggle', row.enabled ? 'Désactiver' : 'Activer', { reaction_id: row.id, enabled: row.enabled ? 'false' : 'true' }, { small: true })}
              ${actionButton('auto_react_remove', 'Supprimer', { reaction_id: row.id }, { small: true, kind: 'danger', confirm: 'Supprimer cette auto-réaction ?', confirmTitle: 'Supprimer l’auto-réaction' })}
            </div>` : '',
          ],
        })), { empty: 'Aucune auto-réaction.', icon: 'sparkles' })}`, { flush: true })}</div>
      ${!admin ? `<div class="notice mt-14">${icon('info')}<div>La configuration des rappels périodiques et des auto-réactions est réservée aux administrateurs. Les rappels ponctuels restent disponibles.</div></div>` : ''}
    `;
  };

  PAGES.radio = () => {
    const data = state.data || {};
    const radio = data.radio || {};
    const playing = radio.playing || {};
    const stations = radio.stations || boot.radios || [];
    const moderator = can('mod');
    const connected = !!playing.connected;
    const live = !!playing.playing;
    return pageHead('Radio', 'Diffusez une webradio dans un salon vocal.', `
      <div class="page-actions">
        ${moderator ? openButton('radio_start', 'Lancer la radio', { kind: 'primary', icon: 'play' }) : ''}
        ${moderator ? actionButton('radio_stop', 'Arrêter', {}, { icon: 'stop', kind: 'danger', confirm: 'Arrêter la radio en cours ?', confirmTitle: 'Arrêter la radio' }) : ''}
      </div>`) + `
      <div class="grid grid-2">
        ${card('État actuel', 'Connexion vocale et lecture en cours.', `<div class="stat-grid" style="grid-template-columns:repeat(2,minmax(0,1fr));margin-bottom:0">
          ${stat('Connexion', connected ? 'Connectée' : 'Déconnectée', playing.channel ? `salon : ${truncate(playing.channel, 24)}` : 'aucun salon', 'mic')}
          ${stat('Lecture', live ? 'En cours' : 'Arrêtée', live ? 'flux actif' : 'silence', 'radio')}
        </div>
        <div class="notice mt-14">${icon('info')}<div>La diffusion nécessite <span class="mono">ffmpeg</span> sur la machine du bot. Le bot doit avoir accès au salon vocal sélectionné.</div></div>`)}
        ${card('Stations disponibles', 'Webradios proposées par le bot.', `<div class="chips">${stations.map((station) => `<span class="chip">${icon('radio')}${esc(station)}</span>`).join('') || '<span class="muted">Aucune station configurée.</span>'}</div>
        ${moderator ? `<div class="row mt-14">${openButton('radio_start', 'Choisir une station', { icon: 'play' })}</div>` : ''}`)}
      </div>
      ${!moderator ? `<div class="notice mt-14">${icon('lock')}<div>Le contrôle de la radio nécessite des permissions de modération.</div></div>` : ''}
    `;
  };

  PAGES.ai = () => {
    const data = state.data || {};
    const facts = (data.ai_memory || []).map((fact) => (typeof fact === 'string' ? fact : JSON.stringify(fact)));
    const admin = can('admin');
    const rows = (data.ai_backends || []).map((row) => {
      const configured = !!row?.configured;
      const active = !!row?.active;
      return {
        name: String(row?.label || row?.backend || ''),
        status: active ? 'Actif' : (configured ? 'Configuré' : 'Non configuré'),
        state: active ? 'active' : (configured ? 'configured' : 'inactive'),
        detail: String(row?.last_error || row?.model || '—'),
      };
    }).filter((row) => row.name);
    const healthy = rows.filter((row) => row.state === 'active').length;

    return pageHead('IA & mémoire', 'Fournisseur actif, santé des backends et mémoire du serveur.', admin
      ? `<div class="page-actions">${openButton('ai_backend', 'Changer de backend', { kind: 'primary', icon: 'settings' })}${openButton('ai_memory_add', 'Ajouter une information', { icon: 'plus' })}</div>`
      : '') + `
      <div class="stat-grid">
        ${stat('Backend actif', String(data.ai_backend || 'auto'), 'fournisseur sélectionné', 'brain')}
        ${stat('Backends disponibles', formatNumber(rows.length), `${formatNumber(healthy)} opérationnels`, 'network')}
        ${stat('Mémoire', `${formatNumber(facts.length)} / 100`, 'informations retenues', 'list')}
        ${stat('État', healthy ? 'Opérationnel' : 'À vérifier', healthy ? 'au moins un backend prêt' : 'aucun backend disponible', 'activity')}
      </div>
      <div class="grid grid-2">
        ${card('Fournisseurs', 'État de santé des backends IA.', rows.length ? table('ai-backends', [
          { label: 'Backend' }, { label: 'État' }, { label: 'Détail', className: 'wrap' },
        ], rows.map((row) => ({
          search: `${row.name} ${row.status} ${row.detail}`,
          cells: [badge(row.name, 'accent'), esc(row.status), `<span class="mono">${esc(row.detail)}</span>`],
        })), { empty: 'Aucun backend détecté.', icon: 'activity' }) : emptyState('Aucun backend détecté', 'Les fournisseurs IA configurés dans le bot apparaîtront ici.', 'brain'), admin ? { actions: openButton('ai_backend', 'Changer', { small: true }) } : {})}
        ${card('Mémoire du serveur', 'Faits et consignes que le bot retient.', facts.length ? table('ai-memory', [
          { label: '#', num: true }, { label: 'Information', className: 'wrap' }, { label: '', num: true },
        ], facts.map((fact, index) => ({
          search: fact,
          cells: [
            `<span class="rank">${index + 1}</span>`,
            esc(truncate(fact, 140)),
            admin ? `<div class="actions">${actionButton('ai_memory_remove', 'Supprimer', { index }, { small: true, kind: 'danger' })}</div>` : '',
          ],
        })), { empty: 'Mémoire vide.', icon: 'brain' }) : emptyState('Mémoire vide', 'Ajoutez des informations utiles pour personnaliser les réponses du bot.', 'brain'), admin ? { actions: openButton('ai_memory_add', 'Ajouter', { small: true, icon: 'plus' }) } : {})}
      </div>
      ${admin ? `<div class="mt-14">${card('Zone sensible', 'La mémoire est partagée par toutes les conversations du serveur.', `<div class="row">
        ${actionButton('ai_memory_clear', 'Effacer toute la mémoire', {}, {
          kind: 'danger', icon: 'trash', confirm: 'Effacer toute la mémoire IA de ce serveur ? Cette opération est définitive.', confirmTitle: 'Effacer la mémoire', confirmOk: 'Tout effacer',
        })}
      </div>`, { className: 'danger-zone' })}</div>` : ''}
    `;
  };

  PAGES.network = () => {
    const data = state.data || {};
    const code = String(data.network_code || '');
    const admin = can('admin');
    return pageHead('Réseau inter-serveur', 'Connectez ce serveur à un réseau partagé avec un code.', admin
      ? `<div class="page-actions">${openButton('network_create', code ? 'Régénérer le code' : 'Créer un code', { kind: 'primary', icon: 'key' })}${openButton('network_join', 'Rejoindre un réseau', { icon: 'network' })}</div>`
      : '') + `
      <div class="grid grid-2">
        ${card('Code du réseau', 'Partagé avec les serveurs qui doivent rejoindre ce réseau.', `
          <div class="row-between" style="padding:14px;border:1px solid var(--border);border-radius:8px;background:var(--bg-subtle)">
            <span class="mono" style="font-size:18px;color:var(--text);letter-spacing:.05em">${esc(code || 'Aucun réseau')}</span>
            ${code ? `<button class="btn sm" type="button" data-copy="${escAttr(code)}">${icon('copy')}Copier</button>` : ''}
          </div>
          <p class="text-sm muted mt-14">${code ? 'Les autres serveurs peuvent rejoindre ce réseau avec ce code.' : 'Créez un code puis partagez-le aux serveurs que vous souhaitez connecter.'}</p>
          ${admin ? `<div class="row mt-14">${openButton('network_create', code ? 'Régénérer' : 'Créer', { icon: 'refresh' })}${code ? actionButton('network_leave', 'Quitter', {}, { kind: 'danger', confirm: 'Quitter le réseau inter-serveur ?', confirmTitle: 'Quitter le réseau' }) : ''}</div>` : ''}
        `)}
        ${card('Rejoindre un réseau', 'Entrez le code fourni par un autre serveur.', admin ? `<div class="stack" style="gap:8px">
          ${openButton('network_join', 'Saisir un code', { kind: 'primary', icon: 'key' })}
          ${code ? actionButton('network_leave', 'Quitter le réseau actuel', {}, { kind: 'danger', icon: 'logout', confirm: 'Quitter le réseau inter-serveur ?', confirmTitle: 'Quitter le réseau' }) : ''}
        </div>
        <div class="notice mt-14">${icon('info')}<div>Rejoindre un réseau remplace le code actuel. Le réseau permet le partage de fonctionnalités entre serveurs.</div></div>` : emptyState('Accès administrateur requis', 'La gestion du réseau inter-serveur est réservée aux administrateurs.', 'lock'))}
      </div>
    `;
  };

  PAGES.configuration = () => {
    const data = state.data || {};
    const config = data.configuration || {};
    const fields = Object.entries(boot.configFields || {});
    const admin = can('admin');
    if (!admin) {
      return `<div class="card"><div class="card-body" style="padding:44px 24px">${emptyState('Accès restreint', 'La configuration est réservée aux administrateurs du serveur.', 'lock')}</div></div>`;
    }
    const displayValue = (key, meta, value) => {
      const type = meta?.type || 'text';
      if (value === undefined || value === null || value === '') return '<span class="muted">non défini</span>';
      if (type === 'bool') return String(value) === 'true' ? badge('Activé', 'success') : badge('Désactivé');
      if (type === 'channel') return `<span class="mono">${esc(channelName(value))}</span>`;
      if (type === 'role') return `<span class="mono">${esc(roleName(value))}</span>`;
      if (type === 'textarea') return `<span class="text-sm">${esc(truncate(value, 80))}</span>`;
      return `<span class="mono">${esc(truncate(value, 60))}</span>`;
    };
    const rows = fields
      .sort((a, b) => String(a[1]?.label || a[0]).localeCompare(String(b[1]?.label || b[0]), 'fr'))
      .map(([key, meta]) => ({
        search: `${key} ${meta?.label || ''} ${config[key] ?? ''}`,
        cells: [
          `<span class="strong">${esc(meta?.label || key)}</span><span class="sub mono">${esc(key)}</span>`,
          esc(meta?.type || 'text'),
          displayValue(key, meta, config[key]),
          `<div class="actions">${openButton('config_set', 'Modifier', { small: true, prefill: { key, value: config[key] ?? '' } })}</div>`,
        ],
      }));
    return pageHead('Configuration', 'Toutes les clés modifiables du serveur. Les secrets ne sont jamais exposés.', '') + `
      <div class="stat-grid">
        ${stat('Paramètres', formatNumber(fields.length), 'clés disponibles', 'settings')}
        ${stat('Définis', formatNumber(fields.filter(([key]) => config[key] !== undefined && config[key] !== '').length), 'valeurs enregistrées', 'check')}
        ${stat('Salons', formatNumber(fields.filter(([, meta]) => meta?.type === 'channel').length), 'paramètres de salon', 'hash')}
        ${stat('Rôles', formatNumber(fields.filter(([, meta]) => meta?.type === 'role').length), 'paramètres de rôle', 'users')}
      </div>
      ${card('Paramètres du serveur', 'Recherchez une clé puis modifiez sa valeur.', `
        ${tableToolbar('configuration', { search: 'Rechercher un paramètre, une clé…' })}
        ${table('configuration', [
          { label: 'Paramètre' }, { label: 'Type' }, { label: 'Valeur' }, { label: '', num: true },
        ], rows, { empty: 'Aucun paramètre.', icon: 'settings' })}`, { flush: true })}
      <div class="notice mt-14">${icon('info')}<div>Certaines clés sensibles (tokens, secrets, identifiants) ne sont jamais transmises au navigateur et ne peuvent pas être modifiées ici.</div></div>
    `;
  };

  /* ---------- chargement des donnees ---------- */

  async function loadStatus() {
    try {
      state.status = await api('/api/status');
      syncShell();
    } catch (_) {
      /* le statut est informatif, on ignore les erreurs transitoires */
    }
  }

  async function loadGuild(options = {}) {
    if (!state.guildId) {
      state.data = null;
      state.loading = false;
      state.error = '';
      syncShell();
      renderView();
      return;
    }
    if (!options.silent) {
      state.loading = true;
      renderView();
    }
    try {
      state.data = await api(`/api/dashboard?guild_id=${encodeURIComponent(state.guildId)}`);
      state.error = '';
      const section = sectionById(state.page);
      if ((section.admin && !can('admin')) || (section.mod && !can('mod'))) {
        state.page = 'overview';
        if (window.location.hash !== '#/overview') {
          window.history.replaceState(null, '', '#/overview');
        }
      }
    } catch (error) {
      state.error = error.message || 'Chargement impossible.';
      if (!options.silent) state.data = null;
      if (options.silent) toast(state.error, 'error');
    } finally {
      state.loading = false;
      syncShell();
      renderView();
    }
  }

  async function loadAll(options = {}) {
    state.loading = true;
    state.error = '';
    syncShell();
    renderView();
    try {
      const [status, guildPayload] = await Promise.all([api('/api/status'), api('/api/guilds')]);
      state.status = status || null;
      state.guilds = (guildPayload && guildPayload.guilds) || [];
      if (!state.guilds.some((guild) => String(guild.id) === String(state.guildId))) {
        state.guildId = state.guilds.length ? String(state.guilds[0].id) : '';
      }
      if (state.guildId) store.set('cocomu.guild', state.guildId);
      await loadGuild({ silent: true });
    } catch (error) {
      state.loading = false;
      state.error = error.message || 'Impossible de charger le dashboard.';
      state.data = null;
      syncShell();
      renderView();
    }
    if (options.toast) toast('Données actualisées.', 'info');
  }

  /* ---------- palette de commandes ---------- */

  function paletteEntries() {
    const entries = allowedSections().map((section) => ({
      group: 'Pages', label: section.label, hint: section.group, icon: section.icon,
      run: () => navigate(section.id),
    }));
    if (can('mod')) {
      entries.push(
        { group: 'Actions', label: 'Envoyer un message', hint: 'message_send', icon: 'message', run: () => openForm('message_send') },
        { group: 'Actions', label: 'Avertir un membre', hint: 'mod_warn', icon: 'shield', run: () => openForm('mod_warn') },
        { group: 'Actions', label: 'Lancer un giveaway', hint: 'giveaway_create', icon: 'gift', run: () => openForm('giveaway_create') },
        { group: 'Actions', label: 'Programmer un rappel', hint: 'remind_create', icon: 'bell', run: () => openForm('remind_create') },
      );
    }
    if (can('admin')) {
      entries.push(
        { group: 'Actions', label: 'Ajouter une mémoire IA', hint: 'ai_memory_add', icon: 'brain', run: () => openForm('ai_memory_add') },
        { group: 'Actions', label: 'Configurer un salon de logs', hint: 'log_set', icon: 'scroll', run: () => openForm('log_set') },
      );
    }
    entries.push(
      { group: 'Système', label: 'Actualiser les données', hint: 'Rafraîchir', icon: 'refresh', run: () => loadAll({ toast: true }) },
      { group: 'Système', label: 'Changer de thème', hint: 'Clair / sombre', icon: 'sun', run: () => toggleTheme() },
      { group: 'Système', label: 'Se déconnecter', hint: 'Session', icon: 'logout', run: () => logout() },
    );
    return entries;
  }

  function openPalette() {
    if (state.paletteOpen) return;
    state.paletteOpen = true;
    const overlay = document.createElement('div');
    overlay.className = 'palette-overlay';
    overlay.id = 'paletteOverlay';
    overlay.innerHTML = `<div class="palette" role="dialog" aria-modal="true" aria-label="Palette de commandes">
      <div class="palette-input">${icon('search')}<input id="paletteInput" type="text" placeholder="Rechercher une page ou une action…" autocomplete="off" spellcheck="false"><kbd>Échap</kbd></div>
      <div class="palette-list" id="paletteList"></div>
    </div>`;
    document.body.appendChild(overlay);
    const input = overlay.querySelector('#paletteInput');
    const list = overlay.querySelector('#paletteList');
    const all = paletteEntries();
    let visible = [];
    let activeIndex = 0;

    function close() {
      if (!state.paletteOpen) return;
      state.paletteOpen = false;
      overlay.remove();
    }

    function choose(index) {
      const entry = visible[index];
      if (!entry) return;
      close();
      setTimeout(() => entry.run(), 0);
    }

    function paint() {
      const query = input.value.trim().toLowerCase();
      visible = query
        ? all.filter((entry) => `${entry.group} ${entry.label} ${entry.hint || ''}`.toLowerCase().includes(query))
        : all;
      activeIndex = Math.min(activeIndex, Math.max(0, visible.length - 1));
      let currentGroup = '';
      list.innerHTML = visible.length ? visible.map((entry, index) => {
        const heading = entry.group !== currentGroup ? `<div class="palette-group">${esc(entry.group)}</div>` : '';
        currentGroup = entry.group;
        return `${heading}<button class="palette-item${index === activeIndex ? ' active' : ''}" type="button" data-index="${index}">${icon(entry.icon)}<span>${esc(entry.label)}</span><span class="hint">${esc(entry.hint || '')}</span></button>`;
      }).join('') : '<div class="palette-empty">Aucun résultat.</div>';
    }

    function setActive(next) {
      if (!visible.length) return;
      activeIndex = (next + visible.length) % visible.length;
      $$('.palette-item', list).forEach((item, index) => item.classList.toggle('active', index === activeIndex));
      const node = list.querySelector(`[data-index="${activeIndex}"]`);
      if (node) node.scrollIntoView({ block: 'nearest' });
    }

    input.addEventListener('input', () => { activeIndex = 0; paint(); });
    input.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowDown') { event.preventDefault(); setActive(activeIndex + 1); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(activeIndex - 1); }
      else if (event.key === 'Enter') { event.preventDefault(); choose(activeIndex); }
      else if (event.key === 'Escape') { event.preventDefault(); close(); }
    });
    overlay.addEventListener('click', (event) => {
      if (event.target === overlay) close();
    });
    list.addEventListener('click', (event) => {
      const item = event.target.closest('.palette-item');
      if (item) choose(Number(item.dataset.index));
    });
    list.addEventListener('mousemove', (event) => {
      const item = event.target.closest('.palette-item');
      if (item) setActive(Number(item.dataset.index));
    });
    paint();
    input.focus();
  }

  /* ---------- actions ---------- */

  const ACTION_SUCCESS = {
    ticket_close: 'Ticket fermé.',
    ticket_reopen: 'Ticket rouvert.',
    antiraid_lockdown: 'Serveur verrouillé.',
    antiraid_unlockdown: 'Serveur déverrouillé.',
    giveaway_join: 'Participation enregistrée.',
    giveaway_end: 'Giveaway terminé.',
    giveaway_cancel: 'Giveaway annulé.',
    giveaway_reroll: 'Nouveau tirage effectué.',
    giveaway_remove_participant: 'Participant retiré.',
    quest_approve: 'Quête approuvée.',
    quest_request: 'Validation demandée.',
    bump: 'Bump enregistré.',
    bump_reset: 'Système de bump réinitialisé.',
    bump_disable: 'Bump désactivé.',
    remind_recurring_stop: 'Rappel périodique arrêté.',
    auto_react_toggle: 'État mis à jour.',
    auto_react_remove: 'Auto-réaction supprimée.',
    ai_memory_remove: 'Information supprimée.',
    ai_memory_clear: 'Mémoire effacée.',
    network_leave: 'Réseau quitté.',
    radio_stop: 'Radio arrêtée.',
    log_remove: 'Salon de logs retiré.',
    automod_rule_delete: 'Règle supprimée.',
    automod_exemption_remove: 'Exemption retirée.',
  };

  async function activateElement(element) {
    const action = element.dataset.act;
    if (!action) return;
    if (element.dataset.confirm) {
      const accepted = await confirmDialog({
        title: element.dataset.confirmTitle || 'Confirmer',
        text: element.dataset.confirm,
        confirmLabel: element.dataset.confirmOk || 'Confirmer',
        kind: element.dataset.kind || 'danger',
      });
      if (!accepted) return;
    }
    const payload = parseAttr(element.dataset.payload);
    element.disabled = true;
    try {
      await runAction(action, payload, ACTION_SUCCESS[action] || 'Action effectuée.');
    } finally {
      element.disabled = false;
    }
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      toast('Copié dans le presse-papiers.', 'success');
    } catch (_) {
      const area = document.createElement('textarea');
      area.value = text;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      try { document.execCommand('copy'); toast('Copié dans le presse-papiers.', 'success'); }
      catch (error) { toast('Copie impossible.', 'error'); }
      area.remove();
    }
  }

  async function logout() {
    try {
      await api('/auth/logout', { method: 'POST' });
    } catch (_) {
      /* la session est peut-être déjà expirée */
    }
    window.location.href = '/';
  }

  function closeSidebar() {
    const sidebar = $('#sidebar');
    const scrim = $('#scrim');
    if (sidebar) sidebar.classList.remove('open');
    if (scrim) scrim.hidden = true;
  }

  /* ---------- filtres de tableaux ---------- */

  function applyTableFilter(target) {
    const tableElement = document.getElementById(target);
    if (!tableElement) return;
    const searchInput = document.querySelector(`[data-table-search="${CSS.escape(target)}"]`);
    const group = document.querySelector(`[data-filter-target="${CSS.escape(target)}"]`);
    const query = (searchInput?.value || '').trim().toLowerCase();
    const status = group?.querySelector('.active')?.dataset.filter || '';
    const rows = $$('tbody tr[data-row]', tableElement);
    let visible = 0;
    rows.forEach((row) => {
      const matchesSearch = !query || String(row.dataset.search || '').toLowerCase().includes(query);
      const matchesStatus = !status || String(row.dataset.status || '') === status;
      const show = matchesSearch && matchesStatus;
      row.hidden = !show;
      if (show) visible += 1;
    });
    const wrap = tableElement.closest('.table-wrap');
    const empty = wrap ? wrap.nextElementSibling : null;
    if (empty && empty.hasAttribute('data-table-empty')) {
      const title = empty.querySelector('.title');
      if (title) {
        if (!empty.dataset.originalTitle) empty.dataset.originalTitle = title.textContent;
        title.textContent = rows.length > 0 && visible === 0 ? 'Aucun résultat' : empty.dataset.originalTitle;
      }
      empty.hidden = visible > 0;
    }
  }

  /* ---------- evenements ---------- */

  function bindEvents() {
    document.addEventListener('click', (event) => {
      const target = event.target;

      const paletteButton = target.closest('#paletteBtn');
      if (paletteButton) { openPalette(); return; }

      const themeButton = target.closest('#themeBtn, [data-theme-toggle]');
      if (themeButton) {
        toggleTheme();
        const menu = $('#userMenu');
        if (menu) menu.open = false;
        return;
      }

      const refreshButton = target.closest('#refreshBtn');
      if (refreshButton) { loadAll({ toast: true }); return; }

      const navToggle = target.closest('#navToggle');
      if (navToggle) {
        const sidebar = $('#sidebar');
        const scrim = $('#scrim');
        if (sidebar) sidebar.classList.toggle('open');
        if (scrim) scrim.hidden = !sidebar?.classList.contains('open');
        return;
      }

      const scrim = target.closest('#scrim');
      if (scrim) { closeSidebar(); return; }

      const logoutButton = target.closest('[data-logout]');
      if (logoutButton) { logout(); return; }

      const copyButton = target.closest('[data-copy]');
      if (copyButton) { copyText(copyButton.dataset.copy || ''); return; }

      const retry = target.closest('[data-retry]');
      if (retry) { loadAll(); return; }

      const pageTarget = target.closest('[data-page]');
      if (pageTarget && pageTarget.tagName === 'A') {
        event.preventDefault();
        closeSidebar();
        navigate(pageTarget.dataset.page);
        return;
      }

      const openTarget = target.closest('[data-open]');
      if (openTarget) {
        openForm(openTarget.dataset.open, parseAttr(openTarget.dataset.prefill));
        return;
      }

      const actionTarget = target.closest('[data-act]');
      if (actionTarget) {
        activateElement(actionTarget);
        return;
      }

      const filterButton = target.closest('[data-filter]');
      if (filterButton) {
        const group = filterButton.closest('[data-filter-target]');
        if (group) {
          $$('button', group).forEach((button) => button.classList.remove('active'));
          filterButton.classList.add('active');
          applyTableFilter(group.dataset.filterTarget);
        }
        return;
      }

      const userMenu = $('#userMenu');
      if (userMenu?.open && !target.closest('#userMenu')) userMenu.open = false;
    });

    document.addEventListener('input', (event) => {
      const input = event.target.closest('[data-table-search]');
      if (input) applyTableFilter(input.dataset.tableSearch);
    });

    document.addEventListener('keydown', (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        openPalette();
      }
    });

    const guildSelect = $('#guildSelect');
    if (guildSelect) {
      guildSelect.addEventListener('change', async (event) => {
        state.guildId = String(event.target.value || '');
        store.set('cocomu.guild', state.guildId);
        await loadGuild();
      });
    }

    window.addEventListener('hashchange', () => {
      state.page = pageFromHash();
      closeSidebar();
      syncShell();
      renderView();
      window.scrollTo({ top: 0, behavior: 'instant' });
    });
  }

  /* ---------- demarrage ---------- */

  async function bootApp() {
    const app = document.getElementById('app');
    if (!app) return;
    applyTheme(store.get('cocomu.theme', '') || (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'));
    state.page = pageFromHash();
    app.innerHTML = shellMarkup();
    bindEvents();
    syncShell();
    renderView();
    await loadAll();
    window.setInterval(loadStatus, 30000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      bootApp().catch((error) => {
        const app = document.getElementById('app');
        if (app) app.innerHTML = `<div class="fatal"><div class="card"><div class="card-body">${icon('alert')}<h2>Erreur de démarrage</h2><p class="muted text-sm">${esc(error.message || '')}</p><button class="btn primary" type="button" onclick="location.reload()">Recharger</button></div></div></div>`;
      });
    });
  } else {
    bootApp().catch((error) => {
      const app = document.getElementById('app');
      if (app) app.innerHTML = `<div class="fatal"><div class="card"><div class="card-body">${icon('alert')}<h2>Erreur de démarrage</h2><p class="muted text-sm">${esc(error.message || '')}</p><button class="btn primary" type="button" onclick="location.reload()">Recharger</button></div></div></div>`;
    });
  }
})();

