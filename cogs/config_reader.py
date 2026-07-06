"""
cogs/config_reader.py

Reads pinned messages from #nova-config channel in each server.
Nova auto-updates her knowledge every hour from these pinned messages.

Format for pinned message in #nova-config:
BRAND: ScaleHouse
DESCRIPTION: We help TikTok creators find brand deals
PRODUCTS: TikTok campaigns, samples, creator resources
WELCOME: Hey! Welcome to ScaleHouse!
CAMPAIGNS_CHANNEL: #campaigns
SAMPLES_CHANNEL: #request-sample
SUPPORT_CHANNEL: #create-ticket
INSTRUCTIONS: Any custom instructions for Nova here

Nova reads this every hour and updates server context automatically.
"""

import json
import os
import re

import discord
from discord.ext import commands, tasks

CONFIG_CHANNEL_NAME = "nova-config"

SUPPORTED_KEYS = {
    "BRAND":              "brand_name",
    "DESCRIPTION":        "description",
    "PRODUCTS":           "products",
    "WELCOME":            "welcome_message",
    "CAMPAIGNS_CHANNEL":  "campaigns_channel",
    "SAMPLES_CHANNEL":    "samples_channel",
    "SUPPORT_CHANNEL":    "support_channel",
    "INSTRUCTIONS":       "custom_instructions",
}

BASE_DIR     = os.path.dirname(os.path.dirname(__file__))
CONFIGS_PATH = os.path.join(BASE_DIR, "server_configs.json")


def _load_configs() -> dict:
    if not os.path.exists(CONFIGS_PATH):
        return {}
    try:
        with open(CONFIGS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_configs(data: dict) -> None:
    with open(CONFIGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _parse_config_message(content: str) -> dict:
    """Parse KEY: value lines from pinned message."""
    result = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([A-Z_]+)\s*:\s*(.+)$", line)
        if match:
            key   = match.group(1).strip().upper()
            value = match.group(2).strip()
            if key in SUPPORTED_KEYS:
                result[SUPPORTED_KEYS[key]] = value
    return result


class ConfigReader(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.read_configs.start()
        print("✅ Config reader started — checking #nova-config every hour")

    def cog_unload(self):
        self.read_configs.cancel()

    @tasks.loop(hours=1)
    async def read_configs(self):
        for guild in self.bot.guilds:
            await self._update_guild_config(guild)

    @read_configs.before_loop
    async def before_read(self):
        await self.bot.wait_until_ready()
        await self.read_configs()

    async def _update_guild_config(self, guild: discord.Guild):
        config_ch = discord.utils.get(guild.text_channels, name=CONFIG_CHANNEL_NAME)
        if not config_ch:
            return

        try:
            pins = await config_ch.pins()
            if not pins:
                return

            pinned_msg = pins[0]
            parsed     = _parse_config_message(pinned_msg.content)
            if not parsed:
                return

            configs    = _load_configs()
            guild_name = guild.name
            existing   = configs.get(guild_name, {})
            existing.update(parsed)

            # Handle channels
            channels = existing.get("key_channels", {})
            for field, key in [("campaigns_channel", "campaigns"),
                                ("samples_channel",   "samples"),
                                ("support_channel",   "support")]:
                if field in existing:
                    channels[key] = existing.pop(field)
            existing["key_channels"] = channels

            # Handle instructions
            if "custom_instructions" in existing:
                rules       = existing.get("rules", [])
                instruction = existing.pop("custom_instructions")
                if instruction not in rules:
                    rules.append(instruction)
                existing["rules"] = rules

            configs[guild_name] = existing
            _save_configs(configs)
            print(f"✅ Config updated for {guild_name} from #nova-config")

        except discord.Forbidden:
            print(f"⚠️  Cannot read pins in {guild.name} #nova-config — missing permissions")
        except Exception as e:
            print(f"❌ Config read error for {guild.name}: {e}")

    @discord.app_commands.command(
        name="readconfig",
        description="Force Nova to re-read the #nova-config pinned message now"
    )
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def read_config_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self._update_guild_config(interaction.guild)
        await interaction.followup.send(
            "✅ Nova re-read **#nova-config** and updated her knowledge!\n"
            "Use `/novacontext` to verify what she knows now.",
            ephemeral=True
        )

    @discord.app_commands.command(
        name="configtemplate",
        description="Show the template to paste in #nova-config"
    )
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def config_template(self, interaction: discord.Interaction):
        template = (
            "```\n"
            "BRAND: Your Brand Name\n"
            "DESCRIPTION: What your community is about\n"
            "PRODUCTS: What you offer (campaigns, samples, etc.)\n"
            "WELCOME: Custom welcome message for new members\n"
            "CAMPAIGNS_CHANNEL: #campaigns\n"
            "SAMPLES_CHANNEL: #request-sample\n"
            "SUPPORT_CHANNEL: #create-ticket\n"
            "INSTRUCTIONS: Any specific instructions for Nova\n"
            "```\n\n"
            "**How to use:**\n"
            "1. Create a private `#nova-config` channel (admins only)\n"
            "2. Paste the template above and fill in your details\n"
            "3. **Pin the message** (right-click → Pin Message)\n"
            "4. Nova reads it every hour automatically\n"
            "5. Run `/readconfig` to apply changes immediately\n"
            "6. Run `/novacontext` to verify Nova's updated knowledge"
        )
        embed = discord.Embed(
            title="📋 Nova Config Template",
            description=template,
            color=discord.Color.blurple()
        )
        embed.set_footer(text="Pin this in #nova-config and Nova reads it automatically!")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ConfigReader(bot))