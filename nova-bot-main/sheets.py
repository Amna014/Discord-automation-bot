"""
sheets.py — Google Sheets integration for Nova Bot.

- Uses Sheet ID directly — no Google Drive API needed
- Creates a tab per server named after the server
- Adds correct headers matching the Jonny Master Log format
- Appends a new row every time someone completes onboarding
"""

import json
import os
from datetime import datetime, timezone

import gspread
from google.oauth2.service_account import Credentials

import config

# ── Google Sheets scope only — no Drive needed ────────────────────────────────
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
]

# ── Column headers (matching Jonny Master Log exactly) ────────────────────────
HEADERS = [
    "Timestamp",
    "Guild Name",
    "Discord Username",
    "Full Name",
    "Phone",
    "SMS Consent",
    "Email",
    "Email Consent",
    "Region",
    "TikTok Handle",
    "Primary Content Category",
    "Total GMV (30d)",
    "Brand GMV (30d)",
    "Roles Added",
    "Source",
    "Discord User ID",
]


def _get_credentials() -> Credentials:
    """
    Load Google credentials from:
    1. GOOGLE_CREDENTIALS env var (Railway production)
    2. credentials.json file (local development)
    """
    creds_env = os.getenv("GOOGLE_CREDENTIALS")
    if creds_env:
        creds_dict = json.loads(creds_env)
        return Credentials.from_service_account_info(creds_dict, scopes=SCOPES)

    creds_path = os.path.join(os.path.dirname(__file__), "credential.json")
    if not os.path.exists(creds_path):
        raise FileNotFoundError(
            "credentials.json not found. "
            "Download it from Google Cloud Console → Service Accounts → Keys."
        )
    return Credentials.from_service_account_file(creds_path, scopes=SCOPES)


def _get_or_create_tab(spreadsheet: gspread.Spreadsheet, tab_name: str) -> gspread.Worksheet:
    """
    Find a worksheet tab by name or create it with headers if it doesn't exist.
    """
    try:
        worksheet = spreadsheet.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(title=tab_name, rows=1000, cols=len(HEADERS))
        worksheet.append_row(HEADERS)
        print(f"✅ Created new tab: {tab_name}")
    return worksheet


def append_onboarding_row(
    guild_name: str,
    username: str,
    user_id: int,
    responses: dict,
    gmv_role: str,
    auto_approved: bool,
) -> bool:
    """
    Append a new row to the server's tab in the Google Sheet.
    Uses Sheet ID directly — no Drive API needed.
    Returns True on success, False on failure.
    """
    try:
        if not config.SHEET_ID:
            print("⚠️  GOOGLE_SHEET_ID not set in .env — skipping Sheets update.")
            return False

        creds       = _get_credentials()
        client      = gspread.authorize(creds)
        spreadsheet = client.open_by_key(config.SHEET_ID)
        worksheet   = _get_or_create_tab(spreadsheet, guild_name)

        # Build roles added string
        roles = []
        if auto_approved:
            roles.append("Member")
        if gmv_role:
            roles.append(gmv_role)
        roles_str = ", ".join(roles) if roles else "Pending"

        # Build row matching HEADERS exactly
        row = [
            datetime.now(timezone.utc).isoformat(),
            guild_name,
            username,
            responses.get("full_name",        ""),
            responses.get("phone",            ""),
            responses.get("sms_consent",      ""),
            responses.get("email",            ""),
            responses.get("email_consent",    ""),
            responses.get("region",           ""),
            responses.get("tiktok_handle",    ""),
            responses.get("content_category", ""),
            responses.get("total_gmv",        0),
            responses.get("brand_gmv",        0),
            roles_str,
            "Completed Onboarding",
            str(user_id),
        ]

        worksheet.append_row(row)
        print(f"✅ Appended row to '{guild_name}' tab for {username}")
        return True

    except FileNotFoundError as e:
        print(f"❌ Sheets credentials error: {e}")
        return False
    except gspread.exceptions.APIError as e:
        print(f"❌ Sheets API error for {username}: {e}")
        return False
    except Exception as e:
        print(f"❌ Sheets error for {username}: {e}")
        return False