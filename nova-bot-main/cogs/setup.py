"""
cogs/setup.py

Smart server setup:
- Checks what exists before creating anything
- Only creates roles/channels that are missing
- Never duplicates or overwrites existing ones
- Posts a detailed report of what was done
"""

import discord
from discord.ext import commands
import config

# ── Minimum required roles ────────────────────────────────────────────────────
REQUIRED_ROLES = [
    {"name": "Moderator",      "color": discord.Color.blue(),    "hoist": True,  "permissions": discord.Permissions(manage_guild=True)},
    {"name": "Member",         "color": discord.Color.green(),   "hoist": True,  "permissions": discord.Permissions()},
    {"name": "Unverified",     "color": discord.Color.red(),     "hoist": True,  "permissions": discord.Permissions()},
    {"name": "Elite Creator",  "color": discord.Color.gold(),    "hoist": False, "permissions": discord.Permissions()},
    {"name": "Pro Creator",    "color": discord.Color.purple(),  "hoist": False, "permissions": discord.Permissions()},
    {"name": "Rising Creator", "color": discord.Color.teal(),    "hoist": False, "permissions": discord.Permissions()},
    {"name": "New Creator",    "color": discord.Color.greyple(), "hoist": False, "permissions": discord.Permissions()},
]

# ── Minimum required channels ─────────────────────────────────────────────────
REQUIRED_CHANNELS = [
    {"name": "mod-approvals", "topic": "Nova Bot — moderator approval queue.",  "mod_only": True},
    {"name": "logs",          "topic": "Nova Bot — activity logs.",             "mod_only": True},
]


async def run_setup(guild: discord.Guild) -> dict:
    """
    Smart setup — only creates what's missing.
    Returns a detailed report dict.
    """
    report = {
        "roles_created":    [],
        "roles_existing":   [],
        "channels_created": [],
        "channels_existing":[],
        "errors":           [],
    }

    # ── Step 1: Roles ─────────────────────────────────────────────────────────
    for role_def in REQUIRED_ROLES:
        existing = discord.utils.get(guild.roles, name=role_def["name"])
        if existing:
            report["roles_existing"].append(role_def["name"])
            continue
        try:
            await guild.create_role(
                name=role_def["name"],
                color=role_def["color"],
                hoist=role_def["hoist"],
                permissions=role_def["permissions"],
                reason="Nova Bot auto-setup",
            )
            report["roles_created"].append(role_def["name"])
        except discord.Forbidden:
            report["errors"].append(f"Cannot create role '{role_def['name']}' — missing permissions.")
        except Exception as e:
            report["errors"].append(f"Error creating role '{role_def['name']}': {e}")

    # Re-fetch so we can use newly created roles in channel overwrites
    await guild.fetch_roles()
    unverified_role = discord.utils.get(guild.roles, name=config.UNVERIFIED_ROLE_NAME)
    mod_role        = discord.utils.get(guild.roles, name=config.MODERATOR_ROLE_NAME)

    # ── Step 2: Required channels (mod-approvals, logs) ───────────────────────
    for ch_def in REQUIRED_CHANNELS:
        existing = discord.utils.get(guild.text_channels, name=ch_def["name"])
        if existing:
            report["channels_existing"].append(ch_def["name"])
            continue
        try:
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
            }
            if ch_def.get("mod_only") and mod_role:
                overwrites[mod_role] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True
                )

            await guild.create_text_channel(
                name=ch_def["name"],
                topic=ch_def.get("topic", ""),
                overwrites=overwrites,
                reason="Nova Bot auto-setup",
            )
            report["channels_created"].append(ch_def["name"])
        except discord.Forbidden:
            report["errors"].append(f"Cannot create '#{ch_def['name']}' — missing permissions.")
        except Exception as e:
            report["errors"].append(f"Error creating '#{ch_def['name']}': {e}")

    # ── Step 3: Restrict existing channels from Unverified ───────────────────
    # Only update channels that don't already have Unverified restrictions
    if unverified_role:
        skip_channels = {"mod-approvals", "logs"}
        # Also skip verification fallback channels
        skip_channels.update(config.VERIFICATION_FALLBACK_CHANNELS)
        skip_channels.update(config.WELCOME_CHANNEL_NAMES)

        for ch in guild.text_channels:
            if ch.name in skip_channels:
                continue
            # Check if Unverified already has an overwrite
            existing_overwrite = ch.overwrites_for(unverified_role)
            if existing_overwrite.view_channel is False:
                continue  # already restricted
            try:
                await ch.set_permissions(
                    unverified_role,
                    view_channel=False,
                    send_messages=False,
                    reason="Nova Bot — restricting Unverified role",
                )
            except discord.Forbidden:
                pass  # skip silently if no permission

    return report


def _build_report_embed(guild: discord.Guild, report: dict) -> discord.Embed:
    has_errors = bool(report["errors"])
    embed = discord.Embed(
        title="🤖 Nova Bot — Setup Report",
        description=f"Setup complete for **{guild.name}**!",
        color=discord.Color.orange() if has_errors else discord.Color.green(),
    )

    if report["roles_created"]:
        embed.add_field(
            name="✅ Roles Created",
            value="\n".join(f"• {r}" for r in report["roles_created"]),
            inline=True,
        )
    if report["roles_existing"]:
        embed.add_field(
            name="☑️ Roles Already Existed",
            value="\n".join(f"• {r}" for r in report["roles_existing"]),
            inline=True,
        )
    if report["channels_created"]:
        embed.add_field(
            name="✅ Channels Created",
            value="\n".join(f"• #{c}" for c in report["channels_created"]),
            inline=True,
        )
    if report["channels_existing"]:
        embed.add_field(
            name="☑️ Channels Already Existed",
            value="\n".join(f"• #{c}" for c in report["channels_existing"]),
            inline=True,
        )
    if has_errors:
        embed.add_field(
            name="⚠️ Issues",
            value="\n".join(f"• {e}" for e in report["errors"]),
            inline=False,
        )
        embed.add_field(
            name="💡 Fix",
            value="Make sure **Nova Bot's role is at the top** of Server Settings → Roles.",
            inline=False,
        )

    embed.set_footer(text="Nova Bot is ready! New members will be automatically onboarded.")
    return embed


class Setup(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        print(f"📥 Joined: {guild.name} (ID: {guild.id})")
        report = await run_setup(guild)
        embed  = _build_report_embed(guild, report)

        # Post in first available channel bot can write to
        for ch in guild.text_channels:
            try:
                await ch.send(embed=embed)
                break
            except discord.Forbidden:
                continue

    @discord.app_commands.command(name="setup", description="Set up Nova Bot — creates missing roles and channels only.")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def setup_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer()
        report = await run_setup(interaction.guild)
        embed  = _build_report_embed(interaction.guild, report)
        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="checksetup", description="Check Nova Bot setup status for this server.")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def check_setup(self, interaction: discord.Interaction):
        guild = interaction.guild
        lines = []

        for r in REQUIRED_ROLES:
            exists = discord.utils.get(guild.roles, name=r["name"])
            lines.append(f"{'✅' if exists else '❌'} Role: **{r['name']}**")

        for c in REQUIRED_CHANNELS:
            exists = discord.utils.get(guild.text_channels, name=c["name"])
            lines.append(f"{'✅' if exists else '❌'} Channel: **#{c['name']}**")

        # Check welcome channel
        welcome_found = any(
            discord.utils.get(guild.text_channels, name=n)
            for n in config.WELCOME_CHANNEL_NAMES
        )
        lines.append(f"{'✅' if welcome_found else '⚠️'} Welcome channel: **{'found' if welcome_found else 'not found — will use first available'}**")

        embed = discord.Embed(
            title="🔍 Nova Bot Setup Status",
            description="\n".join(lines),
            color=discord.Color.blurple(),
        )
        embed.set_footer(text="Run /setup to fix any missing items.")
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Setup(bot))