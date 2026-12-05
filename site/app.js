/* Mini-site Cocomu : questionnaire, état réel et chat branché sur l'IA du bot. */
(() => {
  "use strict";

  const QUESTIONS = [
    {
      label: "Ton prénom",
      text: "Salut ! Moi c'est Cocomu. Toi, c'est quoi ton prénom ?",
      type: "text",
      placeholder: "Écris ton prénom…",
      reply: (value) => `Enchanté, ${value}. Je fais pas semblant d'être impressionné, mais je note.`
    },
    {
      label: "Ta langue",
      text: "Au fait, tu parles quelle langue ? Je demande, parce que je fais pas semblant de tout comprendre.",
      type: "choice",
      options: [
        { value: "Français", key: "FR", reply: "Français. Ouf, on est sauvés." },
        { value: "English", key: "EN", reply: "English. Fine, I'll keep the translator in check." },
        { value: "Español", key: "ES", reply: "Español. Mon accent sera probablement un crime." },
        { value: "Autre langue", key: "??", reply: "Une autre langue. Je suis largué, mais je suis curieux." }
      ]
    },
    {
      label: "Ta vibe",
      text: "Et toi, tu préfères qu'on soit plutôt chill ou un peu chaotique ?",
      type: "choice",
      options: [
        { value: "Chill", key: "01", reply: "Chill, noté. Moins de cris, plus de café." },
        { value: "Chaotique", key: "02", reply: "Ah, enfin quelqu'un intéressant." },
        { value: "Un peu des deux", key: "03", reply: "Le juste milieu. Pratique, un peu lâche." }
      ]
    },
    {
      label: "Ton usage",
      text: "Tu parles à un bot comme moi depuis ton PC ou ton téléphone ?",
      type: "choice",
      options: [
        { value: "PC", key: "PC", reply: "PC. Classique. Au moins tu tapes correctement." },
        { value: "Téléphone", key: "TEL", reply: "Téléphone. Tes doigts font plus de travail que ton cerveau, je salue l'effort." },
        { value: "Les deux", key: "X2", reply: "Les deux. Tu n'arrives pas à choisir, mais au moins tu es omniprésent." }
      ]
    },
    {
      label: "Ce qui compte",
      text: "C'est quoi le plus important pour toi dans un bot ?",
      type: "choice",
      options: [
        { value: "La rapidité", key: "V", reply: "Rapidité. Très bien, je vais faire semblant de ne pas prendre mon temps." },
        { value: "La mémoire", key: "M", reply: "La mémoire. Cool, je me souviendrai de ça. Normalement." },
        { value: "L'humour", key: "H", reply: "L'humour. Tant mieux, je suis déjà payé pour être insolent." }
      ]
    },
    {
      label: "Dernière question",
      text: "Dernière question : on continue la discussion ici ou tu préfères Discord ?",
      type: "choice",
      options: [
        { value: "Ici", key: "ICI", reply: "Ici. D'accord, mais ne regarde pas trop longtemps mon expression." },
        { value: "Sur Discord", key: "DC", reply: "Sur Discord. Parfait, c'est là que je suis le plus à l'aise." },
        { value: "Peu importe", key: "—", reply: "Peu importe. La beauté de l'indécision, je suppose." }
      ]
    }
  ];

  const els = {
    workspace: document.querySelector(".workspace"),
    sectionKicker: document.getElementById("section-kicker"),
    sectionTitle: document.getElementById("section-title"),
    sectionSubtitle: document.getElementById("section-subtitle"),
    homeCard: document.getElementById("home-card"),
    homeStatus: document.getElementById("home-status"),
    homeStatusText: document.getElementById("home-status-text"),
    homeStatusMeta: document.getElementById("home-status-meta"),
    homeStart: document.getElementById("home-start"),
    homeState: document.getElementById("home-state"),
    tabHome: document.getElementById("tab-home"),
    questionCard: document.getElementById("question-card"),
    transcript: document.getElementById("transcript"),
    step: document.getElementById("step-label"),
    progress: document.getElementById("progress-fill"),
    meter: document.getElementById("progress-meter"),
    question: document.getElementById("question-text"),
    answers: document.getElementById("answers"),
    back: document.getElementById("back-btn"),
    next: document.getElementById("next-btn"),
    hint: document.getElementById("hint"),
    mascot: document.getElementById("mascot"),
    mouth: document.getElementById("mouth"),
    stateCard: document.getElementById("state-card"),
    stateGrid: document.getElementById("state-grid"),
    stateMeta: document.getElementById("state-meta"),
    refreshState: document.getElementById("refresh-state"),
    stateRestart: document.getElementById("state-restart"),
    communityCard: document.getElementById("community-card"),
    communityMeta: document.getElementById("community-meta"),
    tabCommunity: document.getElementById("tab-community"),
    tabGiveaway: document.getElementById("tab-giveaway"),
    tabRanking: document.getElementById("tab-ranking"),
    tabBump: document.getElementById("tab-bump"),
    giveawayView: document.getElementById("giveaway-view"),
    giveawayMeta: document.getElementById("giveaway-meta"),
    giveawayList: document.getElementById("giveaway-list"),
    rankingView: document.getElementById("ranking-view"),
    rankingMeta: document.getElementById("ranking-meta"),
    rankingList: document.getElementById("ranking-list"),
    bumpView: document.getElementById("bump-view"),
    bumpMeta: document.getElementById("bump-meta"),
    bumpList: document.getElementById("bump-list"),
    tabQuiz: document.getElementById("tab-quiz"),
    tabStatus: document.getElementById("tab-status"),
    tabChat: document.getElementById("tab-chat"),
    tabAdmin: document.getElementById("tab-admin"),
    adminCard: document.getElementById("admin-card"),
    adminMeta: document.getElementById("admin-meta"),
    tabEmergency: document.getElementById("tab-emergency"),
    emergencyState: document.getElementById("emergency-state"),
    emergencyForm: document.getElementById("emergency-form"),
    emergencyPassword: document.getElementById("emergency-password"),
    emergencyOn: document.getElementById("emergency-on"),
    emergencyOff: document.getElementById("emergency-off"),
    emergencyHint: document.getElementById("emergency-hint"),
    chatCard: document.getElementById("chat-card"),
    chatMeta: document.getElementById("chat-meta"),
    chatEmpty: document.getElementById("chat-empty"),
    chatLog: document.getElementById("chat-log"),
    chatForm: document.getElementById("chat-form"),
    chatInput: document.getElementById("chat-input"),
    chatSend: document.getElementById("chat-send"),
    chatClear: document.getElementById("chat-clear"),
    chatApi: document.getElementById("chat-api"),
    chatApiSave: document.getElementById("chat-api-save"),
    chatModeBot: document.getElementById("chat-mode-bot"),
    chatModePeople: document.getElementById("chat-mode-people"),
    chatBotView: document.getElementById("chat-bot-view"),
    chatPeopleView: document.getElementById("chat-people-view"),
    roomOpen: document.getElementById("room-open"),
    roomDock: document.getElementById("room-dock"),
    roomDockCount: document.getElementById("room-dock-count"),
    roomDrawer: document.getElementById("room-drawer"),
    roomDrawerClose: document.getElementById("room-drawer-close"),
    roomDrawerMeta: document.getElementById("room-drawer-meta"),
    roomLiveCount: document.getElementById("room-live-count"),
    roomSidebarCount: document.getElementById("room-sidebar-count"),
    roomPeople: document.getElementById("room-people"),
    roomName: document.getElementById("room-name"),
    roomJoin: document.getElementById("room-join"),
    roomLeave: document.getElementById("room-leave"),
    roomMeta: document.getElementById("room-meta"),
    roomLog: document.getElementById("room-log"),
    roomEmpty: document.getElementById("room-empty"),
    roomForm: document.getElementById("room-form"),
    roomInput: document.getElementById("room-input"),
    roomSend: document.getElementById("room-send")
  };

  const answers = new Array(QUESTIONS.length).fill(null);
  const turns = new Array(QUESTIONS.length).fill(null);
  let current = 0;
  let finished = false;
  let talkTimer = 0;
  let emergencyBusy = false;
  let chatBusy = false;
  let chatMode = "bot";
  let communityTab = "giveaway";
  let section = "home";
  const SECTION_SLUGS = {
    home: "accueil",
    quiz: "questionnaire",
    state: "etat",
    community: "communaute",
    giveaways: "giveaways",
    ranking: "classement",
    bump: "bump",
    chat: "chat",
    admin: "admin"
  };
  const SLUG_SECTIONS = Object.fromEntries(
    Object.entries(SECTION_SLUGS).map(([name, slug]) => [slug, name])
  );
  let chatHistory = [];
  let roomSocket = null;
  let roomId = "";
  let roomName = "";
  let roomWanted = false;
  let roomAttempts = 0;
  let roomTimer = 0;
  let roomPeople = 0;
  let roomDrawerOpen = false;
  let roomReturnFocus = null;
  let roomStopped = false;
  const roomFailedUntil = new Map();
  const roomSeen = new Set();
  const DEFAULT_API_BASE = String(window.COCOMU_API_BASE || "").trim().replace(/\/+$/, "");
  let storedApi = null;
  try {
    storedApi = localStorage.getItem("cocomu_api_base");
  } catch (_) {
    storedApi = null;
  }
  let apiBase = storedApi === null
    ? DEFAULT_API_BASE
    : String(storedApi).trim().replace(/\/+$/, "");
  let roomOptOut = false;
  try {
    roomName = String(localStorage.getItem("cocomu_room_name") || "").trim().slice(0, 24);
    roomOptOut = localStorage.getItem("cocomu_room_optout") === "1";
  } catch (_) {
    roomName = "";
    roomOptOut = false;
  }
  if (!roomName) roomName = `Invité ${Math.floor(1000 + Math.random() * 9000)}`;
  roomWanted = !roomOptOut;
  if (!roomWanted) els.roomDockCount.textContent = "—";

  function node(tag, className = "", text = "") {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== "") element.textContent = text;
    return element;
  }

  function speak(text, { smile = false, nod = false } = {}) {
    els.question.textContent = text;
    els.mouth.classList.add("talking");
    if (smile) els.mouth.classList.add("smile");
    if (nod) {
      els.mascot.classList.remove("nod");
      void els.mascot.offsetWidth;
      els.mascot.classList.add("nod");
    }
    window.clearTimeout(talkTimer);
    talkTimer = window.setTimeout(() => els.mouth.classList.remove("talking"), 520);
  }

  function miniAvatar() {
    const avatar = node("div", "avatar avatar--mini");
    avatar.setAttribute("aria-hidden", "true");
    avatar.append(node("span", "eye"), node("span", "eye"), node("span", "mouth"));
    return avatar;
  }

  function renderTranscript() {
    const limit = finished ? turns.length : current;
    const entries = turns.slice(0, limit).filter(Boolean).flat().slice(-6);
    els.transcript.replaceChildren();
    entries.forEach((turn) => {
      const user = turn.role === "user";
      const row = node("div", `message-row message-row--${user ? "user" : "bot"}`);
      const stack = node("div", `message-stack${user ? " message-stack--user" : ""}`);
      stack.append(node("div", "message-author", user ? "Toi" : "Cocomu"));
      const bubble = node("div", `bubble${user ? " bubble--user" : ""}`);
      bubble.append(node("p", "", turn.text));
      stack.append(bubble);
      row.append(user ? stack : miniAvatar(), user ? node("span") : stack);
      els.transcript.append(row);
    });
  }

  function render() {
    if (finished) {
      renderSummary();
      return;
    }

    renderTranscript();
    const q = QUESTIONS[current];
    els.step.textContent = `Question ${current + 1} sur ${QUESTIONS.length}`;
    els.progress.style.transform = `scaleX(${current / QUESTIONS.length})`;
    if (els.meter) {
      els.meter.setAttribute("aria-valuenow", String(current));
      els.meter.setAttribute("aria-valuetext", `Question ${current + 1} sur ${QUESTIONS.length}`);
    }
    els.answers.replaceChildren();
    els.mouth.classList.remove("smile", "talking");

    if (q.type === "text") {
      const input = node("input", "text-input");
      input.id = "answer-input";
      input.type = "text";
      input.maxLength = 60;
      input.name = "answer";
      input.autocomplete = current === 0 ? "given-name" : "off";
      input.placeholder = q.placeholder || "Ta réponse…";
      input.value = answers[current] || "";
      input.setAttribute("aria-label", q.label);
      input.addEventListener("input", () => {
        answers[current] = input.value.trim();
        els.next.disabled = !answers[current];
      });
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && answers[current]) goNext();
      });
      els.answers.append(input);
      els.next.disabled = !answers[current];
      els.hint.textContent = "Entrée valide la réponse.";
      if (section === "quiz") window.setTimeout(() => input.focus(), 50);
    } else {
      q.options.forEach((option) => {
        const btn = node("button", "key choice");
        btn.type = "button";
        if (answers[current] === option.value) btn.classList.add("selected");
        btn.append(node("span", "choice-key", option.key), node("span", "", option.value));
        btn.addEventListener("click", () => {
          answers[current] = option.value;
          els.next.disabled = false;
          els.answers.querySelectorAll(".choice").forEach((item) => item.classList.remove("selected"));
          btn.classList.add("selected");
          speak("Noté.", { nod: true });
          els.next.focus();
        });
        els.answers.append(btn);
      });
      els.next.disabled = !answers[current];
      els.hint.textContent = "Choisis une réponse puis clique sur Valider.";
    }

    els.next.textContent = "Valider →";
    els.next.hidden = false;
    els.back.hidden = current === 0;
    speak(q.text);
  }

  function goNext() {
    if (current >= QUESTIONS.length || !answers[current]) return;

    const q = QUESTIONS[current];
    const value = answers[current];
    let reply = "Bien noté.";
    if (q.type === "choice") {
      const picked = q.options.find((option) => option.value === value);
      if (picked && picked.reply) reply = picked.reply;
    } else if (q.reply) {
      reply = q.reply(value);
    }
    // Deux bulles pour la même étape : la réponse de la personne, puis la mienne.
    turns[current] = [
      { role: "user", text: value },
      { role: "bot", text: reply }
    ];

    if (current === QUESTIONS.length - 1) {
      finished = true;
      els.progress.style.transform = "scaleX(1)";
      if (els.meter) {
        els.meter.setAttribute("aria-valuenow", String(QUESTIONS.length));
        els.meter.setAttribute("aria-valuetext", "Questionnaire terminé");
      }
      els.step.textContent = "Terminé";
      els.back.hidden = true;
      els.next.hidden = true;
      els.hint.textContent = "";
      renderSummary();
      return;
    }

    current += 1;
    speak(reply);
    window.setTimeout(render, 820);
  }

  function goBack() {
    if (current === 0) return;
    current -= 1;
    render();
  }

  function syncMain(name) {
    const community = ["community", "giveaways", "ranking", "bump"].includes(name);
    section = community ? "community" : name;
    const copy = {
      home: ["Bienvenue", "Bienvenue chez Cocomu", "Tout ce que le bot sait faire, au même endroit."],
      quiz: ["Conversation", "Parle avec Cocomu", "Six questions, une à la fois. Réponses courtes, ton direct."],
      state: ["Instruments", "Ce que fait le bot", "Lecture directe sur le vrai serveur, aucun chiffre inventé."],
      community: ["La communauté", "Ce que le bot partage", "Giveaways, classement XP et bump, lus sur le vrai serveur."],
      giveaways: ["Giveaways", "Les lots à gagner", "Les giveaways ouverts et les derniers résultats, sans invention."],
      ranking: ["Classement XP", "Les plus actifs", "Le classement XP réel, agrégé sur tous les serveurs du bot."],
      bump: ["Bump", "Les serveurs qui montent", "L’historique réel des serveurs poussés par la communauté."],
      chat: ["Deux voix", "Choisis ta conversation", "Cocomu IA ou visiteurs du site, au même endroit."],
      admin: ["Accès", "Admin", "Arrêt d'urgence réel du bot, protégé par mot de passe."]
    }[name];
    els.sectionKicker.textContent = copy[0];
    els.sectionTitle.textContent = copy[1];
    els.sectionSubtitle.textContent = copy[2];
    const selected = ["giveaways", "ranking", "bump"].includes(name) ? "community" : name;
    [
      [els.tabHome, "home"], [els.tabQuiz, "quiz"], [els.tabStatus, "state"],
      [els.tabCommunity, "community"], [els.tabChat, "chat"], [els.tabAdmin, "admin"]
    ].forEach(([tab, key]) => {
      tab.setAttribute("aria-selected", String(key === selected));
      tab.tabIndex = key === selected ? 0 : -1;
    });
  }

  function sectionFromHash() {
    const slug = String(location.hash || "").replace(/^#/, "").toLowerCase();
    return SLUG_SECTIONS[slug] || "home";
  }

  function setSectionHash(name, { replace = false } = {}) {
    const slug = SECTION_SLUGS[name];
    if (!slug || location.hash === `#${slug}`) return;
    try {
      if (replace) history.replaceState(null, "", `#${slug}`);
      else history.pushState(null, "", `#${slug}`);
    } catch (_) {
      // file:// ou contexte sans History API : l'onglet fonctionne quand même.
    }
  }

  function showSection(name, { updateHash = true } = {}) {
    const communityNames = ["community", "giveaways", "ranking", "bump"];
    const isCommunity = communityNames.includes(name);
    const isChat = name === "chat";
    const isState = name === "state";
    const isAdmin = name === "admin";
    const isHome = name === "home";
    syncMain(name);
    if (updateHash) setSectionHash(name);
    els.homeCard.hidden = !isHome;
    els.questionCard.hidden = name !== "quiz";
    els.stateCard.hidden = !isState;
    els.communityCard.hidden = !isCommunity;
    els.chatCard.hidden = !isChat;
    els.adminCard.hidden = !isAdmin;
    [els.stateCard, els.communityCard, els.chatCard, els.adminCard].forEach((card) => {
      card.classList.remove("reveal");
    });

    window.scrollTo({ top: 0, behavior: "auto" });
    if (els.workspace) els.workspace.scrollTop = 0;

    if (isCommunity) {
      const tab = name === "community" ? communityTab : name;
      syncCommunityTabs(tab);
      void els.communityCard.offsetWidth;
      els.communityCard.classList.add("reveal");
      if (tab === "bump") loadBump();
      else if (tab === "ranking") loadRanking();
      else loadGiveaways();
    } else if (isChat) {
      void els.chatCard.offsetWidth;
      els.chatCard.classList.add("reveal");
      if (chatMode === "people") {
        openRoomDrawer();
      } else {
        els.chatInput.focus();
      }
    } else if (isState) {
      void els.stateCard.offsetWidth;
      els.stateCard.classList.add("reveal");
      loadState();
    } else if (isAdmin) {
      els.tabEmergency.setAttribute("aria-selected", "true");
      void els.adminCard.offsetWidth;
      els.adminCard.classList.add("reveal");
      loadEmergency();
    } else if (isHome) {
      loadHomeStatus();
    } else if (!finished) {
      render();
    }
  }

  function restartQuiz() {
    answers.fill(null);
    turns.fill(null);
    current = 0;
    finished = false;
    chatHistory = [];
    showSection("quiz");
  }

  const COMMUNITY_TABS = ["giveaway", "ranking", "bump"];

  function syncCommunityTabs(name) {
    communityTab = COMMUNITY_TABS.includes(name) ? name : "giveaway";
    [
      [els.tabGiveaway, "giveaway"],
      [els.tabRanking, "ranking"],
      [els.tabBump, "bump"]
    ].forEach(([tab, key]) => {
      const active = key === communityTab;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    });
    els.giveawayView.hidden = communityTab !== "giveaway";
    els.rankingView.hidden = communityTab !== "ranking";
    els.bumpView.hidden = communityTab !== "bump";
  }

  function setCommunityTab(name) {
    const target = name === "bump" ? "bump" : name === "ranking" ? "ranking" : "giveaway";
    syncCommunityTabs(target);
    const sectionName = target === "giveaway" ? "giveaways" : target;
    syncMain(sectionName);
    setSectionHash(sectionName);
    if (target === "bump") loadBump();
    else if (target === "ranking") loadRanking();
    else loadGiveaways();
  }

  function renderSummary() {
    renderTranscript();
    els.answers.replaceChildren();
    els.mouth.classList.add("smile");
    speak("Voilà, j'ai tout noté. On continue où tu veux : état du bot ou vraie conversation.", { smile: true });

    const summary = node("div", "summary");
    QUESTIONS.forEach((q, index) => {
      const row = node("div", "summary-row");
      row.append(node("span", "", q.label), node("span", "", answers[index] || "—"));
      summary.append(row);
    });
    els.answers.append(summary);

    const validate = node("button", "key key--primary", "Voir l'état en direct →");
    validate.type = "button";
    validate.addEventListener("click", () => {
      validate.disabled = true;
      speak("Parfait. Voici ce que le bot fait vraiment.", { smile: true, nod: true });
      showSection("state");
    });
    els.answers.append(validate);

    const restart = node("button", "key key--ghost", "↺ Recommencer");
    restart.type = "button";
    restart.addEventListener("click", restartQuiz);
    els.answers.append(restart);
  }

  /* ── État du bot : données live, aucun secret ────────────────────────── */
  function pill(ok, yes, no, yesClass = "chip--ok", noClass = "chip--bad") {
    return node("span", `chip ${ok ? yesClass : noClass}`, ok ? yes : no);
  }

  function measured(value) {
    return node("span", "measured", value === null || value === undefined || value === "" ? "—" : String(value));
  }

  function line(label, value, numeric = false) {
    const row = node("div", "state-line");
    const wrapper = node("span", "");
    if (value instanceof Node) wrapper.append(value);
    else if (numeric) wrapper.append(measured(value));
    else wrapper.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
    row.append(node("span", "", label), wrapper);
    return row;
  }

  function card(title) {
    const item = node("div", "state-item");
    item.append(node("h3", "", title));
    return item;
  }

  function listCard(title, values) {
    const item = card(title);
    const list = node("ul", "state-list");
    if (!values || !values.length) list.append(node("li", "", "Aucun"));
    else values.forEach((value) => list.append(node("li", "", String(value))));
    item.append(list);
    return item;
  }

  function formatUptime(seconds) {
    if (seconds === null || seconds === undefined) return "—";
    const total = Math.max(0, Math.floor(seconds));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    return `${h ? `${h}h ` : ""}${m ? `${m}m ` : ""}${s}s`;
  }

  function formatSize(bytes) {
    if (bytes === null || bytes === undefined) return "—";
    if (bytes < 1024) return `${bytes} o`;
    if (bytes < 1024 * 1024) return `${NUMBER_FORMATTER.format(bytes / 1024)} Ko`;
    return `${NUMBER_FORMATTER.format(bytes / (1024 * 1024))} Mo`;
  }

  const TIME_FORMATTER = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const DATE_TIME_FORMATTER = new Intl.DateTimeFormat("fr-FR", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"
  });
  const NUMBER_FORMATTER = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });

  function formatDate(seconds) {
    if (!seconds) return "—";
    return DATE_TIME_FORMATTER.format(new Date(seconds * 1000));
  }

  function apiCandidates(path) {
    // Même origine d'abord : le site est normalement servi par le webserver du bot.
    // Une URL explicite (champ API ou window.COCOMU_API_BASE) prend la priorité.
    // Les ports locaux ne sont tentés que depuis une page locale ou HTTP :
    // en HTTPS, un fetch vers http://127.0.0.1 est bloqué comme contenu mixte.
    const candidates = [];
    if (apiBase) candidates.push(`${apiBase}${path}`);
    candidates.push(path);
    const localPage = location.hostname === "localhost" || location.hostname === "127.0.0.1";
    if (localPage || location.protocol === "http:") {
      const host = location.hostname || "127.0.0.1";
      candidates.push(`http://${host}:8080${path}`, `http://${host}:8081${path}`);
    }
    return [...new Set(candidates)];
  }

  async function fetchApi(path, valid) {
    for (const url of apiCandidates(path)) {
      try {
        const response = await fetch(url, { cache: "no-store" });
        if (!response.ok) continue;
        const data = await response.json();
        if (valid(data)) return data;
      } catch (_) {
        // Port suivant.
      }
    }
    return null;
  }

  async function postApi(path, body) {
    let error = "Le bot n'est pas joignable. Lance-le ou enregistre une URL d'API publique dans l'onglet Chat.";
    for (const url of apiCandidates(path)) {
      try {
        const response = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        });
        let payload = null;
        try { payload = await response.json(); } catch (_) { /* réponse vide */ }
        if (response.ok) return { data: payload, url };
        if (payload && payload.error) error = String(payload.error);
      } catch (_) {
        // Port suivant.
      }
    }
    return { data: null, error };
  }

  function fetchState() {
    return fetchApi("/api/mini-state", (data) => Boolean(data && data.bot && data.webserver));
  }

  function fetchBump() {
    return fetchApi("/api/mini-bump", (data) => Boolean(data && data.servers));
  }

  function fetchGiveaways() {
    return fetchApi("/api/mini-giveaways", (data) => Boolean(data && Array.isArray(data.giveaways)));
  }

  function fetchRanking() {
    return fetchApi("/api/mini-ranking", (data) => Boolean(data && Array.isArray(data.leaderboard)));
  }

  /* Hub : uniquement des valeurs lues sur le bot, jamais d'état décoratif. */
  async function loadHomeStatus() {
    els.homeStatus.removeAttribute("data-state");
    els.homeStatusText.textContent = "Lecture de l'état du bot…";
    els.homeStatusMeta.textContent = "";
    const data = await fetchState();
    if (!data || !data.bot) {
      els.homeStatus.dataset.state = "offline";
      els.homeStatusText.textContent = "Bot injoignable pour le moment. Vérifie qu’il est lancé, puis recharge la page.";
      return;
    }
    const bot = data.bot;
    const online = Boolean(bot.ready);
    els.homeStatus.dataset.state = online ? "online" : "offline";
    els.homeStatusText.textContent = online
      ? `Cocomu est en ligne sur ${bot.guilds} serveur${bot.guilds === 1 ? "" : "s"}.`
      : "Cocomu est connecté mais pas encore prêt.";
    const latency = Number(bot.latency_ms);
    els.homeStatusMeta.textContent = Number.isFinite(latency)
      ? `${Math.round(latency)} ms · commandes : ${Array.isArray(bot.commands) ? bot.commands.length : "—"}`
      : "";
  }

  /* ── Admin : arrêt d'urgence branché sur le bot ────────────────────── */
  function showEmergencyState(active) {
    if (active === null) {
      els.emergencyState.removeAttribute("data-emergency");
      els.emergencyState.textContent = "État d'urgence indisponible : le bot n'est pas joignable.";
      return;
    }
    els.emergencyState.dataset.emergency = active ? "active" : "inactive";
    els.emergencyState.textContent = active
      ? "État d'urgence : activé. Toutes les commandes du bot sont bloquées."
      : "État d'urgence : désactivé. Les commandes répondent normalement.";
  }

  async function loadEmergency() {
    showEmergencyState(null);
    const data = await fetchApi("/api/mini-admin", (payload) => Boolean(payload && typeof payload.active === "boolean"));
    showEmergencyState(data ? data.active : null);
    els.adminMeta.textContent = data
      ? "Contrôle réel de l'arrêt d'urgence du bot."
      : "Bot injoignable : recharge après l'avoir lancé.";
  }

  async function setEmergency(active) {
    if (emergencyBusy) return;
    const password = String(els.emergencyPassword.value || "");
    if (!password) {
      els.emergencyHint.textContent = "Entre le mot de passe admin avant de continuer.";
      els.emergencyPassword.focus();
      return;
    }
    emergencyBusy = true;
    if (active && !window.confirm("Activer l'arrêt d'urgence ? Toutes les commandes du bot seront bloquées jusqu'à réactivation.")) {
      emergencyBusy = false;
      return;
    }
    els.emergencyOn.disabled = true;
    els.emergencyOff.disabled = true;
    els.emergencyHint.textContent = "Envoi de la demande au bot…";
    const result = await postApi("/api/mini-admin", { password, active });
    const data = result.data;
    if (data && typeof data.active === "boolean") {
      showEmergencyState(data.active);
      els.emergencyHint.textContent = data.active
        ? "Arrêt d'urgence activé. Les commandes du bot renvoient le message d'erreur."
        : "Arrêt d'urgence désactivé. Les commandes sont de nouveau disponibles.";
      els.emergencyPassword.value = "";
    } else {
      els.emergencyHint.textContent = result.error || "Impossible de joindre le bot.";
    }
    els.emergencyOn.disabled = false;
    els.emergencyOff.disabled = false;
    emergencyBusy = false;
  }

  function renderState(data) {
    const stamp = data.generated_at ? TIME_FORMATTER.format(new Date(data.generated_at * 1000)) : "—";
    els.stateMeta.textContent = `Données live · ${data.webserver.host}:${data.webserver.port} · ${stamp}`;
    els.stateGrid.replaceChildren();

    const bot = data.bot || {};
    const botCard = card("Bot");
    botCard.append(
      line("Identité", `${bot.name || "—"} (${bot.id || "—"})`),
      line("Connexion", pill(Boolean(bot.ready), "Connecté", "Hors ligne")),
      line("Latence", bot.latency_ms === undefined ? "—" : `${bot.latency_ms} ms`, true),
      line("Uptime", formatUptime(bot.uptime_seconds)),
      line("Serveurs", bot.guilds ?? "—", true),
      line("Membres visibles", bot.members ?? "—", true)
    );
    els.stateGrid.append(botCard);

    const ia = data.ia || {};
    const providers = ia.providers || {};
    const iaCard = card("IA");
    iaCard.append(
      line("Backend actif", ia.backend || "—"),
      line("Cooldown", ia.cooldown_seconds === null || ia.cooldown_seconds === undefined ? "—" : `${ia.cooldown_seconds} s`, true)
    );
    ["groq", "gemini", "cerebras", "deepseek", "openrouter", "openai", "mistral"].forEach((name) => {
      const provider = providers[name] || {};
      const wrapper = document.createDocumentFragment();
      wrapper.append(pill(Boolean(provider.configured), "Configuré", "Absent", "chip--ok", "chip--cool"));
      if (provider.model) wrapper.append(document.createTextNode(` ${provider.model}`));
      iaCard.append(line(name.charAt(0).toUpperCase() + name.slice(1), wrapper));
    });
    const ollama = providers.ollama || {};
    iaCard.append(
      line("Ollama", pill(Boolean(ollama.reachable), "En ligne", "Indisponible", "chip--ok", "chip--cool")),
      line("Modèle Ollama", ollama.model || "—"),
      line("Modèles installés", ollama.models_installed ?? "—", true)
    );
    els.stateGrid.append(iaCard);

    const memory = data.memory || {};
    const memoryCard = card("Mémoire IA");
    memoryCard.append(
      line("Messages conservés", memory.conversation_rows ?? "—", true),
      line("Faits du serveur", memory.server_facts ?? "—", true),
      line("Configurations", memory.config_rows ?? "—", true)
    );
    els.stateGrid.append(memoryCard);

    const bump = data.bump || {};
    const bumpCard = card("Bump");
    bumpCard.append(
      line("Statut", pill(bump.active, "Actif", "Désactivé", "chip--ok", "chip--cool")),
      line("Données historiques", bump.historical_rows ?? "—", true)
    );
    els.stateGrid.append(bumpCard);

    const web = data.webserver || {};
    const webCard = card("Serveur web");
    webCard.append(line("Adresse", web.mini_url || "—"), line("Statut", pill(Boolean(web.running), "En ligne", "Arrêté")));
    els.stateGrid.append(webCard);

    const db = data.database || {};
    const fileName = db.path ? String(db.path).split(/[\\/]/).pop() : "—";
    const dbCard = card("Base de données");
    dbCard.append(line("Fichier", fileName), line("Taille", formatSize(db.size_bytes)));
    els.stateGrid.append(dbCard);

    const runtime = data.runtime || {};
    const runtimeCard = card("Environnement");
    runtimeCard.append(line("Python", runtime.python || "—"), line("discord.py", runtime.discord_py || "—"));
    els.stateGrid.append(runtimeCard);

    const safeCard = card("Sécurité");
    safeCard.append(line("Clés API", "Configuré / Absent seulement"));
    els.stateGrid.append(safeCard);

    els.stateGrid.append(listCard("Commandes slash", bot.commands));
    els.stateGrid.append(listCard("Cogs chargés", bot.cogs));
    els.stateGrid.append(
      listCard(
        "Serveurs connectés",
        (bot.guild_list || []).map((guild) => `${guild.name} — ${guild.members ?? "?"} membre(s)`)
      )
    );
  }

  function renderBump(data) {
    const stamp = data.generated_at ? TIME_FORMATTER.format(new Date(data.generated_at * 1000)) : "—";
    const mode = data.active ? "actif" : "historique";
    els.bumpMeta.textContent = `${data.server_count ?? 0} serveur(s) · ${data.total_bumps ?? 0} bump(s) · ${mode} · ${stamp}`;
    els.bumpList.replaceChildren();

    const servers = data.servers || [];
    if (!servers.length) {
      els.bumpList.append(node("p", "bump-empty", "Aucun serveur n'a encore été enregistré dans l'historique du bump."));
      return;
    }

    servers.forEach((server) => {
      const item = node("div", "bump-server");
      const head = node("div", "bump-server-head");
      head.append(
        node("span", "bump-server-name", server.name || "Serveur"),
        node("span", "bump-server-count measured", String(server.bump_count ?? 0))
      );
      item.append(head);

      const meta = node("div", "bump-server-meta");
      meta.append(
        node("span", "", `Dernier bump : ${formatDate(server.last_bump)}`),
        node("span", "", `Salon : ${server.channel_configured ? "configuré" : "—"}`),
        node("span", "", `Invitation : ${server.invite_configured ? "renseignée" : "—"}`)
      );
      if (server.description) meta.append(node("span", "", server.description));
      item.append(meta);

      const tops = server.top_bumpers || [];
      if (tops.length) {
        const label = node("p", "bump-top-label");
        const spark = node("span", "bump-spark", "✦");
        spark.setAttribute("aria-hidden", "true");
        label.append(spark, node("span", "", "Top bumpers"));
        item.append(label);
        const list = node("ul", "bump-top");
        tops.forEach((bumper) => {
          const row = node("li");
          row.append(
            node("span", "", bumper.name || "Membre"),
            node("span", "measured", String(bumper.count ?? 0))
          );
          list.append(row);
        });
        item.append(list);
      }
      els.bumpList.append(item);
    });
  }

  function formatRemaining(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    if (total <= 0) return "tirage imminent";
    const days = Math.floor(total / 86400);
    const hours = Math.floor((total % 86400) / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    if (days) return `${days} j ${hours} h`;
    if (hours) return `${hours} h ${minutes} min`;
    if (minutes) return `${minutes} min`;
    return "moins d’une minute";
  }

  function renderGiveaways(data) {
    const stamp = data.generated_at ? TIME_FORMATTER.format(new Date(data.generated_at * 1000)) : "—";
    els.giveawayMeta.textContent = `${data.active_count ?? 0} en cours · ${data.total ?? 0} au total · ${stamp}`;
    els.giveawayList.replaceChildren();

    const items = data.giveaways || [];
    if (!items.length) {
      els.giveawayList.append(
        node("p", "bump-empty", "Aucun giveaway enregistré pour le moment. Les tirages apparaîtront ici dès qu’un admin en lancera un.")
      );
      return;
    }

    items.forEach((giveaway) => {
      const active = giveaway.status === "active";
      const card = node("article", `giveaway-card ${active ? "giveaway-card--active" : "giveaway-card--ended"}`);

      const head = node("div", "giveaway-head");
      const title = node("div", "giveaway-title");
      title.append(
        node("span", "giveaway-status", active ? "En cours" : "Terminé"),
        node("h3", "giveaway-prize", giveaway.prize || "Lot surprise")
      );
      head.append(title, node("span", "giveaway-guild", giveaway.guild || "Serveur partenaire"));
      card.append(head);

      const facts = node("div", "giveaway-facts");
      facts.append(
        node("span", "", `${giveaway.participant_count ?? 0} participant(s)`),
        node("span", "", `${active ? "Fin" : "Terminé"} : ${formatDate(giveaway.end_at)}`),
        node("span", "", `${giveaway.winners_expected ?? 1} gagnant(s)`)
      );
      if (active) {
        facts.append(node("span", "giveaway-countdown", `Tirage dans ${formatRemaining(giveaway.ends_in)}`));
      }
      if (giveaway.host) facts.append(node("span", "", `Organisé par ${giveaway.host}`));
      card.append(facts);

      const winners = giveaway.winners || [];
      if (winners.length) {
        const box = node("div", "giveaway-winners");
        box.append(node("span", "giveaway-winners-label", "Gagnant(s)"));
        const list = node("ul", "giveaway-winner-list");
        winners.forEach((name) => list.append(node("li", "", name)));
        box.append(list);
        card.append(box);
      }

      els.giveawayList.append(card);
    });
  }

  function renderRanking(data) {
    const stamp = data.generated_at ? TIME_FORMATTER.format(new Date(data.generated_at * 1000)) : "—";
    els.rankingMeta.textContent = `${data.member_count ?? 0} membre(s) classé(s) · ${stamp}`;
    els.rankingList.replaceChildren();

    const rows = data.leaderboard || [];
    if (!rows.length) {
      els.rankingList.append(
        node("li", "bump-empty", "Aucun membre classé pour le moment. L’XP apparaît dès que les membres discutent sur un serveur.")
      );
      return;
    }

    rows.forEach((entry, index) => {
      const row = node("li", "ranking-row");
      const rank = node("span", `ranking-rank${index < 3 ? " ranking-rank--top" : ""}`, String(index + 1));
      rank.setAttribute("aria-label", `Rang ${index + 1}`);

      const person = node("div", "ranking-person");
      const line = node("div", "ranking-line");
      line.append(
        node("strong", "ranking-name", entry.name || "Membre"),
        node("span", "ranking-level", `Niveau ${entry.level ?? 0}`)
      );
      person.append(line);

      const bar = node("div", "ranking-bar");
      bar.setAttribute("role", "progressbar");
      bar.setAttribute("aria-label", `Progression du niveau ${entry.level ?? 0}`);
      bar.setAttribute("aria-valuemin", "0");
      bar.setAttribute("aria-valuemax", "100");
      bar.setAttribute("aria-valuenow", String(entry.progress ?? 0));
      const fill = node("span", "ranking-bar-fill");
      fill.style.width = `${Math.max(0, Math.min(100, Number(entry.progress) || 0))}%`;
      bar.append(fill);
      person.append(bar);

      const xp = node("span", "ranking-xp measured", `${NUMBER_FORMATTER.format(entry.xp ?? 0)} XP`);
      row.append(rank, person, xp);
      els.rankingList.append(row);
    });
  }

  /* ── Chat : vraies réponses de l'IA de Cocomu ───────────────────────── */
  function clock() {
    return TIME_FORMATTER.format(new Date());
  }

  function appendChat(role, text, error = false) {
    if (els.chatEmpty.isConnected) els.chatEmpty.remove();
    const classes = ["chat-msg", role === "user" ? "chat-msg--user" : "", error ? "chat-msg--error" : ""]
      .filter(Boolean).join(" ");
    const item = node("div", classes);
    item.append(node("span", "chat-who", role === "user" ? "Toi" : "Cocomu"));
    item.append(document.createTextNode(text));
    els.chatLog.append(item);
    els.chatLog.scrollTop = els.chatLog.scrollHeight;
  }

  function typing(active) {
    const existing = els.chatLog.querySelector(".chat-typing");
    if (!active) {
      if (existing) existing.remove();
      return;
    }
    if (existing) return;
    const dots = node("div", "chat-typing");
    dots.setAttribute("aria-hidden", "true");
    dots.append(node("span"), node("span"), node("span"));
    els.chatLog.append(dots);
    els.chatLog.scrollTop = els.chatLog.scrollHeight;
  }

  async function sendChat(text) {
    if (chatBusy || !text) return;
    chatBusy = true;
    els.chatInput.disabled = true;
    els.chatSend.disabled = true;
    els.chatSend.textContent = "…";
    appendChat("user", text);
    const userTurn = { role: "user", content: text };
    chatHistory.push(userTurn);
    chatHistory = chatHistory.slice(-12);
    typing(true);
    els.chatMeta.textContent = "Cocomu réfléchit…";

    const result = await postApi("/api/mini-chat", {
      message: text,
      history: chatHistory.slice(0, -1)
    });
    typing(false);

    const reply = result.data && result.data.reply ? String(result.data.reply).trim() : "";
    if (!reply) {
      const failed = chatHistory.indexOf(userTurn);
      if (failed !== -1) chatHistory.splice(failed, 1);
      appendChat("assistant", result.error || "Cocomu n'a pas répondu.", true);
      els.chatMeta.textContent = "Réponse indisponible";
    } else {
      appendChat("assistant", reply);
      chatHistory.push({ role: "assistant", content: reply });
      chatHistory = chatHistory.slice(-12);
      const backend = result.data.backend ? ` · ${result.data.backend}` : "";
      els.chatMeta.textContent = `En ligne${backend} · ${clock()}`;
    }

    chatBusy = false;
    els.chatInput.disabled = false;
    els.chatSend.disabled = false;
    els.chatSend.textContent = "Envoyer →";
    els.chatInput.focus();
  }

  function clearChat() {
    if (chatBusy) return;
    chatHistory = [];
    els.chatLog.replaceChildren(els.chatEmpty);
    els.chatMeta.textContent = "Une vraie conversation avec Cocomu.";
    els.chatInput.focus();
  }

  function saveApiBase() {
    const raw = String(els.chatApi.value || "").trim().replace(/\/+$/, "");
    if (raw && !/^https?:\/\//i.test(raw)) {
      els.chatMeta.textContent = "URL invalide : commence par http:// ou https://";
      return;
    }
    if (location.protocol === "https:" && /^http:\/\//i.test(raw)) {
      els.chatMeta.textContent = "URL HTTP bloquée en HTTPS : utilise https://.";
      return;
    }
    apiBase = raw;
    try {
      if (raw) localStorage.setItem("cocomu_api_base", raw);
      else localStorage.removeItem("cocomu_api_base");
    } catch (_) {
      /* stockage indisponible : la session courante fonctionne quand même */
    }
    els.chatApi.value = raw;
    const locale = location.hostname === "localhost" || location.hostname === "127.0.0.1";
    els.chatMeta.textContent = raw
      ? `API enregistrée · ${clock()}`
      : locale ? "API locale · 8080/8081" : "Aucune API publique enregistrée";

    // Un changement d'API doit reconnecter le salon, sinon on reste sur l'ancienne URL.
    roomFailedUntil.clear();
    roomAttempts = 0;
    roomStopped = false;
    window.clearTimeout(roomTimer);
    if (roomSocket) {
      try { roomSocket.close(); } catch (_) { /* déjà fermé */ }
      roomSocket = null;
    }
    if (roomWanted) connectRoom();
  }

  /* ── Chat collectif : UN seul salon pour tous les visiteurs du site ───── */
  function wsCandidates(path) {
    const now = Date.now();
    return apiCandidates(path).map((url) => {
      try {
        const resolved = new URL(url, location.href);
        resolved.protocol = resolved.protocol === "https:" ? "wss:" : "ws:";
        return resolved.toString();
      } catch (_) {
        return url;
      }
    }).filter((url) => (roomFailedUntil.get(url) || 0) <= now);
  }

  function markRoomFailure(url) {
    roomFailedUntil.set(url, Date.now() + 60000);
  }

  function setRoomMeta(text) {
    els.roomMeta.textContent = text;
    els.roomDrawerMeta.textContent = text;
  }

  function setRoomEnabled(enabled) {
    els.roomInput.disabled = !enabled;
    els.roomSend.disabled = !enabled;
    els.roomJoin.hidden = enabled;
    els.roomLeave.hidden = !enabled;
  }

  function roomHue(name) {
    let hash = 0;
    for (const char of String(name || "?")) hash = (hash * 31 + char.charCodeAt(0)) % 360;
    return 218 + Math.floor(hash / 5);
  }

  function renderRoomPeople(names) {
    const list = (names || []).slice(0, 12);
    const items = list.map((name) => {
      const item = node("li");
      item.style.setProperty("--room-hue", String(roomHue(name)));
      item.append(node("span", "room-people-dot"), document.createTextNode(name));
      return item;
    });
    if (!items.length) items.push(node("li", "", "Personne connectée pour le moment"));
    els.roomPeople.replaceChildren(...items);
  }

  function openRoomDrawer() {
    if (!roomDrawerOpen) roomReturnFocus = document.activeElement;
    roomDrawerOpen = true;
    els.roomDrawer.hidden = false;
    document.body.classList.add("room-open");
    els.roomDock.setAttribute("aria-expanded", "true");
    els.roomDock.classList.remove("room-dock--unread");
    els.roomLiveCount.textContent = String(roomPeople);
    els.roomName.value = roomName;
    const page = document.querySelector(".page");
    if (page) page.inert = true;
    els.roomDock.inert = true;
    if (roomWanted && !roomSocket) connectRoom();
    els.roomLog.scrollTop = els.roomLog.scrollHeight;
    if (!els.roomInput.disabled) els.roomInput.focus();
    else if (!els.roomJoin.hidden) els.roomJoin.focus();
    else els.roomName.focus();
  }

  function closeRoomDrawer() {
    roomDrawerOpen = false;
    els.roomDrawer.hidden = true;
    document.body.classList.remove("room-open");
    els.roomDock.setAttribute("aria-expanded", "false");
    const page = document.querySelector(".page");
    if (page) page.inert = false;
    els.roomDock.inert = false;
    if (roomReturnFocus && document.contains(roomReturnFocus) && !roomReturnFocus.closest("[hidden]")) {
      roomReturnFocus.focus();
    } else {
      els.roomDock.focus();
    }
    roomReturnFocus = null;
  }

  function appendRoomMessage(item, fromHistory = false) {
    const id = Number(item.id || 0);
    if (id && roomSeen.has(id)) return;
    if (id) roomSeen.add(id);
    if (els.roomEmpty.isConnected) els.roomEmpty.remove();
    const own = Boolean(item.from) && item.from === roomId;
    const classes = ["room-msg", own ? "room-msg--own" : "", fromHistory ? "room-msg--history" : ""]
      .filter(Boolean).join(" ");
    const message = node("div", classes);
    message.style.setProperty("--room-hue", String(roomHue(item.name || "Quelqu'un")));
    const meta = node("div", "room-msg-meta");
    meta.append(node("span", "", own ? "Toi" : (item.name || "Quelqu'un")));
    const when = item.at
      ? TIME_FORMATTER.format(new Date(item.at * 1000))
      : "";
    meta.append(node("time", "", when));
    message.append(meta, document.createTextNode(String(item.text || "")));
    els.roomLog.append(message);
    els.roomLog.scrollTop = els.roomLog.scrollHeight;
    if (!fromHistory && !own && !roomDrawerOpen) els.roomDock.classList.add("room-dock--unread");
  }

  function connectRoom() {
    if (!roomWanted) return;
    if (roomSocket && [0, 1].includes(roomSocket.readyState)) return;
    window.clearTimeout(roomTimer);
    const candidates = wsCandidates("/ws/mini-room");
    let index = 0;

    const next = () => {
      if (!roomWanted) return;
      if (index >= candidates.length) {
        roomAttempts += 1;
        setRoomEnabled(false);
        els.roomJoin.hidden = false;
        if (roomAttempts >= 4) {
          roomStopped = true;
          setRoomMeta("Salon indisponible. Clique sur Rejoindre pour réessayer.");
          return;
        }
        setRoomMeta("Salon indisponible. Le bot ou le tunnel est éteint ? Nouvel essai…");
        roomTimer = window.setTimeout(connectRoom, Math.min(15000, 1500 * roomAttempts));
        return;
      }

      const url = candidates[index++];
      let ws;
      try {
        ws = new WebSocket(url);
      } catch (_) {
        markRoomFailure(url);
        next();
        return;
      }
      roomSocket = ws;
      let opened = false;
      setRoomMeta(`Connexion au salon collectif… (${url.replace(/^wss?:\/\//, "")})`);

      ws.addEventListener("open", () => {
        if (roomSocket !== ws || !roomWanted) {
          ws.close();
          return;
        }
        opened = true;
        roomAttempts = 0;
        roomStopped = false;
        roomFailedUntil.clear();
        ws.send(JSON.stringify({ type: "hello", name: roomName }));
        setRoomEnabled(true);
      });

      ws.addEventListener("message", (event) => {
        if (roomSocket !== ws) return;
        let data;
        try {
          data = JSON.parse(event.data);
        } catch (_) {
          return;
        }
        if (data.type === "history") {
          roomId = String(data.you || "");
          roomSeen.clear();
          els.roomLog.replaceChildren(els.roomEmpty);
          (data.messages || []).forEach((item) => appendRoomMessage(item, true));
          setRoomMeta(`${(data.messages || []).length} message(s) déjà échangé(s) sur le site.`);
        } else if (data.type === "message") {
          appendRoomMessage(data);
        } else if (data.type === "presence") {
          roomPeople = Number(data.people || 0);
          els.roomDockCount.textContent = roomWanted ? String(roomPeople) : "—";
          els.roomLiveCount.textContent = String(roomPeople);
          els.roomSidebarCount.textContent = String(roomPeople);
          const names = data.names || [];
          renderRoomPeople(names);
          setRoomMeta(`${roomPeople} personne(s) connectée(s)${names.length ? ` · ${names.join(", ")}` : ""}`);
        } else if (data.type === "notice") {
          setRoomMeta(String(data.text || ""));
        }
      });

      ws.addEventListener("close", () => {
        if (roomSocket === ws) roomSocket = null;
        if (!opened) markRoomFailure(url);
        setRoomEnabled(false);
        els.roomJoin.hidden = false;
        els.roomDockCount.textContent = roomWanted ? "0" : "—";
        els.roomLiveCount.textContent = "0";
        els.roomSidebarCount.textContent = "0";
        renderRoomPeople([]);
        if (roomWanted && !roomStopped) {
          setRoomMeta("Session perdue, reconnexion au salon collectif…");
          roomTimer = window.setTimeout(connectRoom, Math.min(15000, 1500 * (roomAttempts + 1)));
        } else if (roomWanted) {
          setRoomMeta("Salon indisponible. Clique sur Rejoindre pour réessayer.");
        } else {
          setRoomMeta("Tu as quitté le chat collectif. Rejoins quand tu veux.");
        }
      });

      ws.addEventListener("error", () => {
        try { ws.close(); } catch (_) { /* déjà fermé */ }
      });
    };

    next();
  }

  function joinRoom() {
    const wanted = String(els.roomName.value || "").trim().slice(0, 24);
    if (!wanted) {
      setRoomMeta("Mets un pseudo pour écrire dans le chat collectif.");
      els.roomName.focus();
      return;
    }
    roomName = wanted;
    try {
      localStorage.setItem("cocomu_room_name", roomName);
      localStorage.removeItem("cocomu_room_optout");
    } catch (_) {
      /* stockage indisponible : la session courante marche quand même */
    }
    roomWanted = true;
    roomFailedUntil.clear();
    roomAttempts = 0;
    roomStopped = false;
    window.clearTimeout(roomTimer);
    els.roomDockCount.textContent = String(roomPeople);
    if (roomSocket && roomSocket.readyState === 1) {
      roomSocket.send(JSON.stringify({ type: "hello", name: roomName }));
    }
    connectRoom();
  }

  function leaveRoom() {
    roomWanted = false;
    try {
      localStorage.setItem("cocomu_room_optout", "1");
    } catch (_) {
      /* stockage indisponible : la session courante marche quand même */
    }
    window.clearTimeout(roomTimer);
    if (roomSocket) {
      try { roomSocket.close(); } catch (_) { /* déjà fermé */ }
      roomSocket = null;
    }
    setRoomEnabled(false);
    els.roomJoin.hidden = false;
    els.roomDockCount.textContent = "—";
    els.roomLiveCount.textContent = "0";
    els.roomSidebarCount.textContent = "0";
    renderRoomPeople([]);
    setRoomMeta("Tu as quitté le chat collectif. Rejoins quand tu veux.");
    els.roomName.focus();
  }

  function setChatMode(name) {
    chatMode = name === "people" ? "people" : "bot";
    const people = chatMode === "people";
    els.chatModeBot.setAttribute("aria-selected", String(!people));
    els.chatModePeople.setAttribute("aria-selected", String(people));
    els.chatModeBot.tabIndex = people ? -1 : 0;
    els.chatModePeople.tabIndex = people ? 0 : -1;
    els.chatBotView.hidden = people;
    els.chatPeopleView.hidden = !people;
    els.chatClear.hidden = people;
    if (people) {
      els.roomName.value = roomName;
      els.chatMeta.textContent = "Le salon unique de tous les visiteurs, accessible partout.";
      if (roomWanted && !roomSocket) connectRoom();
      openRoomDrawer();
    } else {
      els.chatMeta.textContent = "Une vraie conversation avec Cocomu.";
      els.chatInput.focus();
    }
  }

  async function loadGiveaways() {
    els.giveawayList.setAttribute("aria-busy", "true");
    els.giveawayMeta.textContent = "Lecture des giveaways…";
    els.giveawayList.replaceChildren(node("p", "bump-empty", "Connexion au bot…"));

    try {
      const data = await fetchGiveaways();
      if (!data) {
        els.giveawayMeta.textContent = "Giveaways indisponibles";
        els.giveawayList.replaceChildren(
          node("p", "bump-empty", "Le bot n'est pas joignable. Relance-le, puis rouvre cet onglet.")
        );
        return;
      }
      renderGiveaways(data);
    } finally {
      els.giveawayList.removeAttribute("aria-busy");
    }
  }

  async function loadRanking() {
    els.rankingList.setAttribute("aria-busy", "true");
    els.rankingMeta.textContent = "Lecture du classement…";
    els.rankingList.replaceChildren(node("li", "bump-empty", "Connexion au bot…"));

    try {
      const data = await fetchRanking();
      if (!data) {
        els.rankingMeta.textContent = "Classement indisponible";
        els.rankingList.replaceChildren(
          node("li", "bump-empty", "Le bot n'est pas joignable. Relance-le, puis rouvre cet onglet.")
        );
        return;
      }
      renderRanking(data);
    } finally {
      els.rankingList.removeAttribute("aria-busy");
    }
  }

  async function loadBump() {
    els.bumpList.setAttribute("aria-busy", "true");
    els.bumpMeta.textContent = "Lecture de l'historique…";
    els.bumpList.replaceChildren(node("p", "bump-empty", "Connexion au bot…"));

    try {
      const data = await fetchBump();
      if (!data) {
        els.bumpMeta.textContent = "Historique indisponible";
        els.bumpList.replaceChildren(
          node("p", "bump-empty", "Le bot n'est pas joignable. Relance-le, puis rouvre cet onglet.")
        );
        return;
      }
      renderBump(data);
    } finally {
      els.bumpList.removeAttribute("aria-busy");
    }
  }

  async function loadState() {
    els.refreshState.disabled = true;
    els.stateGrid.setAttribute("aria-busy", "true");
    els.stateMeta.textContent = "Lecture des instruments…";
    els.stateGrid.replaceChildren(node("p", "state-error", "Connexion au bot…"));

    try {
      const data = await fetchState();
      if (!data) {
        els.stateMeta.textContent = "Source indisponible";
        els.stateGrid.replaceChildren(
          node(
            "p",
            "state-error",
            "Le bot n'est pas joignable. Relance-le, ou enregistre une URL d'API publique dans l'onglet Chat."
          )
        );
        return;
      }
      renderState(data);
    } finally {
      els.refreshState.disabled = false;
      els.stateGrid.removeAttribute("aria-busy");
    }
  }

  els.homeStart.addEventListener("click", () => showSection("quiz"));
  els.homeState.addEventListener("click", () => showSection("state"));
  document.querySelectorAll(".home-card[data-goto]").forEach((card) => {
    card.addEventListener("click", () => {
      const target = card.dataset.goto;
      if (target === "room") openRoomDrawer();
      else if (target === "giveaway") showSection("giveaways");
      else showSection(target);
    });
  });

  els.next.addEventListener("click", goNext);
  els.back.addEventListener("click", goBack);
  els.refreshState.addEventListener("click", loadState);
  els.stateRestart.addEventListener("click", restartQuiz);
  els.tabGiveaway.addEventListener("click", () => setCommunityTab("giveaway"));
  els.tabRanking.addEventListener("click", () => setCommunityTab("ranking"));
  els.tabBump.addEventListener("click", () => setCommunityTab("bump"));
  const mainSections = ["home", "quiz", "state", "community", "chat", "admin"];
  [els.tabHome, els.tabQuiz, els.tabStatus, els.tabCommunity, els.tabChat, els.tabAdmin].forEach((tab, index, tabs) => {
    tab.addEventListener("click", () => showSection(mainSections[index]));
    tab.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : tabs.length - 1;
      const nextIndex = (index + step) % tabs.length;
      showSection(mainSections[nextIndex]);
      tabs[nextIndex].focus();
    });
  });
  [els.tabGiveaway, els.tabRanking, els.tabBump].forEach((tab, index, tabs) => {
    tab.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : tabs.length - 1;
      const next = tabs[(index + step) % tabs.length];
      setCommunityTab(next === els.tabBump ? "bump" : next === els.tabRanking ? "ranking" : "giveaway");
      next.focus();
    });
  });

  els.emergencyForm.addEventListener("submit", (event) => {
    event.preventDefault();
    setEmergency(true);
  });
  els.emergencyOff.addEventListener("click", () => setEmergency(false));
  els.emergencyPassword.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      setEmergency(true);
    }
  });

  els.chatForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = String(els.chatInput.value || "").trim();
    if (!text || chatBusy) return;
    els.chatInput.value = "";
    sendChat(text);
  });
  els.chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      els.chatForm.requestSubmit();
    }
  });
  els.chatClear.addEventListener("click", clearChat);
  els.chatApiSave.addEventListener("click", saveApiBase);
  els.chatApi.value = apiBase;
  els.chatApi.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      saveApiBase();
    }
  });

  els.chatModeBot.addEventListener("click", () => setChatMode("bot"));
  els.chatModePeople.addEventListener("click", () => setChatMode("people"));
  [els.chatModeBot, els.chatModePeople].forEach((tab, index, tabs) => {
    tab.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : tabs.length - 1;
      const next = tabs[(index + step) % tabs.length];
      setChatMode(next === els.chatModePeople ? "people" : "bot");
      next.focus();
    });
  });

  els.roomName.value = roomName;
  els.roomDock.addEventListener("click", () => {
    if (roomDrawerOpen) closeRoomDrawer();
    else openRoomDrawer();
  });
  els.roomDrawerClose.addEventListener("click", closeRoomDrawer);
  els.roomOpen.addEventListener("click", () => setChatMode("people"));
  els.roomJoin.addEventListener("click", joinRoom);
  els.roomLeave.addEventListener("click", leaveRoom);
  els.roomName.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      joinRoom();
    }
  });
  els.roomForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = String(els.roomInput.value || "").trim();
    if (!text || !roomSocket || roomSocket.readyState !== 1) return;
    roomSocket.send(JSON.stringify({ type: "message", text }));
    els.roomInput.value = "";
    els.roomSend.classList.remove("room-send--pulse");
    void els.roomSend.offsetWidth;
    els.roomSend.classList.add("room-send--pulse");
    window.setTimeout(() => els.roomSend.classList.remove("room-send--pulse"), 420);
  });
  els.roomInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      els.roomForm.requestSubmit();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && roomDrawerOpen) closeRoomDrawer();
    if (section !== "quiz" || event.key !== "Enter" || finished) return;
    if (document.activeElement && ["INPUT", "TEXTAREA", "BUTTON", "SELECT", "A"].includes(document.activeElement.tagName)) return;
    if (!els.next.hidden && !els.next.disabled) goNext();
  });

  setRoomEnabled(false);
  if (roomWanted) window.setTimeout(connectRoom, 350);
  render();
  const initialSection = sectionFromHash();
  showSection(initialSection, { updateHash: false });
  if (initialSection !== "home") loadHomeStatus();
  setSectionHash(initialSection, { replace: true });
  window.addEventListener("popstate", () => {
    showSection(sectionFromHash(), { updateHash: false });
  });
})();
