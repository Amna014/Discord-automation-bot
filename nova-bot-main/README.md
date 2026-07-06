# Discord Creator Onboarding Bot

A Python bot that automates creator verification, GMV-based role assignment,
and onboarding for Discord communities.

---

## Features

- Assigns `Unverified` role on join — restricts server access automatically
- Sends 5 onboarding questions via DM
- Auto-detects GMV tier and assigns the matching creator role
- Posts approval embed with ✅/❌ buttons to your mod channel
- Moderator prefix commands: `!approve`, `!reject`, `!pending`, `!userinfo`
- FastAPI admin dashboard at `http://localhost:8000/docs`
- All responses stored in `data/users.json`

---

## Quick Start

### 1. Clone / open in VS Code
```bash
cd discord-onboarding-bot
```

### 2. Create virtual environment
```bash
python -m venv venv

# Windows
venv\Scripts\activate

# Mac / Linux
source venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure environment
```bash
cp .env.example .env
# Edit .env and fill in your values
```

### 5. Discord Developer Portal setup
1. Go to https://discord.com/developers/applications → New Application
2. Bot tab → Add Bot → copy **Token** → paste into `.env`
3. Enable all three **Privileged Gateway Intents**
4. OAuth2 → URL Generator → scopes: `bot`, `applications.commands`
5. Permissions: `Manage Roles`, `Send Messages`, `Read Messages`
6. Open the invite URL and add the bot to your server

### 6. Discord server setup (do this before running)
Create these **roles** in your server (Server Settings → Roles):

| Role name       | Purpose                              |
|-----------------|--------------------------------------|
| Unverified      | Auto-assigned on join, limited access |
| Member          | Full server access after approval    |
| New Creator     | GMV $0+                              |
| Rising Creator  | GMV $10,000+                         |
| Pro Creator     | GMV $50,000+                         |
| Elite Creator   | GMV $100,000+                        |

Set **channel permissions**:
- `#welcome` and `#verification` → allow `Unverified` to view and send
- All other channels → deny `Unverified`

Copy the **Role IDs** and **Channel IDs** into `.env`.

> ⚠️ The bot's role must be **higher** than all the above roles in the role list.

### 7. Run the bot
```bash
python main.py
```

### 8. Run the admin dashboard (optional, separate terminal)
```bash
uvicorn api:app --reload --port 8000
```
Open http://localhost:8000/docs

---

## Moderator Commands

| Command              | Description                          |
|----------------------|--------------------------------------|
| `!approve <user_id>` | Approve a user, grant Member role    |
| `!reject <user_id>`  | Reject and kick a user               |
| `!pending`           | List all pending verifications       |
| `!userinfo <user_id>`| Show a user's onboarding answers     |

---

## Project Structure

```
discord-onboarding-bot/
├── main.py              # Bot entry point
├── api.py               # FastAPI admin dashboard
├── config.py            # All settings in one place
├── database.py          # JSON read/write helpers
├── cogs/
│   ├── onboarding.py    # Join event, DM flow, approval buttons
│   ├── verification.py  # !approve / !reject / !pending commands
│   └── roles.py         # GMV parsing + role assignment
├── data/
│   └── users.json       # Auto-created on first run
├── .env                 # Your secrets (never commit)
├── .env.example         # Template for .env
├── requirements.txt
└── .vscode/
    ├── launch.json      # F5 run configs
    └── settings.json    # Python interpreter path
```

---

## Customisation

**Change the onboarding questions** — edit `ONBOARDING_QUESTIONS` in `config.py`.

**Change GMV tiers** — edit `GMV_TIERS` in `config.py`. Each tier needs a matching role name in your Discord server.

**Scale to a real database** — replace `database.py` with `aiosqlite` or `SQLAlchemy`. The function signatures stay the same; only the internals change.
