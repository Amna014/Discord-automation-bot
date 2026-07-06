"""
database.py — JSON-based persistent storage for user onboarding data.
"""

import json
import os
from datetime import datetime, timezone

DB_FILE = "data/users.json"


def _load() -> dict:
    os.makedirs("data", exist_ok=True)
    if not os.path.exists(DB_FILE):
        return {}
    with open(DB_FILE, "r", encoding="utf-8") as f:
        content = f.read().strip()
        if not content:
            return {}
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            backup = DB_FILE + ".bak"
            os.replace(DB_FILE, backup)
            print(f"⚠️  users.json corrupted — backed up to {backup}, starting fresh.")
            return {}


def _save(data: dict) -> None:
    os.makedirs("data", exist_ok=True)
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def save_incomplete_user(user_id: int, guild_id: int, guild_name: str, username: str) -> None:
    """
    Save a user who just joined but hasn't completed onboarding yet.
    This allows the reminder system to track and DM them later.
    Only saves if user doesn't already have a record.
    """
    data = _load()
    key  = str(user_id)
    if key not in data:
        data[key] = {
            "username":       username,
            "user_id":        user_id,
            "guild_id":       guild_id,
            "guild_name":     guild_name,
            "responses":      {},
            "status":         "incomplete",
            "gmv_role":       "",
            "joined_at":      datetime.now(timezone.utc).isoformat(),
            "reviewed_at":    None,
            "reminders_sent": 0,
        }
        _save(data)


def save_user_response(user_id: int, guild_id: int, guild_name: str,
                       username: str, responses: dict, gmv_role: str = "") -> None:
    """Store completed onboarding responses with status 'pending'."""
    data = _load()
    # Preserve join time and reminders_sent from incomplete record if exists
    existing       = data.get(str(user_id), {})
    reminders_sent = existing.get("reminders_sent", 0)
    joined_at      = existing.get("joined_at", datetime.now(timezone.utc).isoformat())

    data[str(user_id)] = {
        "username":       username,
        "user_id":        user_id,
        "guild_id":       guild_id,
        "guild_name":     guild_name,
        "responses":      responses,
        "status":         "pending",
        "gmv_role":       gmv_role,
        "joined_at":      joined_at,
        "reviewed_at":    None,
        "reminders_sent": reminders_sent,
    }
    _save(data)


def get_user(user_id: int) -> dict | None:
    return _load().get(str(user_id))


def update_status(user_id: int, status: str) -> None:
    data = _load()
    key  = str(user_id)
    if key in data:
        data[key]["status"]      = status
        data[key]["reviewed_at"] = datetime.now(timezone.utc).isoformat()
        _save(data)


def get_all_pending() -> dict:
    return {uid: u for uid, u in _load().items() if u["status"] == "pending"}


def get_all_users() -> dict:
    return _load()


def delete_user(user_id: int) -> bool:
    data = _load()
    key  = str(user_id)
    if key in data:
        del data[key]
        _save(data)
        return True
    return False