"""SQLite database layer for Loader Panel.

The database stores loader panel settings, entries, and configuration.
All methods are designed to be safe to call concurrently.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import aiosqlite

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    """UTC aware now."""
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class LoaderPanelSettings:
    """Settings for the loader panel per guild."""
    guild_id: int
    webhook_url: str | None
    webhook_name: str | None
    mention_role_ids: list[int]
    created_at: str | None


@dataclass(slots=True)
class LoaderEntry:
    """A single loader entry."""
    id: int
    guild_id: int
    title: str
    description: str | None
    download_url: str | None
    image_url: str | None
    created_by: int
    created_at: str
    is_active: bool


def _csv_to_int_list(value: str | None) -> list[int]:
    """Convert comma-separated string to list of ints."""
    if not value:
        return []
    out: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            continue
    return out


def _int_list_to_csv(value: list[int] | None) -> str:
    """Convert list of ints to comma-separated string."""
    if not value:
        return ""
    return ",".join(str(v) for v in value)


class Database:
    """Async SQLite database wrapper."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        """Open the SQLite connection and create schema."""
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._init_schema()

    async def close(self) -> None:
        """Close the database connection."""
        if self._conn is None:
            return
        await self._conn.close()
        self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        """Get the database connection."""
        if self._conn is None:
            raise RuntimeError("Database not connected")
        return self._conn

    async def _init_schema(self) -> None:
        """Initialize database schema."""
        await self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS loader_settings (
                guild_id INTEGER PRIMARY KEY,
                webhook_url TEXT,
                webhook_name TEXT,
                mention_role_ids TEXT DEFAULT '',
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS loader_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                download_url TEXT,
                image_url TEXT,
                created_by INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                is_active INTEGER DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_loader_entries_guild 
                ON loader_entries (guild_id);
            CREATE INDEX IF NOT EXISTS idx_loader_entries_active 
                ON loader_entries (guild_id, is_active);
            """
        )
        await self.conn.commit()

    # -------------------------------------------------------------------------
    # Loader Settings
    # -------------------------------------------------------------------------

    async def ensure_loader_settings(self, guild_id: int) -> None:
        """Create default settings for a guild if they do not exist."""
        ts = utcnow().isoformat()
        await self.conn.execute(
            """
            INSERT OR IGNORE INTO loader_settings 
            (guild_id, mention_role_ids, created_at) 
            VALUES (?, '', ?)
            """,
            (guild_id, ts),
        )
        await self.conn.commit()

    async def get_loader_settings(self, guild_id: int) -> LoaderPanelSettings:
        """Get loader panel settings for a guild."""
        await self.ensure_loader_settings(guild_id)
        async with self.conn.execute(
            "SELECT * FROM loader_settings WHERE guild_id = ?", (guild_id,)
        ) as cur:
            row = await cur.fetchone()
        assert row is not None
        return LoaderPanelSettings(
            guild_id=row["guild_id"],
            webhook_url=row["webhook_url"],
            webhook_name=row["webhook_name"],
            mention_role_ids=_csv_to_int_list(row["mention_role_ids"]),
            created_at=row["created_at"],
        )

    async def update_loader_settings(self, guild_id: int, **kwargs: Any) -> None:
        """Update loader panel settings."""
        if not kwargs:
            return

        await self.ensure_loader_settings(guild_id)

        normalized: dict[str, Any] = {}
        for key, value in kwargs.items():
            if key == "mention_role_ids":
                if isinstance(value, list):
                    normalized[key] = _int_list_to_csv([int(v) for v in value])
                else:
                    normalized[key] = str(value)
            else:
                normalized[key] = value

        fields = ", ".join(f"{k} = ?" for k in normalized)
        params = list(normalized.values()) + [guild_id]
        await self.conn.execute(
            f"UPDATE loader_settings SET {fields} WHERE guild_id = ?", params
        )
        await self.conn.commit()

    # -------------------------------------------------------------------------
    # Loader Entries
    # -------------------------------------------------------------------------

    async def add_loader_entry(
        self,
        *,
        guild_id: int,
        title: str,
        description: str | None = None,
        download_url: str | None = None,
        image_url: str | None = None,
        created_by: int,
    ) -> int:
        """Add a new loader entry."""
        ts = utcnow().isoformat()
        cur = await self.conn.execute(
            """
            INSERT INTO loader_entries 
            (guild_id, title, description, download_url, image_url, created_by, created_at, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (guild_id, title, description, download_url, image_url, created_by, ts),
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def remove_loader_entry(self, entry_id: int, guild_id: int) -> bool:
        """Remove a loader entry by ID."""
        cur = await self.conn.execute(
            "DELETE FROM loader_entries WHERE id = ? AND guild_id = ?",
            (entry_id, guild_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_loader_entry(self, entry_id: int, guild_id: int) -> LoaderEntry | None:
        """Get a specific loader entry."""
        async with self.conn.execute(
            "SELECT * FROM loader_entries WHERE id = ? AND guild_id = ?",
            (entry_id, guild_id),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return LoaderEntry(
            id=row["id"],
            guild_id=row["guild_id"],
            title=row["title"],
            description=row["description"],
            download_url=row["download_url"],
            image_url=row["image_url"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            is_active=bool(row["is_active"]),
        )

    async def get_active_entries(self, guild_id: int) -> list[LoaderEntry]:
        """Get all active loader entries for a guild."""
        async with self.conn.execute(
            """
            SELECT * FROM loader_entries 
            WHERE guild_id = ? AND is_active = 1 
            ORDER BY id DESC
            """,
            (guild_id,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            LoaderEntry(
                id=row["id"],
                guild_id=row["guild_id"],
                title=row["title"],
                description=row["description"],
                download_url=row["download_url"],
                image_url=row["image_url"],
                created_by=row["created_by"],
                created_at=row["created_at"],
                is_active=bool(row["is_active"]),
            )
            for row in rows
        ]

    async def deactivate_loader_entry(self, entry_id: int, guild_id: int) -> bool:
        """Deactivate a loader entry (soft delete)."""
        cur = await self.conn.execute(
            "UPDATE loader_entries SET is_active = 0 WHERE id = ? AND guild_id = ?",
            (entry_id, guild_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def get_entry_count(self, guild_id: int) -> int:
        """Get the count of active entries for a guild."""
        async with self.conn.execute(
            "SELECT COUNT(*) as count FROM loader_entries WHERE guild_id = ? AND is_active = 1",
            (guild_id,),
        ) as cur:
            row = await cur.fetchone()
        return row["count"] if row else 0
