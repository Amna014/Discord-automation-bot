"""
cogs/roles.py — GMV parsing and dynamic role assignment.
"""

import re
import discord
from discord.ext import commands
import config


def parse_gmv(text: str) -> int:
    text = text.lower().replace(",", "").replace("$", "").strip()
    match = re.search(r"([\d.]+)\s*([km]?)", text)
    if not match:
        return 0
    value = float(match.group(1))
    suffix = match.group(2)
    if suffix == "k":
        value *= 1_000
    elif suffix == "m":
        value *= 1_000_000
    return int(value)


def is_valid_gmv(text: str) -> bool:
    text = text.lower().replace(",", "").replace("$", "").strip()
    return bool(re.search(r"[\d.]+\s*[km]?", text))


async def assign_gmv_role(member: discord.Member, gmv: int) -> str:
    guild = member.guild
    for tier in config.GMV_TIERS:
        if gmv >= tier["min"]:
            role = discord.utils.get(guild.roles, name=tier["role"])
            if role:
                try:
                    await member.add_roles(role, reason=f"GMV tier: ${gmv:,}")
                except discord.Forbidden:
                    print(f"⚠️  Cannot assign '{tier['role']}' to {member} in {guild.name}")
            else:
                print(f"⚠️  Role '{tier['role']}' not found in {guild.name} — run /setup to create it.")
            return tier["role"]
    return ""


class Roles(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @discord.app_commands.command(name="assign_role", description="Manually assign a GMV role to a member.")
    @discord.app_commands.checks.has_permissions(manage_roles=True)
    async def assign_role(self, interaction: discord.Interaction, member: discord.Member, role_name: str):
        role = discord.utils.get(interaction.guild.roles, name=role_name)
        if not role:
            await interaction.response.send_message(f"❌ Role `{role_name}` not found.", ephemeral=True)
            return
        await member.add_roles(role)
        await interaction.response.send_message(f"✅ Assigned **{role_name}** to {member.mention}.", ephemeral=True)

    @discord.app_commands.command(name="list_tiers", description="Show all GMV tier roles and thresholds.")
    async def list_tiers(self, interaction: discord.Interaction):
        lines = [f"**{t['role']}** — ${t['min']:,}+" for t in config.GMV_TIERS]
        await interaction.response.send_message("**GMV Tiers:**\n" + "\n".join(lines), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Roles(bot))