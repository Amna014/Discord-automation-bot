"""
cogs/onboarding.py

Handles:
  - on_member_join → assigns Unverified role, starts DM flow
  - Full Jonny-style onboarding with validation & smart responses
  - Multi-server: all roles/channels looked up dynamically
  - Smart channel fallback — works with any server structure
  - Auto-approves if TikTok handle + GMV > 0, else sends to mod review
  - No sample request question — 10 questions total
  - Saves incomplete record on join for reminder system
  - User can type "start" in DM to restart onboarding anytime
"""

import asyncio
import re
import discord
from discord.ext import commands

import config
from database import save_user_response, update_status, delete_user, get_user, save_incomplete_user
from cogs.roles import assign_gmv_role, parse_gmv, is_valid_gmv
from sheets import append_onboarding_row


def _has_mod_role(interaction: discord.Interaction) -> bool:
    mod_role = discord.utils.get(interaction.guild.roles, name=config.MODERATOR_ROLE_NAME)
    return (
        (mod_role in interaction.user.roles) or
        interaction.user.guild_permissions.administrator
    )


def _get_first_channel(guild: discord.Guild, names: list) -> discord.TextChannel | None:
    for name in names:
        ch = discord.utils.get(guild.text_channels, name=name)
        if ch:
            return ch
    return None


async def _log(guild: discord.Guild, message: str):
    log_ch = discord.utils.get(guild.text_channels, name=config.LOG_CHANNEL_NAME)
    if log_ch:
        try:
            await log_ch.send(message)
        except discord.Forbidden:
            pass


def _is_valid_phone(text: str) -> bool:
    return len(re.sub(r"\D", "", text)) == 10


def _is_valid_region(text: str) -> bool:
    return text.strip().upper() in {"USA", "EUR", "UK", "AUS", "CA"}


def _is_yes_no(text: str) -> bool:
    return text.strip().lower() in {"yes", "no", "y", "n"}


def _normalize_yes_no(text: str) -> str:
    return "Yes" if text.strip().lower() in {"yes", "y"} else "No"


# Track users currently in onboarding to avoid double-starting
_active_onboarding: set[int] = set()


class ApprovalView(discord.ui.View):
    def __init__(self, user_id: int, bot: commands.Bot):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.bot = bot
        self.approve_btn.custom_id = f"approve_{user_id}"
        self.reject_btn.custom_id  = f"reject_{user_id}"

    @discord.ui.button(label="✅  Approve", style=discord.ButtonStyle.success, custom_id="approve_placeholder")
    async def approve_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not _has_mod_role(interaction):
            await interaction.response.send_message("🚫 Only **Moderators** can approve verifications.", ephemeral=True)
            return

        guild  = interaction.guild
        member = guild.get_member(self.user_id)

        if not member:
            await interaction.response.send_message("⚠️ Member not found — they may have left.", ephemeral=True)
            return

        unverified_role = discord.utils.get(guild.roles, name=config.UNVERIFIED_ROLE_NAME)
        member_role     = discord.utils.get(guild.roles, name=config.MEMBER_ROLE_NAME)

        if not member_role:
            await interaction.response.send_message(
                f"⚠️ '{config.MEMBER_ROLE_NAME}' role not found — run `/setup`.", ephemeral=True
            )
            return

        if unverified_role:
            await member.remove_roles(unverified_role, reason="Verification approved")
        await member.add_roles(member_role, reason="Verification approved")
        update_status(self.user_id, "approved")

        try:
            await member.send(
                "🎉 **Your verification has been approved!**\n"
                "Welcome to the community — you now have full access to all channels."
            )
        except discord.Forbidden:
            pass

        await interaction.message.edit(content=f"✅ Approved by {interaction.user.mention}", view=None)
        await interaction.response.send_message(f"✅ **{member.display_name}** approved.", ephemeral=True)
        await _log(guild, f"✅ **{member}** approved by {interaction.user}.")

    @discord.ui.button(label="❌  Reject", style=discord.ButtonStyle.danger, custom_id="reject_placeholder")
    async def reject_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not _has_mod_role(interaction):
            await interaction.response.send_message("🚫 Only **Moderators** can reject verifications.", ephemeral=True)
            return

        guild  = interaction.guild
        member = guild.get_member(self.user_id)
        update_status(self.user_id, "rejected")

        if member:
            try:
                await member.send(
                    "❌ **Your verification was not approved.**\n"
                    "If you believe this is a mistake, please contact a moderator."
                )
            except discord.Forbidden:
                pass
            await member.kick(reason="Verification rejected by moderator")

        await interaction.message.edit(content=f"❌ Rejected by {interaction.user.mention}", view=None)
        await interaction.response.send_message("❌ User rejected and removed.", ephemeral=True)

        name = str(member) if member else f"ID {self.user_id}"
        await _log(guild, f"❌ **{name}** rejected by {interaction.user}.")


class Onboarding(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── Listen for "start" in DMs ─────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # Only handle DMs, ignore bots
        if not isinstance(message.channel, discord.DMChannel):
            return
        if message.author.bot:
            return

        # User types "start" to restart onboarding
        if message.content.strip().lower() in {"start", "hi", "hello", "hey"}:
            user_id = message.author.id

            # Don't start if already in onboarding
            if user_id in _active_onboarding:
                await message.channel.send(
                    "⏳ Your onboarding is already in progress — please answer the current question!"
                )
                return

            # Find which guild the user is in with Unverified role
            target_member = None
            for guild in self.bot.guilds:
                member = guild.get_member(user_id)
                if member:
                    unverified = discord.utils.get(guild.roles, name=config.UNVERIFIED_ROLE_NAME)
                    if unverified and unverified in member.roles:
                        target_member = member
                        break

            if target_member:
                # Clear old record and restart fresh
                if get_user(user_id):
                    delete_user(user_id)
                save_incomplete_user(
                    target_member.id,
                    target_member.guild.id,
                    target_member.guild.name,
                    str(target_member)
                )
                await self._run_onboarding(target_member)
            else:
                await message.channel.send(
                    "⚠️ I couldn't find you as an unverified member in any server.\n"
                    "Make sure you've joined the server first!"
                )

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild

        # Clear old record if rejoining
        if get_user(member.id):
            delete_user(member.id)

        # Assign Unverified role
        unverified_role = discord.utils.get(guild.roles, name=config.UNVERIFIED_ROLE_NAME)
        if unverified_role:
            try:
                await member.add_roles(unverified_role, reason="New member — awaiting verification")
            except discord.Forbidden:
                print(f"⚠️  Cannot assign Unverified in {guild.name} — check bot role hierarchy!")
        else:
            print(f"⚠️  '{config.UNVERIFIED_ROLE_NAME}' role not found in {guild.name} — run /setup")

        # Save incomplete record for reminder system
        save_incomplete_user(member.id, guild.id, guild.name, str(member))

        # Welcome message
        welcome_ch = _get_first_channel(guild, config.WELCOME_CHANNEL_NAMES)
        if welcome_ch:
            try:
                await welcome_ch.send(
                    f"👋 Welcome, {member.mention}! "
                    "Please check your **DMs** to complete verification and unlock the server."
                )
            except discord.Forbidden:
                pass

        # Start DM onboarding
        try:
            await self._run_onboarding(member)
        except discord.Forbidden:
            fallback_ch = _get_first_channel(guild, config.VERIFICATION_FALLBACK_CHANNELS)
            if fallback_ch:
                try:
                    await fallback_ch.send(
                        f"{member.mention} I couldn't DM you. "
                        "Please **enable DMs** from server members, then DM me **start** to begin!"
                    )
                except discord.Forbidden:
                    pass

    async def _ask(self, dm: discord.DMChannel, member: discord.Member,
                   question: str, validator=None, error_msg: str = None,
                   retries: int = 3) -> str | None:
        await dm.send(question)
        for attempt in range(retries):
            def check(m):
                return m.author.id == member.id and isinstance(m.channel, discord.DMChannel)
            try:
                msg = await self.bot.wait_for("message", check=check, timeout=config.RESPONSE_TIMEOUT)
                answer = msg.content.strip()
                if validator is None or validator(answer):
                    return answer
                if error_msg:
                    await dm.send(error_msg)
                if attempt == retries - 1:
                    await dm.send("⚠️ Too many invalid attempts — skipping this question.")
                    return None
            except asyncio.TimeoutError:
                await dm.send(
                    "⏰ **No worries!** Take your time. 😊\n\n"
                    "Whenever you're ready to complete your verification, "
                    "just DM me **start** and I'll begin right away!"
                )
                return None
        return None

    async def _run_onboarding(self, member: discord.Member):
        # Track active onboarding to prevent duplicates
        _active_onboarding.add(member.id)

        try:
            dm = await member.create_dm()

            await dm.send(
                f"👋 Hey **{member.display_name}**, welcome to **{member.guild.name}**! 🎉\n\n"
                "I'm **Nova**, your verification manager, and I'll walk you through our quick "
                "onboarding so you can dive right in.\n\n"
                "If you need a break, just DM me **start** to continue anytime!\n\n"
                "Let's get started! 🚀"
            )

            responses = {}

            # Q1: Full name
            name = await self._ask(dm, member, "**What is your first and last name?**")
            if name is None: return
            responses["full_name"] = name

            # Q2: Phone
            phone = await self._ask(
                dm, member,
                "**What is the best phone number to reach you at?**\n*(10 digits, e.g. 3051234567)*",
                validator=_is_valid_phone,
                error_msg="⚠️ Please enter a valid 10-digit phone number. Example: 3051234567"
            )
            if phone is None: return
            responses["phone"] = re.sub(r"\D", "", phone)

            # Q3: SMS consent
            sms = await self._ask(
                dm, member,
                "**Do you consent to receiving SMS messages from us at the number you just provided?**\n*(yes or no)*",
                validator=_is_yes_no,
                error_msg="⚠️ Please reply with **yes** or **no**."
            )
            if sms is None: return
            sms = _normalize_yes_no(sms)
            responses["sms_consent"] = sms
            await dm.send("✅ Great, we'll keep you updated via SMS." if sms == "Yes"
                          else "No problem at all, we will not send you any SMS messages.")

            # Q4: Email
            email = await self._ask(dm, member, "**What is the best email address for you?**")
            if email is None: return
            responses["email"] = email

            # Q5: Email consent
            email_consent = await self._ask(
                dm, member,
                f"**Do you consent to receiving emails from us at {email}?**\n*(yes or no)*",
                validator=_is_yes_no,
                error_msg="⚠️ Please reply with **yes** or **no**."
            )
            if email_consent is None: return
            email_consent = _normalize_yes_no(email_consent)
            responses["email_consent"] = email_consent
            await dm.send("✅ Perfect, we'll be in touch via email." if email_consent == "Yes"
                          else "Got it, we will not send you any emails.")

            # Q6: Region
            region = await self._ask(
                dm, member,
                "**Which region are you in?**\n*(USA, EUR, UK, AUS, CA)*",
                validator=_is_valid_region,
                error_msg="⚠️ Please enter a valid region: **USA**, **EUR**, **UK**, **AUS**, or **CA**."
            )
            if region is None: return
            responses["region"] = region.strip().upper()

            # Q7: TikTok handle
            tiktok = await self._ask(dm, member, "**What is your TikTok handle?**\n*(e.g. @yourhandle)*")
            if tiktok is None: return
            responses["tiktok_handle"] = tiktok

            # Q8: Content category
            category = await self._ask(
                dm, member,
                "**What is your primary TikTok Shop content category?**\n"
                "*(e.g. Beauty, Health & Wellness, Tech, Fashion, Food, Fitness, Gaming)*"
            )
            if category is None: return
            responses["content_category"] = category
            await dm.send(f"Great category — there is a huge audience there. We've noted **{category}** as your primary content category.")

            # Q9: Total GMV
            total_gmv_text = await self._ask(
                dm, member,
                "**How much total GMV have you generated on TikTok Shop in the last 30 days?**\n"
                "*(e.g. 1000, $1,000, 2500)*",
                validator=is_valid_gmv,
                error_msg="⚠️ Please enter a valid number. Examples: 1000, $1,000, 2500"
            )
            if total_gmv_text is None: return
            total_gmv = parse_gmv(total_gmv_text)
            responses["total_gmv"] = total_gmv
            await dm.send("Solid performance. Thank you for sharing that.")

            # Q10: Brand GMV
            brand_gmv_text = await self._ask(
                dm, member,
                "**How much GMV have you driven for our brand specifically in the last 30 days?**\n"
                "*(e.g. 1000, $1,000, 2500)*",
                validator=is_valid_gmv,
                error_msg="⚠️ Please enter a valid number. Examples: 1000, $1,000, 2500"
            )
            if brand_gmv_text is None: return
            brand_gmv = parse_gmv(brand_gmv_text)
            responses["brand_gmv"] = brand_gmv
            await dm.send("Solid brand GMV so far. Thank you for sharing that and for supporting the brand.")

            # ── Auto-approval check ───────────────────────────────────────────
            has_tiktok   = bool(responses.get("tiktok_handle", "").strip())
            has_gmv      = total_gmv > 0
            auto_approve = has_tiktok and has_gmv

            # Save to DB
            gmv_role_name = await assign_gmv_role(member, total_gmv)
            save_user_response(
                member.id, member.guild.id, member.guild.name,
                str(member), responses, gmv_role_name
            )

            # Save to Google Sheets in background
            loop = asyncio.get_event_loop()
            loop.run_in_executor(
                None,
                lambda: append_onboarding_row(
                    guild_name    = member.guild.name,
                    username      = str(member),
                    user_id       = member.id,
                    responses     = responses,
                    gmv_role      = gmv_role_name,
                    auto_approved = has_tiktok and has_gmv,
                )
            )

            if auto_approve:
                guild           = member.guild
                unverified_role = discord.utils.get(guild.roles, name=config.UNVERIFIED_ROLE_NAME)
                member_role     = discord.utils.get(guild.roles, name=config.MEMBER_ROLE_NAME)

                if unverified_role:
                    await member.remove_roles(unverified_role, reason="Auto-approved")
                if member_role:
                    await member.add_roles(member_role, reason="Auto-approved")

                update_status(member.id, "approved")

                await dm.send(
                    "🎉 **You've been automatically verified and approved!**\n"
                    "Welcome to the community — you now have full access to all channels. 🚀"
                )
                await self._post_mod_embed(member, responses, gmv_role_name, auto_approved=True)
                await _log(member.guild, f"✅ **{member}** auto-approved (TikTok: {responses.get('tiktok_handle')} | GMV: ${total_gmv:,}).")

            else:
                reasons = []
                if not has_tiktok: reasons.append("no TikTok handle")
                if not has_gmv:    reasons.append("GMV is $0")

                await dm.send(
                    "✅ **All done! Your answers have been submitted.**\n"
                    "A moderator will review your application shortly.\n"
                    "You'll receive a DM once you're approved. 🎉"
                )
                await self._post_mod_embed(member, responses, gmv_role_name, auto_approved=False)
                await _log(member.guild, f"📋 **{member}** sent to mod review — {', '.join(reasons)}.")

        finally:
            # Always remove from active set when done or on error
            _active_onboarding.discard(member.id)

    async def _post_mod_embed(self, member: discord.Member, responses: dict,
                               gmv_role: str, auto_approved: bool = False):
        guild  = member.guild
        mod_ch = discord.utils.get(guild.text_channels, name=config.MOD_CHANNEL_NAME)

        if not mod_ch:
            print(f"⚠️  '{config.MOD_CHANNEL_NAME}' not found in {guild.name} — run /setup")
            return

        color = discord.Color.green()  if auto_approved else discord.Color.orange()
        title = "✅ Auto-Approved Creator" if auto_approved else "🆕 New Creator — Needs Review"

        embed = discord.Embed(
            title=title,
            description=f"**{member.display_name}** (`{member}`) from **{guild.name}**.",
            color=color,
        )
        embed.set_thumbnail(url=member.display_avatar.url)

        fields = [
            ("👤 Full Name",        responses.get("full_name",        "—")),
            ("📞 Phone",            responses.get("phone",            "—")),
            ("💬 SMS Consent",      responses.get("sms_consent",      "—")),
            ("📧 Email",            responses.get("email",            "—")),
            ("📨 Email Consent",    responses.get("email_consent",    "—")),
            ("🌍 Region",           responses.get("region",           "—")),
            ("🎵 TikTok Handle",    responses.get("tiktok_handle",    "—")),
            ("🎨 Content Category", responses.get("content_category", "—")),
            ("💰 Total GMV (30d)",  f"${responses.get('total_gmv', 0):,}"),
            ("🏷️ Brand GMV (30d)",  f"${responses.get('brand_gmv', 0):,}"),
        ]

        for name, value in fields:
            embed.add_field(name=name, value=value or "—", inline=True)

        embed.add_field(name="🏅 GMV Role", value=gmv_role or "—", inline=True)
        embed.add_field(name="🆔 User ID",  value=str(member.id),   inline=True)
        embed.add_field(name="🏠 Server",   value=guild.name,       inline=True)

        if auto_approved:
            embed.set_footer(text="✅ This user was automatically approved.")
            await mod_ch.send(embed=embed)
        else:
            embed.set_footer(text="⚠️ This user needs manual review — use buttons below.")
            view = ApprovalView(member.id, self.bot)
            await mod_ch.send(embed=embed, view=view)


async def setup(bot: commands.Bot):
    await bot.add_cog(Onboarding(bot))