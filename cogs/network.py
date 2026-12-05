"""Cog réseau inter-serveur : les serveurs se lient via un code d'invitation.

Les messages inter-serveurs (/gmsg, /gannounce) ne circulent qu'entre
serveurs membres du même réseau.
"""
from __future__ import annotations

import secrets

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

NETWORK_KEY = "network_code"


class Network(commands.Cog):
    """Réseau inter-serveur."""

    # Groupe unique pour rester sous la limite de 100 commandes slash.
    network_group = app_commands.Group(
        name="network",
        description="Réseau inter-serveur : créer, rejoindre, quitter, lister",
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── Helpers ──────────────────────────────────────────────────────────
    def _sync(self) -> None:
        """Vide le cache en base avant une lecture cross-serveur."""
        try:
            self.bot.db.flush()
        except Exception:
            pass

    def _get_network_code(self, guild_id: int) -> str | None:
        """Retourne le code réseau d'un serveur."""
        self._sync()
        row = self.bot.db._conn.execute(
            "SELECT value FROM guild_config WHERE guild_id = ? AND key = ?",
            (guild_id, NETWORK_KEY),
        ).fetchone()
        return row["value"] if row else None

    def _is_code_taken(self, code: str) -> bool:
        """Vérifie si un code est déjà utilisé par un serveur (tous serveurs)."""
        self._sync()
        row = self.bot.db._conn.execute(
            "SELECT 1 FROM guild_config WHERE key = ? AND value = ?",
            (NETWORK_KEY, code),
        ).fetchone()
        return row is not None

    def _list_network_guilds(self, code: str) -> list[int]:
        """Liste tous les serveurs ayant ce code réseau."""
        self._sync()
        rows = self.bot.db._conn.execute(
            "SELECT guild_id FROM guild_config WHERE key = ? AND value = ?",
            (NETWORK_KEY, code),
        ).fetchall()
        return [r["guild_id"] for r in rows]

    # ── /network create : créer un réseau ───────────────────────────────
    @network_group.command(name="create", description="Créer un réseau inter-serveur")
    @app_commands.checks.has_permissions(administrator=True)
    async def network_create(self, interaction: discord.Interaction) -> None:
        db = self.bot.db
        gid = interaction.guild_id
        existing = self._get_network_code(gid)
        if existing:
            await interaction.response.send_message(
                f"ℹ️ Ce serveur est déjà dans le réseau `{existing}`.\n"
                "Utilisez `/network leave` pour le quitter d'abord.", ephemeral=True
            )
            return
        # Génère un code unique
        for _ in range(10):
            code = secrets.token_hex(4).upper()
            if not self._is_code_taken(code):
                break
        else:
            await interaction.response.send_message(
                "❌ Impossible de générer un code unique. Réessayez.", ephemeral=True
            )
            return
        db.set_config(gid, NETWORK_KEY, code)
        embed = discord.Embed(
            title="🌐 Réseau créé",
            description=(
                f"Code de votre réseau : **`{code}`**\n\n"
                "Partagez ce code avec les administrateurs d'autres serveurs.\n"
                "Ils devront utiliser `/network join` pour rejoindre votre réseau."
            ),
            color=EMBED_COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── /network join : rejoindre un réseau ─────────────────────────────
    @network_group.command(name="join", description="Rejoindre un réseau inter-serveur")
    @app_commands.describe(code="Code du réseau (ex : A1B2C3D4)")
    @app_commands.checks.has_permissions(administrator=True)
    async def network_join(self, interaction: discord.Interaction, code: str) -> None:
        db = self.bot.db
        gid = interaction.guild_id
        code = code.strip().upper()
        if not code:
            await interaction.response.send_message("❌ Code invalide.", ephemeral=True)
            return
        existing = self._get_network_code(gid)
        if existing:
            await interaction.response.send_message(
                f"ℹ️ Ce serveur est déjà dans le réseau `{existing}`.\n"
                "Utilisez `/network leave` pour le quitter d'abord.", ephemeral=True
            )
            return
        # Vérifie que le code existe bien (cherché sur TOUS les serveurs)
        if not self._is_code_taken(code):
            await interaction.response.send_message(
                "❌ Code de réseau introuvable. Vérifiez le code auprès de l'administrateur.",
                ephemeral=True
            )
            return
        db.set_config(gid, NETWORK_KEY, code)
        embed = discord.Embed(
            title="🌐 Réseau rejoint",
            description=(
                f"Votre serveur a rejoint le réseau **`{code}`**.\n"
                "Les messages inter-serveurs sont maintenant possibles."
            ),
            color=EMBED_COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── /network leave : quitter le réseau ──────────────────────────────
    @network_group.command(name="leave", description="Quitter le réseau inter-serveur")
    @app_commands.checks.has_permissions(administrator=True)
    async def network_leave(self, interaction: discord.Interaction) -> None:
        db = self.bot.db
        gid = interaction.guild_id
        code = self._get_network_code(gid)
        if not code:
            await interaction.response.send_message("ℹ️ Ce serveur n'est dans aucun réseau.", ephemeral=True)
            return
        db.delete_config(gid, NETWORK_KEY)
        await interaction.response.send_message(f"✅ Serveur retiré du réseau `{code}`.", ephemeral=True)

    # ── /network list : lister les serveurs du réseau ───────────────────
    @network_group.command(name="list", description="Liste des serveurs de votre réseau")
    async def network_list(self, interaction: discord.Interaction) -> None:
        gid = interaction.guild_id
        code = self._get_network_code(gid)
        if not code:
            await interaction.response.send_message(
                "ℹ️ Ce serveur n'est dans aucun réseau.\n"
                "Utilisez `/network create` pour en créer un ou `/network join` pour en rejoindre un.",
                ephemeral=True
            )
            return
        guild_ids = self._list_network_guilds(code)
        embed = discord.Embed(
            title=f"🌐 Réseau {code}",
            description=f"**{len(guild_ids)}** serveur(s) dans le réseau :",
            color=EMBED_COLOR,
        )
        for g_id in guild_ids:
            guild = self.bot.get_guild(g_id)
            name = guild.name if guild else f"Serveur {g_id}"
            embed.add_field(name=name, value=f"`{g_id}`", inline=False)
        await interaction.response.send_message(embed=embed)

    # ── /network info : infos sur le réseau ─────────────────────────────
    @network_group.command(name="info", description="Informations sur votre réseau")
    async def network_info(self, interaction: discord.Interaction) -> None:
        gid = interaction.guild_id
        code = self._get_network_code(gid)
        if not code:
            await interaction.response.send_message("ℹ️ Ce serveur n'est dans aucun réseau.", ephemeral=True)
            return
        channel_id = self.bot.db.get_config(gid, "global_channel")
        channel_mention = f"<#{int(channel_id)}>" if channel_id and channel_id.isdigit() else "❌ non configuré"
        embed = discord.Embed(
            title="🌐 Informations réseau",
            description=(
                f"**Code :** `{code}`\n"
                f"**Salon inter-serveur :** {channel_mention}\n\n"
                "Commandes disponibles :\n"
                "• `/gmsg serveur_id message` — message à un serveur du réseau\n"
                "• `/gannounce message` — annonce sur tout le réseau (propriétaire du bot)\n"
                "• `/gconfig salon` — changer le salon de réception"
            ),
            color=EMBED_COLOR,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Network(bot))
