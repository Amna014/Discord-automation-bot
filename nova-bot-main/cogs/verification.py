"""
cogs/verification.py — Moderator commands (multi-server).
"""

import discord
from discord.ext import commands

import config
from database import get_user, update_status, get_all_pending


def is_mod():
    async def predicate(ctx: commands.Context):
        return ctx.author.guild_permissions.manage_guild
    return commands.check(predicate)


class Verification(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="approve")
    @is_mod()
    async def approve(self, ctx: commands.Context, user_id: int):
        guild  = ctx.guild
        member = guild.get_member(user_id)

        if not member:
            await ctx.send(f"⚠️ Member `{user_id}` not found — they may have left.")
            return

        unverified_role = discord.utils.get(guild.roles, name=config.UNVERIFIED_ROLE_NAME)
        member_role     = discord.utils.get(guild.roles, name=config.MEMBER_ROLE_NAME)

        if not member_role:
            await ctx.send(f"⚠️ `{config.MEMBER_ROLE_NAME}` role not found — run `/setup` first.")
            return

        if unverified_role:
            await member.remove_roles(unverified_role, reason="Manual approval")
        await member.add_roles(member_role, reason="Manual approval")
        update_status(user_id, "approved")

        try:
            await member.send("🎉 **Your verification has been approved!** Welcome to the community.")
        except discord.Forbidden:
            pass

        await ctx.send(f"✅ **{member.display_name}** approved and granted Member access.")

    @commands.command(name="reject")
    @is_mod()
    async def reject(self, ctx: commands.Context, user_id: int):
        guild  = ctx.guild
        member = guild.get_member(user_id)
        update_status(user_id, "rejected")

        if member:
            try:
                await member.send(
                    "❌ **Your verification was not approved.**\n"
                    "Contact a moderator if you believe this is a mistake."
                )
            except discord.Forbidden:
                pass
            await member.kick(reason="Verification rejected")
            await ctx.send(f"❌ **{member.display_name}** rejected and removed.")
        else:
            await ctx.send(f"❌ User `{user_id}` not found. Status updated to rejected.")

    @commands.command(name="pending")
    @is_mod()
    async def pending(self, ctx: commands.Context):
        users = get_all_pending()
        if not users:
            await ctx.send("✅ No pending verifications.")
            return

        lines     = [f"• **{u['username']}** — {u.get('guild_name','?')} (ID: `{uid}`)" for uid, u in users.items()]
        page_size = 20
        pages     = [lines[i:i + page_size] for i in range(0, len(lines), page_size)]

        for i, page in enumerate(pages):
            embed = discord.Embed(
                title=f"⏳ Pending Verifications ({len(lines)} total)" if i == 0 else f"⏳ Pending (page {i+1})",
                description="\n".join(page),
                color=discord.Color.orange(),
            )
            if len(pages) > 1:
                embed.set_footer(text=f"Page {i+1} of {len(pages)}")
            await ctx.send(embed=embed)

    @commands.command(name="userinfo")
    @is_mod()
    async def userinfo(self, ctx: commands.Context, user_id: int):
        user = get_user(user_id)
        if not user:
            await ctx.send(f"❌ No data found for user `{user_id}`.")
            return

        r = user.get("responses", {})
        embed = discord.Embed(
            title=f"📋 User Info: {user['username']}",
            color=discord.Color.blurple()
        )
        embed.add_field(name="👤 Full Name",        value=r.get("full_name",        "—"), inline=True)
        embed.add_field(name="📞 Phone",            value=r.get("phone",            "—"), inline=True)
        embed.add_field(name="💬 SMS Consent",      value=r.get("sms_consent",      "—"), inline=True)
        embed.add_field(name="📧 Email",            value=r.get("email",            "—"), inline=True)
        embed.add_field(name="📨 Email Consent",    value=r.get("email_consent",    "—"), inline=True)
        embed.add_field(name="🌍 Region",           value=r.get("region",           "—"), inline=True)
        embed.add_field(name="🎵 TikTok Handle",    value=r.get("tiktok_handle",    "—"), inline=True)
        embed.add_field(name="🎨 Content Category", value=r.get("content_category", "—"), inline=True)
        embed.add_field(name="💰 Total GMV",        value=f"${r.get('total_gmv', 0):,}", inline=True)
        embed.add_field(name="🏷️ Brand GMV",        value=f"${r.get('brand_gmv', 0):,}", inline=True)
        embed.add_field(name="🏅 GMV Role",         value=user.get("gmv_role",      "—"), inline=True)
        embed.add_field(name="📊 Status",           value=user.get("status",        "—"), inline=True)
        embed.add_field(name="🏠 Server",           value=user.get("guild_name",    "—"), inline=True)
        embed.add_field(name="📅 Joined At",        value=user.get("joined_at",     "—"), inline=True)
        await ctx.send(embed=embed)

    @approve.error
    @reject.error
    @pending.error
    @userinfo.error
    async def mod_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.CheckFailure):
            await ctx.send("🚫 You don't have permission to use this command.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f"⚠️ Usage: `!{ctx.command.name} <user_id>`")
        else:
            await ctx.send(f"❌ Error: {error}")


async def setup(bot: commands.Bot):
    await bot.add_cog(Verification(bot))