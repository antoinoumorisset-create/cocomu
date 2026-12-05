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

