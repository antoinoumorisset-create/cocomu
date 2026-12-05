"""Cog d'automodération avancée : invitations, liens, mots interdits, spam, mentions, majuscules, contournement."""
from __future__ import annotations

import datetime
import logging
import re
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

logger = logging.getLogger("bot.automod")


# ──────────────────────────────────────────────────────────────────────────────
# Règles de détection
# ──────────────────────────────────────────────────────────────────────────────

INVITE_PATTERN = re.compile(
    r"(discord\.(gg|com/invite|io)/[a-zA-Z0-9]+|discordapp\.com/invite/[a-zA-Z0-9]+)",
    re.IGNORECASE,
)

# Liens suspects : raccourcisseurs, domaines connus pour phishing/malware
SUSPICIOUS_LINK_PATTERN = re.compile(
    r"(bit\.ly|tinyurl|t\.co|goo\.gl|is\.gd|v\.gd|shorturl|ow\.ly|buff\.ly|adf\.ly|"
    r"discord\.gift|discord\.nitro|free.?nitro|steam.?gift|free.?steam|"
    r"click\.here|verify.?account|confirm.?identity|update.?payment)",
    re.IGNORECASE,
)

# Détection de contournement basique (caractères invisibles, zwnj, etc.)
BYPASS_PATTERNS = [
    re.compile(r"[\u200b-\u200f\ufeff]"),  # Zero-width chars
    re.compile(r"(.)\1{10,}"),  # Même caractère répété 11+ fois
]


class AutomodRuleModal(discord.ui.Modal, title="Configurer une règle d'automod"):
    def __init__(self, cog: "Automod", rule_type: str = None, rule_id: int = None) -> None:
        super().__init__()
        self.cog = cog
        self.rule_type = rule_type
        self.rule_id = rule_id

        # Types de règles disponibles
        self.rule_types = {
            "invites": ("Invitations Discord", "Détecte discord.gg, discord.com/invite, etc."),
            "links": ("Liens suspects", "Raccourcisseurs, phishing, offres gratuites trompeuses"),
            "words": ("Mots interdits", "Liste personnalisée de mots/phrases interdits"),
            "spam": ("Spam messages", "Trop de messages en peu de temps"),
            "mentions": ("Mentions excessives", "Trop de @membres ou @rôles par message"),
            "caps": ("Majuscules excessives", "Pourcentage de majuscules dans le message"),
            "repeats": ("Répétitions", "Même message envoyé plusieurs fois"),
            "bypass": ("Contournement", "Caractères invisibles, répétition de caractères"),
        }

        if rule_type and rule_type in self.rule_types:
            label, desc = self.rule_types[rule_type]
            self.rule_type_input = discord.ui.TextInput(
                label="Type de règle", default=label, max_length=50, required=False
            )
        else:
            options = "\n".join(f"`{k}` : {v[0]} — {v[1]}" for k, v in self.rule_types.items())
            self.rule_type_input = discord.ui.TextInput(
                label="Type de règle", placeholder=f"Types: invites, links, words, spam, mentions, caps, repeats, bypass\n{options}",
                max_length=20, required=True
            )
        self.add_item(self.rule_type_input)

        self.enabled_input = discord.ui.TextInput(
            label="Activé (true/false)", default="true", max_length=5, required=False
        )
        self.add_item(self.enabled_input)

        self.action_input = discord.ui.TextInput(
            label="Action (delete, warn, timeout, kick, log)", default="warn", max_length=10, required=False
        )
        self.add_item(self.action_input)

        self.threshold_input = discord.ui.TextInput(
            label="Seuil (nb mentions, % majuscules, etc.)", default="5", max_length=5, required=False
        )
        self.add_item(self.threshold_input)

        self.config_input = discord.ui.TextInput(
            label="Config JSON (mots interdits, etc.)", placeholder='{"words": ["mot1", "mot2"]} pour words',
            style=discord.TextStyle.paragraph, max_length=1000, required=False
        )
        self.add_item(self.config_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            rule_type = self.rule_type_input.value.strip().lower() if self.rule_type_input.value else self.rule_type
            if rule_type not in self.rule_types:
                await interaction.response.send_message(
                    f"❌ Type invalide. Choisis parmi : {', '.join(self.rule_types.keys())}", ephemeral=True
                )
                return

            enabled = self.enabled_input.value.strip().lower() not in ("false", "0", "non", "no", "f")
            action = self.action_input.value.strip().lower() or "warn"
            if action not in ("delete", "warn", "timeout", "kick", "log"):
                await interaction.response.send_message("❌ Action invalide : delete, warn, timeout, kick, log", ephemeral=True)
                return

            try:
                threshold = int(self.threshold_input.value.strip() or "0")
            except ValueError:
                await interaction.response.send_message("❌ Seuil doit être un nombre.", ephemeral=True)
                return

            import json
            config = {}
            if self.config_input.value.strip():
                try:
                    config = json.loads(self.config_input.value.strip())
                except json.JSONDecodeError:
                    await interaction.response.send_message("❌ JSON invalide dans la config.", ephemeral=True)
                    return

            if self.rule_id:
                # Mise à jour
                self.cog.db.update_automod_rule(self.rule_id, enabled, action, threshold, config)
                await interaction.response.send_message(f"✅ Règle `{rule_type}` mise à jour.", ephemeral=True)
            else:
                # Création
                rule_id = self.cog.db.add_automod_rule(interaction.guild_id, rule_type, enabled, action, threshold, config)
                await interaction.response.send_message(f"✅ Règle `{rule_type}` créée (ID: {rule_id}).", ephemeral=True)

        except Exception as e:
            logger.exception("Erreur dans AutomodRuleModal")
            await interaction.response.send_message(f"❌ Erreur : {e}", ephemeral=True)


class ExemptionModal(discord.ui.Modal, title="Ajouter une exemption"):
    def __init__(self, cog: "Automod") -> None:
        super().__init__()
        self.cog = cog

        self.target_type = discord.ui.TextInput(
            label="Type (channel, role, user)", placeholder="channel, role ou user", max_length=10, required=True
        )
        self.add_item(self.target_type)

        self.target_id = discord.ui.TextInput(
            label="ID de la cible", placeholder="Ex: 123456789012345678", max_length=20, required=True
        )
        self.add_item(self.target_id)

        self.rule_types = discord.ui.TextInput(
            label="Types de règles (all ou liste séparée par virgules)", placeholder="all ou invites,links,words...", max_length=100, required=False
        )
        self.add_item(self.rule_types)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        target_type = self.target_type.value.strip().lower()
        if target_type not in ("channel", "role", "user"):
            await interaction.response.send_message("❌ Type invalide : channel, role ou user", ephemeral=True)
            return

        try:
            target_id = int(self.target_id.value.strip())
        except ValueError:
            await interaction.response.send_message("❌ ID invalide.", ephemeral=True)
            return

        rule_types = self.rule_types.value.strip() or "all"
        self.cog.db.add_automod_exemption(interaction.guild_id, target_type, target_id, rule_types)
        await interaction.response.send_message(
            f"✅ Exemption ajoutée : {target_type} `{target_id}` pour règles `{rule_types}`.", ephemeral=True
        )


class AutomodView(discord.ui.View):
    def __init__(self, cog: "Automod") -> None:
        super().__init__(timeout=300)
        self.cog = cog

    @discord.ui.button(label="Ajouter règle", style=discord.ButtonStyle.primary, emoji="➕", row=0)
    async def add_rule(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(AutomodRuleModal(self.cog))

    @discord.ui.button(label="Voir règles", style=discord.ButtonStyle.secondary, emoji="📋", row=0)
    async def view_rules(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog._show_rules(interaction)

    @discord.ui.button(label="Ajouter exemption", style=discord.ButtonStyle.success, emoji="🛡️", row=0)
    async def add_exemption(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(ExemptionModal(self.cog))

    @discord.ui.button(label="Voir exemptions", style=discord.ButtonStyle.secondary, emoji="📋", row=1)
    async def view_exemptions(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog._show_exemptions(interaction)

    @discord.ui.button(label="Tester message", style=discord.ButtonStyle.secondary, emoji="🧪", row=1)
    async def test_message(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(TestMessageModal(self.cog))


class TestMessageModal(discord.ui.Modal, title="Tester l'automod sur un message"):
    content = discord.ui.TextInput(
        label="Contenu du message", style=discord.TextStyle.paragraph, placeholder="Colle un message à tester...", max_length=2000, required=True
    )

    def __init__(self, cog: "Automod") -> None:
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Simuler la vérification
        results = await self.cog._check_message_content(
            interaction.guild_id, interaction.user, interaction.channel, self.content.value
        )
        if not results:
            await interaction.response.send_message("✅ Aucune règle déclenchée. Le message est OK.", ephemeral=True)
        else:
            embed = discord.Embed(title="🧪 Résultats du test", color=EMBED_COLOR_WARNING)
            for rule_type, action, reason in results:
                embed.add_field(name=f"Règle: {rule_type}", value=f"Action: {action}\nRaison: {reason}", inline=False)
            await interaction.response.send_message(embed=embed, ephemeral=True)


class Automod(commands.Cog):
    """Automodération configurable par serveur."""

    # Groupe unique pour rester sous la limite de 100 commandes slash.
    automod_group = app_commands.Group(
        name="automod", description="Automodération : règles, exemptions, test"
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db
        # Cache des règles par serveur pour éviter les requêtes DB à chaque message
        self._rules_cache: dict[int, list[sqlite3.Row]] = {}
        self._exemptions_cache: dict[int, list[sqlite3.Row]] = {}
        self._cache_ttl = 60  # secondes
        self._last_cache_update: dict[int, float] = {}

    def _get_rules(self, guild_id: int) -> list[sqlite3.Row]:
        now = time.time()
        if guild_id not in self._rules_cache or now - self._last_cache_update.get(guild_id, 0) > self._cache_ttl:
            self._rules_cache[guild_id] = self.db.get_automod_rules(guild_id)
            self._exemptions_cache[guild_id] = self.db.get_automod_exemptions(guild_id)
            self._last_cache_update[guild_id] = now
        return self._rules_cache[guild_id]

    def _get_exemptions(self, guild_id: int) -> list[sqlite3.Row]:
        now = time.time()
        if guild_id not in self._exemptions_cache or now - self._last_cache_update.get(guild_id, 0) > self._cache_ttl:
            self._exemptions_cache[guild_id] = self.db.get_automod_exemptions(guild_id)
            self._last_cache_update[guild_id] = now
        return self._exemptions_cache[guild_id]

    def invalidate_cache(self, guild_id: int) -> None:
        self._rules_cache.pop(guild_id, None)
        self._exemptions_cache.pop(guild_id, None)
        self._last_cache_update.pop(guild_id, None)

    # ──────────────────────────────────────────────────────────────────────────
    # Commandes slash
    # ──────────────────────────────────────────────────────────────────────────

    @automod_group.command(name="configurer", description="Configurer l'automodération")
    @app_commands.checks.has_permissions(administrator=True)
    async def automod(self, interaction: discord.Interaction) -> None:
        """Panneau de configuration de l'automodération."""
        embed = discord.Embed(title="🛡️ Configuration Automodération", color=EMBED_COLOR)
        embed.description = (
            "Gère les règles de détection automatique.\n"
            "• **Types** : invites, links, words, spam, mentions, caps, repeats, bypass\n"
            "• **Actions** : delete, warn, timeout, kick, log\n"
            "• **Exemptions** : canaux, rôles, utilisateurs exclus de certaines règles"
        )
        await interaction.response.send_message(embed=embed, view=AutomodView(self), ephemeral=True)

    @automod_group.command(name="supprimer", description="Supprimer une règle d'automod")
    @app_commands.describe(rule_id="ID de la règle à supprimer")
    @app_commands.checks.has_permissions(administrator=True)
    async def automod_supprimer(self, interaction: discord.Interaction, rule_id: int) -> None:
        if self.db.delete_automod_rule(rule_id):
            self.invalidate_cache(interaction.guild_id)
            await interaction.response.send_message("✅ Règle supprimée.", ephemeral=True)
        else:
            await interaction.response.send_message("❌ Règle introuvable.", ephemeral=True)

    @automod_group.command(name="exemption", description="Ajouter une exemption d'automod")
    @app_commands.describe(
        type="Type: channel, role, user",
        target_id="ID du salon, rôle ou utilisateur",
        rules="Règles concernées (all ou liste: invites,links...)"
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def automod_exemption(
        self,
        interaction: discord.Interaction,
        type: str,
        target_id: int,
        rules: str = "all"
    ) -> None:
        if type not in ("channel", "role", "user"):
            await interaction.response.send_message("❌ Type invalide : channel, role, user", ephemeral=True)
            return
        self.db.add_automod_exemption(interaction.guild_id, type, target_id, rules)
        self.invalidate_cache(interaction.guild_id)
        await interaction.response.send_message(f"✅ Exemption ajoutée pour {type} `{target_id}` ({rules}).", ephemeral=True)

    @automod_group.command(name="exemption-supprimer", description="Supprimer une exemption")
    @app_commands.describe(exemption_id="ID de l'exemption")
    @app_commands.checks.has_permissions(administrator=True)
    async def automod_exemption_supprimer(self, interaction: discord.Interaction, exemption_id: int) -> None:
        if self.db.remove_automod_exemption(exemption_id):
            self.invalidate_cache(interaction.guild_id)
            await interaction.response.send_message("✅ Exemption supprimée.", ephemeral=True)
        else:
            await interaction.response.send_message("❌ Exemption introuvable.", ephemeral=True)

    @automod_group.command(name="test", description="Tester l'automod sur un message")
    @app_commands.describe(message="Message à tester")
    @app_commands.checks.has_permissions(administrator=True)
    async def automod_test(self, interaction: discord.Interaction, message: str) -> None:
        results = await self._check_message_content(interaction.guild_id, interaction.user, interaction.channel, message)
        if not results:
            await interaction.response.send_message("✅ Aucune règle déclenchée.", ephemeral=True)
        else:
            embed = discord.Embed(title="🧪 Résultats du test", color=EMBED_COLOR_WARNING)
            for rule_type, action, reason in results:
                embed.add_field(name=f"Règle: {rule_type}", value=f"Action: {action}\nRaison: {reason}", inline=False)
            await interaction.response.send_message(embed=embed, ephemeral=True)

    # ──────────────────────────────────────────────────────────────────────────
    # Vérification du contenu (appelé depuis events.py)
    # ──────────────────────────────────────────────────────────────────────────

    async def check_message(self, message: discord.Message) -> bool:
        """Vérifie un message contre les règles d'automod. Retourne True si le message a été traité (supprimé/sanctionné)."""
        if message.author.bot or message.guild is None:
            return False

        # Ignorer si l'utilisateur a le permission manage_messages (modérateurs)
        if message.author.guild_permissions.manage_messages:
            return False

        results = await self._check_message_content(
            message.guild.id, message.author, message.channel, message.content
        )

        if not results:
            return False

        # Appliquer l'action la plus sévère
        # Priorité : kick > timeout > warn > delete > log
        action_priority = {"kick": 5, "timeout": 4, "warn": 3, "delete": 2, "log": 1}
        results.sort(key=lambda x: action_priority.get(x[1], 0), reverse=True)
        primary_action = results[0][1]

        # Supprimer le message si demandé par au moins une règle
        if any(a == "delete" for _, a, _ in results):
            try:
                await message.delete()
            except discord.HTTPException:
                pass

        # Appliquer l'action principale
        member = message.author
        reason_parts = [f"{r} ({a})" for r, a, _ in results]
        reason = f"Automod: {', '.join(reason_parts)}"

        try:
            if primary_action == "warn":
                case_id = self.db.add_warning(message.guild.id, member.id, self.bot.user.id, reason)
                case_id = self.db.create_mod_case(message.guild.id, "warn", member.id, self.bot.user.id, reason)
                try:
                    await member.send(f"⚠️ Avertissement automatique sur **{message.guild.name}** : {reason}")
                except discord.HTTPException:
                    pass
            elif primary_action == "timeout":
                await member.timeout(datetime.timedelta(minutes=10), reason=reason)
                self.db.create_mod_case(message.guild.id, "timeout", member.id, self.bot.user.id, reason, 600)
            elif primary_action == "kick":
                await member.kick(reason=reason)
                self.db.create_mod_case(message.guild.id, "kick", member.id, self.bot.user.id, reason)
            # "log" ne fait qu'enregistrer (déjà fait via _send_automod_log ci-dessous)
        except discord.Forbidden:
            logger.warning(f"Impossible d'appliquer l'action {primary_action} sur {member} (permissions)")
        except discord.HTTPException as e:
            logger.error(f"Erreur HTTP appliquant {primary_action}: {e}")

        # Log dans le salon d'automod
        await self._send_automod_log(message.guild, member, message.channel, results, message.content[:500])

        return True

    async def _check_message_content(
        self, guild_id: int, author: discord.Member, channel: discord.TextChannel, content: str
    ) -> list[tuple[str, str, str]]:
        """Vérifie le contenu contre toutes les règles actives. Retourne liste de (rule_type, action, reason)."""
        if not content:
            return []

        rules = self._get_rules(guild_id)
        if not rules:
            return []

        exemptions = self._get_exemptions(guild_id)
        triggered = []

        for rule in rules:
            if not rule["enabled"]:
                continue

            rule_type = rule["rule_type"]
            action = rule["action"]
            threshold = rule["threshold"]
            import json
            config = json.loads(rule["config"] or "{}")

            # Vérifier exemption
            if self._is_exempt(author, channel, rule_type, exemptions):
                continue

            # Exécuter la vérification spécifique
            reason = await self._check_rule(rule_type, content, author, channel, threshold, config)
            if reason:
                triggered.append((rule_type, action, reason))

        return triggered

    def _is_exempt(self, author: discord.Member, channel: discord.TextChannel, rule_type: str, exemptions: list) -> bool:
        for ex in exemptions:
            if ex["rule_types"] != "all" and rule_type not in ex["rule_types"].split(","):
                continue
            if ex["target_type"] == "user" and ex["target_id"] == author.id:
                return True
            if ex["target_type"] == "channel" and ex["target_id"] == channel.id:
                return True
            if ex["target_type"] == "role" and any(r.id == ex["target_id"] for r in author.roles):
                return True
        return False

    async def _check_rule(
        self, rule_type: str, content: str, author: discord.Member, channel: discord.TextChannel,
        threshold: int, config: dict
    ) -> Optional[str]:
        """Vérifie une règle spécifique. Retourne la raison si déclenchée, None sinon."""
        if rule_type == "invites":
            if INVITE_PATTERN.search(content):
                return "Invitation Discord détectée"
            return None

        if rule_type == "links":
            # Détecter tous les liens
            urls = re.findall(r"https?://\S+", content)
            for url in urls:
                if SUSPICIOUS_LINK_PATTERN.search(url):
                    return f"Lien suspect détecté: {url[:50]}"
            # Option: bloquer TOUS les liens si threshold > 0
            if threshold > 0 and len(urls) >= threshold:
                return f"Trop de liens ({len(urls)} >= {threshold})"
            return None

        if rule_type == "words":
            forbidden = config.get("words", [])
            if not isinstance(forbidden, list):
                return None
            content_lower = content.lower()
            for word in forbidden:
                if word.lower() in content_lower:
                    return f"Mot interdit détecté: {word}"
            return None

        if rule_type == "spam":
            # Le spam est géré dans events.py par _check_spam
            # Ici on pourrait ajouter une détection complémentaire
            return None

        if rule_type == "mentions":
            # Compter les mentions uniques (users + roles)
            mention_count = len(set(re.findall(r"<@!?(\d+)>", content))) + len(set(re.findall(r"<@&(\d+)>", content)))
            if mention_count >= (threshold or 5):
                return f"Mentions excessives: {mention_count} (seuil: {threshold or 5})"
            return None

        if rule_type == "caps":
            if len(content) < 10:  # Ignorer messages trop courts
                return None
            letters = [c for c in content if c.isalpha()]
            if not letters:
                return None
            upper = sum(1 for c in letters if c.isupper())
            pct = (upper / len(letters)) * 100
            if pct >= (threshold or 70):
                return f"Majuscules excessives: {pct:.0f}% (seuil: {threshold or 70}%)"
            return None

        if rule_type == "repeats":
            # Détection de caractères répétés
            for pattern in BYPASS_PATTERNS:
                if pattern.search(content):
                    return "Contournement détecté (caractères répétés/invisibles)"
            return None

        if rule_type == "bypass":
            for pattern in BYPASS_PATTERNS:
                if pattern.search(content):
                    return "Tentative de contournement (caractères invisibles/zwnj)"
            return None

        return None

    # ──────────────────────────────────────────────────────────────────────────
    # Logs et helpers UI
    # ──────────────────────────────────────────────────────────────────────────

    async def _send_automod_log(
        self, guild: discord.Guild, author: discord.Member, channel: discord.TextChannel,
        results: list[tuple[str, str, str]], content_preview: str
    ) -> None:
        log_channel_id = self.db.get_log_channel(guild.id, "automod")
        if not log_channel_id:
            return
        log_channel = guild.get_channel(log_channel_id)
        if not isinstance(log_channel, discord.TextChannel):
            return

        embed = discord.Embed(
            title="🛡️ Automod - Message intercepté",
            color=EMBED_COLOR_WARNING,
            timestamp=discord.utils.utcnow()
        )
        embed.add_field(name="Auteur", value=f"{author.mention} (`{author.id}`)", inline=True)
        embed.add_field(name="Salon", value=f"{channel.mention} (`{channel.id}`)", inline=True)
        embed.add_field(name="Règles déclenchées", value="\n".join(f"• **{r}** → `{a}` : {rsn}" for r, a, rsn in results), inline=False)
        embed.add_field(name="Contenu (aperçu)", value=content_preview or "*vide*", inline=False)
        embed.set_footer(text=f"ID: {author.id}")

        try:
            await log_channel.send(embed=embed)
        except discord.HTTPException:
            pass

    async def _show_rules(self, interaction: discord.Interaction) -> None:
        rules = self.db.get_automod_rules(interaction.guild_id)
        if not rules:
            await interaction.response.send_message("ℹ️ Aucune règle configurée.", ephemeral=True)
            return

        embed = discord.Embed(title="📋 Règles d'automodération", color=EMBED_COLOR)
        for rule in rules:
            import json
            config = json.loads(rule["config"] or "{}")
            config_str = json.dumps(config, ensure_ascii=False) if config else "—"
            embed.add_field(
                name=f"ID {rule['id']} • {rule['rule_type']} {'✅' if rule['enabled'] else '❌'}",
                value=f"Action: **{rule['action']}** | Seuil: **{rule['threshold']}**\nConfig: `{config_str[:200]}`",
                inline=False
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _show_exemptions(self, interaction: discord.Interaction) -> None:
        exemptions = self.db.get_automod_exemptions(interaction.guild_id)
        if not exemptions:
            await interaction.response.send_message("ℹ️ Aucune exemption.", ephemeral=True)
            return

        embed = discord.Embed(title="🛡️ Exemptions d'automodération", color=EMBED_COLOR)
        for ex in exemptions:
            target_str = ""
            if ex["target_type"] == "channel":
                ch = interaction.guild.get_channel(ex["target_id"])
                target_str = ch.mention if ch else f"ID:{ex['target_id']}"
            elif ex["target_type"] == "role":
                role = interaction.guild.get_role(ex["target_id"])
                target_str = role.mention if role else f"ID:{ex['target_id']}"
            elif ex["target_type"] == "user":
                member = interaction.guild.get_member(ex["target_id"])
                target_str = member.mention if member else f"ID:{ex['target_id']}"
            embed.add_field(
                name=f"ID {ex['id']} • {ex['target_type']}",
                value=f"Cible: {target_str}\nRègles: `{ex['rule_types']}`",
                inline=True
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Automod(bot))
