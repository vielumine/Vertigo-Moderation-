"""Helper utilities for Loader Panel.

This module contains:
- parsing (ids)
- permission checks
- embed / response builders
- pagination views
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

import discord
from discord.ext import commands

import config
from database import LoaderPanelSettings

logger = logging.getLogger(__name__)


_ID_RE = re.compile(r"(\d{15,25})")


def utcnow() -> datetime:
    """Get current UTC time."""
    return datetime.now(timezone.utc)


def extract_id(value: str) -> int | None:
    """Extract a Discord snowflake from a mention or raw string."""
    match = _ID_RE.search(value)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def parse_id_list(value: str) -> list[int]:
    """Parse comma-separated ids/mentions into a list of ints."""
    out: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        snowflake = extract_id(part)
        if snowflake is not None:
            out.append(snowflake)
    return out


def is_admin_member(member: discord.Member, settings: LoaderPanelSettings | None = None) -> bool:
    """Check if a member is an admin (has administrator permission)."""
    return member.guild_permissions.administrator


def is_owner(user_id: int) -> bool:
    """Check if user is the bot owner."""
    return user_id == config.OWNER_ID if config.OWNER_ID else False


def can_admin_interact(member: discord.Member) -> bool:
    """Check if member can use admin-only features."""
    return is_owner(member.id) or member.guild_permissions.administrator


def make_embed(*, action: str, title: str, description: str | None = None) -> discord.Embed:
    """Create a styled embed."""
    embed = discord.Embed(
        title=title,
        description=description or "",
        color=config.get_embed_color(action),
        timestamp=utcnow(),
    )
    embed.set_footer(text=config.BOT_NAME)
    return embed


async def safe_delete(message: discord.Message) -> None:
    """Safely delete a message, ignoring errors."""
    try:
        await message.delete()
    except (discord.Forbidden, discord.NotFound):
        return
    except Exception:
        logger.exception("Failed to delete message")


async def safe_dm(user: discord.abc.User, *, content: str | None = None, embed: discord.Embed | None = None) -> None:
    """Safely send a DM, ignoring errors."""
    try:
        await user.send(content=content, embed=embed)
    except discord.Forbidden:
        return
    except Exception:
        logger.exception("Failed to DM user %s", getattr(user, "id", "?"))


def require_admin() -> commands.Check:
    """Decorator to require admin permissions."""
    async def predicate(ctx: commands.Context) -> bool:
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            return False
        if not can_admin_interact(ctx.author):
            embed = make_embed(
                action="error",
                title="No Permission",
                description="You need administrator permissions to use this command.",
            )
            await ctx.send(embed=embed)
            return False
        return True
    return commands.check(predicate)


@dataclass(slots=True)
class Page:
    """A single page for pagination."""
    embed: discord.Embed
    file: discord.File | None = None


class PaginationView(discord.ui.View):
    """Button-based pagination for embeds."""

    def __init__(self, *, pages: list[Page], author_id: int, timeout: float = 180) -> None:
        super().__init__(timeout=timeout)
        self.pages = pages
        self.author_id = author_id
        self.index = 0

        self.prev_button.disabled = len(pages) <= 1
        self.next_button.disabled = len(pages) <= 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user and interaction.user.id != self.author_id:
            await interaction.response.send_message("This menu isn't for you.", ephemeral=True)
            return False
        return True

    async def _render(self, interaction: discord.Interaction) -> None:
        page = self.pages[self.index]
        # Clean up files from other pages
        for i, p in enumerate(self.pages):
            if i == self.index:
                continue
            if p.file is not None:
                try:
                    p.file.close()
                except Exception:
                    pass
        await interaction.response.edit_message(
            embed=page.embed,
            attachments=[page.file] if page.file else [],
            view=self,
        )

    @discord.ui.button(label="◀ Prev", style=discord.ButtonStyle.secondary)
    async def prev_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.index = (self.index - 1) % len(self.pages)
        await self._render(interaction)

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.index = (self.index + 1) % len(self.pages)
        await self._render(interaction)
