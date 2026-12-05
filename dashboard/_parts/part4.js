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
