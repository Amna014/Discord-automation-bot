import os
from dotenv import load_dotenv

load_dotenv()

# ── Bot credentials ───────────────────────────────────────────────────────────
TOKEN = os.getenv("DISCORD_TOKEN")
SHEET_NAME = os.getenv("GOOGLE_SHEET_NAME", "Nova Bot Logger")
SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "")

# ── Role names — bot looks for these in any server ───────────────────────────
# If they don't exist, bot creates them automatically
UNVERIFIED_ROLE_NAME = "Unverified"
MEMBER_ROLE_NAME     = "Member"
MODERATOR_ROLE_NAME  = "Moderator"

# ── Channel names — bot looks for these in any server ────────────────────────
# If they don't exist, bot creates them automatically
MOD_CHANNEL_NAME         = "mod-approvals"
LOG_CHANNEL_NAME         = "logs"

# ── Verification fallback channel ─────────────────────────────────────────────
# Bot posts here if it can't DM a user.
# It checks these names in order and uses the first one it finds.
VERIFICATION_FALLBACK_CHANNELS = [
    "verification",
    "start-here",
    "welcome",
    "general",
]

# ── Welcome channel ───────────────────────────────────────────────────────────
# Bot posts welcome message here when user joins.
# Checks these names in order, uses first match.
WELCOME_CHANNEL_NAMES = [
    "welcome",
    "start-here",
    "introductions",
    "new-members",
    "general",
]

# ── GMV tiers (highest first) ────────────────────────────────────────────────
GMV_TIERS = [
    {"min": 100_000, "role": "$100,000+ GMV"},
    {"min": 50_000,  "role": "$50,000+ GMV"},
    {"min": 10_000,  "role": "$10,000+ GMV"},
    {"min": 1_000,   "role": "$1,000+ GMV"},
    {"min": 0,       "role": "Verified"},
]

# ── Response timeout (seconds) ───────────────────────────────────────────────
RESPONSE_TIMEOUT = 1800  # 5 minutes per question