"""Loader Panel Bot configuration.

This module centralizes all bot-wide configuration:
- Embed color theme (loader panel theme)
- Environment driven constants (token, owner id, webhook urls, etc.)
"""

from __future__ import annotations

import os
from pathlib import Path


# ---------------------------------------------------------------------------
# Core identifiers / env
# ---------------------------------------------------------------------------

BOT_NAME: str = os.getenv("BOT_NAME", "Loader Panel")

DEFAULT_PREFIX: str = os.getenv("DEFAULT_PREFIX", ",")

OWNER_ID: int = int(os.getenv("OWNER_ID", "0") or 0)

DATABASE_PATH: str = os.getenv("DATABASE_PATH", "loader_panel.db")


# ---------------------------------------------------------------------------
# Embed colors (Loader Panel Theme - Deep Blue & Gold)
# ---------------------------------------------------------------------------

# Primary Colors
EMBED_COLOR_DEEP_BLUE = 0x1A1A2E      # Deep blue background
EMBED_COLOR_GOLD = 0xFFD700           # Gold accent
EMBED_COLOR_DARK_NAVY = 0x16213E      # Dark navy
EMBED_COLOR_TEAL = 0x0F3460           # Teal accent

# Contextual Colors
EMBED_COLOR_ERROR = 0xE74C3C          # Red for errors
EMBED_COLOR_SUCCESS = 0x27AE60        # Green for success
EMBED_COLOR_WARNING = 0xF39C12        # Orange for warnings
EMBED_COLOR_INFO = EMBED_COLOR_TEAL   # Teal for info


EMBED_COLORS: dict[str, int] = {
    # Primary panel actions
    "panel": EMBED_COLOR_DEEP_BLUE,
    "webhook": EMBED_COLOR_TEAL,
    "entry": EMBED_COLOR_GOLD,
    
    # CRUD operations
    "add": EMBED_COLOR_SUCCESS,
    "remove": EMBED_COLOR_ERROR,
    "update": EMBED_COLOR_TEAL,
    "view": EMBED_COLOR_INFO,
    
    # Webhook operations
    "send": EMBED_COLOR_GOLD,
    "settings": EMBED_COLOR_DARK_NAVY,
    
    # Status
    "success": EMBED_COLOR_SUCCESS,
    "error": EMBED_COLOR_ERROR,
    "warning": EMBED_COLOR_WARNING,
    "info": EMBED_COLOR_INFO,
}


def get_embed_color(action_type: str) -> int:
    """Return an embed color for a given action type."""
    return EMBED_COLORS.get(str(action_type).lower(), EMBED_COLOR_DEEP_BLUE)


# ---------------------------------------------------------------------------
# Project root
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent
