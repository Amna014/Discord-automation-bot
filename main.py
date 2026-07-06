"""
main.py — Nova Bot entry point.
Run with: python main.py
"""

import asyncio
import logging

import discord
from discord.ext import commands
import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("bot")

intents = discord.Intents.default()
intents.members         = True
intents.message_content = True
intents.guilds          = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

COGS = [
    "cogs.setup",
    "cogs.roles",
    "cogs.onboarding",
    "cogs.verification",
    "cogs.nova_ai",
    "cogs.reminders",
    "cogs.config_reader",

]


@bot.event
async def on_ready():
    log.info(f"Logged in as {bot.user} (ID: {bot.user.id})")
    log.info(f"Active in {len(bot.guilds)} server(s): {[g.name for g in bot.guilds]}")
    try:
        synced = await bot.tree.sync()
        log.info(f"Synced {len(synced)} slash command(s).")
    except Exception as e:
        log.error(f"Failed to sync commands: {e}")
    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.watching,
            name="new creator verifications 👀"
        )
    )


@bot.event
async def on_command_error(ctx: commands.Context, error):
    if isinstance(error, commands.CommandNotFound):
        return
    log.error(f"Command error in {ctx.command}: {error}")


async def main():
    async with bot:
        for cog in COGS:
            try:
                await bot.load_extension(cog)
                log.info(f"Loaded cog: {cog}")
            except Exception as e:
                log.error(f"Failed to load cog {cog}: {e}")

        if not config.TOKEN:
            log.critical("DISCORD_TOKEN is not set in .env — aborting.")
            return

        await bot.start(config.TOKEN)


if __name__ == "__main__":
    asyncio.run(main())