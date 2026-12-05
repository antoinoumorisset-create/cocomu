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
