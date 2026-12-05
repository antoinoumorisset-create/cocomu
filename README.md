# 🤖 Cocomu — bot Discord minimal

Version réduite : **IA conversationnelle (Cocomu) et bump**. Toutes les autres
fonctionnalités (modération, XP, quêtes, tickets, radio, logs, etc.) ne sont pas
chargées au démarrage.

## Fonctionnalités

### 🧠 IA — Cocomu

Cocomu répond quand on le mentionne ou quand on répond à l'un de ses messages.
Il utilise le prompt système sarcastique/provocateur défini dans `config.py`, avec
mémoire de conversation par utilisateur et gestion des fichiers/images joints.

Commandes :

| Commande | Description |
|---|---|
| `/ask question` | Parler à Cocomu en privé (réponse éphémère) |
| `/debat modele_2 sujet tours` | Faire dialoguer Cocomu avec une autre IA jusqu'à « stop » |
| `/status` | État du bot et de l'IA |
| `/ai-backend backend` | Choisir le fournisseur IA du serveur |
| `/ai-backends` | Lister les fournisseurs disponibles |
| `/add-memoir-ia info` | Ajouter une information à la mémoire du serveur |
| `/memoir-ia` | Voir les informations en mémoire |
| `/clear-memoir-ia` | Vider la mémoire IA du serveur |
| `/compact-memoir-ia` | Résumer l'historique pour économiser des tokens |

Dans le chat : « oublie la mémoire » / `!reset` et « compacte la conversation »
sont aussi reconnus quand on répond au bot ou qu'on le mentionne.

### 🚀 Bump

Le système de bump est de nouveau chargé. Le bot publie le bump et tient le
classement des serveurs et des bumpers. Le bump automatique **et** les rappels
proactifs sont désactivés par défaut : ce sont les membres qui déclenchent le
bump via `/bump` ou le bouton du message. `BUMP_REMINDERS_ENABLED=true` dans le
`.env` réactive le message « le bump est disponible », mais jamais pendant un
arrêt d'urgence. Pour que la mention du
rôle notifie vraiment, le rôle doit être mentionnable ou le bot doit avoir la
permission « Mentionner @everyone, @here et tous les rôles » ; sinon Discord
affiche le `@` sans notification.

| Commande | Description |
|---|---|
| `/bump` | Bumper le serveur (description optionnelle) |
| `/config-bump` | Régler le délai entre deux bumps, tous serveurs |
| `/message-bump` | Personnaliser le message et le rôle mentionné |
| `/bumpers` | Top 10 des bumpers du serveur |
| `/bump_config` | Configurer le salon et les rappels (admin) |
| `/bump_disable` | Désactiver le bump sur le serveur (admin) |

### 🧠 Lore collectif — la mémoire votée

La mémoire IA n'est plus seulement écrite par les admins : les membres proposent
des faits sur le serveur (surnoms, private jokes, lore, histoire), la communauté
vote avec 👍 / 👎, et une fois validé le fait devient **canon** puis est injecté
dans `ai_memory_facts` : Cocomu s'en souvient vraiment dans ses réponses.
Une proposition est tranchée quand son score net atteint le seuil configuré
(5 par défaut) ou, à défaut, après 48 h de vote (majorité simple). Un admin peut
toujours forcer la décision.

| Commande | Description |
|---|---|
| `/lore proposer fait` | Proposer un fait à faire valider par les membres |
| `/lore livre` | Lire le lore validé du serveur (paginé) |
| `/lore en-attente` | Lister les propositions en attente (staff) |
| `/lore valider id` | Forcer la validation d'une proposition (staff) |
| `/lore rejeter id` | Forcer le rejet d'une proposition (staff) |
| `/lore supprimer id` | Retirer un fait du lore et de la mémoire IA (staff) |
| `/lore config` | Choisir le salon de publication et le seuil de votes (staff) |

Chaque proposition est publiée dans le salon courant ou dans le salon configuré,
avec un identifiant `#N`. Les votes sont uniques par membre (on peut changer
d'avis en retirant puis en remettant une réaction). Un membre est limité à
3 propositions en attente à la fois. La mémoire IA reste plafonnée à 100 faits
(comme `/add-memoir-ia`) : il faut supprimer un lore pour en valider un nouveau
quand c'est plein.

## Installation

```bat
py -m pip install -r requirements.txt
```

Copie `.env` et renseigne au minimum :

```env
DISCORD_TOKEN=ton_token_de_bot
```

Le token est lu depuis `.env` par `config.py`. En cas de token invalide, le bot
affiche un message clair et s'arrête avec le code `1`.

## Démarrage

```bat
py main.py
```

Seuls ces cogs sont chargés :

- `cogs.events` — réponses IA et mémoire conversationnelle ;
- `cogs.aimemory` — commandes de mémoire/backend IA ;
- `cogs.aiask` — commande `/ask` ;
- `cogs.debat` — commande `/debat` (deux IA qui se parlent) ;
- `cogs.lore` — lore collectif voté (mémoire co-construite par les membres) ;
- `cogs.status` — commande `/status` ;
- `cogs.bump` — bump, classement et rappels ;
- `cogs.welcome` — panneau de bienvenue ;
- `cogs.imagegen` — commande `/image` ;
- `cogs.advent` — calendrier de l'avent.

Les autres fichiers dans `cogs/` restent présents sur le disque mais ne sont pas
chargés. La base de données existante est conservée : mémoire IA et historique du
bump restent intacts.

## Configuration IA

Les fournisseurs sont configurés dans `.env` (`GROQ_API_KEY`, `DEEPSEEK_API_KEY`,
`OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `CEREBRAS_API_KEY`, `MISTRAL_API_KEY`,
`OLLAMA_HOST`, etc.). Le backend par défaut est défini par
`AI_BACKEND`. Le prompt de personnalité est `DEFAULT_GROQ_SYSTEM_PROMPT` dans
`config.py` ; la variable `GROQ_SYSTEM_PROMPT` peut le remplacer si elle est
définie. Le cooldown entre deux réponses IA pour un même membre est réglable avec
`AI_COOLDOWN_SECONDS` (3 secondes par défaut, `0` pour désactiver).

## Mini-site (étape 1)

Un premier site static est présent dans `site/` : un petit bonhomme (Cocomu)
pose 6 questions à l'utilisateur (dont sa langue), avec un récapitulatif à la fin. Aucun serveur
n'est nécessaire pour l'instant : ouvre `site/index.html` dans un navigateur,
ou sers le dossier avec :

```bat
py -m http.server 8000 --directory site
```

Après le bouton **Voir l'état en direct**, le site affiche l'état du bot :
connexion, latence, uptime, serveurs, backends IA configurés, mémoire,
commandes, cogs, base de données, etc. Le panneau interroge directement l'API
du bot sur `8080` puis `8081` : jamais de données de démonstration. Aucune clé
ni token n'est exposé, seulement des indicateurs `Configuré / Absent`.
L'interface est une vraie coque de chatbot : rail de navigation, fond sombre
violet/bleu animé discrètement, bulles de conversation et historique des
réponses du questionnaire. L'onglet **Bump** affiche l'historique réel des
serveurs enregistrés : nombre de bumps, dernier bump, état du salon/invitation
et les trois meilleurs bumpers par serveur. Le système est actif côté bot :
l’onglet indique `Actif` quand le cog est chargé. Le violet/glow reste mesuré
sur Bump et Chat ; le panneau **État** reste strictement console.

L’onglet **Chat**, lui, est une section de premier niveau bien séparée (accent
violet, pastille, libellé « parler »). Il envoie les messages à
`POST /api/mini-chat` : les réponses viennent du vrai moteur IA (`AI_ENGINE`
avec la personnalité Cocomu), pas d’un script. L’historique de la conversation
est gardé en mémoire dans la page et transmis pour garder le fil. Une limite de
8 messages/minute et 1,5 s entre deux envois protège l’API publique. Le champ
« API du bot » permet d’enregistrer une URL publique (tunnel) dans le
navigateur. Sur une page servie en HTTPS, les ports `127.0.0.1:8080`/`8081` ne
sont pas tentés (le navigateur les bloquerait comme contenu mixte) : il faut
donc garder le tunnel public ou enregistrer une URL `https://`.

Le sous-onglet **Chat collectif** ouvre le même salon que le bouton flottant
présent sur **toutes les pages** du site (questionnaire, état, bump, chat).
Tout le site utilise un thème sombre moderne (`#0a0a0f`, `#15151f`), des accents
violet `#a78bfa` et bleu `#7dd3fc`, Inter, des rayons 20/14/12 px, des animations
douces et un mode mouvement réduit respecté. L'esprit Vencord reste dans la
hiérarchie et les contrastes, sans reprendre le logo, les textes ni les composants
du site d'origine.

Le chat collectif s’ouvre en **plein écran** : rail latéral, pastille « en direct »
qui pulse, compteur de présence, couleur de pseudo calculée localement et bulles
de messages avec transition. Le violet et le bleu restent réservés à l'identité
Cocomu (Bump, Chat, direct). Le reste du site passe au second plan ; Échap referme :
`WebSocket /ws/mini-room`, une seule conversation globale pour tous les
visiteurs, présence en direct avec compteur, historique des 50 derniers messages
et 1 s entre deux envois. Aucune IA ne répond là : ce sont les autres personnes
connectées au site. Un pseudo est attribué automatiquement (`Invité 1234`) ou
repris de `localStorage.cocomu_room_name`, et peut être changé dans le tiroir.
`localStorage.cocomu_room_optout` permet de quitter le salon.

L’onglet **Admin** ajoute un sous-onglet **Arrêt d’urgence** : il lit l’état réel
du bot via `GET /api/mini-admin` et ne change rien sans le mot de passe (`POST`,
comparaison constante côté serveur). Quand l’arrêt est actif, un garde global
bloque toutes les commandes slash et classiques et répond exactement. Les
tâches automatiques (rappels de bump, rappels programmés, giveaways, classements
horaires) sont aussi suspendues tant que le mode est actif :

```
le bot a u un petit proleme ou a du etre arreter en urgence code d'ereur 2713873189 donne le a un admin du bot pour plus d'information est si tes pressé de m'utiliser ba chéééééééé
```

Le mot de passe n’est jamais stocké dans le navigateur ni renvoyé au site ; le
code d’erreur `2713873189` est le seul identifiant affiché. Le serveur web doit
être redémarré avec le bot pour exposer la nouvelle route.

Passage QA du site public : `meta description`, `theme-color`, `robots.txt` valide,
Inter chargée localement (`Inter.var-subset.woff2`), contraste corrigé sur les
textes secondaires, focus rendu à la page après fermeture du salon, zéro tentative
`http://127.0.0.1` depuis une page HTTPS, reconnexion du salon quand l’API change,
et plus de boucle de reconnexion infinie sur une URL invalide. Lighthouse :
accessibilité 100, bonnes pratiques 100, SEO 100.

Pour voir l'état **en direct** et discuter, lance le bot puis ouvre :

```
http://127.0.0.1:8080/mini/
```

(remplace `127.0.0.1:8080` par ton tunnel si tu passes par Cloudflare, ou par
`127.0.0.1:8081` si le port 8080 est déjà occupé par une ancienne instance du
bot). Si tu ouvres directement `site/index.html`, le panneau indique que le bot
n'est pas joignable : c'est normal, il faut que le bot tourne.

### Déploiement Appwrite

Le site est aussi hébergé sur Appwrite (projet `My first project`, site
`Cocomu`) : https://cocomu.appwrite.network. L’archive envoyée est
`cocomu-site.tar.gz` à la racine du dépôt ; elle contient `index.html`,
`style.css`, `app.js`, `robots.txt` et `Inter.var-subset.woff2`, avec les
build/install commands laissées vides. Le build actuel est `?v=21`.

Le questionnaire fonctionne sur cette URL. Les panneaux **État/Bump/Chat/Admin**
cherchent l’API du bot sur le même domaine puis sur `127.0.0.1:8080`/`8081` :
depuis un navigateur public, ils afficheront donc « bot non joignable » tant
que l’API n’est pas exposée derrière une URL publique (tunnel Cloudflare,
etc.). Un tunnel Cloudflare quick est lancé pour l’API :
`https://selective-idle-photographic-teenage.trycloudflare.com`. Son URL est
écrite dans `site/index.html` (`window.COCOMU_API_BASE`) : le chat et les états
live fonctionnent donc depuis Appwrite sans rien configurer. Le champ « API du
bot » permet de surcharger cette URL dans le navigateur, ou de la vider pour
revenir au bot local. Une URL quick change si le tunnel redémarre : mets alors
`window.COCOMU_API_BASE` à jour dans `index.html` et redéploie l’archive.

Le vrai site web complet viendra ensuite.

## Vérifications

- compilation Python : OK ;
- chargement des 9 cogs : OK ;
- commandes slash enregistrées : **19** ;
- tests unitaires : bump, chat IA, salon entre humains, arrêt d’urgence et lore collectif inclus, 167 passent, 23 sous-tests passent (5 modules préexistants absents du dépôt ignorés).
