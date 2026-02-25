"""Loader Panel Bot - Main entry point.

A standalone Discord bot with admin-only buttons for managing loader entries,
webhook sending, and configuration.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Sequence

import aiohttp
import discord
from discord.ext import commands
from dotenv import load_dotenv

import config
from database import Database, LoaderEntry, LoaderPanelSettings
from helpers import (
    Page,
    PaginationView,
    can_admin_interact,
    is_admin_member,
    make_embed,
    parse_id_list,
    require_admin,
    safe_delete,
    utcnow,
)

logger = logging.getLogger(__name__)


# ============================================================================
# Views
# ============================================================================

class LoaderPanelView(discord.ui.View):
    """Main panel view with 6 admin-only buttons."""

    def __init__(
        self,
        settings: LoaderPanelSettings,
        bot: commands.Bot,
        guild_id: int,
        timeout: float = 300,
    ) -> None:
        super().__init__(timeout=timeout)
        self.settings = settings
        self.bot = bot
        self.guild_id = guild_id
        self.message: discord.Message | None = None
        self.original_author_id: int | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """Verify only admins can use these buttons."""
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "This panel can only be used in a server.", ephemeral=True
            )
            return False

        if not can_admin_interact(interaction.user):
            await interaction.response.send_message(
                "You need administrator permissions to use this panel.", ephemeral=True
            )
            return False

        return True

    @discord.ui.button(
        label="Set Webhook",
        style=discord.ButtonStyle.primary,
        emoji="🔗",
        row=0,
    )
    async def set_webhook_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        """Button 1: Set webhook URL and name."""
        modal = WebhookModal(self)
        await interaction.response.send_modal(modal)

    @discord.ui.button(
        label="Add Entry",
        style=discord.ButtonStyle.success,
        emoji="➕",
        row=0,
    )
    async def add_entry_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        """Button 2: Add a new loader entry."""
        modal = AddEntryModal(self)
        await interaction.response.send_modal(modal)

    @discord.ui.button(
        label="Remove Entry",
        style=discord.ButtonStyle.danger,
        emoji="🗑️",
        row=0,
    )
    async def remove_entry_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        """Button 3: Remove a loader entry via dropdown."""
        entries = await self.bot.db.get_active_entries(self.guild_id)
        if not entries:
            embed = make_embed(
                action="error",
                title="No Entries",
                description="There are no entries to remove.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        view = EntrySelectView(self, entries)
        embed = make_embed(
            action="remove",
            title="Select Entry to Remove",
            description="Choose an entry from the dropdown below to remove it.",
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(
        label="View Entries",
        style=discord.ButtonStyle.secondary,
        emoji="📋",
        row=1,
    )
    async def view_entries_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        """Button 4: View all entries with pagination."""
        entries = await self.bot.db.get_active_entries(self.guild_id)
        if not entries:
            embed = make_embed(
                action="info",
                title="No Entries",
                description="There are no loader entries yet. Use 'Add Entry' to create one.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        pages = self._create_entry_pages(entries)
        view = PaginationView(pages=pages, author_id=interaction.user.id)
        await interaction.response.send_message(embed=pages[0].embed, view=view, ephemeral=True)

    def _create_entry_pages(self, entries: list[LoaderEntry]) -> list[Page]:
        """Create paginated embeds for entries."""
        pages: list[Page] = []
        items_per_page = 5

        for i in range(0, len(entries), items_per_page):
            chunk = entries[i : i + items_per_page]
            embed = make_embed(
                action="view",
                title=f"📋 Loader Entries (Page {i // items_per_page + 1})",
                description=f"Total entries: {len(entries)}",
            )

            for entry in chunk:
                value_parts = []
                if entry.description:
                    value_parts.append(entry.description[:200])
                if entry.download_url:
                    value_parts.append(f"[Download]({entry.download_url})")
                if entry.image_url:
                    value_parts.append("Has image")

                value = "\n".join(value_parts) if value_parts else "No details"
                embed.add_field(
                    name=f"#{entry.id}: {entry.title}",
                    value=value,
                    inline=False,
                )

            pages.append(Page(embed=embed))

        return pages

    @discord.ui.button(
        label="Send to Webhook",
        style=discord.ButtonStyle.success,
        emoji="📤",
        row=1,
    )
    async def send_webhook_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        """Button 5: Send loader panel data via webhook."""
        settings = await self.bot.db.get_loader_settings(self.guild_id)
        if not settings.webhook_url:
            embed = make_embed(
                action="error",
                title="No Webhook",
                description="Please configure a webhook first using 'Set Webhook'.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        entries = await self.bot.db.get_active_entries(self.guild_id)
        if not entries:
            embed = make_embed(
                action="error",
                title="No Entries",
                description="There are no entries to send.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        await self._send_to_webhook(interaction, settings, entries)

    async def _send_to_webhook(
        self,
        interaction: discord.Interaction,
        settings: LoaderPanelSettings,
        entries: list[LoaderEntry],
    ) -> None:
        """Send entries to configured webhook."""
        try:
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(settings.webhook_url, session=session)

                # Create role mentions
                guild = interaction.guild
                role_mentions = []
                if guild:
                    for role_id in settings.mention_role_ids:
                        role = guild.get_role(role_id)
                        if role:
                            role_mentions.append(role.mention)

                content = " ".join(role_mentions) if role_mentions else None

                # Send main embed
                main_embed = make_embed(
                    action="send",
                    title="🚀 Loader Panel Update",
                    description=f"**{len(entries)}** entries available",
                )
                main_embed.set_footer(
                    text=f"Sent by {interaction.user} | {config.BOT_NAME}"
                )

                await webhook.send(
                    content=content,
                    embed=main_embed,
                    username=settings.webhook_name or config.BOT_NAME,
                )

                # Send each entry as a separate embed (up to 10 per webhook call)
                for i in range(0, min(len(entries), 10), 10):
                    chunk = entries[i : i + 10]
                    embeds = []
                    for entry in chunk:
                        entry_embed = discord.Embed(
                            title=entry.title,
                            description=entry.description or "",
                            color=config.EMBED_COLOR_GOLD,
                        )
                        if entry.image_url:
                            entry_embed.set_image(url=entry.image_url)
                        if entry.download_url:
                            entry_embed.add_field(
                                name="Download",
                                value=f"[Click here]({entry.download_url})",
                                inline=False,
                            )
                        embeds.append(entry_embed)

                    if embeds:
                        await webhook.send(
                            embeds=embeds,
                            username=settings.webhook_name or config.BOT_NAME,
                        )

            embed = make_embed(
                action="success",
                title="✅ Webhook Sent",
                description=f"Successfully sent {len(entries)} entries to the webhook.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)

        except Exception as exc:
            logger.error("Failed to send webhook: %s", exc)
            embed = make_embed(
                action="error",
                title="❌ Webhook Failed",
                description="Failed to send webhook. Please check the URL and try again.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(
        label="Settings",
        style=discord.ButtonStyle.primary,
        emoji="⚙️",
        row=1,
    )
    async def settings_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        """Button 6: Show current settings."""
        settings = await self.bot.db.get_loader_settings(self.guild_id)
        embed = await self.create_settings_embed(settings)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def create_settings_embed(
        self, settings: LoaderPanelSettings
    ) -> discord.Embed:
        """Create settings display embed."""
        guild = self.bot.get_guild(self.guild_id)

        # Get role mentions
        role_lines = []
        missing_roles = []
        if guild:
            for role_id in settings.mention_role_ids:
                role = guild.get_role(role_id)
                if role:
                    role_lines.append(role.mention)
                else:
                    missing_roles.append(str(role_id))

        roles_display = "\n".join(role_lines) if role_lines else "None"
        if missing_roles:
            roles_display += f"\n⚠️ Missing: {', '.join(missing_roles)}"

        # Get entry count
        entry_count = await self.bot.db.get_entry_count(self.guild_id)

        embed = make_embed(
            action="settings",
            title="⚙️ Loader Panel Settings",
            description=f"**Guild:** {guild.name if guild else 'Unknown'}\n**Entries:** {entry_count}",
        )
        embed.add_field(
            name="Webhook URL",
            value=settings.webhook_url or "Not set",
            inline=False,
        )
        embed.add_field(
            name="Webhook Name",
            value=settings.webhook_name or "Not set",
            inline=True,
        )
        embed.add_field(
            name="Mention Roles",
            value=roles_display,
            inline=False,
        )
        return embed

    async def refresh_message(self) -> None:
        """Refresh the panel message with updated settings."""
        if not self.message:
            return
        self.settings = await self.bot.db.get_loader_settings(self.guild_id)
        embed = await self.create_panel_embed()
        await self.message.edit(embed=embed, view=self)

    async def create_panel_embed(self) -> discord.Embed:
        """Create the main panel embed."""
        entry_count = await self.bot.db.get_entry_count(self.guild_id)
        webhook_status = "✅" if self.settings.webhook_url else "❌"

        embed = make_embed(
            action="panel",
            title="🚀 Loader Panel",
            description="Manage loader entries and send webhook updates.",
        )
        embed.add_field(
            name="Status",
            value=f"Webhook: {webhook_status}\nEntries: {entry_count}",
            inline=False,
        )
        embed.add_field(
            name="Instructions",
            value=(
                "🔗 **Set Webhook** - Configure webhook URL\n"
                "➕ **Add Entry** - Add new loader entry\n"
                "🗑️ **Remove Entry** - Remove an entry\n"
                "📋 **View Entries** - View all entries\n"
                "📤 **Send to Webhook** - Send entries via webhook\n"
                "⚙️ **Settings** - View configuration"
            ),
            inline=False,
        )
        return embed


class EntrySelectView(discord.ui.View):
    """View with dropdown for selecting an entry to remove."""

    def __init__(
        self,
        panel: LoaderPanelView,
        entries: list[LoaderEntry],
        timeout: float = 180,
    ) -> None:
        super().__init__(timeout=timeout)
        self.panel = panel
        self.entries = entries

        # Add the select menu
        self.select_menu = EntrySelectDropdown(entries)
        self.add_item(self.select_menu)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not can_admin_interact(interaction.user):  # type: ignore[arg-type]
            await interaction.response.send_message(
                "You don't have permission.", ephemeral=True
            )
            return False
        return True


class EntrySelectDropdown(discord.ui.Select):
    """Dropdown for selecting an entry to remove."""

    def __init__(self, entries: list[LoaderEntry]) -> None:
        options = []
        for entry in entries[:25]:  # Discord limit is 25 options
            description = (entry.description or "No description")[:100]
            options.append(
                discord.SelectOption(
                    label=f"#{entry.id}: {entry.title[:50]}",
                    description=description,
                    value=str(entry.id),
                )
            )

        super().__init__(
            placeholder="Select an entry to remove...",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        entry_id = int(self.values[0])
        view = self.view
        if isinstance(view, EntrySelectView):
            # Show confirmation modal
            modal = RemoveConfirmModal(view.panel, entry_id)
            await interaction.response.send_modal(modal)


# ============================================================================
# Modals
# ============================================================================

class WebhookModal(discord.ui.Modal):
    """Modal for setting webhook configuration."""

    def __init__(self, panel: LoaderPanelView) -> None:
        super().__init__(title="Set Webhook", timeout=300)
        self.panel = panel

        self.add_item(
            discord.ui.TextInput(
                label="Webhook URL",
                placeholder="https://discord.com/api/webhooks/...",
                style=discord.TextStyle.short,
                required=True,
                max_length=500,
            )
        )
        self.add_item(
            discord.ui.TextInput(
                label="Webhook Name (optional)",
                placeholder="Loader Updates",
                style=discord.TextStyle.short,
                required=False,
                max_length=80,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        webhook_url = self.children[0].value.strip()
        webhook_name = self.children[1].value.strip() or None

        # Validate webhook
        try:
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(webhook_url, session=session)
                webhook_data = await webhook.fetch()
                if (
                    interaction.guild
                    and webhook_data.guild_id
                    and webhook_data.guild_id != interaction.guild.id
                ):
                    raise ValueError("Webhook does not belong to this server")
                if not webhook_name:
                    webhook_name = webhook_data.name
        except Exception as exc:
            logger.error("Invalid webhook URL: %s", exc)
            embed = make_embed(
                action="error",
                title="❌ Invalid Webhook",
                description="Please provide a valid webhook URL.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        await self.panel.bot.db.update_loader_settings(
            self.panel.guild_id,
            webhook_url=webhook_url,
            webhook_name=webhook_name,
        )
        self.panel.settings = await self.panel.bot.db.get_loader_settings(
            self.panel.guild_id
        )

        embed = make_embed(
            action="success",
            title="✅ Webhook Saved",
            description=f"Webhook configured successfully as **{webhook_name}**.",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        await self.panel.refresh_message()


class AddEntryModal(discord.ui.Modal):
    """Modal for adding a new loader entry."""

    def __init__(self, panel: LoaderPanelView) -> None:
        super().__init__(title="Add Loader Entry", timeout=300)
        self.panel = panel

        self.add_item(
            discord.ui.TextInput(
                label="Title",
                placeholder="Entry name/title",
                style=discord.TextStyle.short,
                required=True,
                max_length=100,
            )
        )
        self.add_item(
            discord.ui.TextInput(
                label="Description",
                placeholder="Description of this entry...",
                style=discord.TextStyle.paragraph,
                required=False,
                max_length=500,
            )
        )
        self.add_item(
            discord.ui.TextInput(
                label="Download URL (optional)",
                placeholder="https://example.com/download",
                style=discord.TextStyle.short,
                required=False,
                max_length=500,
            )
        )
        self.add_item(
            discord.ui.TextInput(
                label="Image URL (optional)",
                placeholder="https://example.com/image.png",
                style=discord.TextStyle.short,
                required=False,
                max_length=500,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        title = self.children[0].value
        description = self.children[1].value or None
        download_url = self.children[2].value or None
        image_url = self.children[3].value or None

        entry_id = await self.panel.bot.db.add_loader_entry(
            guild_id=self.panel.guild_id,
            title=title,
            description=description,
            download_url=download_url,
            image_url=image_url,
            created_by=interaction.user.id,
        )

        embed = make_embed(
            action="success",
            title="✅ Entry Added",
            description=f"Entry **#{entry_id}** - **{title}** has been added successfully.",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        await self.panel.refresh_message()


class RemoveConfirmModal(discord.ui.Modal):
    """Modal for confirming entry removal."""

    def __init__(self, panel: LoaderPanelView, entry_id: int) -> None:
        super().__init__(title="Confirm Removal", timeout=300)
        self.panel = panel
        self.entry_id = entry_id

        self.add_item(
            discord.ui.TextInput(
                label="Type 'DELETE' to confirm",
                placeholder="DELETE",
                style=discord.TextStyle.short,
                required=True,
                max_length=10,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        confirm_text = self.children[0].value.strip().upper()

        if confirm_text != "DELETE":
            embed = make_embed(
                action="error",
                title="❌ Cancelled",
                description="Removal cancelled. You must type 'DELETE' to confirm.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        entry = await self.panel.bot.db.get_loader_entry(
            self.entry_id, self.panel.guild_id
        )
        if not entry:
            embed = make_embed(
                action="error",
                title="❌ Not Found",
                description="Entry not found or already removed.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        success = await self.panel.bot.db.deactivate_loader_entry(
            self.entry_id, self.panel.guild_id
        )

        if success:
            embed = make_embed(
                action="success",
                title="✅ Entry Removed",
                description=f"Entry **#{self.entry_id}** - **{entry.title}** has been removed.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            await self.panel.refresh_message()
        else:
            embed = make_embed(
                action="error",
                title="❌ Failed",
                description="Failed to remove entry. Please try again.",
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)


# ============================================================================
# Cog
# ============================================================================

class LoaderPanelCog(commands.Cog):
    """Main cog for the Loader Panel bot."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def db(self) -> Database:
        return self.bot.db  # type: ignore[attr-defined]

    @commands.command(name="lp")
    @commands.guild_only()
    @require_admin()
    async def loader_panel(self, ctx: commands.Context) -> None:
        """Open the Loader Panel."""
        settings = await self.db.get_loader_settings(ctx.guild.id)  # type: ignore[union-attr]
        view = LoaderPanelView(settings, self.bot, ctx.guild.id)  # type: ignore[union-attr]
        view.original_author_id = ctx.author.id

        embed = await view.create_panel_embed()
        message = await ctx.send(embed=embed, view=view)
        view.message = message

    @commands.command(name="lpadd")
    @commands.guild_only()
    @require_admin()
    async def quick_add(
        self,
        ctx: commands.Context,
        title: str,
        description: str | None = None,
        download_url: str | None = None,
    ) -> None:
        """Quickly add a loader entry without using the panel."""
        entry_id = await self.db.add_loader_entry(
            guild_id=ctx.guild.id,  # type: ignore[union-attr]
            title=title,
            description=description,
            download_url=download_url,
            created_by=ctx.author.id,
        )
        embed = make_embed(
            action="success",
            title="✅ Entry Added",
            description=f"Entry **#{entry_id}** - **{title}** has been added.",
        )
        await ctx.send(embed=embed)

    @commands.command(name="lpsetroles")
    @commands.guild_only()
    @require_admin()
    async def set_roles(self, ctx: commands.Context, *, role_input: str) -> None:
        """Set roles to mention when sending webhook updates.
        
        Usage: ,lpsetroles @Role1 @Role2 1234567890
        """
        role_ids = list(dict.fromkeys(parse_id_list(role_input)))
        if not role_ids:
            embed = make_embed(
                action="error",
                title="❌ Invalid Roles",
                description="Provide at least one valid role mention or ID.",
            )
            await ctx.send(embed=embed)
            return

        await self.db.update_loader_settings(ctx.guild.id, mention_role_ids=role_ids)  # type: ignore[union-attr]

        embed = make_embed(
            action="success",
            title="✅ Roles Saved",
            description=f"Saved {len(role_ids)} role(s) for webhook mentions.",
        )
        await ctx.send(embed=embed)


# ============================================================================
# Bot Setup
# ============================================================================

COGS: Sequence[str] = (
    "main",  # Self-reference for the cog in this file
)


class LoaderPanelBot(commands.Bot):
    """Custom bot class with database."""
    db: Database


async def _get_prefix(bot: commands.Bot, message: discord.Message) -> str | list[str]:
    """Get command prefix."""
    if message.guild is None:
        return config.DEFAULT_PREFIX
    return config.DEFAULT_PREFIX


def create_bot() -> LoaderPanelBot:
    """Create and configure the bot."""
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    intents.guilds = True
    intents.messages = True

    bot = LoaderPanelBot(
        command_prefix=_get_prefix,
        intents=intents,
        help_command=None,
        allowed_mentions=discord.AllowedMentions(users=True, roles=True, everyone=False),
    )
    return bot


async def _load_cogs(bot: commands.Bot) -> None:
    """Load all cogs."""
    # The cog is in this file, so we add it directly
    await bot.add_cog(LoaderPanelCog(bot))
    logger.info("Loaded LoaderPanelCog")


def _setup_logging() -> None:
    """Configure logging."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


async def main() -> None:
    """Main entry point."""
    load_dotenv()
    _setup_logging()

    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN is not set")

    bot = create_bot()
    bot.db = Database(config.DATABASE_PATH)
    await bot.db.connect()

    @bot.event
    async def on_ready() -> None:
        logger.info("Logged in as %s (%s)", bot.user, bot.user.id if bot.user else "?")

    @bot.event
    async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
        """Handle command errors."""
        if isinstance(error, commands.CheckFailure):
            return
        if isinstance(error, commands.MissingRequiredArgument):
            usage = f"{config.DEFAULT_PREFIX}{ctx.command.qualified_name} {ctx.command.signature}"
            embed = make_embed(
                action="error",
                title="⚠️ Usage",
                description=usage,
            )
            await ctx.send(embed=embed)
            return
        if isinstance(error, commands.BadArgument):
            usage = f"{config.DEFAULT_PREFIX}{ctx.command.qualified_name} {ctx.command.signature}"
            embed = make_embed(
                action="error",
                title="⚠️ Usage",
                description=usage,
            )
            await ctx.send(embed=embed)
            return
        if isinstance(error, commands.CommandNotFound):
            return
        logger.exception("Unhandled command error", exc_info=error)
        embed = make_embed(
            action="error",
            title="Error",
            description="An error occurred. Please try again later.",
        )
        await ctx.send(embed=embed)

    await _load_cogs(bot)

    try:
        await bot.start(token)
    finally:
        await bot.db.close()


def run() -> None:
    """Run the bot."""
    asyncio.run(main())


if __name__ == "__main__":
    run()
