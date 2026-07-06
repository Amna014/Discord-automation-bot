"""
cogs/nova_ai.py

Nova Bot AI Community Manager — Multi-Model Version
Uses the right Gemini model for each task:
  - gemini-2.5-pro     → TikTok video/image analysis (most capable)
  - gemini-2.5-flash   → General chat, questions, community management
  - gemini-2.0-flash   → Simple onboarding responses (fastest, cheapest)

Features:
  - Responds to questions, @mentions, TikTok links, replies to Nova
  - Per-server system prompts via prompts.py + server_configs.json
  - Conversation memory per channel (last 15 messages)
  - Rate limiting — 1 response per user per 3 seconds
  - Graceful error handling — never shows raw errors to users
  - Smart model routing based on task type
  - /help, /feedback, /myinfo, /campaigns (user commands)
  - /setcontext, /addinstruction, /setprompt, /novacontext, /clearmemory (mod commands)
"""

import json
import os
import re
import asyncio
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands
from google import genai
from google.genai import types as genai_types

from prompts import (
    NOVA_PERSONA,
    DEFAULT_SYSTEM_PROMPT,
    TIKTOK_REVIEW_PROMPT,
    HELP_RESPONSE,
    HELP_RESPONSE_MOD,
    FEEDBACK_PROMPT,
    SERVER_PROMPTS,
    FALLBACK_RESPONSES,
)

# ── Gemini setup ──────────────────────────────────────────────────────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# ── Model routing ─────────────────────────────────────────────────────────────
MODELS = {
    "media":  "gemini-2.5-pro",    # TikTok video/image analysis
    "chat":   "gemini-2.5-flash",  # General chat and questions
    "simple": "gemini-2.0-flash",  # Simple fast replies
}

# ── Media URL patterns ────────────────────────────────────────────────────────
TIKTOK_PATTERN = re.compile(
    r"https?://(?:www\.)?(?:tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com)[^\s]*"
)
IMAGE_PATTERN = re.compile(
    r"https?://[^\s]+\.(?:jpg|jpeg|png|gif|webp|mp4|mov)[^\s]*",
    re.IGNORECASE
)

# ── Conversation memory ───────────────────────────────────────────────────────
conversation_history: dict[int, deque] = defaultdict(lambda: deque(maxlen=15))

# ── Rate limiting ─────────────────────────────────────────────────────────────
last_response_time: dict[int, float] = {}
RATE_LIMIT_SECONDS = 3

# ── File paths ────────────────────────────────────────────────────────────────
BASE_DIR            = os.path.dirname(os.path.dirname(__file__))
CONFIGS_PATH        = os.path.join(BASE_DIR, "server_configs.json")
CUSTOM_PROMPTS_PATH = os.path.join(BASE_DIR, "custom_prompts.json")

# ── Messages to ignore ────────────────────────────────────────────────────────
IGNORE_RE = re.compile(
    r"^(lol|lmao|haha|ok|okay|yes|no|thanks|ty|np|gg|👍|🔥|😂|❤️|✅|😊|💯|nice|cool|wow|yep|nope|sure)$",
    re.IGNORECASE
)

# ── Fallback ──────────────────────────────────────────────────────────────────
_fallback_index = 0

def _get_fallback() -> str:
    global _fallback_index
    r = FALLBACK_RESPONSES[_fallback_index % len(FALLBACK_RESPONSES)]
    _fallback_index += 1
    return r


# ── Config helpers ────────────────────────────────────────────────────────────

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

def _load_custom_prompts() -> dict:
    if not os.path.exists(CUSTOM_PROMPTS_PATH):
        return {}
    try:
        with open(CUSTOM_PROMPTS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def _save_custom_prompts(data: dict) -> None:
    with open(CUSTOM_PROMPTS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def _get_server_config(guild_name: str) -> dict:
    configs = _load_configs()
    return configs.get(guild_name, configs.get("default", {
        "brand_name": guild_name,
        "description": "A Discord creator community",
        "products": "creator resources and brand deals",
        "rules": ["Be helpful and encouraging", "Keep responses concise"],
        "key_channels": {},
        "restricted_channels": ["mod-approvals", "logs", "reports", "verification"],
    }))

def _get_system_prompt(guild: discord.Guild) -> str:
    """
    Get system prompt in priority order:
    1. Custom prompt set via /setprompt
    2. Server-specific prompt from prompts.py
    3. Default prompt built from server_configs.json
    """
    guild_name = guild.name

    # 1. Custom prompt
    custom = _load_custom_prompts()
    if guild_name in custom:
        return custom[guild_name]

    # 2. Server-specific from prompts.py
    if guild_name in SERVER_PROMPTS:
        return SERVER_PROMPTS[guild_name]

    # 3. Build default
    cfg       = _get_server_config(guild_name)
    channels  = cfg.get("key_channels", {})
    rules     = cfg.get("rules", [])
    ch_str    = "\n".join(f"- {v}: {k}" for k, v in channels.items()) if channels else "- Use channel names as seen in server"
    rules_str = "\n".join(f"- {r}" for r in rules) if rules else "- Be helpful and encouraging"

    return DEFAULT_SYSTEM_PROMPT.format(
        persona     = NOVA_PERSONA,
        guild_name  = guild_name,
        brand_name  = cfg.get("brand_name", guild_name),
        description = cfg.get("description", "A creator community"),
        products    = cfg.get("products", "creator resources"),
        channels    = ch_str,
        rules       = rules_str,
    )

def _clear_guild_memory(guild: discord.Guild) -> None:
    for ch in guild.channels:
        conversation_history.pop(ch.id, None)


# ── Smart model selector ──────────────────────────────────────────────────────

def _select_model(
    tiktok_url: str | None,
    image_url: str | None,
    message: str,
) -> tuple[str, str]:
    if tiktok_url or image_url:
        return MODELS["media"], "media"
    if len(message) > 50 or any(w in message.lower() for w in [
        "how", "why", "what", "explain", "tell me", "campaign",
        "payment", "guidelines", "strategy", "feedback", "review",
        "content", "brand", "gmv", "collab", "deal"
    ]):
        return MODELS["chat"], "chat"
    return MODELS["simple"], "simple"


# ── Gemini call ───────────────────────────────────────────────────────────────

async def _call_gemini(
    guild: discord.Guild,
    channel_id: int,
    user_message: str,
    username: str,
    tiktok_url: str | None = None,
    image_url: str | None = None,
) -> str:
    if not client:
        return "Nova AI isn't configured yet — ask an admin to set the GEMINI_API_KEY."

    model_name = "gemini-2.0-flash"  # default before assignment
    try:
        system_prompt          = _get_system_prompt(guild)
        model_name, task_type  = _select_model(tiktok_url, image_url, user_message)

        print(f"🤖 Model: {model_name} | Task: {task_type} | User: {username} | Server: {guild.name}")

        # Build prompt
        if tiktok_url:
            prompt = TIKTOK_REVIEW_PROMPT.format(
                tiktok_url = tiktok_url,
                username   = username,
                message    = user_message or "(just shared the link)",
            )
        elif image_url:
            prompt = (
                f"{username} shared a media file: {image_url}\n"
                f"Their message: {user_message or '(just shared the file)'}\n\n"
                f"Analyze the content and give relevant, encouraging feedback "
                f"from a TikTok creator community perspective."
            )
        else:
            prompt = f"{username} says: {user_message}"

        # Build conversation contents
        history  = list(conversation_history[channel_id])
        contents = []

        if not history:
            contents.extend([
                genai_types.Content(role="user",  parts=[genai_types.Part(text=f"[CONTEXT]\n{system_prompt}")]),
                genai_types.Content(role="model", parts=[genai_types.Part(text="Got it — ready to help the community! 🚀")]),
            ])
        else:
            contents.extend(history)

        contents.append(genai_types.Content(role="user", parts=[genai_types.Part(text=prompt)]))

        # Call Gemini with new SDK
        response = await asyncio.to_thread(
            client.models.generate_content,
            model    = model_name,
            contents = contents,
            config   = genai_types.GenerateContentConfig(
                max_output_tokens = 600,
                temperature       = 0.85,
                top_p             = 0.9,
            ),
        )

        reply = response.text.strip() if response.text else ""
        if not reply:
            return _get_fallback()

        # Save to history
        conversation_history[channel_id].append(
            genai_types.Content(role="user",  parts=[genai_types.Part(text=prompt)])
        )
        conversation_history[channel_id].append(
            genai_types.Content(role="model", parts=[genai_types.Part(text=reply)])
        )

        return reply

    except Exception as e:
        print(f"❌ Gemini error [{guild.name}] model={model_name}: {type(e).__name__}: {e}")
        return _get_fallback()


# ── Cog ───────────────────────────────────────────────────────────────────────

class NovAI(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _detect_media(self, message: discord.Message) -> tuple[str | None, str | None]:
        content      = message.content
        tiktok_match = TIKTOK_PATTERN.search(content)
        tiktok_url   = tiktok_match.group(0) if tiktok_match else None

        image_url = None
        if message.attachments:
            for att in message.attachments:
                if any(att.filename.lower().endswith(ext) for ext in
                       ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.mp4', '.mov']):
                    image_url = att.url
                    break
        if not image_url:
            img_match = IMAGE_PATTERN.search(content)
            if img_match:
                image_url = img_match.group(0)

        return tiktok_url, image_url

    def _should_respond(self, message: discord.Message, tiktok_url: str | None, image_url: str | None) -> bool:
        content = message.content.strip()

        if tiktok_url or image_url:                                     return True
        if self.bot.user in message.mentions:                           return True
        if (
            message.reference and
            message.reference.resolved and
            isinstance(message.reference.resolved, discord.Message) and
            message.reference.resolved.author == self.bot.user
        ):                                                              return True
        if len(content) < 4:                                            return False
        if IGNORE_RE.match(content):                                    return False
        if content.endswith("?") and len(content) > 10:                 return True

        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # Auto-reply disabled — Nova no longer responds automatically to
        # mentions, replies, TikTok/image links, or question messages.
        # Slash commands (/help, /feedback, /myinfo, /campaigns) still work.
        return
        if message.author.bot or not message.guild:
            return

        guild   = message.guild
        channel = message.channel
        content = message.content.strip()

        cfg        = _get_server_config(guild.name)
        restricted = cfg.get("restricted_channels", ["mod-approvals", "logs", "reports", "verification"])
        if channel.name in restricted:
            return

        tiktok_url, image_url = self._detect_media(message)

        if not self._should_respond(message, tiktok_url, image_url):
            return

        now  = time.time()
        last = last_response_time.get(message.author.id, 0)
        if now - last < RATE_LIMIT_SECONDS:
            return
        last_response_time[message.author.id] = now

        clean = re.sub(r"<@!?\d+>", "", content).strip() or "Hey Nova!"

        async with channel.typing():
            reply = await _call_gemini(
                guild        = guild,
                channel_id   = channel.id,
                user_message = clean,
                username     = message.author.display_name,
                tiktok_url   = tiktok_url,
                image_url    = image_url,
            )

        if len(reply) > 1900:
            chunks = [reply[i:i+1900] for i in range(0, len(reply), 1900)]
            await message.reply(chunks[0], mention_author=True)
            for chunk in chunks[1:]:
                await channel.send(chunk)
        else:
            await message.reply(reply, mention_author=True)

    # ══════════════════════════════════════════════════════════════════════════
    # USER COMMANDS
    # ══════════════════════════════════════════════════════════════════════════

    @discord.app_commands.command(name="help", description="Show everything Nova can do")
    async def help_cmd(self, interaction: discord.Interaction):
        # Show mod commands only to users with Manage Guild permission
        is_mod = interaction.user.guild_permissions.manage_guild
        template = HELP_RESPONSE_MOD if is_mod else HELP_RESPONSE
        response = template.format(username=interaction.user.display_name)
        embed = discord.Embed(
            title="🤖 Nova Bot — Help",
            description=response,
            color=discord.Color.blurple()
        )
        embed.set_footer(text="Just ask me anything — I'm here to help! 🚀")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.app_commands.command(name="feedback", description="Leave feedback about Nova")
    @discord.app_commands.describe(rating="Rate Nova from 1-5", comment="Your feedback comment")
    @discord.app_commands.choices(rating=[
        discord.app_commands.Choice(name="⭐ 1 - Poor",          value=1),
        discord.app_commands.Choice(name="⭐⭐ 2 - Fair",         value=2),
        discord.app_commands.Choice(name="⭐⭐⭐ 3 - Good",       value=3),
        discord.app_commands.Choice(name="⭐⭐⭐⭐ 4 - Great",    value=4),
        discord.app_commands.Choice(name="⭐⭐⭐⭐⭐ 5 - Amazing", value=5),
    ])
    async def feedback_cmd(self, interaction: discord.Interaction, rating: int, comment: str):
        await interaction.response.defer()
        print(f"📝 Feedback [{interaction.guild.name}] {interaction.user}: {rating}/5 — {comment}")
        prompt = FEEDBACK_PROMPT.format(
            username = interaction.user.display_name,
            rating   = rating,
            comment  = comment,
        )
        reply = await _call_gemini(
            guild        = interaction.guild,
            channel_id   = interaction.channel_id,
            user_message = prompt,
            username     = interaction.user.display_name,
        )
        embed = discord.Embed(
            title       = "Thanks for your feedback! 💙",
            description = reply,
            color       = discord.Color.green() if rating >= 4 else discord.Color.orange()
        )
        embed.add_field(name="Rating", value="⭐" * rating,                 inline=True)
        embed.add_field(name="From",   value=interaction.user.display_name, inline=True)
        await interaction.followup.send(embed=embed)

    @discord.app_commands.command(name="myinfo", description="Check your verification status")
    async def myinfo_cmd(self, interaction: discord.Interaction):
        from database import get_user
        user = get_user(interaction.user.id)
        if not user:
            await interaction.response.send_message(
                "You haven't completed onboarding yet! Check your DMs or rejoin the server to start verification.",
                ephemeral=True
            )
            return
        r = user.get("responses", {})
        embed = discord.Embed(title=f"👤 Your Info — {interaction.user.display_name}", color=discord.Color.blurple())
        embed.add_field(name="Status",           value=user.get("status", "—").capitalize(), inline=True)
        embed.add_field(name="GMV Role",         value=user.get("gmv_role", "—"),            inline=True)
        embed.add_field(name="TikTok Handle",    value=r.get("tiktok_handle", "—"),          inline=True)
        embed.add_field(name="Content Category", value=r.get("content_category", "—"),       inline=True)
        embed.add_field(name="Total GMV (30d)",  value=f"${r.get('total_gmv', 0):,}",        inline=True)
        embed.add_field(name="Brand GMV (30d)",  value=f"${r.get('brand_gmv', 0):,}",        inline=True)
        embed.add_field(name="Region",           value=r.get("region", "—"),                 inline=True)
        embed.add_field(name="Joined",           value=user.get("joined_at", "—")[:10],      inline=True)
        embed.set_footer(text="Contact a moderator to update your information.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.app_commands.command(name="campaigns", description="Get info about active campaigns")
    async def campaigns_cmd(self, interaction: discord.Interaction):
        await interaction.response.defer()
        reply = await _call_gemini(
            guild        = interaction.guild,
            channel_id   = interaction.channel_id,
            user_message = f"{interaction.user.display_name} is asking about active campaigns. Tell them where to find campaign info and how to join.",
            username     = interaction.user.display_name,
        )
        embed = discord.Embed(title="📣 Campaigns", description=reply, color=discord.Color.orange())
        await interaction.followup.send(embed=embed)

    # ══════════════════════════════════════════════════════════════════════════
    # MOD COMMANDS
    # ══════════════════════════════════════════════════════════════════════════

    @discord.app_commands.command(name="setcontext", description="Set Nova's knowledge about this server")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def set_context(self, interaction: discord.Interaction, brand_name: str, description: str, products: str):
        await interaction.response.defer(ephemeral=True)
        configs    = _load_configs()
        guild_name = interaction.guild.name
        existing   = configs.get(guild_name, _get_server_config(guild_name).copy())
        existing.update({"brand_name": brand_name, "description": description, "products": products})
        configs[guild_name] = existing
        _save_configs(configs)
        _clear_guild_memory(interaction.guild)
        await interaction.followup.send(
            f"✅ Nova updated!\n**Brand:** {brand_name}\n**Description:** {description}\n**Products:** {products}",
            ephemeral=True
        )

    @discord.app_commands.command(name="setprompt", description="Set a fully custom AI prompt for Nova")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def set_prompt(self, interaction: discord.Interaction, prompt: str):
        await interaction.response.defer(ephemeral=True)
        custom                         = _load_custom_prompts()
        custom[interaction.guild.name] = prompt
        _save_custom_prompts(custom)
        _clear_guild_memory(interaction.guild)
        await interaction.followup.send(
            f"✅ Custom prompt set!\n\n**Preview:** {prompt[:200]}{'...' if len(prompt) > 200 else ''}\n\nUse `/clearprompt` to revert to default.",
            ephemeral=True
        )

    @discord.app_commands.command(name="clearprompt", description="Remove custom prompt and revert to default")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def clear_prompt(self, interaction: discord.Interaction):
        custom = _load_custom_prompts()
        if interaction.guild.name in custom:
            del custom[interaction.guild.name]
            _save_custom_prompts(custom)
            _clear_guild_memory(interaction.guild)
            await interaction.response.send_message("✅ Custom prompt removed — back to default!", ephemeral=True)
        else:
            await interaction.response.send_message("No custom prompt set for this server.", ephemeral=True)

    @discord.app_commands.command(name="addinstruction", description="Add a custom rule for Nova")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def add_instruction(self, interaction: discord.Interaction, instruction: str):
        configs    = _load_configs()
        guild_name = interaction.guild.name
        existing   = configs.get(guild_name, _get_server_config(guild_name).copy())
        rules      = existing.get("rules", [])
        rules.append(instruction)
        existing["rules"] = rules
        configs[guild_name] = existing
        _save_configs(configs)
        _clear_guild_memory(interaction.guild)
        await interaction.response.send_message(f"✅ Instruction added: *{instruction}*", ephemeral=True)

    @discord.app_commands.command(name="removeinstructions", description="Clear all custom instructions for Nova")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def remove_instructions(self, interaction: discord.Interaction):
        configs    = _load_configs()
        guild_name = interaction.guild.name
        if guild_name in configs:
            configs[guild_name]["rules"] = []
            _save_configs(configs)
            _clear_guild_memory(interaction.guild)
        await interaction.response.send_message("✅ All custom instructions cleared!", ephemeral=True)

    @discord.app_commands.command(name="novacontext", description="View Nova's current context")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def view_context(self, interaction: discord.Interaction):
        cfg        = _get_server_config(interaction.guild.name)
        custom     = _load_custom_prompts()
        has_custom = interaction.guild.name in custom
        embed      = discord.Embed(title=f"🤖 Nova Context — {interaction.guild.name}", color=discord.Color.blurple())
        embed.add_field(name="Prompt Source", value="🔧 Custom (`/clearprompt` to reset)" if has_custom else "📄 Default from prompts.py", inline=False)
        embed.add_field(name="Brand",         value=cfg.get("brand_name",  "—"), inline=True)
        embed.add_field(name="Description",   value=cfg.get("description", "—"), inline=False)
        embed.add_field(name="Products",      value=cfg.get("products",    "—"), inline=False)
        rules = cfg.get("rules", [])
        if rules:
            embed.add_field(name="Rules", value="\n".join(f"• {r}" for r in rules[:10]), inline=False)
        channels = cfg.get("key_channels", {})
        if channels:
            embed.add_field(name="Channels", value="\n".join(f"• {v}: {k}" for k, v in channels.items()), inline=False)
        embed.add_field(
            name  = "🤖 Model Routing",
            value = (
                f"**Media/TikTok:** `{MODELS['media']}`\n"
                f"**General Chat:** `{MODELS['chat']}`\n"
                f"**Simple Replies:** `{MODELS['simple']}`"
            ),
            inline=False
        )
        embed.set_footer(text="/setcontext • /setprompt • /addinstruction • /clearmemory")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.app_commands.command(name="clearmemory", description="Clear Nova's conversation memory")
    @discord.app_commands.checks.has_permissions(manage_guild=True)
    async def clear_memory(self, interaction: discord.Interaction):
        _clear_guild_memory(interaction.guild)
        await interaction.response.send_message("🧹 Nova's memory cleared!", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(NovAI(bot))