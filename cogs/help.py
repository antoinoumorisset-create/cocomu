"""Cog /help : menu interactif avec toutes les commandes."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR

CATEGORIES: dict[str, list[tuple[str, str]]] = {
    "🛡️ Modération": [
        ("/warn", "Avertir un membre"),
        ("/unwarn", "Retirer un avertissement"),
        ("/warnings", "Voir les avertissements"),
        ("/clearwarnings", "Réinitialiser tous les avertissements (admin)"),
        ("/timeout", "Mettre en timeout"),
        ("/untimeout", "Retirer le timeout"),
        ("/ban", "Bannir un membre"),
        ("/unban", "Débannir un utilisateur"),
        ("/softban", "Softban (ban + unban pour nettoyer messages)"),
        ("/clear", "Supprimer des messages (1-100)"),
        ("/purge", "Supprimer messages selon critères avancés"),
        ("/lock", "Verrouiller un salon"),
        ("/unlock", "Déverrouiller un salon"),
        ("/slowmode", "Configurer le mode lent"),
        ("/nickname", "Gérer le pseudo d'un membre"),
        ("/cases", "Voir l'historique des sanctions"),
        ("/reason", "Modifier la raison d'un cas (admin)"),
        ("/modstats", "Statistiques de modération"),
    ],
    "🤖 Automodération": [
        ("/automod configurer", "Panneau config automodération"),
        ("/automod supprimer", "Supprimer une règle"),
        ("/automod exemption", "Ajouter une exemption"),
        ("/automod exemption-supprimer", "Supprimer une exemption"),
        ("/automod test", "Tester l'automod sur un message"),
    ],
    "🚨 Anti-Raid": [
        ("/antiraid configurer", "Configurer l'anti-raid avancé"),
        ("/antiraid lockdown", "Verrouillage d'urgence"),
        ("/antiraid unlockdown", "Levé du verrouillage"),
        ("/antiraid status", "Statut et arrivées récentes"),
    ],
    "📜 Logs & Audit": [
        ("/setlogs", "Configurer salons de logs par événement"),
        ("/logconfig", "Configurer un type de log"),
        ("/audit", "Consulter l'historique d'audit"),
    ],
    "📋 Signalements": [
        ("/report creer", "Signaler un membre ou message"),
        ("/report liste", "Lister les signalements (staff)"),
        ("/report info", "Détails d'un signalement (staff)"),
        ("/report note", "Ajouter note interne (staff)"),
    ],
    "👥 Communauté": [
        ("/bienvenue", "Commande unique: config, questions, vérification, rôle-réaction/bouton, restrictions"),
        ("/suggestion", "Publier une suggestion"),
        ("/suggestion_configurer", "Choisir le salon de suggestions"),
        ("/sondage", "Créer un sondage interactif"),
        ("/giveaway_creer", "Créer un giveaway"),
        ("/giveaway_terminer", "Terminer un giveaway"),
        ("/giveaway_annuler", "Annuler un giveaway"),
        ("/giveaway_retirer", "Nouveau tirage"),
        ("/role_ajouter", "Attribuer un rôle"),
        ("/role_retirer", "Retirer un rôle"),
        ("/ticket_configurer", "Configurer les tickets"),
        ("/ticket_fermer", "Fermer un ticket"),
        ("/ticket_ajouter", "Ajouter un membre à un ticket"),
    ],
    "🎮 Divertissement": [
        ("/8ball", "Boule magique"),
        ("/rps", "Pierre-feuille-ciseaux"),
        ("/quiz", "Question de quiz"),
        ("/combat defier", "Défier un membre et gagner de l'XP en cas de victoire"),
        ("/combat configurer", "Choisir les salons de combat et de rappels (admin)"),
        ("/niveaux", "Voir le niveau et la progression XP"),
        ("/niveau_role", "Configurer un rôle de récompense de niveau"),
        ("/recompense-role", "Créer un rôle de rareté à gagner à un niveau (staff)"),
        ("/badge", "Voir les badges gagnés avec les niveaux"),
        ("/leaderboard", "Classement du serveur"),
    ],
    "🧠 Lore collectif": [
        ("/lore proposer", "Proposer un fait à faire valider par la communauté"),
        ("/lore livre", "Lire le lore validé du serveur"),
        ("/lore en-attente", "Lister les propositions en attente (staff)"),
        ("/lore valider", "Forcer la validation d'une proposition (staff)"),
        ("/lore rejeter", "Forcer le rejet d'une proposition (staff)"),
        ("/lore supprimer", "Retirer un fait du lore et de la mémoire IA (staff)"),
        ("/lore config", "Choisir le salon et le seuil de votes (staff)"),
    ],
    "🚀 Bump": [
        ("/bump", "Bumper le serveur"),
        ("/bumpers", "Top 10 des membres qui bumpent le plus ce serveur"),
        ("/config-bump", "Modifier le délai entre deux bumps (administrateur)"),
    ],
    "📜 Quêtes": [
        ("/quete attribuer", "Attribuer une quête à un membre (Gérer le serveur)"),
        ("/quete liste", "Voir vos quêtes en cours"),
        ("/quete faire", "Soumettre une quête terminée à l'approbation admin"),
        ("/quete-ok", "Approuver une quête soumise (Gérer le serveur)"),
    ],
    "🔧 Utilitaire": [
        ("/image", "Générer une image par IA (1 fois par personne et par jour)"),
        ("/serverinfo", "Informations du serveur"),
        ("/userinfo", "Informations d'un membre"),
        ("/avatar", "Afficher un avatar"),
        ("/poll", "Vote simple oui/non"),
        ("/embed", "Créer un embed personnalisé"),
        ("/remind", "Programmer un rappel"),
        ("/rapelle", "Configurer un rappel périodique pour tout le serveur"),
        ("/rapelle_stop", "Arrêter le rappel périodique du serveur"),
        ("/setup", "Panneau de configuration"),
    ],
}


class HelpSelect(discord.ui.Select):
    """Menu déroulant des catégories."""

    def __init__(self) -> None:
        options = [
            discord.SelectOption(label=name, description=f"{len(cmds)} commandes")
            for name, cmds in CATEGORIES.items()
        ]
        super().__init__(placeholder="Choisissez une catégorie…", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        category = self.values[0]
        cmds = CATEGORIES[category]
        embed = discord.Embed(title=f"❓ Aide — {category}", color=EMBED_COLOR)
        for name, desc in cmds:
            embed.add_field(name=name, value=desc, inline=False)
        await interaction.response.edit_message(embed=embed, view=self.view)


class HelpView(discord.ui.View):
    """Vue avec menu déroulant."""

    def __init__(self) -> None:
        super().__init__(timeout=180)
        self.add_item(HelpSelect())


class Help(commands.Cog):
    """Commande /help."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Afficher l'aide des commandes")
    async def help(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(
            title="❓ Aide du bot",
            description=(
                "Utilisez le menu déroulant pour naviguer entre les catégories.\n"
                "Configuration : `/setup` (administrateurs uniquement)."
            ),
            color=EMBED_COLOR,
        )
        await interaction.response.send_message(embed=embed, view=HelpView(), ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Help(bot))
