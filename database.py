"""Couche d'accès SQLite optimisée : cache en mémoire + écriture différée.

Les lectures de config et d'XP passent par un cache (instantané, non bloquant).
Les écritures marquent les entrées « dirty » et sont vidées en base par un
tâche de fond périodique — la boucle d'événements n'est jamais bloquée.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional
import discord

from config import DATABASE_PATH

_FLUSH_INTERVAL = 5.0  # secondes entre deux écritures différées


class Database:
    """Gestionnaire de base de données avec cache mémoire."""

    def __init__(self, path: str = DATABASE_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_tables()
        self._cleanup_ai_history_once()

        # Cache config : {(guild_id, key): value}
        self._config_cache: dict[tuple[int, str], str] = {}
        self._config_dirty: set[tuple[int, str]] = set()

        # Cache XP : {(guild_id, user_id): {"xp": int, "last_msg_at": float}}
        self._xp_cache: dict[tuple[int, int], dict[str, Any]] = {}
        self._xp_dirty: set[tuple[int, int]] = set()

        # Pré-remplit le cache config
        for row in self._conn.execute("SELECT guild_id, key, value FROM guild_config"):
            self._config_cache[(row["guild_id"], row["key"])] = row["value"]

        # Tâche de fond pour l'écriture différée
        self._flush_timer = threading.Timer(_FLUSH_INTERVAL, self._flush_loop)
        self._flush_timer.daemon = True
        self._flush_timer.start()

    def _init_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS guild_config (
                guild_id INTEGER NOT NULL,
                key      TEXT    NOT NULL,
                value    TEXT,
                PRIMARY KEY (guild_id, key)
            );
            CREATE TABLE IF NOT EXISTS advent_calendar (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                year        INTEGER NOT NULL,
                day         INTEGER NOT NULL,
                reward_text TEXT    NOT NULL,
                opened_at   REAL    NOT NULL,
                PRIMARY KEY (guild_id, user_id, year, day)
            );
            CREATE TABLE IF NOT EXISTS warnings (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id     INTEGER NOT NULL,
                user_id      INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                reason       TEXT    NOT NULL,
                created_at   REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS xp (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                xp          INTEGER NOT NULL DEFAULT 0,
                level       INTEGER NOT NULL DEFAULT 0,
                last_msg_at REAL    NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS voice_xp (
                guild_id       INTEGER NOT NULL,
                user_id        INTEGER NOT NULL,
                last_award_at  REAL    NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS hourly_activity (
                guild_id     INTEGER NOT NULL,
                user_id      INTEGER NOT NULL,
                hour_bucket  INTEGER NOT NULL,
                messages     INTEGER NOT NULL DEFAULT 0,
                game_seconds INTEGER NOT NULL DEFAULT 0,
                games        TEXT    NOT NULL DEFAULT '[]',
                PRIMARY KEY (guild_id, user_id, hour_bucket)
            );
            CREATE TABLE IF NOT EXISTS quests (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id     INTEGER NOT NULL,
                user_id      INTEGER NOT NULL,
                title        TEXT    NOT NULL,
                description  TEXT    NOT NULL,
                xp_reward    INTEGER NOT NULL DEFAULT 100,
                role_id      INTEGER,
                status       TEXT    NOT NULL DEFAULT 'assigned',
                assigned_by  INTEGER NOT NULL,
                created_at   REAL    NOT NULL,
                completed_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_quests_member
                ON quests(guild_id, user_id, status);
            CREATE TABLE IF NOT EXISTS badges (
                guild_id   INTEGER NOT NULL,
                user_id    INTEGER NOT NULL,
                badge_id   TEXT    NOT NULL,
                earned_at  REAL    NOT NULL,
                PRIMARY KEY (guild_id, user_id, badge_id)
            );
            CREATE TABLE IF NOT EXISTS tickets (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL UNIQUE,
                user_id     INTEGER NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'open',
                created_at  REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS giveaways (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                message_id  INTEGER NOT NULL UNIQUE,
                prize       TEXT    NOT NULL,
                winners     INTEGER NOT NULL,
                end_at      REAL    NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'active',
                host_id     INTEGER NOT NULL,
                participants TEXT    NOT NULL DEFAULT '',
                winner_ids  TEXT    NOT NULL DEFAULT '',
                created_at  REAL    NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS reminders (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                message     TEXT    NOT NULL,
                end_at      REAL    NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS recurring_reminders (
                guild_id        INTEGER PRIMARY KEY,
                channel_id      INTEGER NOT NULL,
                message         TEXT    NOT NULL,
                interval_minutes INTEGER NOT NULL,
                next_at         REAL    NOT NULL,
                enabled         INTEGER NOT NULL DEFAULT 1,
                created_by      INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS suggestions (
                message_id  INTEGER PRIMARY KEY,
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                content     TEXT    NOT NULL,
                upvotes     INTEGER NOT NULL DEFAULT 0,
                downvotes   INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS polls (
                message_id  INTEGER PRIMARY KEY,
                guild_id    INTEGER NOT NULL,
                question    TEXT    NOT NULL,
                choices     TEXT    NOT NULL,
                votes       TEXT    NOT NULL DEFAULT '{}',
                status      TEXT    NOT NULL DEFAULT 'active'
            );
            CREATE TABLE IF NOT EXISTS meme_templates (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                name        TEXT    NOT NULL,
                prompt      TEXT    NOT NULL,
                image_url   TEXT,
                created_by  INTEGER NOT NULL,
                created_at  REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversation_history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                role        TEXT    NOT NULL,  -- 'user', 'assistant', or 'system' (for summaries)
                content     TEXT    NOT NULL,
                created_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_conv_history ON conversation_history(guild_id, channel_id, user_id);
            
            -- Automod rules per guild
            CREATE TABLE IF NOT EXISTS automod_rules (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                rule_type   TEXT    NOT NULL,  -- 'invites', 'links', 'words', 'spam', 'mentions', 'caps', 'repeats'
                enabled     INTEGER NOT NULL DEFAULT 1,
                action      TEXT    NOT NULL DEFAULT 'warn',  -- 'delete', 'warn', 'timeout', 'kick', 'log'
                threshold   INTEGER NOT NULL DEFAULT 0,       -- e.g., max mentions, max caps %
                config      TEXT    NOT NULL DEFAULT '{}',    -- JSON config for rule-specific settings
                created_at  REAL    NOT NULL,
                updated_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_automod_guild ON automod_rules(guild_id);
            
            -- Automod exemptions (channels, roles, users)
            CREATE TABLE IF NOT EXISTS automod_exemptions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                target_type TEXT    NOT NULL,  -- 'channel', 'role', 'user'
                target_id   INTEGER NOT NULL,
                rule_types  TEXT    NOT NULL DEFAULT 'all',  -- comma-separated or 'all'
                created_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_automod_exempt_guild ON automod_exemptions(guild_id);
            
            -- Moderation cases (unified log of all sanctions)
            CREATE TABLE IF NOT EXISTS mod_cases (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                case_type   TEXT    NOT NULL,  -- 'warn', 'timeout', 'ban', 'kick', 'softban', 'unban', 'unwarn', 'untimeout'
                user_id     INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                reason      TEXT    NOT NULL,
                duration    INTEGER DEFAULT 0,  -- seconds for temporary sanctions
                expires_at  REAL    DEFAULT 0,  -- timestamp when temp sanction expires
                active      INTEGER NOT NULL DEFAULT 1,
                created_at  REAL    NOT NULL,
                updated_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_mod_cases_guild ON mod_cases(guild_id);
            CREATE INDEX IF NOT EXISTS idx_mod_cases_user ON mod_cases(guild_id, user_id);
            CREATE INDEX IF NOT EXISTS idx_mod_cases_active ON mod_cases(guild_id, active);
            
            -- Ban records (for unban command)
            CREATE TABLE IF NOT EXISTS bans (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                reason      TEXT    NOT NULL,
                created_at  REAL    NOT NULL,
                expires_at  REAL    DEFAULT 0,  -- 0 = permanent
                active      INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS idx_bans_guild ON bans(guild_id);
            CREATE INDEX IF NOT EXISTS idx_bans_user ON bans(guild_id, user_id);
            
            -- Audit log events (for /audit command)
            CREATE TABLE IF NOT EXISTS audit_logs (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                event_type  TEXT    NOT NULL,  -- 'member_join', 'member_leave', 'message_delete', 'message_edit', 'role_create', 'role_delete', 'channel_create', 'channel_delete', 'ban_add', 'ban_remove', 'member_update', 'guild_update'
                target_id   INTEGER,
                actor_id    INTEGER,
                details     TEXT    NOT NULL DEFAULT '{}',  -- JSON
                created_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_audit_guild ON audit_logs(guild_id);
            CREATE INDEX IF NOT EXISTS idx_audit_type ON audit_logs(guild_id, event_type);
            CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_logs(guild_id, target_id);
            
            -- Reports (for /report command)
            CREATE TABLE IF NOT EXISTS reports (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                reporter_id INTEGER NOT NULL,
                reported_id INTEGER,
                message_id  INTEGER,
                channel_id  INTEGER,
                reason      TEXT    NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'open',  -- 'open', 'investigating', 'resolved', 'rejected'
                assigned_to INTEGER,
                notes       TEXT    DEFAULT '',  -- internal staff notes
                created_at  REAL    NOT NULL,
                updated_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reports_guild ON reports(guild_id);
            CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(guild_id, status);
            
            -- Anti-raid configuration
            CREATE TABLE IF NOT EXISTS antiraid_config (
                guild_id    INTEGER PRIMARY KEY,
                enabled     INTEGER NOT NULL DEFAULT 0,
                join_threshold INTEGER NOT NULL DEFAULT 10,  -- joins per minute
                join_window INTEGER NOT NULL DEFAULT 60,     -- seconds
                action      TEXT    NOT NULL DEFAULT 'lockdown',  -- 'lockdown', 'verify', 'kick_new'
                account_age INTEGER NOT NULL DEFAULT 7,        -- days
                alert_channel INTEGER,
                created_at  REAL    NOT NULL,
                updated_at  REAL    NOT NULL
            );
            
            -- Progressive warning thresholds
            CREATE TABLE IF NOT EXISTS warning_thresholds (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                threshold   INTEGER NOT NULL,  -- number of warnings
                action      TEXT    NOT NULL,  -- 'notify', 'timeout', 'kick', 'ban', 'review'
                duration    INTEGER DEFAULT 0,  -- for timeout: seconds
                created_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_warn_thresholds_guild ON warning_thresholds(guild_id);
            
            -- Log channel configuration (per event type)
            CREATE TABLE IF NOT EXISTS log_channels (
                guild_id    INTEGER NOT NULL,
                event_type  TEXT    NOT NULL,  -- 'mod', 'message', 'member', 'voice', 'server', 'automod', 'antiraid', 'report'
                channel_id  INTEGER NOT NULL,
                enabled     INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (guild_id, event_type)
            );
            
            -- Auto-reactions (réactions automatiques aux messages)
            CREATE TABLE IF NOT EXISTS auto_reactions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                trigger_type TEXT    NOT NULL,  -- 'keyword', 'user', 'channel', 'regex', 'contains'
                trigger_value TEXT   NOT NULL,  -- mot-clé, user_id, channel_id, pattern regex
                reaction    TEXT    NOT NULL,   -- emoji Unicode ou custom <:name:id>
                enabled     INTEGER NOT NULL DEFAULT 1,
                created_at  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_auto_reactions_guild ON auto_reactions(guild_id);
            
            -- Advanced Ticket System
            CREATE TABLE IF NOT EXISTS ticket_categories (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                name            TEXT    NOT NULL,
                description     TEXT    DEFAULT '',
                emoji           TEXT    DEFAULT '🎫',
                category_id     INTEGER,  -- Discord category channel for ticket channels
                staff_roles     TEXT    DEFAULT '',  -- comma-separated role IDs
                questions       TEXT    DEFAULT '[]',  -- JSON array of questions
                welcome_message TEXT    DEFAULT '',
                priority        TEXT    DEFAULT 'normal',  -- low, normal, high, urgent
                max_per_user    INTEGER DEFAULT 1,
                enabled         INTEGER NOT NULL DEFAULT 1,
                created_at      REAL    NOT NULL,
                updated_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ticket_categories_guild ON ticket_categories(guild_id);
            
            CREATE TABLE IF NOT EXISTS tickets (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                channel_id      INTEGER NOT NULL UNIQUE,
                user_id         INTEGER NOT NULL,
                category_id     INTEGER,  -- reference to ticket_categories
                subject         TEXT    DEFAULT '',  -- ticket subject/title
                reason          TEXT    DEFAULT '',  -- initial reason
                answers         TEXT    DEFAULT '[]',  -- JSON array of form answers
                status          TEXT    NOT NULL DEFAULT 'open',  -- open, claimed, pending_staff, pending_user, in_progress, resolved, refused, closed, archived
                priority        TEXT    NOT NULL DEFAULT 'normal',  -- low, normal, high, urgent
                claimed_by      INTEGER,  -- staff member who claimed
                participants    TEXT    DEFAULT '[]',  -- JSON array of additional participant user IDs
                created_at      REAL    NOT NULL,
                updated_at      REAL    NOT NULL,
                closed_at       REAL,
                closed_by       INTEGER,
                close_reason    TEXT    DEFAULT '',
                transcript_id   INTEGER,
                FOREIGN KEY (category_id) REFERENCES ticket_categories(id)
            );
            CREATE INDEX IF NOT EXISTS idx_tickets_guild ON tickets(guild_id);
            CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets(guild_id, user_id);
            CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(guild_id, status);
            CREATE INDEX IF NOT EXISTS idx_tickets_channel ON tickets(channel_id);
            
            CREATE TABLE IF NOT EXISTS ticket_messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id       INTEGER NOT NULL,
                message_id      INTEGER NOT NULL,
                user_id         INTEGER NOT NULL,
                content         TEXT    NOT NULL,
                attachments     TEXT    DEFAULT '[]',  -- JSON array of attachment URLs
                created_at      REAL    NOT NULL,
                edited_at       REAL,
                deleted         INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (ticket_id) REFERENCES tickets(id)
            );
            CREATE INDEX IF NOT EXISTS idx_ticket_messages_ticket ON ticket_messages(ticket_id);
            
            CREATE TABLE IF NOT EXISTS ticket_transcripts (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                ticket_id       INTEGER NOT NULL,
                channel_id      INTEGER NOT NULL,
                user_id         INTEGER NOT NULL,
                category_id     INTEGER,
                subject         TEXT    DEFAULT '',
                priority        TEXT    NOT NULL DEFAULT 'normal',
                status          TEXT    NOT NULL,
                claimed_by      INTEGER,
                participants    TEXT    DEFAULT '[]',
                messages        TEXT    NOT NULL,  -- JSON array of messages
                created_at      REAL    NOT NULL,
                closed_at       REAL,
                closed_by       INTEGER,
                close_reason    TEXT    DEFAULT '',
                format          TEXT    NOT NULL DEFAULT 'html',  -- html, txt
                FOREIGN KEY (ticket_id) REFERENCES tickets(id)
            );
            CREATE INDEX IF NOT EXISTS idx_ticket_transcripts_guild ON ticket_transcripts(guild_id);
            CREATE INDEX IF NOT EXISTS idx_ticket_transcripts_ticket ON ticket_transcripts(ticket_id);
            
            CREATE TABLE IF NOT EXISTS ticket_logs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                ticket_id       INTEGER NOT NULL,
                action          TEXT    NOT NULL,  -- created, claimed, unclaimed, status_changed, priority_changed, participant_added, participant_removed, closed, reopened, archived, transcript_generated
                actor_id        INTEGER NOT NULL,
                details         TEXT    DEFAULT '{}',  -- JSON
                created_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ticket_logs_guild ON ticket_logs(guild_id);
            CREATE INDEX IF NOT EXISTS idx_ticket_logs_ticket ON ticket_logs(ticket_id);
            
            CREATE TABLE IF NOT EXISTS ticket_blacklist (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                user_id         INTEGER NOT NULL,
                reason          TEXT    DEFAULT '',
                added_by        INTEGER NOT NULL,
                created_at      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ticket_blacklist_guild ON ticket_blacklist(guild_id);
            CREATE INDEX IF NOT EXISTS idx_ticket_blacklist_user ON ticket_blacklist(guild_id, user_id);
            
            CREATE TABLE IF NOT EXISTS bump_data (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL UNIQUE,
                channel_id      INTEGER NOT NULL,
                last_bump       REAL    NOT NULL DEFAULT 0,
                bump_count      INTEGER NOT NULL DEFAULT 0,
                invite_url      TEXT,
                description     TEXT,
                created_at      REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bumper_stats (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                bump_count  INTEGER NOT NULL DEFAULT 0,
                last_bump   REAL NOT NULL,
                PRIMARY KEY (guild_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS bump_reminders (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                channel_id      INTEGER NOT NULL,
                enabled         INTEGER NOT NULL DEFAULT 1,
                last_reminder   REAL    NOT NULL DEFAULT 0,
                last_notice     REAL    NOT NULL DEFAULT 0,
                last_call       REAL    NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS welcome_role_panels (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                message_id  INTEGER NOT NULL UNIQUE,
                title       TEXT    NOT NULL DEFAULT '',
                description TEXT    NOT NULL DEFAULT '',
                mode        TEXT    NOT NULL DEFAULT 'button',
                created_by  INTEGER NOT NULL,
                created_at  REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS welcome_role_panel_items (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                panel_id    INTEGER NOT NULL,
                role_id     INTEGER NOT NULL,
                label       TEXT    NOT NULL,
                emoji       TEXT    NOT NULL DEFAULT '',
                style       TEXT    NOT NULL DEFAULT 'secondary',
                position    INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY(panel_id) REFERENCES welcome_role_panels(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_welcome_role_panels_guild ON welcome_role_panels(guild_id);
            CREATE INDEX IF NOT EXISTS idx_welcome_role_panel_items_panel ON welcome_role_panel_items(panel_id);
            CREATE TABLE IF NOT EXISTS welcome_pending (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                joined_at   REAL    NOT NULL,
                answers     TEXT    NOT NULL DEFAULT '[]',
                step        INTEGER NOT NULL DEFAULT 0,
                status      TEXT    NOT NULL DEFAULT 'pending',
                channel_id  INTEGER,
                message_id  INTEGER,
                PRIMARY KEY (guild_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_welcome_pending_status ON welcome_pending(guild_id, status);
            CREATE TABLE IF NOT EXISTS image_usage (
                user_id     INTEGER NOT NULL,
                day         TEXT    NOT NULL,
                count       INTEGER NOT NULL DEFAULT 0,
                last_used_at REAL   NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, day)
            );
            -- Lore collectif : faits proposés par les membres, votés puis mémorisés
            CREATE TABLE IF NOT EXISTS lore_entries (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                author_id   INTEGER NOT NULL,
                content     TEXT    NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'proposed',  -- proposed, canon, rejected
                message_id  INTEGER,
                channel_id  INTEGER,
                created_at  REAL    NOT NULL,
                decided_at  REAL
            );
            CREATE INDEX IF NOT EXISTS idx_lore_entries_guild
                ON lore_entries(guild_id, status);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_lore_entries_message
                ON lore_entries(message_id) WHERE message_id IS NOT NULL;
            CREATE TABLE IF NOT EXISTS lore_votes (
                entry_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                value       INTEGER NOT NULL,  -- +1 (pour) ou -1 (contre)
                created_at  REAL    NOT NULL,
                PRIMARY KEY (entry_id, user_id),
                FOREIGN KEY(entry_id) REFERENCES lore_entries(id) ON DELETE CASCADE
            );
            -- Capsules temporelles : messages scellés jusqu'à une date
            CREATE TABLE IF NOT EXISTS time_capsules (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                content     TEXT    NOT NULL,
                open_at     REAL    NOT NULL,
                created_at  REAL    NOT NULL,
                opened      INTEGER NOT NULL DEFAULT 0,
                opened_at   REAL
            );
            CREATE INDEX IF NOT EXISTS idx_capsules_due
                ON time_capsules(opened, open_at);
            -- Procès communautaires : litiges drôles jugés par réactions
            CREATE TABLE IF NOT EXISTS trials (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                case_text   TEXT    NOT NULL,
                accused     TEXT    NOT NULL DEFAULT '',
                message_id  INTEGER,
                status      TEXT    NOT NULL DEFAULT 'open',  -- open, judged
                verdict     TEXT    NOT NULL DEFAULT '',
                guilty      INTEGER,
                created_by  INTEGER,
                created_at  REAL    NOT NULL,
                decided_at  REAL
            );
            CREATE INDEX IF NOT EXISTS idx_trials_guild
                ON trials(guild_id, status);
            -- Profils IA personnalisés (réponse via webhook + prompt système dédié)
            CREATE TABLE IF NOT EXISTS ai_profiles (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id      INTEGER NOT NULL,
                name          TEXT    NOT NULL,
                system_prompt TEXT    NOT NULL,
                trigger_type  TEXT    NOT NULL DEFAULT 'prefix', -- 'prefix', 'mention', 'channel'
                trigger_value TEXT    NOT NULL DEFAULT '',
                use_webhook   INTEGER NOT NULL DEFAULT 1,
                avatar_url    TEXT    NOT NULL DEFAULT '',
                created_by    INTEGER NOT NULL,
                created_at    REAL    NOT NULL,
                UNIQUE(guild_id, name)
            );
            CREATE INDEX IF NOT EXISTS idx_ai_profiles_guild
                ON ai_profiles(guild_id);
            """
        )
        # Migration : colonnes historiques de pré-notification (conservées pour compatibilité)
        reminder_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(bump_reminders)")
        }
        if "last_notice" not in reminder_columns:
            self._conn.execute(
                "ALTER TABLE bump_reminders ADD COLUMN last_notice REAL NOT NULL DEFAULT 0"
            )
        if "last_call" not in reminder_columns:
            self._conn.execute(
                "ALTER TABLE bump_reminders ADD COLUMN last_call REAL NOT NULL DEFAULT 0"
            )
        self._conn.execute(
            "DELETE FROM bump_reminders WHERE id NOT IN "
            "(SELECT MAX(id) FROM bump_reminders GROUP BY guild_id)"
        )
        self._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_bump_reminders_guild "
            "ON bump_reminders(guild_id)"
        )
        # Migration : informations complémentaires sur les giveaways
        giveaway_columns = {
            row[1] for row in self._conn.execute("PRAGMA table_info(giveaways)")
        }
        if "winner_ids" not in giveaway_columns:
            self._conn.execute(
                "ALTER TABLE giveaways ADD COLUMN winner_ids TEXT NOT NULL DEFAULT ''"
            )
        if "created_at" not in giveaway_columns:
            self._conn.execute(
                "ALTER TABLE giveaways ADD COLUMN created_at REAL NOT NULL DEFAULT 0"
            )
        self._conn.commit()

    def close(self) -> None:
        self._flush_timer.cancel()
        self.flush()
        self._conn.close()

    # ── Écriture différée ────────────────────────────────────────────────
    def _flush_loop(self) -> None:
        while True:
            time.sleep(_FLUSH_INTERVAL)
            try:
                self.flush()
            except Exception:
                pass

    def flush(self) -> None:
        """Écrit en base toutes les entrées marquées « dirty »."""
        with self._lock:
            rows: list[tuple] = []
            if self._config_dirty:
                rows = [
                    (gid, key, self._config_cache[(gid, key)])
                    for gid, key in self._config_dirty
                    if (gid, key) in self._config_cache
                ]
                self._conn.executemany(
                    "INSERT INTO guild_config (guild_id, key, value) VALUES (?, ?, ?) "
                    "ON CONFLICT(guild_id, key) DO UPDATE SET value = excluded.value",
                    rows,
                )
                self._config_dirty.clear()
            if self._xp_dirty:
                rows = [
                    (
                        gid,
                        uid,
                        self._xp_cache[(gid, uid)]["xp"],
                        self._xp_cache[(gid, uid)].get("level", 0),
                        self._xp_cache[(gid, uid)]["last_msg_at"],
                    )
                    for gid, uid in self._xp_dirty
                    if (gid, uid) in self._xp_cache
                ]
                self._conn.executemany(
                    "INSERT INTO xp (guild_id, user_id, xp, level, last_msg_at) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(guild_id, user_id) DO UPDATE SET "
                    "xp = excluded.xp, level = excluded.level, last_msg_at = excluded.last_msg_at",
                    rows,
                )
                self._xp_dirty.clear()
            if rows:
                self._conn.commit()

    # ── Config (cache) ───────────────────────────────────────────────────
    def get_config(self, guild_id: int, key: str, default: Any = None) -> Any:
        """Lecture instantanée depuis le cache."""
        return self._config_cache.get((guild_id, key), default)

    def set_config(self, guild_id: int, key: str, value: Any) -> None:
        """Écriture en cache + marquage pour écriture différée."""
        self._config_cache[(guild_id, key)] = value
        self._config_dirty.add((guild_id, key))

    def set_config_immediate(self, guild_id: int, key: str, value: Any) -> None:
        """Persist a configuration value before returning, for settings that must survive an immediate restart."""
        stored_value = str(value)
        with self._lock:
            self._conn.execute(
                "INSERT INTO guild_config (guild_id, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(guild_id, key) DO UPDATE SET value = excluded.value",
                (guild_id, key, stored_value),
            )
            self._conn.commit()
            self._config_cache[(guild_id, key)] = stored_value
            self._config_dirty.discard((guild_id, key))

    def delete_config(self, guild_id: int, key: str) -> None:
        self._config_cache.pop((guild_id, key), None)
        with self._lock:
            self._conn.execute(
                "DELETE FROM guild_config WHERE guild_id = ? AND key = ?", (guild_id, key)
            )
            self._conn.commit()

    # ── XP / Niveaux (cache) ─────────────────────────────────────────────
    def _xp_entry(self, guild_id: int, user_id: int) -> dict[str, Any]:
        entry = self._xp_cache.get((guild_id, user_id))
        if entry is None:
            row = self._conn.execute(
                "SELECT xp, level, last_msg_at FROM xp WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            entry = {
                "xp": row["xp"] if row else 0,
                "level": row["level"] if row else 0,
                "last_msg_at": row["last_msg_at"] if row else 0.0,
            }
            self._xp_cache[(guild_id, user_id)] = entry
        return entry

    def get_last_msg(self, guild_id: int, user_id: int) -> float:
        return float(self._xp_entry(guild_id, user_id)["last_msg_at"])

    def set_last_msg(self, guild_id: int, user_id: int, ts: float) -> None:
        self._xp_entry(guild_id, user_id)["last_msg_at"] = ts
        self._xp_dirty.add((guild_id, user_id))

    def get_total_xp(self, guild_id: int, user_id: int) -> int:
        return int(self._xp_entry(guild_id, user_id)["xp"])

    def add_xp(self, guild_id: int, user_id: int, amount: int) -> None:
        entry = self._xp_entry(guild_id, user_id)
        entry["xp"] += amount
        self._xp_dirty.add((guild_id, user_id))

    def get_level(self, guild_id: int, user_id: int) -> int:
        return int(self._xp_entry(guild_id, user_id)["level"])

    def set_level(self, guild_id: int, user_id: int, level: int) -> None:
        self._xp_entry(guild_id, user_id)["level"] = level
        self._xp_dirty.add((guild_id, user_id))

    def mark_voice_xp_activity(self, guild_id: int, user_id: int, timestamp: float) -> None:
        """Démarre ou redémarre le délai d'XP vocal pour un membre."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO voice_xp (guild_id, user_id, last_award_at) VALUES (?, ?, ?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET last_award_at = excluded.last_award_at",
                (guild_id, user_id, timestamp),
            )
            self._conn.commit()

    def ensure_voice_xp_activity(self, guild_id: int, user_id: int, timestamp: float) -> None:
        """Initialise le suivi vocal après un redémarrage sans écraser un suivi existant."""
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO voice_xp (guild_id, user_id, last_award_at) VALUES (?, ?, ?)",
                (guild_id, user_id, timestamp),
            )
            self._conn.commit()

    def claim_voice_xp(
        self, guild_id: int, user_id: int, timestamp: float, cooldown: float = 60.0
    ) -> bool:
        """Réserve un gain vocal si le délai est écoulé; sûr entre plusieurs événements."""
        with self._lock:
            row = self._conn.execute(
                "SELECT last_award_at FROM voice_xp WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO voice_xp (guild_id, user_id, last_award_at) VALUES (?, ?, ?)",
                    (guild_id, user_id, timestamp),
                )
                self._conn.commit()
                return False
            if timestamp - float(row["last_award_at"]) < cooldown:
                return False
            self._conn.execute(
                "UPDATE voice_xp SET last_award_at = ? WHERE guild_id = ? AND user_id = ?",
                (timestamp, guild_id, user_id),
            )
            self._conn.commit()
            return True

    # ── Classement horaire (messages + jeu) ──────────────────────────────
    @staticmethod
    def hour_bucket(timestamp: float | None = None) -> int:
        """Début de l'heure UTC contenant `timestamp`, en secondes epoch."""
        return int((time.time() if timestamp is None else timestamp) // 3600) * 3600

    def record_hourly_message(
        self, guild_id: int, user_id: int, timestamp: float | None = None
    ) -> None:
        bucket = self.hour_bucket(timestamp)
        with self._lock:
            self._conn.execute(
                "INSERT INTO hourly_activity (guild_id, user_id, hour_bucket, messages) "
                "VALUES (?, ?, ?, 1) "
                "ON CONFLICT(guild_id, user_id, hour_bucket) "
                "DO UPDATE SET messages = messages + 1",
                (guild_id, user_id, bucket),
            )
            self._conn.commit()

    def record_hourly_game_session(
        self,
        guild_id: int,
        user_id: int,
        game_name: str,
        started_at: float,
        ended_at: float,
    ) -> None:
        """Enregistre une session de jeu, découpée si elle chevauche deux heures."""
        game = " ".join(str(game_name or "Jeu").split())[:100]
        cursor = float(started_at)
        end = float(ended_at)
        if end <= cursor:
            return

        with self._lock:
            while cursor < end:
                bucket = self.hour_bucket(cursor)
                segment_end = min(end, bucket + 3600)
                seconds = int(round(segment_end - cursor))
                if seconds > 0:
                    row = self._conn.execute(
                        "SELECT games FROM hourly_activity "
                        "WHERE guild_id = ? AND user_id = ? AND hour_bucket = ?",
                        (guild_id, user_id, bucket),
                    ).fetchone()
                    games: set[str] = set()
                    if row and row["games"]:
                        try:
                            games = set(json.loads(row["games"]))
                        except (TypeError, ValueError):
                            games = set()
                    games.add(game)
                    self._conn.execute(
                        "INSERT INTO hourly_activity "
                        "(guild_id, user_id, hour_bucket, game_seconds, games) "
                        "VALUES (?, ?, ?, ?, ?) "
                        "ON CONFLICT(guild_id, user_id, hour_bucket) DO UPDATE SET "
                        "game_seconds = game_seconds + excluded.game_seconds, "
                        "games = excluded.games",
                        (
                            guild_id,
                            user_id,
                            bucket,
                            seconds,
                            json.dumps(sorted(games)[:8], ensure_ascii=False),
                        ),
                    )
                cursor = segment_end
            self._conn.commit()

    def get_hourly_ranking(
        self, guild_id: int, hour_bucket: int | None = None, limit: int = 5
    ) -> dict[str, Any]:
        """Classements messages, jeu et activité globale pour une heure donnée."""
        bucket = self.hour_bucket() - 3600 if hour_bucket is None else int(hour_bucket)
        rows = self._conn.execute(
            "SELECT user_id, messages, game_seconds, games FROM hourly_activity "
            "WHERE guild_id = ? AND hour_bucket = ?",
            (guild_id, bucket),
        ).fetchall()

        entries = []
        for row in rows:
            messages = int(row["messages"] or 0)
            game_seconds = int(row["game_seconds"] or 0)
            try:
                games = json.loads(row["games"] or "[]")
            except (TypeError, ValueError):
                games = []
            entries.append(
                {
                    "user_id": int(row["user_id"]),
                    "messages": messages,
                    "game_seconds": game_seconds,
                    "game_minutes": round(game_seconds / 60),
                    "games": games,
                }
            )

        def ranked(key: str) -> list[dict[str, Any]]:
            candidates = [item for item in entries if item[key] > 0]
            return sorted(
                candidates, key=lambda item: (item[key], item["messages"]), reverse=True
            )[:limit]

        scored = [
            {**item, "score": item["messages"] + item["game_minutes"]}
            for item in entries
            if item["messages"] + item["game_minutes"] > 0
        ]
        return {
            "hour_bucket": bucket,
            "messages": ranked("messages"),
            "games": ranked("game_seconds"),
            "active": sorted(
                scored, key=lambda item: (item["score"], item["messages"]), reverse=True
            )[:limit],
        }

    def prune_hourly_activity(self, retention_days: int = 7) -> int:
        cutoff = self.hour_bucket(time.time() - max(1, retention_days) * 86400)
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM hourly_activity WHERE hour_bucket < ?", (cutoff,)
            )
            self._conn.commit()
            return int(cursor.rowcount or 0)

    def leaderboard(self, guild_id: int, limit: int = 10) -> list[sqlite3.Row]:
        # L'XP vient du cache : on la persiste avant de lire la table, sinon le
        # classement ignore les derniers gains (écriture différée de 5 secondes).
        self.flush()
        return self._conn.execute(
            "SELECT user_id, xp, level FROM xp WHERE guild_id = ? ORDER BY xp DESC LIMIT ?",
            (guild_id, limit),
        ).fetchall()

    def get_global_xp(self, user_id: int) -> int:
        self.flush()
        row = self._conn.execute(
            "SELECT COALESCE(SUM(xp), 0) AS total FROM xp WHERE user_id = ?", (user_id,)
        ).fetchone()
        return int(row["total"])

    def get_global_leaderboard(self, limit: int = 10) -> list[sqlite3.Row]:
        self.flush()
        return self._conn.execute(
            "SELECT user_id, SUM(xp) AS xp, 0 AS level FROM xp "
            "GROUP BY user_id ORDER BY xp DESC LIMIT ?",
            (limit,),
        ).fetchall()

    # ── Quêtes et badges ─────────────────────────────────────────────────
    def create_quest(
        self,
        guild_id: int,
        user_id: int,
        title: str,
        description: str,
        xp_reward: int,
        role_id: int | None,
        assigned_by: int,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO quests "
                "(guild_id, user_id, title, description, xp_reward, role_id, assigned_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, user_id, title, description, xp_reward, role_id, assigned_by, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_active_quests(self, guild_id: int, user_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM quests WHERE guild_id = ? AND user_id = ? AND status = 'assigned' "
            "ORDER BY created_at, id",
            (guild_id, user_id),
        ).fetchall()

    def get_pending_quests(self, guild_id: int, user_id: int | None = None) -> list[sqlite3.Row]:
        if user_id is None:
            return self._conn.execute(
                "SELECT * FROM quests WHERE guild_id = ? AND status = 'pending_approval' "
                "ORDER BY created_at, id",
                (guild_id,),
            ).fetchall()
        return self._conn.execute(
            "SELECT * FROM quests WHERE guild_id = ? AND user_id = ? AND status = 'pending_approval' "
            "ORDER BY created_at, id",
            (guild_id, user_id),
        ).fetchall()

    def request_quest_approval(self, guild_id: int, user_id: int, quest_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE quests SET status = 'pending_approval' "
                "WHERE guild_id = ? AND user_id = ? AND id = ? AND status = 'assigned'",
                (guild_id, user_id, quest_id),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def get_quest(self, guild_id: int, quest_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM quests WHERE guild_id = ? AND id = ?",
            (guild_id, quest_id),
        ).fetchone()

    def complete_quest(self, guild_id: int, user_id: int, quest_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE quests SET status = 'completed', completed_at = ? "
                "WHERE guild_id = ? AND user_id = ? AND id = ? AND status = 'pending_approval'",
                (time.time(), guild_id, user_id, quest_id),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def award_badge(self, guild_id: int, user_id: int, badge_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO badges (guild_id, user_id, badge_id, earned_at) "
                "VALUES (?, ?, ?, ?)",
                (guild_id, user_id, badge_id, time.time()),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def get_badges(self, guild_id: int, user_id: int) -> list[str]:
        rows = self._conn.execute(
            "SELECT badge_id FROM badges WHERE guild_id = ? AND user_id = ? ORDER BY earned_at, badge_id",
            (guild_id, user_id),
        ).fetchall()
        return [str(row["badge_id"]) for row in rows]

    # ── Warnings ──────────────────────────────────────────────────────────
    def add_warning(self, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO warnings (guild_id, user_id, moderator_id, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (guild_id, user_id, moderator_id, reason, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def remove_warning(self, guild_id: int, warning_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM warnings WHERE id = ? AND guild_id = ?", (warning_id, guild_id)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_warnings(self, guild_id: int, user_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY created_at DESC",
            (guild_id, user_id),
        ).fetchall()

    def count_warnings(self, guild_id: int, user_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM warnings WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id),
        ).fetchone()
        return int(row["n"])

    def clear_warnings(self, guild_id: int, user_id: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
            self._conn.commit()
            return cur.rowcount

    # ── Tickets ───────────────────────────────────────────────────────────
    def create_ticket(self, guild_id: int, channel_id: int, user_id: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO tickets (guild_id, channel_id, user_id, created_at) VALUES (?, ?, ?, ?)",
                (guild_id, channel_id, user_id, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ticket_by_channel(self, channel_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM tickets WHERE channel_id = ?", (channel_id,)
        ).fetchone()

    def get_ticket_count(self, guild_id: int, user_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM tickets WHERE guild_id = ? AND user_id = ? AND status = 'open'",
            (guild_id, user_id),
        ).fetchone()
        return int(row["n"])

    def close_ticket(self, channel_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tickets SET status = 'closed' WHERE channel_id = ?", (channel_id,)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def reopen_ticket(self, channel_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tickets SET status = 'open' WHERE channel_id = ?", (channel_id,)
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Giveaways ─────────────────────────────────────────────────────────
    @staticmethod
    def _parse_id_list(raw: Any) -> list[str]:
        return [item.strip() for item in str(raw or "").split(",") if item.strip().isdigit()]

    def create_giveaway(
        self, guild_id: int, channel_id: int, message_id: int, prize: str,
        winners: int, end_at: float, host_id: int, participants: str = "",
        created_at: Optional[float] = None,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO giveaways "
                "(guild_id, channel_id, message_id, prize, winners, end_at, host_id, participants, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    guild_id, channel_id, message_id, prize, winners, end_at,
                    host_id, participants, time.time() if created_at is None else created_at,
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_active_giveaways(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM giveaways WHERE status = 'active' AND end_at <= ?", (time.time(),)
        ).fetchall()

    def get_running_giveaways(self) -> list[sqlite3.Row]:
        """Giveaways encore actifs, pour resynchroniser les messages au démarrage."""
        return self._conn.execute(
            "SELECT * FROM giveaways WHERE status = 'active' AND end_at > ?", (time.time(),)
        ).fetchall()

    def get_guild_giveaways(
        self, guild_id: int, status: str | None = None, limit: int = 50
    ) -> list[sqlite3.Row]:
        """Giveaways d'un serveur, pour le dashboard (tous statuts par défaut)."""
        query = "SELECT * FROM giveaways WHERE guild_id = ?"
        params: list[object] = [guild_id]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY end_at DESC LIMIT ?"
        params.append(min(200, max(1, int(limit))))
        return self._conn.execute(query, params).fetchall()

    def get_giveaway_by_message(self, message_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM giveaways WHERE message_id = ?", (message_id,)
        ).fetchone()

    def get_giveaway(self, giveaway_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM giveaways WHERE id = ?", (giveaway_id,)
        ).fetchone()

    # Alias explicite utilisé par le dashboard.
    get_giveaway_by_id = get_giveaway

    def get_giveaway_participants(self, message_id: int) -> list[int]:
        row = self._conn.execute(
            "SELECT participants FROM giveaways WHERE message_id = ?", (message_id,)
        ).fetchone()
        if row is None:
            return []
        result = []
        for item in self._parse_id_list(row["participants"]):
            try:
                result.append(int(item))
            except (TypeError, ValueError):
                continue
        return result

    def update_giveaway(self, giveaway_id: int, **changes: Any) -> bool:
        """Met à jour les champs modifiables d'un giveaway."""
        allowed = {"prize", "winners", "end_at", "status", "channel_id"}
        fields = {key: value for key, value in changes.items() if key in allowed}
        if not fields:
            return False
        assignments = ", ".join(f"{key} = ?" for key in fields)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE giveaways SET {assignments} WHERE id = ?",
                (*fields.values(), giveaway_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def set_giveaway_winners(self, giveaway_id: int, winners: list[int]) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE giveaways SET winner_ids = ? WHERE id = ?",
                (",".join(str(int(item)) for item in winners), giveaway_id),
            )
            self._conn.commit()

    def end_giveaway(self, giveaway_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE giveaways SET status = 'ended' WHERE id = ?", (giveaway_id,)
            )
            self._conn.commit()

    def cancel_giveaway(self, giveaway_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE giveaways SET status = 'cancelled' WHERE id = ?", (giveaway_id,)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def add_giveaway_participant(self, message_id: int, user_id: int) -> bool:
        """Ajoute un participant (évite les doublons). Retourne True si ajouté."""
        with self._lock:
            row = self._conn.execute(
                "SELECT participants, status FROM giveaways WHERE message_id = ?", (message_id,)
            ).fetchone()
            if row is None or row["status"] != "active":
                return False
            parts = self._parse_id_list(row["participants"])
            if str(user_id) in parts:
                return False
            parts.append(str(user_id))
            self._conn.execute(
                "UPDATE giveaways SET participants = ? WHERE message_id = ?",
                (",".join(parts), message_id),
            )
            self._conn.commit()
            return True

    def remove_giveaway_participant(self, message_id: int, user_id: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT participants FROM giveaways WHERE message_id = ?", (message_id,)
            ).fetchone()
            if row is None:
                return False
            parts = self._parse_id_list(row["participants"])
            if str(user_id) not in parts:
                return False
            parts.remove(str(user_id))
            self._conn.execute(
                "UPDATE giveaways SET participants = ? WHERE message_id = ?",
                (",".join(parts), message_id),
            )
            self._conn.commit()
            return True

    # ── Rappels ───────────────────────────────────────────────────────────
    def create_reminder(self, guild_id: int, user_id: int, channel_id: int, message: str, end_at: float) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reminders (guild_id, user_id, channel_id, message, end_at) VALUES (?, ?, ?, ?, ?)",
                (guild_id, user_id, channel_id, message, end_at),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_pending_reminders(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM reminders WHERE status = 'pending' AND end_at <= ?", (time.time(),)
        ).fetchall()

    def get_guild_reminders(
        self, guild_id: int, pending_only: bool = False, limit: int = 100
    ) -> list[sqlite3.Row]:
        """Rappels d'un serveur, pour le dashboard."""
        query = "SELECT * FROM reminders WHERE guild_id = ?"
        params: list[object] = [guild_id]
        if pending_only:
            query += " AND status = 'pending'"
        query += " ORDER BY end_at DESC LIMIT ?"
        params.append(min(200, max(1, int(limit))))
        return self._conn.execute(query, params).fetchall()

    def get_recurring_reminder(self, guild_id: int) -> Optional[sqlite3.Row]:
        """Rappel périodique configuré pour un serveur, s'il existe."""
        return self._conn.execute(
            "SELECT * FROM recurring_reminders WHERE guild_id = ?", (guild_id,)
        ).fetchone()

    def complete_reminder(self, reminder_id: int) -> None:
        with self._lock:
            self._conn.execute("UPDATE reminders SET status = 'sent' WHERE id = ?", (reminder_id,))
            self._conn.commit()

    def set_recurring_reminder(
        self, guild_id: int, channel_id: int, message: str, interval_minutes: int, created_by: int
    ) -> None:
        next_at = time.time() + interval_minutes * 60
        with self._lock:
            self._conn.execute(
                "INSERT INTO recurring_reminders "
                "(guild_id, channel_id, message, interval_minutes, next_at, enabled, created_by) "
                "VALUES (?, ?, ?, ?, ?, 1, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id, "
                "message = excluded.message, interval_minutes = excluded.interval_minutes, "
                "next_at = excluded.next_at, enabled = 1, created_by = excluded.created_by",
                (guild_id, channel_id, message, interval_minutes, next_at, created_by),
            )
            self._conn.commit()

    def get_due_recurring_reminders(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM recurring_reminders WHERE enabled = 1 AND next_at <= ?",
            (time.time(),),
        ).fetchall()

    def reschedule_recurring_reminder(self, guild_id: int, next_at: float) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE recurring_reminders SET next_at = ? WHERE guild_id = ? AND enabled = 1",
                (next_at, guild_id),
            )
            self._conn.commit()

    def remove_recurring_reminder(self, guild_id: int) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM recurring_reminders WHERE guild_id = ?", (guild_id,)
            )
            self._conn.commit()
            return cursor.rowcount > 0

    # ── Suggestions ───────────────────────────────────────────────────────
    def create_suggestion(self, message_id: int, guild_id: int, user_id: int, content: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO suggestions (message_id, guild_id, user_id, content) VALUES (?, ?, ?, ?)",
                (message_id, guild_id, user_id, content),
            )
            self._conn.commit()

    def get_suggestion(self, message_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM suggestions WHERE message_id = ?", (message_id,)
        ).fetchone()

    def vote_suggestion(self, message_id: int, upvote: bool) -> Optional[str]:
        col = "upvotes" if upvote else "downvotes"
        with self._lock:
            self._conn.execute(
                f"UPDATE suggestions SET {col} = {col} + 1 WHERE message_id = ?", (message_id,)
            )
            self._conn.commit()
        row = self.get_suggestion(message_id)
        if row is None:
            return None
        return f"👍 {row['upvotes']} / 👎 {row['downvotes']}"

    # ── Sondages ──────────────────────────────────────────────────────────
    def create_poll(self, message_id: int, guild_id: int, question: str, choices: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO polls (message_id, guild_id, question, choices) VALUES (?, ?, ?, ?)",
                (message_id, guild_id, question, choices),
            )
            self._conn.commit()

    def get_poll(self, message_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM polls WHERE message_id = ?", (message_id,)
        ).fetchone()

    def vote_poll(self, message_id: int, user_id: int, choice_idx: int) -> Optional[str]:
        row = self.get_poll(message_id)
        if row is None:
            return None
        votes: dict[str, int] = json.loads(row["votes"])
        votes[str(user_id)] = choice_idx
        total = sum(1 for v in votes.values() if v == choice_idx)
        with self._lock:
            self._conn.execute(
                "UPDATE polls SET votes = ? WHERE message_id = ?", (json.dumps(votes), message_id)
            )
            self._conn.commit()
        return f"Total pour ce choix : **{total}** vote(s)"

    # ── Meme Templates ──────────────────────────────────────────────────────
    def add_meme_template(self, guild_id: int, name: str, prompt: str, image_url: str | None, created_by: int) -> int:
        """Ajoute un template de meme personnalisé pour le serveur."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO meme_templates (guild_id, name, prompt, image_url, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, name, prompt, image_url, created_by, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_meme_templates(self, guild_id: int) -> list[sqlite3.Row]:
        """Récupère tous les templates de meme d'un serveur."""
        return self._conn.execute(
            "SELECT * FROM meme_templates WHERE guild_id = ? ORDER BY created_at DESC",
            (guild_id,),
        ).fetchall()

    def delete_meme_template(self, guild_id: int, template_id: int) -> bool:
        """Supprime un template de meme."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM meme_templates WHERE id = ? AND guild_id = ?",
                (template_id, guild_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Conversation History (Memory) ──────────────────────────────────────
    _FORCED_CREATOR_PREFIX = re.compile(r"^ô\s+grand\s+créateur\s*,\s*", re.IGNORECASE)
    _TRAILING_CUSTOM_EMOJI = re.compile(r"\s*<a?:[A-Za-z0-9_]+:\d+>\s*$")
    _TRAILING_EMOJI_RUN = re.compile(
        r"(?:\s*<a?:[A-Za-z0-9_]+:\d+>|\s*[\U0001F300-\U0001FAFF\u2600-\u27BF])+\s*$"
    )
    _REPEATED_UNICODE_EMOJI = re.compile(
        r"([\U0001F300-\U0001FAFF\u2600-\u27BF])\1+"
    )
    _ANY_EMOJI = re.compile(
        r"(?:<a?:[A-Za-z0-9_]+:\d+>|[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F])"
    )

    def clean_ai_history_decorations(self) -> int:
        """Retire le titre et l'emoji forcés des anciennes réponses enregistrées."""
        rows = self._conn.execute(
            "SELECT id, content FROM conversation_history WHERE role = 'assistant'"
        ).fetchall()
        changes: list[tuple[str, int]] = []
        for row in rows:
            content = str(row["content"] or "")
            cleaned = self._FORCED_CREATOR_PREFIX.sub("", content)
            if cleaned == content:
                continue
            cleaned = self._TRAILING_CUSTOM_EMOJI.sub("", cleaned).rstrip()
            changes.append((cleaned, row["id"]))
        if changes:
            with self._lock:
                self._conn.executemany(
                    "UPDATE conversation_history SET content = ? WHERE id = ?", changes
                )
                self._conn.commit()
        return len(changes)

    def clean_ai_history_repeated_emojis(self) -> int:
        """Retire les emojis ajoutés par réflexe en fin de reply dans l'historique.

        Le modèle imitait les dizaines de réponses se terminant toutes par le même
        emoji personnalisé. Nettoyer ces traces casse la boucle sans toucher aux
        réponses envoyées aux utilisateurs.
        """
        rows = self._conn.execute(
            "SELECT id, content FROM conversation_history WHERE role = 'assistant'"
        ).fetchall()
        changes: list[tuple[str, int]] = []
        for row in rows:
            content = str(row["content"] or "")
            cleaned = self._REPEATED_UNICODE_EMOJI.sub(r"\1", content)
            cleaned = self._TRAILING_EMOJI_RUN.sub("", cleaned).rstrip()
            if cleaned != content:
                changes.append((cleaned, row["id"]))
        if changes:
            with self._lock:
                self._conn.executemany(
                    "UPDATE conversation_history SET content = ? WHERE id = ?", changes
                )
                self._conn.commit()
        return len(changes)

    def clean_ai_history_emojis(self) -> int:
        """Efface toute trace d'emoji des réponses assistant déjà enregistrées.

        Même après le nettoyage des emojis de fin, il restait des emoji au milieu
        de phrases. Le modèle s'en servait comme exemple et les reproduisait. On
        ne touche qu'aux réponses du bot : l'historique sert de contexte, pas
        d'affichage.
        """
        rows = self._conn.execute(
            "SELECT id, content FROM conversation_history WHERE role = 'assistant'"
        ).fetchall()
        changes: list[tuple[str, int]] = []
        for row in rows:
            content = str(row["content"] or "")
            cleaned = self._ANY_EMOJI.sub("", content)
            cleaned = re.sub(r"[^\S\n]{2,}", " ", cleaned).rstrip()
            if cleaned != content:
                changes.append((cleaned, row["id"]))
        if changes:
            with self._lock:
                self._conn.executemany(
                    "UPDATE conversation_history SET content = ? WHERE id = ?", changes
                )
                self._conn.commit()
        return len(changes)

    def _cleanup_ai_history_once(self) -> None:
        """Migrations uniques : nettoient l'historique pollué par l'ancien personnage."""
        try:
            marker_v2 = self._conn.execute(
                "SELECT value FROM guild_config "
                "WHERE guild_id = 0 AND key = 'ai_history_cleanup_v2'"
            ).fetchone()
            if marker_v2 is None:
                count = self.clean_ai_history_decorations()
                self._conn.execute(
                    "INSERT OR REPLACE INTO guild_config (guild_id, key, value) "
                    "VALUES (0, 'ai_history_cleanup_v2', ?)",
                    (str(count),),
                )
                self._conn.commit()

            marker_v3 = self._conn.execute(
                "SELECT value FROM guild_config "
                "WHERE guild_id = 0 AND key = 'ai_history_cleanup_v3'"
            ).fetchone()
            if marker_v3 is None:
                count = self.clean_ai_history_repeated_emojis()
                self._conn.execute(
                    "INSERT OR REPLACE INTO guild_config (guild_id, key, value) "
                    "VALUES (0, 'ai_history_cleanup_v3', ?)",
                    (str(count),),
                )
                self._conn.commit()

            marker_v4 = self._conn.execute(
                "SELECT value FROM guild_config "
                "WHERE guild_id = 0 AND key = 'ai_history_cleanup_v4'"
            ).fetchone()
            if marker_v4 is None:
                count = self.clean_ai_history_emojis()
                self._conn.execute(
                    "INSERT OR REPLACE INTO guild_config (guild_id, key, value) "
                    "VALUES (0, 'ai_history_cleanup_v4', ?)",
                    (str(count),),
                )
                self._conn.commit()
        except sqlite3.Error:
            pass

    def add_conversation_message(self, guild_id: int, channel_id: int, user_id: int, role: str, content: str) -> None:
        """Ajoute un message à l'historique de conversation."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO conversation_history (guild_id, channel_id, user_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, channel_id, user_id, role, content, time.time()),
            )
            self._conn.commit()

    def get_conversation_history(self, guild_id: int, channel_id: int, user_id: int, limit: int = 10) -> list[dict]:
        """Récupère l'historique de conversation récent pour un utilisateur dans un salon."""
        rows = self._conn.execute(
            "SELECT role, content FROM conversation_history "
            "WHERE guild_id = ? AND channel_id = ? AND user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (guild_id, channel_id, user_id, limit),
        ).fetchall()
        # Inverser pour avoir l'ordre chronologique
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def get_user_conversation_history(self, guild_id: int, user_id: int, limit: int = 20) -> list[dict]:
        """Récupère l'historique de conversation d'un utilisateur sur tout le serveur."""
        rows = self._conn.execute(
            "SELECT role, content FROM conversation_history "
            "WHERE guild_id = ? AND user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (guild_id, user_id, limit),
        ).fetchall()
        # Inclut aussi les messages système (résumés) pour que l'IA ait le contexte
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    def clear_user_conversation_history(self, guild_id: int, user_id: int) -> int:
        """Efface toute la mémoire de conversation d'un utilisateur sur le serveur."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM conversation_history WHERE guild_id = ? AND user_id = ?",
                (guild_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount

    def clear_conversation_history(self, guild_id: int, channel_id: int, user_id: int) -> int:
        """Efface l'historique de conversation d'un utilisateur dans un salon."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM conversation_history WHERE guild_id = ? AND channel_id = ? AND user_id = ?",
                (guild_id, channel_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount

    def compact_conversation_history(self, guild_id: int, user_id: int, max_messages: int = 20, keep_recent: int = 10) -> tuple[int, str]:
        """
        Compacte l'historique de conversation en résumant les anciens messages.
        
        Args:
            guild_id: ID du serveur
            user_id: ID de l'utilisateur
            max_messages: Nombre max de messages à compacter (les plus anciens)
            keep_recent: Nombre de messages récents à garder intacts
            
        Returns:
            Tuple (nombre de messages compactés, résumé généré)
        """
        with self._lock:
            # Récupère tous les messages de l'utilisateur (ordre chronologique)
            rows = self._conn.execute(
                "SELECT id, role, content, created_at FROM conversation_history "
                "WHERE guild_id = ? AND user_id = ? "
                "ORDER BY created_at ASC",
                (guild_id, user_id),
            ).fetchall()
            
            if len(rows) <= keep_recent:
                return 0, "Pas assez de messages pour compacter."
            
            # Messages à compacter (les plus anciens, en gardant les plus récents)
            to_compact = rows[:-keep_recent]
            if len(to_compact) > max_messages:
                to_compact = to_compact[:max_messages]
            
            if not to_compact:
                return 0, "Aucun message à compacter."
            
            # Prépare le texte à résumer (inclut user, assistant, et system)
            role_labels = {
                'user': 'Utilisateur',
                'assistant': 'Assistant',
                'system': 'Système'
            }
            conversation_text = "\n".join(
                f"{role_labels.get(row['role'], row['role'])}: {row['content']}"
                for row in to_compact
            )
            
            # Récupère les IDs des messages à supprimer
            message_ids = [row['id'] for row in to_compact]
            
            return len(message_ids), conversation_text

    def replace_compacted_history(self, guild_id: int, user_id: int, message_ids: list[int], summary: str) -> int:
        """
        Remplace les messages compactés par un résumé unique.
        
        Args:
            guild_id: ID du serveur
            user_id: ID de l'utilisateur
            message_ids: Liste des IDs des messages à remplacer
            summary: Le résumé généré par l'IA
            
        Returns:
            Nombre de messages supprimés
        """
        if not message_ids:
            return 0
            
        with self._lock:
            # Supprime les anciens messages
            placeholders = ",".join("?" * len(message_ids))
            cur = self._conn.execute(
                f"DELETE FROM conversation_history WHERE id IN ({placeholders})",
                message_ids,
            )
            deleted_count = cur.rowcount
            
            # Insère le résumé comme un message système
            self._conn.execute(
                "INSERT INTO conversation_history (guild_id, channel_id, user_id, role, content, created_at) "
                "VALUES (?, 0, ?, 'system', ?, ?)",
                (guild_id, user_id, f"[RÉSUMÉ DE CONVERSATION PRÉCÉDENTE] {summary}", time.time()),
            )
            self._conn.commit()
            
            return deleted_count

    # ── Bump System ───────────────────────────────────────────────────────────
    def set_bump_channel(self, guild_id: int, channel_id: int, invite_url: str = "", description: str = "") -> None:
        """Configure le salon de bump pour un serveur."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO bump_data (guild_id, channel_id, invite_url, description, created_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id, "
                "invite_url = excluded.invite_url, description = excluded.description",
                (guild_id, channel_id, invite_url, description, time.time()),
            )
            self._conn.commit()

    def get_bump_data(self, guild_id: int) -> Optional[sqlite3.Row]:
        """Récupère les données de bump d'un serveur."""
        return self._conn.execute(
            "SELECT * FROM bump_data WHERE guild_id = ?", (guild_id,)
        ).fetchone()

    def set_bump_count(self, guild_id: int, count: int) -> None:
        """Définit le total de bumps sans modifier la date du dernier bump."""
        if count < 0:
            raise ValueError("Le nombre de bumps ne peut pas être négatif.")
        with self._lock:
            self._conn.execute(
                "INSERT INTO bump_data (guild_id, channel_id, bump_count, created_at) "
                "VALUES (?, 0, ?, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET bump_count = excluded.bump_count",
                (guild_id, count, time.time()),
            )
            self._conn.commit()

    def remove_bump_channel(self, guild_id: int) -> bool:
        """Supprime la configuration de bump d'un serveur."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM bump_data WHERE guild_id = ?", (guild_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def reset_bump_system(self) -> int:
        """Remove every server and all associated data from the bump system."""
        with self._lock:
            configured_servers = self._conn.execute("SELECT COUNT(*) FROM bump_data").fetchone()[0]
            self._conn.execute("DELETE FROM bump_reminders")
            self._conn.execute("DELETE FROM bumper_stats")
            self._conn.execute("DELETE FROM bump_data")
            bump_keys = (
                "bump_cooldown_seconds",
                "bump_notice_seconds",
                "bump_message",
                "bump_mention_role_id",
            )
            for key in bump_keys:
                self._conn.execute("DELETE FROM guild_config WHERE key = ?", (key,))
            stale_keys = [key for key in self._config_cache if key[1] in bump_keys]
            for key in stale_keys:
                self._config_cache.pop(key, None)
                self._config_dirty.discard(key)
            self._conn.commit()
            return configured_servers

    def record_bump(self, guild_id: int, user_id: int | None = None) -> tuple[int, float]:
        """Enregistre un bump global et, si fourni, le compteur du membre."""
        with self._lock:
            now = time.time()
            row = self._conn.execute(
                "SELECT bump_count, last_bump FROM bump_data WHERE guild_id = ?", (guild_id,)
            ).fetchone()
            if row:
                new_count = row["bump_count"] + 1
                self._conn.execute(
                    "UPDATE bump_data SET bump_count = ?, last_bump = ? WHERE guild_id = ?",
                    (new_count, now, guild_id),
                )
                self._conn.execute(
                    "UPDATE bump_reminders SET last_reminder = ? WHERE guild_id = ?",
                    (now, guild_id),
                )
            else:
                new_count = 1
                self._conn.execute(
                    "INSERT INTO bump_data (guild_id, channel_id, last_bump, bump_count, created_at) "
                    "VALUES (?, 0, ?, ?, ?)",
                    (guild_id, now, new_count, now),
                )
            if user_id is not None:
                self._conn.execute(
                    "INSERT INTO bumper_stats (guild_id, user_id, bump_count, last_bump) "
                    "VALUES (?, ?, 1, ?) "
                    "ON CONFLICT(guild_id, user_id) DO UPDATE SET "
                    "bump_count = bumper_stats.bump_count + 1, last_bump = excluded.last_bump",
                    (guild_id, user_id, now),
                )
            self._conn.commit()
            return new_count, now

    def get_bumpers_leaderboard(self, guild_id: int, limit: int = 10) -> list[sqlite3.Row]:
        """Return the members with the most bumps on one server."""
        return self._conn.execute(
            "SELECT user_id, bump_count, last_bump FROM bumper_stats "
            "WHERE guild_id = ? ORDER BY bump_count DESC, last_bump ASC LIMIT ?",
            (guild_id, min(max(limit, 1), 10)),
        ).fetchall()

    def get_bump_leaderboard(self, limit: int = 10) -> list[sqlite3.Row]:
        """Récupère le classement des serveurs les plus bumpés."""
        return self._conn.execute(
            "SELECT guild_id, bump_count, invite_url, description, last_bump "
            "FROM bump_data WHERE bump_count > 0 ORDER BY bump_count DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def set_bump_reminder(self, guild_id: int, channel_id: int, enabled: bool = True) -> None:
        """Active/désactive les rappels de bump automatiques."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO bump_reminders (guild_id, channel_id, enabled, last_reminder) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id, "
                "enabled = excluded.enabled",
                (guild_id, channel_id, 1 if enabled else 0, time.time()),
            )
            self._conn.commit()

    def get_bump_reminders(self) -> list[sqlite3.Row]:
        """Récupère tous les rappels de bump actifs."""
        return self._conn.execute(
            "SELECT br.*, bd.channel_id as bump_channel_id "
            "FROM bump_reminders br "
            "JOIN bump_data bd ON br.guild_id = bd.guild_id "
            "WHERE br.enabled = 1"
        ).fetchall()

    def update_bump_reminder_time(self, guild_id: int) -> None:
        """Met à jour l'heure du dernier rappel."""
        with self._lock:
            self._conn.execute(
                "UPDATE bump_reminders SET last_reminder = ? WHERE guild_id = ?",
                (time.time(), guild_id),
            )
            self._conn.commit()

    def update_bump_notice_time(self, guild_id: int) -> None:
        """Met à jour l'heure de l'ancienne pré-notification (helper de compatibilité)."""
        with self._lock:
            self._conn.execute(
                "UPDATE bump_reminders SET last_notice = ? WHERE guild_id = ?",
                (time.time(), guild_id),
            )
            self._conn.commit()

    def update_bump_call_time(self, guild_id: int) -> None:
        """Met à jour l'heure du dernier rappel « bump disponible dans 1 min »."""
        with self._lock:
            self._conn.execute(
                "UPDATE bump_reminders SET last_call = ? WHERE guild_id = ?",
                (time.time(), guild_id),
            )
            self._conn.commit()

    # ── Automod Rules ────────────────────────────────────────────────────────
    def add_automod_rule(self, guild_id: int, rule_type: str, enabled: bool, action: str, threshold: int, config: dict) -> int:
        with self._lock:
            import json
            cur = self._conn.execute(
                "INSERT INTO automod_rules (guild_id, rule_type, enabled, action, threshold, config, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, rule_type, 1 if enabled else 0, action, threshold, json.dumps(config), time.time(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def update_automod_rule(self, rule_id: int, enabled: bool = None, action: str = None, threshold: int = None, config: dict = None) -> bool:
        with self._lock:
            import json
            updates = []
            params = []
            if enabled is not None:
                updates.append("enabled = ?")
                params.append(1 if enabled else 0)
            if action is not None:
                updates.append("action = ?")
                params.append(action)
            if threshold is not None:
                updates.append("threshold = ?")
                params.append(threshold)
            if config is not None:
                updates.append("config = ?")
                params.append(json.dumps(config))
            if not updates:
                return False
            updates.append("updated_at = ?")
            params.append(time.time())
            params.append(rule_id)
            cur = self._conn.execute(
                f"UPDATE automod_rules SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_automod_rule(self, rule_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM automod_rules WHERE id = ?", (rule_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_automod_rules(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM automod_rules WHERE guild_id = ? ORDER BY rule_type", (guild_id,)
        ).fetchall()

    def get_automod_rule(self, rule_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM automod_rules WHERE id = ?", (rule_id,)).fetchone()

    # ── Automod Exemptions ───────────────────────────────────────────────────
    def add_automod_exemption(self, guild_id: int, target_type: str, target_id: int, rule_types: str = "all") -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO automod_exemptions (guild_id, target_type, target_id, rule_types, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (guild_id, target_type, target_id, rule_types, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def remove_automod_exemption(self, exemption_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM automod_exemptions WHERE id = ?", (exemption_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_automod_exemptions(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM automod_exemptions WHERE guild_id = ?", (guild_id,)
        ).fetchall()

    def is_exempt(self, guild_id: int, user: discord.Member, channel: discord.TextChannel, rule_type: str) -> bool:
        exemptions = self.get_automod_exemptions(guild_id)
        for ex in exemptions:
            if ex["rule_types"] != "all" and rule_type not in ex["rule_types"].split(","):
                continue
            if ex["target_type"] == "user" and ex["target_id"] == user.id:
                return True
            if ex["target_type"] == "channel" and ex["target_id"] == channel.id:
                return True
            if ex["target_type"] == "role" and any(r.id == ex["target_id"] for r in user.roles):
                return True
        return False

    # ── Auto-Reactions ─────────────────────────────────────────────────────────
    def add_auto_reaction(self, guild_id: int, trigger_type: str, trigger_value: str, reaction: str) -> int:
        """Ajoute une règle de réaction automatique."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO auto_reactions (guild_id, trigger_type, trigger_value, reaction, enabled, created_at) "
                "VALUES (?, ?, ?, ?, 1, ?)",
                (guild_id, trigger_type, trigger_value, reaction, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def remove_auto_reaction(self, reaction_id: int) -> bool:
        """Supprime une règle de réaction automatique."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM auto_reactions WHERE id = ?", (reaction_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_auto_reactions(self, guild_id: int) -> list[sqlite3.Row]:
        """Récupère toutes les règles de réaction automatique d'un serveur."""
        return self._conn.execute(
            "SELECT * FROM auto_reactions WHERE guild_id = ? AND enabled = 1 ORDER BY created_at",
            (guild_id,),
        ).fetchall()

    def toggle_auto_reaction(self, reaction_id: int, enabled: bool) -> bool:
        """Active/désactive une règle de réaction automatique."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE auto_reactions SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, reaction_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Moderation Cases ─────────────────────────────────────────────────────
    def create_mod_case(self, guild_id: int, case_type: str, user_id: int, moderator_id: int, reason: str, duration: int = 0) -> int:
        expires_at = time.time() + duration if duration > 0 else 0
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO mod_cases (guild_id, case_type, user_id, moderator_id, reason, duration, expires_at, active, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (guild_id, case_type, user_id, moderator_id, reason, duration, expires_at, time.time(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_mod_case(self, case_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM mod_cases WHERE id = ?", (case_id,)).fetchone()

    def get_mod_cases(self, guild_id: int, user_id: int = None, active_only: bool = False, limit: int = 50) -> list[sqlite3.Row]:
        query = "SELECT * FROM mod_cases WHERE guild_id = ?"
        params = [guild_id]
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        if active_only:
            query += " AND active = 1"
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._conn.execute(query, params).fetchall()

    def update_mod_case(self, case_id: int, active: bool = None, reason: str = None, expires_at: float = None) -> bool:
        with self._lock:
            updates = []
            params = []
            if active is not None:
                updates.append("active = ?")
                params.append(1 if active else 0)
            if reason is not None:
                updates.append("reason = ?")
                params.append(reason)
            if expires_at is not None:
                updates.append("expires_at = ?")
                params.append(expires_at)
            if not updates:
                return False
            updates.append("updated_at = ?")
            params.append(time.time())
            params.append(case_id)
            cur = self._conn.execute(
                f"UPDATE mod_cases SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def get_expired_temp_cases(self) -> list[sqlite3.Row]:
        """Get all active temporary cases that have expired."""
        return self._conn.execute(
            "SELECT * FROM mod_cases WHERE active = 1 AND expires_at > 0 AND expires_at <= ?",
            (time.time(),)
        ).fetchall()

    # ── Bans ─────────────────────────────────────────────────────────────────
    def add_ban(self, guild_id: int, user_id: int, moderator_id: int, reason: str, expires_at: float = 0) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO bans (guild_id, user_id, moderator_id, reason, created_at, expires_at, active) "
                "VALUES (?, ?, ?, ?, ?, ?, 1)",
                (guild_id, user_id, moderator_id, reason, time.time(), expires_at),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ban(self, guild_id: int, user_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM bans WHERE guild_id = ? AND user_id = ? AND active = 1 ORDER BY created_at DESC LIMIT 1",
            (guild_id, user_id),
        ).fetchone()

    def get_bans(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM bans WHERE guild_id = ? AND active = 1 ORDER BY created_at DESC", (guild_id,)
        ).fetchall()

    def remove_ban(self, guild_id: int, user_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE bans SET active = 0 WHERE guild_id = ? AND user_id = ? AND active = 1",
                (guild_id, user_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Audit Logs ───────────────────────────────────────────────────────────
    def add_audit_log(self, guild_id: int, event_type: str, target_id: int = None, actor_id: int = None, details: dict = None) -> None:
        import json
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_logs (guild_id, event_type, target_id, actor_id, details, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, event_type, target_id, actor_id, json.dumps(details or {}), time.time()),
            )
            self._conn.commit()

    def get_audit_logs(self, guild_id: int, event_type: str = None, target_id: int = None, limit: int = 50) -> list[sqlite3.Row]:
        query = "SELECT * FROM audit_logs WHERE guild_id = ?"
        params = [guild_id]
        if event_type:
            query += " AND event_type = ?"
            params.append(event_type)
        if target_id:
            query += " AND target_id = ?"
            params.append(target_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._conn.execute(query, params).fetchall()

    # ── Reports ──────────────────────────────────────────────────────────────
    def create_report(self, guild_id: int, reporter_id: int, reported_id: int = None, message_id: int = None, channel_id: int = None, reason: str = "") -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reports (guild_id, reporter_id, reported_id, message_id, channel_id, reason, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)",
                (guild_id, reporter_id, reported_id, message_id, channel_id, reason, time.time(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_report(self, report_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()

    def get_reports(self, guild_id: int, status: str = None, limit: int = 50) -> list[sqlite3.Row]:
        query = "SELECT * FROM reports WHERE guild_id = ?"
        params = [guild_id]
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._conn.execute(query, params).fetchall()

    def update_report(self, report_id: int, status: str = None, assigned_to: int = None, notes: str = None) -> bool:
        with self._lock:
            updates = []
            params = []
            if status is not None:
                updates.append("status = ?")
                params.append(status)
            if assigned_to is not None:
                updates.append("assigned_to = ?")
                params.append(assigned_to)
            if notes is not None:
                updates.append("notes = ?")
                params.append(notes)
            if not updates:
                return False
            updates.append("updated_at = ?")
            params.append(time.time())
            params.append(report_id)
            cur = self._conn.execute(
                f"UPDATE reports SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Anti-Raid Config ─────────────────────────────────────────────────────
    def get_antiraid_config(self, guild_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM antiraid_config WHERE guild_id = ?", (guild_id,)).fetchone()

    def set_antiraid_config(self, guild_id: int, enabled: bool, join_threshold: int = 10, join_window: int = 60, action: str = "lockdown", account_age: int = 7, alert_channel: int = None) -> None:
        with self._lock:
            now = time.time()
            self._conn.execute(
                "INSERT INTO antiraid_config (guild_id, enabled, join_threshold, join_window, action, account_age, alert_channel, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET enabled = excluded.enabled, join_threshold = excluded.join_threshold, "
                "join_window = excluded.join_window, action = excluded.action, account_age = excluded.account_age, "
                "alert_channel = excluded.alert_channel, updated_at = excluded.updated_at",
                (guild_id, 1 if enabled else 0, join_threshold, join_window, action, account_age, alert_channel, now, now),
            )
            self._conn.commit()

    # ── Warning Thresholds ───────────────────────────────────────────────────
    def add_warning_threshold(self, guild_id: int, threshold: int, action: str, duration: int = 0) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO warning_thresholds (guild_id, threshold, action, duration, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (guild_id, threshold, action, duration, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def remove_warning_threshold(self, threshold_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM warning_thresholds WHERE id = ?", (threshold_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_warning_thresholds(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM warning_thresholds WHERE guild_id = ? ORDER BY threshold", (guild_id,)
        ).fetchall()

    def get_next_warning_action(self, guild_id: int, warning_count: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM warning_thresholds WHERE guild_id = ? AND threshold <= ? ORDER BY threshold DESC LIMIT 1",
            (guild_id, warning_count),
        ).fetchone()

    # ── Log Channels ─────────────────────────────────────────────────────────
    def set_log_channel(self, guild_id: int, event_type: str, channel_id: int, enabled: bool = True) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO log_channels (guild_id, event_type, channel_id, enabled) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(guild_id, event_type) DO UPDATE SET channel_id = excluded.channel_id, enabled = excluded.enabled",
                (guild_id, event_type, channel_id, 1 if enabled else 0),
            )
            self._conn.commit()

    def get_log_channel(self, guild_id: int, event_type: str) -> Optional[int]:
        row = self._conn.execute(
            "SELECT channel_id FROM log_channels WHERE guild_id = ? AND event_type = ? AND enabled = 1",
            (guild_id, event_type),
        ).fetchone()
        return row["channel_id"] if row else None

    def get_log_channels(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM log_channels WHERE guild_id = ?", (guild_id,)
        ).fetchall()

    def remove_log_channel(self, guild_id: int, event_type: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM log_channels WHERE guild_id = ? AND event_type = ?", (guild_id, event_type)
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Advanced Ticket System ────────────────────────────────────────────────
    
    # Ticket Categories
    def create_ticket_category(
        self, guild_id: int, name: str, description: str = "", emoji: str = "🎫",
        category_id: int = None, staff_roles: list = None, questions: list = None,
        welcome_message: str = "", priority: str = "normal", max_per_user: int = 1
    ) -> int:
        import json
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO ticket_categories (guild_id, name, description, emoji, category_id, staff_roles, questions, welcome_message, priority, max_per_user, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (guild_id, name, description, emoji, category_id, 
                 json.dumps(staff_roles or []), json.dumps(questions or []), 
                 welcome_message, priority, max_per_user, time.time(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def update_ticket_category(self, category_id: int, **kwargs) -> bool:
        import json
        with self._lock:
            allowed = {"name", "description", "emoji", "category_id", "staff_roles", "questions", 
                       "welcome_message", "priority", "max_per_user", "enabled"}
            updates = []
            params = []
            for key, value in kwargs.items():
                if key not in allowed:
                    continue
                if key in ("staff_roles", "questions"):
                    value = json.dumps(value)
                updates.append(f"{key} = ?")
                params.append(value)
            if not updates:
                return False
            updates.append("updated_at = ?")
            params.append(time.time())
            params.append(category_id)
            cur = self._conn.execute(
                f"UPDATE ticket_categories SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_ticket_category(self, category_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM ticket_categories WHERE id = ?", (category_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_ticket_category(self, category_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM ticket_categories WHERE id = ?", (category_id,)).fetchone()

    def get_ticket_categories(self, guild_id: int, enabled_only: bool = True) -> list[sqlite3.Row]:
        query = "SELECT * FROM ticket_categories WHERE guild_id = ?"
        params = [guild_id]
        if enabled_only:
            query += " AND enabled = 1"
        query += " ORDER BY name"
        return self._conn.execute(query, params).fetchall()

    # Tickets
    def create_ticket(
        self, guild_id: int, channel_id: int, user_id: int, 
        category_id: int = None, subject: str = "", reason: str = "", answers: list = None,
        priority: str = "normal"
    ) -> int:
        import json
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO tickets (guild_id, channel_id, user_id, category_id, subject, reason, answers, status, priority, participants, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, '[]', ?, ?)",
                (guild_id, channel_id, user_id, category_id, subject, reason, 
                 json.dumps(answers or []), priority, time.time(), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ticket(self, ticket_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()

    def get_ticket_by_channel(self, channel_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM tickets WHERE channel_id = ?", (channel_id,)).fetchone()

    def get_tickets(self, guild_id: int, user_id: int = None, status: str = None, limit: int = 50) -> list[sqlite3.Row]:
        query = "SELECT * FROM tickets WHERE guild_id = ?"
        params = [guild_id]
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        if status is not None:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._conn.execute(query, params).fetchall()

    def get_open_tickets_count(self, guild_id: int, user_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM tickets WHERE guild_id = ? AND user_id = ? AND status IN ('open', 'claimed', 'pending_staff', 'pending_user', 'in_progress')",
            (guild_id, user_id),
        ).fetchone()
        return int(row["n"])

    def update_ticket(self, ticket_id: int, **kwargs) -> bool:
        import json
        with self._lock:
            allowed = {"channel_id", "category_id", "subject", "reason", "answers", "status", "priority", 
                       "claimed_by", "participants", "closed_at", "closed_by", "close_reason", "transcript_id"}
            updates = []
            params = []
            for key, value in kwargs.items():
                if key not in allowed:
                    continue
                if key == "participants" and isinstance(value, list):
                    value = json.dumps(value)
                elif key == "answers" and isinstance(value, list):
                    value = json.dumps(value)
                updates.append(f"{key} = ?")
                params.append(value)
            if not updates:
                return False
            updates.append("updated_at = ?")
            params.append(time.time())
            params.append(ticket_id)
            cur = self._conn.execute(
                f"UPDATE tickets SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def close_ticket(self, ticket_id: int, closed_by: int, close_reason: str = "") -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tickets SET status = 'closed', closed_at = ?, closed_by = ?, close_reason = ?, updated_at = ? WHERE id = ?",
                (time.time(), closed_by, close_reason, time.time(), ticket_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def reopen_ticket(self, ticket_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tickets SET status = 'open', closed_at = NULL, closed_by = NULL, close_reason = '', updated_at = ? WHERE id = ?",
                (time.time(), ticket_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # Ticket Messages
    def add_ticket_message(self, ticket_id: int, message_id: int, user_id: int, content: str, attachments: list = None) -> int:
        import json
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO ticket_messages (ticket_id, message_id, user_id, content, attachments, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (ticket_id, message_id, user_id, content, json.dumps(attachments or []), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ticket_messages(self, ticket_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ticket_messages WHERE ticket_id = ? AND deleted = 0 ORDER BY created_at",
            (ticket_id,)
        ).fetchall()

    def mark_message_deleted(self, message_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE ticket_messages SET deleted = 1 WHERE message_id = ?", (message_id,)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def mark_message_edited(self, message_id: int, new_content: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE ticket_messages SET content = ?, edited_at = ? WHERE message_id = ?",
                (new_content, time.time(), message_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # Ticket Transcripts
    def create_ticket_transcript(
        self, guild_id: int, ticket_id: int, channel_id: int, user_id: int,
        category_id: int, subject: str, priority: str, status: str,
        claimed_by: int, participants: list, messages: list,
        closed_at: float = None, closed_by: int = None, close_reason: str = "",
        format: str = "html"
    ) -> int:
        import json
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO ticket_transcripts (guild_id, ticket_id, channel_id, user_id, category_id, subject, priority, status, claimed_by, participants, messages, created_at, closed_at, closed_by, close_reason, format) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, ticket_id, channel_id, user_id, category_id, subject, priority, status,
                 claimed_by, json.dumps(participants or []), json.dumps(messages or []),
                 time.time(), closed_at, closed_by, close_reason, format),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ticket_transcript(self, transcript_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM ticket_transcripts WHERE id = ?", (transcript_id,)).fetchone()

    def get_ticket_transcripts(self, guild_id: int, ticket_id: int = None, limit: int = 50) -> list[sqlite3.Row]:
        query = "SELECT * FROM ticket_transcripts WHERE guild_id = ?"
        params = [guild_id]
        if ticket_id is not None:
            query += " AND ticket_id = ?"
            params.append(ticket_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._conn.execute(query, params).fetchall()

    # Ticket Logs
    def add_ticket_log(self, guild_id: int, ticket_id: int, action: str, actor_id: int, details: dict = None) -> int:
        import json
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO ticket_logs (guild_id, ticket_id, action, actor_id, details, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, ticket_id, action, actor_id, json.dumps(details or {}), time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ticket_logs(self, guild_id: int, ticket_id: int = None, limit: int = 50) -> list[sqlite3.Row]:
        query = "SELECT * FROM ticket_logs WHERE guild_id = ?"
        params = [guild_id]
        if ticket_id is not None:
            query += " AND ticket_id = ?"
            params.append(ticket_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return self._conn.execute(query, params).fetchall()

    # Ticket Blacklist
    def add_ticket_blacklist(self, guild_id: int, user_id: int, reason: str, added_by: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO ticket_blacklist (guild_id, user_id, reason, added_by, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (guild_id, user_id, reason, added_by, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def remove_ticket_blacklist(self, blacklist_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM ticket_blacklist WHERE id = ?", (blacklist_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def get_ticket_blacklist(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ticket_blacklist WHERE guild_id = ? ORDER BY created_at DESC", (guild_id,)
        ).fetchall()

    def is_ticket_blacklisted(self, guild_id: int, user_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM ticket_blacklist WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        ).fetchone()
        return row is not None

    # Ticket Statistics
    def get_ticket_stats(self, guild_id: int) -> dict:
        stats = {}
        # Total tickets
        row = self._conn.execute("SELECT COUNT(*) AS n FROM tickets WHERE guild_id = ?", (guild_id,)).fetchone()
        stats["total"] = row["n"] if row else 0
        
        # By status
        for status in ["open", "claimed", "pending_staff", "pending_user", "in_progress", "resolved", "refused", "closed", "archived"]:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM tickets WHERE guild_id = ? AND status = ?", (guild_id, status)
            ).fetchone()
            stats[f"status_{status}"] = row["n"] if row else 0
        
        # By category
        rows = self._conn.execute(
            "SELECT tc.name, COUNT(t.id) AS n FROM tickets t "
            "LEFT JOIN ticket_categories tc ON t.category_id = tc.id "
            "WHERE t.guild_id = ? GROUP BY tc.name", (guild_id,)
        ).fetchall()
        stats["by_category"] = {r["name"] or "Sans catégorie": r["n"] for r in rows}
        
        # By priority
        for priority in ["low", "normal", "high", "urgent"]:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM tickets WHERE guild_id = ? AND priority = ?", (guild_id, priority)
            ).fetchone()
            stats[f"priority_{priority}"] = row["n"] if row else 0
        
        # Average resolution time (closed tickets)
        row = self._conn.execute(
            "SELECT AVG(closed_at - created_at) AS avg FROM tickets WHERE guild_id = ? AND status IN ('closed', 'resolved') AND closed_at > 0", 
            (guild_id,)
        ).fetchone()
        stats["avg_resolution_time"] = row["avg"] if row and row["avg"] else 0
        
        # Average first response time (claimed tickets)
        row = self._conn.execute(
            "SELECT AVG(created_at - created_at) AS avg FROM tickets WHERE guild_id = ? AND status IN ('claimed', 'in_progress', 'resolved', 'closed') AND claimed_by IS NOT NULL",
            (guild_id,)
        ).fetchone()
        stats["avg_first_response"] = 0  # Would need more complex query with logs
        
        # Top staff by resolved tickets
        rows = self._conn.execute(
            "SELECT closed_by, COUNT(*) AS n FROM tickets WHERE guild_id = ? AND status IN ('resolved', 'closed') AND closed_by IS NOT NULL GROUP BY closed_by ORDER BY n DESC LIMIT 10",
            (guild_id,)
        ).fetchall()
        stats["top_staff"] = [{"user_id": r["closed_by"], "count": r["n"]} for r in rows]
        
        return stats

    # ── Welcome role panels ───────────────────────────────────────────────
    def create_welcome_role_panel(
        self, guild_id: int, channel_id: int, message_id: int, title: str,
        description: str, mode: str, created_by: int,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO welcome_role_panels (guild_id, channel_id, message_id, title, description, mode, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, channel_id, message_id, title, description, mode, created_by, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def add_welcome_role_panel_item(
        self, panel_id: int, role_id: int, label: str, emoji: str = "", style: str = "secondary", position: int = 0,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO welcome_role_panel_items (panel_id, role_id, label, emoji, style, position) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (panel_id, role_id, label, emoji, style, position),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_welcome_role_panel_by_message(self, message_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM welcome_role_panels WHERE message_id = ?", (message_id,)
        ).fetchone()

    def get_welcome_role_panel(self, panel_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM welcome_role_panels WHERE id = ?", (panel_id,)
        ).fetchone()

    def get_welcome_role_panels(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM welcome_role_panels WHERE guild_id = ? ORDER BY created_at DESC", (guild_id,)
        ).fetchall()

    def get_welcome_role_panel_items(self, panel_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM welcome_role_panel_items WHERE panel_id = ? ORDER BY position, id", (panel_id,)
        ).fetchall()

    def delete_welcome_role_panel(self, panel_id: int) -> bool:
        with self._lock:
            self._conn.execute("DELETE FROM welcome_role_panel_items WHERE panel_id = ?", (panel_id,))
            cur = self._conn.execute("DELETE FROM welcome_role_panels WHERE id = ?", (panel_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ── Welcome pending onboarding ────────────────────────────────────────
    def upsert_welcome_pending(
        self, guild_id: int, user_id: int, *, status: str = "pending",
        answers: Optional[list] = None, step: int = 0,
        channel_id: Optional[int] = None, message_id: Optional[int] = None,
    ) -> None:
        payload = json.dumps(answers or [], ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO welcome_pending (guild_id, user_id, joined_at, answers, step, status, channel_id, message_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET "
                "answers = excluded.answers, step = excluded.step, status = excluded.status, "
                "channel_id = COALESCE(excluded.channel_id, welcome_pending.channel_id), "
                "message_id = COALESCE(excluded.message_id, welcome_pending.message_id)",
                (guild_id, user_id, time.time(), payload, step, status, channel_id, message_id),
            )
            self._conn.commit()

    def get_welcome_pending(self, guild_id: int, user_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM welcome_pending WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
        ).fetchone()

    def set_welcome_pending_status(self, guild_id: int, user_id: int, status: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE welcome_pending SET status = ? WHERE guild_id = ? AND user_id = ?",
                (status, guild_id, user_id),
            )
            self._conn.commit()

    def delete_welcome_pending(self, guild_id: int, user_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM welcome_pending WHERE guild_id = ? AND user_id = ?", (guild_id, user_id)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def list_welcome_pending(self, guild_id: int, status: str = "pending") -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM welcome_pending WHERE guild_id = ? AND status = ? ORDER BY joined_at ASC",
            (guild_id, status),
        ).fetchall()

    # ── Quota journalier de génération d'images ───────────────────────────
    def get_image_usage(self, user_id: int, day: str) -> int:
        """Nombre d'images déjà générées par cet utilisateur pour ce jour UTC."""
        row = self._conn.execute(
            "SELECT count FROM image_usage WHERE user_id = ? AND day = ?", (user_id, day)
        ).fetchone()
        return int(row[0]) if row else 0

    def reserve_image_quota(self, user_id: int, day: str, limit: int = 1) -> bool:
        """Réserve une image de façon atomique ; False si la limite est atteinte."""
        with self._lock:
            row = self._conn.execute(
                "SELECT count FROM image_usage WHERE user_id = ? AND day = ?", (user_id, day)
            ).fetchone()
            if row and int(row[0]) >= limit:
                return False
            self._conn.execute(
                "INSERT INTO image_usage (user_id, day, count, last_used_at) VALUES (?, ?, 1, ?) "
                "ON CONFLICT(user_id, day) DO UPDATE SET "
                "count = image_usage.count + 1, last_used_at = excluded.last_used_at",
                (user_id, day, time.time()),
            )
            self._conn.commit()
            return True

    def refund_image_quota(self, user_id: int, day: str) -> None:
        """Rend l'image réservée quand la génération a échoué."""
        with self._lock:
            self._conn.execute(
                "UPDATE image_usage SET count = MAX(0, count - 1) "
                "WHERE user_id = ? AND day = ?",
                (user_id, day),
            )
            self._conn.commit()

    def reset_image_usage(self, user_id: int, day: str | None = None) -> int:
        """Efface le quota d'un utilisateur (jour donné ou tous les jours)."""
        with self._lock:
            if day is None:
                cur = self._conn.execute(
                    "DELETE FROM image_usage WHERE user_id = ?", (user_id,)
                )
            else:
                cur = self._conn.execute(
                    "DELETE FROM image_usage WHERE user_id = ? AND day = ?", (user_id, day)
                )
            self._conn.commit()
            return int(cur.rowcount)

    # ── Calendrier de l'Avent ────────────────────────────────────────────────

    def get_advent_days(self, guild_id: int, user_id: int, year: int) -> list[int]:
        """Retourne la liste triée des jours (1..24) déjà ouverts par l'utilisateur."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT day FROM advent_calendar "
                "WHERE guild_id = ? AND user_id = ? AND year = ? ORDER BY day ASC",
                (guild_id, user_id, year),
            ).fetchall()
            return [int(r[0]) for r in rows]

    def open_advent_day(
        self, guild_id: int, user_id: int, year: int, day: int, reward_text: str
    ) -> bool:
        """Enregistre l'ouverture d'une case du calendrier. Retourne False si déjà ouverte."""
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO advent_calendar (guild_id, user_id, year, day, reward_text, opened_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (guild_id, user_id, year, day, reward_text, time.time()),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    # ── Lore collectif (mémoire votée) ───────────────────────────────────
    def create_lore_entry(
        self,
        guild_id: int,
        author_id: int,
        content: str,
        channel_id: Optional[int] = None,
        message_id: Optional[int] = None,
    ) -> int:
        """Crée une proposition de lore au statut `proposed`."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO lore_entries "
                "(guild_id, author_id, content, channel_id, message_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, author_id, content, channel_id, message_id, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def set_lore_message(self, entry_id: int, message_id: int, channel_id: int) -> None:
        """Associe le message Discord de vote à une proposition."""
        with self._lock:
            self._conn.execute(
                "UPDATE lore_entries SET message_id = ?, channel_id = ? WHERE id = ?",
                (message_id, channel_id, entry_id),
            )
            self._conn.commit()

    def get_lore_entry(
        self, entry_id: int, guild_id: Optional[int] = None
    ) -> Optional[sqlite3.Row]:
        if guild_id is None:
            return self._conn.execute(
                "SELECT * FROM lore_entries WHERE id = ?", (entry_id,)
            ).fetchone()
        return self._conn.execute(
            "SELECT * FROM lore_entries WHERE id = ? AND guild_id = ?",
            (entry_id, guild_id),
        ).fetchone()

    def get_lore_entry_by_message(self, message_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM lore_entries WHERE message_id = ?", (message_id,)
        ).fetchone()

    def find_lore_content(self, guild_id: int, content: str) -> Optional[sqlite3.Row]:
        """Cherche une proposition ou un lore déjà existant (insensible à la casse)."""
        return self._conn.execute(
            "SELECT * FROM lore_entries "
            "WHERE guild_id = ? AND status IN ('proposed', 'canon') "
            "AND lower(trim(content)) = lower(trim(?)) "
            "ORDER BY id DESC LIMIT 1",
            (guild_id, content),
        ).fetchone()

    def set_lore_vote(self, entry_id: int, user_id: int, value: int) -> tuple[int, int]:
        """Enregistre (ou remplace) le vote d'un membre et retourne (pour, contre)."""
        if value not in (1, -1):
            raise ValueError("Le vote doit valoir +1 ou -1.")
        with self._lock:
            self._conn.execute(
                "INSERT INTO lore_votes (entry_id, user_id, value, created_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(entry_id, user_id) DO UPDATE SET "
                "value = excluded.value, created_at = excluded.created_at",
                (entry_id, user_id, value, time.time()),
            )
            self._conn.commit()
        return self.count_lore_votes(entry_id)

    def remove_lore_vote(
        self, entry_id: int, user_id: int, value: Optional[int] = None
    ) -> bool:
        """Retire le vote d'un membre (optionnellement seulement s'il vaut `value`)."""
        with self._lock:
            if value is None:
                cur = self._conn.execute(
                    "DELETE FROM lore_votes WHERE entry_id = ? AND user_id = ?",
                    (entry_id, user_id),
                )
            else:
                cur = self._conn.execute(
                    "DELETE FROM lore_votes WHERE entry_id = ? AND user_id = ? AND value = ?",
                    (entry_id, user_id, value),
                )
            self._conn.commit()
            return cur.rowcount > 0

    def count_lore_votes(self, entry_id: int) -> tuple[int, int]:
        row = self._conn.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN value = 1 THEN 1 ELSE 0 END), 0) AS up, "
            "COALESCE(SUM(CASE WHEN value = -1 THEN 1 ELSE 0 END), 0) AS down "
            "FROM lore_votes WHERE entry_id = ?",
            (entry_id,),
        ).fetchone()
        return int(row["up"]), int(row["down"])

    def count_lore_entries(self, guild_id: int, status: Optional[str] = None) -> int:
        if status is None:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM lore_entries WHERE guild_id = ?", (guild_id,)
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n FROM lore_entries WHERE guild_id = ? AND status = ?",
                (guild_id, status),
            ).fetchone()
        return int(row["n"])

    def count_pending_lore_by_author(self, guild_id: int, author_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM lore_entries "
            "WHERE guild_id = ? AND author_id = ? AND status = 'proposed'",
            (guild_id, author_id),
        ).fetchone()
        return int(row["n"])

    def get_pending_lore(self, guild_id: int, limit: int = 100) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM lore_entries WHERE guild_id = ? AND status = 'proposed' "
            "ORDER BY created_at ASC, id ASC LIMIT ?",
            (guild_id, min(max(limit, 1), 500)),
        ).fetchall()

    def get_canon_lore(self, guild_id: int, limit: int = 200) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM lore_entries WHERE guild_id = ? AND status = 'canon' "
            "ORDER BY COALESCE(decided_at, created_at) ASC, id ASC LIMIT ?",
            (guild_id, min(max(limit, 1), 500)),
        ).fetchall()

    def get_expired_lore(self, cutoff: float, limit: int = 100) -> list[sqlite3.Row]:
        """Propositions encore ouvertes dont le vote a expiré, tous serveurs confondus."""
        return self._conn.execute(
            "SELECT * FROM lore_entries WHERE status = 'proposed' AND created_at <= ? "
            "ORDER BY created_at ASC, id ASC LIMIT ?",
            (cutoff, min(max(limit, 1), 500)),
        ).fetchall()

    def decide_lore_entry(self, entry_id: int, status: str) -> bool:
        """Tranche une proposition (`canon` ou `rejected`). False si déjà tranchée."""
        if status not in ("canon", "rejected"):
            raise ValueError("Statut de lore invalide.")
        with self._lock:
            cur = self._conn.execute(
                "UPDATE lore_entries SET status = ?, decided_at = ? "
                "WHERE id = ? AND status = 'proposed'",
                (status, time.time(), entry_id),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def delete_lore_entry(self, entry_id: int) -> bool:
        """Supprime définitivement une proposition et ses votes."""
        with self._lock:
            self._conn.execute("DELETE FROM lore_votes WHERE entry_id = ?", (entry_id,))
            cur = self._conn.execute(
                "DELETE FROM lore_entries WHERE id = ?", (entry_id,)
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ── Radar de décrochage ──────────────────────────────────────────────
    def get_activity_totals(
        self, guild_id: int, start_ts: float, end_ts: float
    ) -> dict[int, int]:
        """Messages par membre entre deux timestamps (bornes de buckets incluses)."""
        start_bucket = self.hour_bucket(start_ts)
        end_bucket = self.hour_bucket(end_ts)
        rows = self._conn.execute(
            "SELECT user_id, SUM(messages) AS messages FROM hourly_activity "
            "WHERE guild_id = ? AND hour_bucket >= ? AND hour_bucket < ? "
            "GROUP BY user_id",
            (guild_id, start_bucket, end_bucket),
        ).fetchall()
        return {
            int(row["user_id"]): int(row["messages"] or 0)
            for row in rows
            if int(row["messages"] or 0) > 0
        }

    def get_activity_summary(
        self, guild_id: int, start_ts: float, end_ts: float
    ) -> dict[str, Any]:
        """Résumé d'activité entre deux timestamps (total, participants, heure de pointe)."""
        start_bucket = self.hour_bucket(start_ts)
        end_bucket = self.hour_bucket(end_ts)
        total = self._conn.execute(
            "SELECT SUM(messages) AS total, COUNT(DISTINCT user_id) AS speakers "
            "FROM hourly_activity WHERE guild_id = ? AND hour_bucket >= ? AND hour_bucket < ?",
            (guild_id, start_bucket, end_bucket),
        ).fetchone()
        busiest = self._conn.execute(
            "SELECT hour_bucket, SUM(messages) AS messages FROM hourly_activity "
            "WHERE guild_id = ? AND hour_bucket >= ? AND hour_bucket < ? "
            "GROUP BY hour_bucket ORDER BY messages DESC LIMIT 1",
            (guild_id, start_bucket, end_bucket),
        ).fetchone()
        return {
            "total_messages": int(total["total"] or 0) if total else 0,
            "speakers": int(total["speakers"] or 0) if total else 0,
            "busiest_bucket": int(busiest["hour_bucket"]) if busiest else 0,
            "busiest_messages": int(busiest["messages"] or 0) if busiest else 0,
        }

    def get_recent_conversation(
        self, guild_id: int, limit: int = 12
    ) -> list[sqlite3.Row]:
        """Derniers messages de conversation IA (proxy du ton du serveur)."""
        return self._conn.execute(
            "SELECT role, content FROM conversation_history "
            "WHERE guild_id = ? ORDER BY id DESC LIMIT ?",
            (guild_id, limit),
        ).fetchall()

    # ── Capsules temporelles ─────────────────────────────────────────────
    def add_time_capsule(
        self, guild_id: int, channel_id: int, user_id: int, content: str, open_at: float
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO time_capsules "
                "(guild_id, channel_id, user_id, content, open_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, channel_id, user_id, content, open_at, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def count_pending_capsules(self, guild_id: int, user_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM time_capsules "
            "WHERE guild_id = ? AND user_id = ? AND opened = 0",
            (guild_id, user_id),
        ).fetchone()
        return int(row[0]) if row else 0

    def get_pending_capsules(self, guild_id: int, user_id: int, limit: int = 10) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM time_capsules "
            "WHERE guild_id = ? AND user_id = ? AND opened = 0 "
            "ORDER BY open_at LIMIT ?",
            (guild_id, user_id, limit),
        ).fetchall()

    def get_due_capsules(self, now: float | None = None, limit: int = 50) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM time_capsules WHERE opened = 0 AND open_at <= ? "
            "ORDER BY open_at LIMIT ?",
            (time.time() if now is None else now, limit),
        ).fetchall()

    def mark_capsule_opened(self, capsule_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE time_capsules SET opened = 1, opened_at = ? "
                "WHERE id = ? AND opened = 0",
                (time.time(), capsule_id),
            )
            self._conn.commit()
            return cur.rowcount == 1

    # ── Procès communautaires ────────────────────────────────────────────
    def create_trial(
        self, guild_id: int, channel_id: int, case_text: str, accused: str,
        created_by: int,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO trials "
                "(guild_id, channel_id, case_text, accused, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (guild_id, channel_id, case_text, accused, created_by, time.time()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_open_trials(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM trials WHERE guild_id = ? AND status = 'open' "
            "ORDER BY created_at ASC",
            (guild_id,),
        ).fetchall()

    def get_trial(self, trial_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM trials WHERE id = ?", (trial_id,)
        ).fetchone()

    def set_trial_message(self, trial_id: int, message_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE trials SET message_id = ? WHERE id = ?",
                (message_id, trial_id),
            )
            self._conn.commit()

    def judge_trial(self, trial_id: int, verdict: str, guilty: bool) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE trials SET status = 'judged', verdict = ?, guilty = ?, "
                "decided_at = ? WHERE id = ? AND status = 'open'",
                (verdict, 1 if guilty else 0, time.time(), trial_id),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def get_past_trials(self, guild_id: int, limit: int = 20) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM trials WHERE guild_id = ? AND status = 'judged' "
            "ORDER BY decided_at DESC LIMIT ?",
            (guild_id, limit),
        ).fetchall()

    # ── Profils IA personnalisés ─────────────────────────────────────────

    def create_ai_profile(
        self,
        guild_id: int,
        name: str,
        system_prompt: str,
        trigger_type: str = "prefix",
        trigger_value: str = "",
        use_webhook: bool = True,
        avatar_url: str = "",
        created_by: int = 0,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO ai_profiles
                    (guild_id, name, system_prompt, trigger_type, trigger_value,
                     use_webhook, avatar_url, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    name.strip(),
                    system_prompt.strip(),
                    trigger_type,
                    trigger_value.strip(),
                    1 if use_webhook else 0,
                    avatar_url.strip(),
                    created_by,
                    time.time(),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_ai_profiles(self, guild_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_profiles WHERE guild_id = ? ORDER BY name COLLATE NOCASE",
            (guild_id,),
        ).fetchall()

    def get_ai_profile(self, guild_id: int, name: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM ai_profiles WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
            (guild_id, name.strip()),
        ).fetchone()

    def update_ai_profile(
        self,
        guild_id: int,
        name: str,
        *,
        system_prompt: Optional[str] = None,
        trigger_type: Optional[str] = None,
        trigger_value: Optional[str] = None,
        use_webhook: Optional[bool] = None,
        avatar_url: Optional[str] = None,
    ) -> bool:
        fields: list[str] = []
        values: list[object] = []
        if system_prompt is not None:
            fields.append("system_prompt = ?")
            values.append(system_prompt.strip())
        if trigger_type is not None:
            fields.append("trigger_type = ?")
            values.append(trigger_type)
        if trigger_value is not None:
            fields.append("trigger_value = ?")
            values.append(trigger_value.strip())
        if use_webhook is not None:
            fields.append("use_webhook = ?")
            values.append(1 if use_webhook else 0)
        if avatar_url is not None:
            fields.append("avatar_url = ?")
            values.append(avatar_url.strip())
        if not fields:
            return False
        values.extend([guild_id, name.strip()])
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE ai_profiles SET {', '.join(fields)} "
                "WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                values,
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_ai_profile(self, guild_id: int, name: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM ai_profiles WHERE guild_id = ? AND LOWER(name) = LOWER(?)",
                (guild_id, name.strip()),
            )
            self._conn.commit()
            return cur.rowcount > 0
