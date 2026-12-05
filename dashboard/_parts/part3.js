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
