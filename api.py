"""
api.py — FastAPI admin dashboard for moderators.

Run with:  uvicorn api:app --reload --port 8000
Then open: http://localhost:8000/docs  (Swagger UI — free, auto-generated)

Endpoints:
  GET  /              — health check
  GET  /users         — all user records
  GET  /users/pending — pending verifications only
  GET  /users/{id}    — single user record
  POST /users/{id}/approve
  POST /users/{id}/reject
  DELETE /users/{id}  — remove record
"""

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from database import get_all_users, get_all_pending, get_user, update_status, delete_user

app = FastAPI(
    title="Discord Onboarding Bot — Admin API",
    description="Moderator dashboard for creator verification management.",
    version="1.0.0",
)

# Allow local dashboard / future frontend to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:8000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse, tags=["Health"])
def root():
    pending = len(get_all_pending())
    total = len(get_all_users())
    return f"""
    <html><body style="font-family:sans-serif;padding:2rem;background:#f5f5f5;">
      <h1>🤖 Discord Onboarding Bot — Admin</h1>
      <p>Bot is running. Use the endpoints below or visit
         <a href="/docs">/docs</a> for the interactive panel.</p>
      <ul>
        <li>Total users: <strong>{total}</strong></li>
        <li>Pending review: <strong>{pending}</strong></li>
      </ul>
    </body></html>
    """


# ── Users ─────────────────────────────────────────────────────────────────────

@app.get("/users", tags=["Users"])
def list_all_users():
    """Return all onboarding records."""
    return get_all_users()


@app.get("/users/pending", tags=["Users"])
def list_pending():
    """Return only users with status = pending."""
    return get_all_pending()


@app.get("/users/{user_id}", tags=["Users"])
def get_one_user(user_id: int):
    user = get_user(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


# ── Actions ───────────────────────────────────────────────────────────────────

@app.post("/users/{user_id}/approve", tags=["Actions"])
def approve_user(user_id: int):
    """
    Mark a user as approved in the database.
    NOTE: This only updates the DB — it does NOT assign Discord roles.
    For full approval including Discord role changes, use the mod-channel buttons
    or the !approve command in Discord.
    """
    if not get_user(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    update_status(user_id, "approved")
    return {"status": "approved", "user_id": user_id}


@app.post("/users/{user_id}/reject", tags=["Actions"])
def reject_user(user_id: int):
    """
    Mark a user as rejected in the database.
    NOTE: This only updates the DB — it does NOT kick the user from Discord.
    Use the mod channel buttons or !reject command in Discord for full rejection.
    """
    if not get_user(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    update_status(user_id, "rejected")
    return {"status": "rejected", "user_id": user_id}


@app.delete("/users/{user_id}", tags=["Actions"])
def remove_user(user_id: int):
    """Permanently delete a user record from the database."""
    if not delete_user(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    return {"deleted": True, "user_id": user_id}