# Loader Panel Bot

A standalone Discord bot for managing loader entries and sending webhook updates.

## Features

- **6 Admin-Only Buttons:**
  1. 🔗 **Set Webhook** - Configure webhook URL and name
  2. ➕ **Add Entry** - Add new loader entries via modal
  3. 🗑️ **Remove Entry** - Remove entries via dropdown selection
  4. 📋 **View Entries** - View all entries with pagination
  5. 📤 **Send to Webhook** - Send entries via webhook with role mentions
  6. ⚙️ **Settings** - View current configuration

- **SQLite Database** - Persistent storage for settings and entries
- **Interactive Modals** - Clean data entry forms
- **Dropdown Selection** - Easy entry removal
- **Webhook Integration** - Send formatted updates to any webhook
- **Role Mentions** - Configure roles to ping when sending updates

## Setup

1. **Install Dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure Environment:**
   ```bash
   cp .env.example .env
   # Edit .env with your Discord token and settings
   ```

3. **Run the Bot:**
   ```bash
   python main.py
   ```

## Commands

| Command | Description | Permission |
|---------|-------------|------------|
| `,lp` | Open the Loader Panel | Admin only |
| `,lpadd <title> [description] [url]` | Quickly add entry | Admin only |
| `,lpsetroles <@role1 @role2 ...>` | Set mention roles | Admin only |

## Database Schema

### loader_settings
- `guild_id` - Primary key
- `webhook_url` - Discord webhook URL
- `webhook_name` - Custom webhook name
- `mention_role_ids` - Comma-separated role IDs to mention
- `created_at` - Timestamp

### loader_entries
- `id` - Auto-increment primary key
- `guild_id` - Guild this entry belongs to
- `title` - Entry title
- `description` - Entry description
- `download_url` - Optional download link
- `image_url` - Optional image URL
- `created_by` - User ID who created the entry
- `created_at` - Timestamp
- `is_active` - Soft delete flag

## Architecture

```
loader-panel/
├── main.py           # Bot entry point, views, modals, cog
├── database.py       # SQLite database layer
├── helpers.py        # Utility functions
├── config.py         # Configuration and colors
├── requirements.txt  # Dependencies
├── .env.example      # Environment template
└── README.md         # This file
```

## Security

- All panel buttons require Administrator permission
- Webhook validation before saving
- Confirmation required for destructive actions
- Soft delete for entries (can be recovered)
