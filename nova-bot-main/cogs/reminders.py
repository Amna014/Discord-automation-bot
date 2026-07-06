"""
cogs/reminders.py

Sends reminder DMs to users who haven't completed onboarding.

Schedule:
  - 24 hours after joining → Reminder 1
  - 48 hours after joining → Reminder 2 (final)
  - No kicks — user stays until they verify themselves

Tracks sent reminders to avoid duplicates.
"""

import asyncio
from datetime import datetime, timezone, timedelta

import discord
from discord.ext import commands, tasks

import config
from database import get_all_users, update_status, _load, _save

# ── How long to wait before each reminder ────────────────────────────────────
REMINDER_1_HOURS = 24
REMINDER_2_HOURS = 48

# ── Reminder messages ─────────────────────────────────────────────────────────
REMINDER_1 = """
👋 Hey **{username}**!

Just a friendly reminder — you still haven't completed your verification for **{guild_name}**!

It only takes **2-3 minutes** to answer the questions and unlock full access to the server. 🚀

To get started, just **rejoin the server** and I'll walk you through it, or if you're still in the server, DM me and type **start** to begin!

See you inside! 💪
""".strip()

REMINDER_2 = """
⏰ Hey **{username}**!

So we noticed you still haven't completed your verification for **{guild_name}**.

This is your **last reminder** to complete your verification please!.

You're one step away from getting full access to:
- 📣 Campaigns and brand deals
- 💬 Community chat
- 🏆 Creator leaderboard
- And much more!

Complete your verification now — just **rejoin the server** or DM me **start** to begin!

We'd love to have you fully onboarded 🎉
""".strip()


class Reminders(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.check_reminders.start()
        print("✅ Reminder task started — checking every hour")

    def cog_unload(self):
        self.check_reminders.cancel()

    @tasks.loop(hours=1)
    async def check_reminders(self):
        """Runs every hour — checks for users who need reminders."""
        now = datetime.now(timezone.utc)
        data = _load()

        for user_id_str, user in data.items():
            # Only check pending/incomplete users
            if user.get("status") not in ("pending", "incomplete"):
                continue

            # Skip if already sent both reminders
            reminders_sent = user.get("reminders_sent", 0)
            if reminders_sent >= 2:
                continue

            # Parse join time
            joined_at_str = user.get("joined_at")
            if not joined_at_str:
                continue

            try:
                joined_at = datetime.fromisoformat(joined_at_str)
            except Exception:
                continue

            hours_since_join = (now - joined_at).total_seconds() / 3600

            # Determine which reminder to send
            should_send = False
            reminder_num = 0

            if reminders_sent == 0 and hours_since_join >= REMINDER_1_HOURS:
                should_send = True
                reminder_num = 1
            elif reminders_sent == 1 and hours_since_join >= REMINDER_2_HOURS:
                should_send = True
                reminder_num = 2

            if not should_send:
                continue

            # Get the user from Discord
            user_id = int(user_id_str)
            discord_user = self.bot.get_user(user_id)

            if not discord_user:
                try:
                    discord_user = await self.bot.fetch_user(user_id)
                except Exception:
                    continue

            # Get guild name
            guild_name = user.get("guild_name", "our server")
            username   = user.get("username", discord_user.display_name)

            # Send reminder DM
            try:
                message = REMINDER_1 if reminder_num == 1 else REMINDER_2
                await discord_user.send(message.format(
                    username   = discord_user.display_name,
                    guild_name = guild_name,
                ))

                # Update reminders_sent count
                data[user_id_str]["reminders_sent"] = reminders_sent + 1
                _save(data)

                print(f"📨 Reminder {reminder_num} sent to {username} ({guild_name})")

            except discord.Forbidden:
                # User has DMs disabled — skip silently
                print(f"⚠️  Cannot DM {username} — DMs disabled")
            except Exception as e:
                print(f"❌ Reminder error for {username}: {e}")

    @check_reminders.before_loop
    async def before_reminders(self):
        """Wait for bot to be ready before starting."""
        await self.bot.wait_until_ready()
        # Wait 1 minute after startup before first check
        await asyncio.sleep(60)


async def setup(bot: commands.Bot):
    await bot.add_cog(Reminders(bot))