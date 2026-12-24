"""Opt-in server commands. Permission checks run at execution time."""
import asyncio
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from discord.ext import tasks

from appeals import AppealBridgeError, AppealWorker
from cogs.core import ModuleStatus, RegisteredCommand
from cogs.registry import install_features, module_catalog, module_enabled
from configuration import ID, defaults, validate
from moderation import ModerationCases, clean_reason
from moderation_sync import ModerationWorker
from replies import send_reply
from store import Store

LOG = logging.getLogger(__name__)
NO_MENTIONS = discord.AllowedMentions.none()


class Modules:
    def __init__(self, bot, state_path):
        self.bot = bot
        self.store = Store(state_path)
        self.cases = ModerationCases(self.store.db)
        self.appeals = None
        self.moderation_sync = None
        moderation_key = os.getenv("EVANESCENT_DISCORD_MODERATION_KEY", "")
        appeals_key = os.getenv("EVANESCENT_DISCORD_APPEAL_KEY", "")
        if appeals_key:
            if appeals_key == os.getenv("EVANESCENT_DISCORD_CONFIG_KEY"):
                raise ValueError("Use a separate appeal API key.")
            self.appeals = AppealWorker(
                bot, self.cases, str(bot.owner_discord_id or ""), appeals_key,
            )
        if moderation_key:
            if moderation_key in {appeals_key, os.getenv("EVANESCENT_DISCORD_CONFIG_KEY")}:
                raise ValueError("Use a separate moderation dashboard API key.")
            self.moderation_sync = ModerationWorker(bot, self.cases, moderation_key)
        self.config = defaults()
        self.last_refresh = 0
        self._config_invalid = False
        self._registered_commands: tuple[RegisteredCommand, ...] | None = None
        self._install_failed = False
        self.started = time.monotonic()
        self.messages = defaultdict(deque)
        self.joins = deque()
        self.afk = {}
        self.ticket_locks = defaultdict(asyncio.Lock)
        self.install()

    @property
    def guild(self):
        return self.bot.get_guild(self.bot.guild_id)

    def enabled(self, module):
        # Legacy hooks, global installs and background workers are intentionally
        # blocked in V2; supported home commands enter through check().
        if getattr(self.bot, "config_mode", "v1") == "v2":
            return False
        return module_enabled(module, self.config, self.last_refresh, invalid=self._config_invalid)

    def channel(self, key):
        guild = self.guild
        value = self.config.get(key) if isinstance(self.config, dict) else None
        if guild and isinstance(value, str) and ID.fullmatch(value):
            return guild.get_channel(int(value))
        return None

    def role(self, key):
        guild = self.guild
        value = self.config.get(key) if isinstance(self.config, dict) else None
        role = (guild.get_role(int(value))
                if guild and isinstance(value, str) and ID.fullmatch(value) else None)
        if (role and not role.is_default() and not role.managed and guild.me
                and role < guild.me.top_role and role.permissions.value == 0
                and not any(channel.overwrites_for(role).pair()[0].value for channel in guild.channels)):
            return role
        return None

    async def send(self, interaction, message, **options):
        if getattr(self.bot, "config_mode", "v1") == "v2":
            from v2_ingress import cleanup_pending_response
            try:
                await send_reply(interaction, message, **options)
            finally:
                await cleanup_pending_response(interaction)
        else:
            await send_reply(interaction, message, **options)

    async def check(self, interaction, module, perm=None, target=None):
        v2 = getattr(self.bot, "config_mode", "v1") == "v2"
        if interaction.guild_id != self.bot.guild_id or (not v2 and not self.enabled(module)):
            await self.send(interaction, "This module is disabled or unavailable.", warning=True)
            return False
        if v2 and (self.bot.v2_consumer is None or not self.bot.v2_consumer.legacy_ready(interaction, module)):
            await self.send(interaction, "This command is disabled or unavailable.", warning=True)
            return False
        owner_override = module == "moderation" and self.bot.is_home_owner(interaction)
        if perm and (not isinstance(interaction.user, discord.Member)
                     or (not owner_override and not getattr(interaction.permissions, perm, False))
                     or not getattr(interaction.app_permissions, perm, False)):
            await self.send(interaction, "You and the bot need the required channel permission.", warning=True)
            return False
        if target is not None:
            actor, guild = interaction.user, interaction.guild
            if (target.id in {actor.id, guild.owner_id, self.bot.user.id}
                    or (not owner_override and actor.id != guild.owner_id and target.top_role >= actor.top_role)
                    or target.top_role >= guild.me.top_role):
                await self.send(interaction, "That member is outside your or the bot's role hierarchy.", warning=True)
                return False
        if v2:
            consumer = self.bot.v2_consumer
            await consumer.begin_response(interaction, module)
            if not await consumer.permit_legacy(interaction, module, perm=perm, target=target):
                await self.send(interaction, "This command is disabled or unavailable.", warning=True)
                return False
        return True

    async def defer(self, interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

    @staticmethod
    def case_lines(rows):
        return [
            f"**#{row['number']}** · {row['action']} · {row['status']} · {row['subject']} · "
            f"{discord.utils.escape_markdown(row['reason'][:120])}"
            for row in rows
        ]

    async def apply_case(self, interaction, member, action, reason, perform=None):
        try:
            reason = clean_reason(reason)
        except ValueError as exc:
            await self.send(interaction, str(exc), warning=True)
            return

        await self.defer(interaction)
        guild = interaction.guild_id
        number = self.cases.begin(guild=guild, subject=member.id, actor=interaction.user.id,
                                  action=action, reason=reason)
        if perform is not None:
            try:
                await perform(f"Case #{number}: {reason}")
            except discord.HTTPException as exc:
                outcome = "failed" if 400 <= exc.status < 500 else "unverified"
                self.cases.finish(guild, number, outcome)
                await self.send(interaction, f"Discord action {outcome}. Check case #{number}.",
                                warning=True)
                return
            except (TimeoutError, OSError):
                self.cases.finish(guild, number, "unverified")
                await self.send(interaction, f"Check Discord before retrying case #{number}.",
                                warning=True)
                return
            self.cases.finish(guild, number, "applied")
        await self.log(f"Moderation case #{number}: {action} applied to user {member.id}.")
        await self.send(interaction, f"{action.capitalize()} recorded in case #{number}.")

    async def log(self, message):
        if self.enabled("logging"):
            channel = self.channel("log_channel")
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.send(message[:1900], allowed_mentions=NO_MENTIONS)
                    return True
                except discord.HTTPException:
                    LOG.warning("Could not post audit event.")
        return False

    def install(self) -> tuple[RegisteredCommand, ...]:
        """Register each built-in feature once; switching modules gates execution only."""
        if self._install_failed:
            raise RuntimeError("Feature registration failed; create a fresh bot instance.")
        if self._registered_commands is None:
            # A failing registrar may already have added commands to the tree.
            # Fail startup and never retry that partially initialized instance.
            self._install_failed = True
            self._registered_commands = install_features(self)
            self._install_failed = False
        return self._registered_commands

    @property
    def registered_commands(self) -> tuple[RegisteredCommand, ...]:
        """Immutable metadata for the commands actually installed by feature registrars."""
        return self._registered_commands or ()

    def catalog(self) -> tuple[ModuleStatus, ...]:
        """Read-only configuration/freshness view, not a Discord permission audit."""
        if getattr(self.bot, "config_mode", "v1") == "v2":
            return self.bot.v2_consumer.catalog()
        return module_catalog(self.config, self.last_refresh, invalid=self._config_invalid)

    async def open_ticket(self, i, category):
        if self.store.get("ticket", i.guild_id, i.user.id):
            existing = i.guild.get_channel(int(self.store.get("ticket", i.guild_id, i.user.id)))
            if existing:
                return await self.send(i, f"Existing ticket: {existing.mention}")
        overwrites = {i.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                      i.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
                      i.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, manage_channels=True)}
        channel = await i.guild.create_text_channel(f"ticket-{i.user.id}", category=category, overwrites=overwrites)
        self.store.put("ticket", i.guild_id, i.user.id, str(channel.id))
        await channel.send("Support ticket. Server administrators can access this channel. Closing deletes the channel.")
        await self.send(i, f"Opened {channel.mention}.")

    def role_view(self):
        modules = self
        class RoleView(discord.ui.View):
            def __init__(self):
                super().__init__(timeout=None)
            @discord.ui.button(label="Toggle role", custom_id="evan:self-role")
            async def toggle(self, interaction, button):
                if await modules.check(interaction, "roles"):
                    await modules.toggle_role(interaction)
        return RoleView()

    async def toggle_role(self, i):
        role = self.role("self_role")
        if role is None:
            return await self.send(i, "A safe self-service role is not configured.")
        await self.defer(i)
        if role in i.user.roles:
            await i.user.remove_roles(role)
        else:
            await i.user.add_roles(role)
        await self.send(i, "Role updated.")

    async def translate(self, i, language, text):
        origin = os.getenv("EVANESCENT_TRANSLATION_URL", "")
        if not origin.startswith("https://") or not re.fullmatch(r"[a-z]{2,3}", language):
            return await self.send(i, "Set up an HTTPS translation provider and use a language code.")
        await i.response.defer(ephemeral=True)
        try:
            async with self.bot.bridge.session.post(origin, json={"q": text[:2000], "source": "auto", "target": language, "format": "text"}, allow_redirects=False) as response:
                response.raise_for_status()
                data = await response.json()
                await self.send(i, str(data["translatedText"]))
        except (aiohttp.ClientError, ValueError, KeyError, TimeoutError):
            await self.send(i, "Translation provider unavailable.")

    @tasks.loop(seconds=30)
    async def sync_moderation(self):
        if not self.moderation_sync or not self.bot.is_ready():
            return
        try:
            await self.moderation_sync.run()
        except AppealBridgeError:
            LOG.warning("Moderation dashboard sync failed.")

    @tasks.loop(seconds=30)
    async def check_appeals(self):
        if not self.appeals or not self.bot.is_ready():
            return
        try:
            await self.appeals.run()
        except AppealBridgeError:
            LOG.warning("Appeal sync failed; queued case references remain in the case log.")

    @tasks.loop(seconds=30)
    async def refresh(self):
        if getattr(self.bot, "config_mode", "v1") == "v2":
            return
        key = os.getenv("EVANESCENT_DISCORD_CONFIG_KEY", "")
        if not key:
            self._config_invalid = True
            return
        if not self.bot.is_ready() or not self.guild:
            return
        try:
            async with self.bot.bridge.session.post(
                f"{self.bot.bridge.origin}/api/discord/v1/config/",
                json={"guild_id": str(self.bot.guild_id)}, headers={"Authorization": f"Bearer {key}"},
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    # Rate-limited or failed transport can retain a last valid
                    # snapshot only until its TTL. Redirects, unexpected 2xx and
                    # other non-success responses cannot authorize or renew it.
                    if response.status == 429 or 500 <= response.status <= 599:
                        LOG.warning("Configuration refresh failed; modules expire after 90 seconds.")
                        return
                    self._config_invalid = True
                    LOG.warning("Configuration response unavailable; modules disabled until refresh.")
                    return
                try:
                    config = validate(await response.json())
                except (aiohttp.ContentTypeError, TypeError, ValueError, RecursionError):
                    # A malformed successful response is not a usable snapshot.
                    # Keep the last-known switches for display, but stop execution.
                    self._config_invalid = True
                    LOG.warning("Invalid configuration response; modules unavailable until a valid refresh.")
                    return
                self.config = config
                self.last_refresh = time.monotonic()
                self._config_invalid = False
        except (aiohttp.ClientError, ValueError, TimeoutError):
            # Transport failures retain the previous valid snapshot only until its TTL.
            LOG.warning("Configuration refresh failed; modules expire after 90 seconds.")

    @tasks.loop(seconds=20)
    async def dispatch(self):
        if not self.guild:
            return
        if self.enabled("voice"):
            for channel_id, _ in self.store.items("voice", self.bot.guild_id):
                channel = self.guild.get_channel(int(channel_id))
                if channel is None:
                    self.store.delete("voice", self.bot.guild_id, channel_id)
                elif isinstance(channel, discord.VoiceChannel) and not channel.members and channel.created_at < datetime.now(timezone.utc)-timedelta(seconds=45):
                    try:
                        await channel.delete(reason="Empty temporary room")
                        self.store.delete("voice", self.bot.guild_id, channel_id)
                    except discord.HTTPException:
                        LOG.warning("Temporary room cleanup failed.")
        if not self.enabled("scheduled"):
            return
        for key, job in self.store.items("job", self.bot.guild_id):
            if job["due"] > time.time():
                continue
            try:
                if "user" in job:
                    target = await self.bot.fetch_user(int(job["user"]))
                else:
                    target = self.guild.get_channel(int(job["channel"]))
                    actor = await self.guild.fetch_member(int(job["actor"]))
                    if not target or not actor.guild_permissions.manage_guild or not target.permissions_for(actor).send_messages:
                        self.store.delete("job", self.bot.guild_id, key)
                        continue
                if not self.enabled("scheduled") or self.store.get("job", self.bot.guild_id, key) != job:
                    continue
                if job.get("repeat"):
                    job["due"] = time.time() + job["repeat"] * 60
                    self.store.put("job", self.bot.guild_id, key, job)
                else:
                    self.store.delete("job", self.bot.guild_id, key)  # Claim before send.
                await target.send(job["text"], allowed_mentions=NO_MENTIONS)
            except discord.HTTPException:
                self.store.delete("job", self.bot.guild_id, key)
                LOG.warning("Scheduled delivery failed.")

    @tasks.loop(minutes=10)
    async def feeds(self):
        if not self.enabled("feeds") or not isinstance(self.channel("feed_channel"), discord.TextChannel):
            return
        sources = []
        if self.config["rss_feed"]:
            sources.append(("rss", self.config["rss_feed"]))
        if self.config["github_repo"]:
            base = f"https://api.github.com/repos/{self.config['github_repo']}"
            sources.extend([("github", base + "/releases/latest"), ("commit", base + "/commits?per_page=1")])
        for kind, url in sources:
            try:
                async with self.bot.bridge.session.get(url, allow_redirects=False) as response:
                    if response.status != 200:
                        continue
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(16384):
                        body.extend(chunk)
                        if len(body) > 262144:
                            break
                    if len(body) > 262144:
                        continue
                if kind == "github":
                    import json
                    item = json.loads(body)
                    identity, title, link = str(item["id"]), item["name"] or item["tag_name"], item["html_url"]
                elif kind == "commit":
                    import json
                    item = json.loads(body)[0]
                    identity, title, link = item["sha"], item["commit"]["message"].splitlines()[0], item["html_url"]
                else:
                    item = ET.fromstring(body).find("./channel/item")
                    if item is None:
                        continue
                    title, link = item.findtext("title"), item.findtext("link")
                    identity = item.findtext("guid") or link
                if not link or not link.startswith("https://") or not title:
                    continue
                old = self.store.get("feed", self.bot.guild_id, url)
                if old != identity:
                    self.store.put("feed", self.bot.guild_id, url, identity)
                    if old is not None:
                        await self.channel("feed_channel").send(f"{title[:200]}\n{link[:500]}", allowed_mentions=NO_MENTIONS)
            except (aiohttp.ClientError, discord.HTTPException, ValueError, KeyError, IndexError, TypeError, ET.ParseError, TimeoutError):
                LOG.warning("Feed lookup failed.")

    async def member_join(self, member):
        if member.guild.id != self.bot.guild_id:
            return
        await self.log(f"Member joined: {member.id}")
        if self.enabled("welcome"):
            channel = self.channel("welcome_channel")
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.send((self.config["welcome_text"] or "Welcome, {user}!").replace("{user}", member.display_name), allowed_mentions=NO_MENTIONS)
                except discord.HTTPException:
                    LOG.warning("Welcome delivery failed.")
        if self.enabled("roles") and self.role("auto_role"):
            try:
                await member.add_roles(self.role("auto_role"))
            except discord.HTTPException:
                LOG.warning("Automatic role assignment failed.")
        if self.enabled("automod"):
            now = time.monotonic()
            self.joins.append(now)
            while self.joins and self.joins[0] < now-30:
                self.joins.popleft()
            if len(self.joins) == self.config["raid_limit"]:
                await self.log("Join-rate alert: possible raid. Review server verification and AutoMod.")

    async def member_remove(self, member):
        if member.guild.id == self.bot.guild_id:
            await self.log(f"Member left: {member.id}")
            channel = self.channel("farewell_channel")
            if self.enabled("welcome") and isinstance(channel, discord.TextChannel):
                await channel.send((self.config["farewell_text"] or "{user} left.").replace("{user}", member.display_name), allowed_mentions=NO_MENTIONS)

    async def message(self, message):
        if not message.guild or message.guild.id != self.bot.guild_id or message.author.bot:
            return
        if not self.enabled("automod") or message.author.guild_permissions.manage_messages:
            return
        now = time.monotonic()
        if len(self.messages) > 10000:
            self.messages.clear()
        recent = self.messages[message.author.id]
        recent.append(now)
        while recent and recent[0] < now-8:
            recent.popleft()
        terms = [w.strip().casefold() for w in self.config["words"].split(",") if w.strip()]
        blocked = any(term in message.content.casefold() for term in terms)
        blocked |= self.config["block_links"] and bool(re.search(r"https?://|discord\.gg/", message.content, re.I))
        if blocked or len(recent) >= self.config["spam_limit"]:
            try:
                await message.delete()
                await self.log(f"AutoMod removed message {message.id} from {message.author.id}")
            except discord.HTTPException:
                LOG.warning("AutoMod lacked deletion permission.")

    async def voice(self, member, before, after):
        if member.bot or member.guild.id != self.bot.guild_id or not self.enabled("voice"):
            return
        if after.channel and after.channel == self.channel("voice_lobby") and before.channel != after.channel:
            lobby = after.channel
            channel = await member.guild.create_voice_channel(f"{member.display_name[:60]}'s room", category=lobby.category)
            self.store.put("voice", member.guild.id, channel.id, True)
            try:
                await member.move_to(channel)
            except discord.HTTPException:
                try:
                    if not channel.members:
                        await channel.delete(reason="Temporary room move failed")
                        self.store.delete("voice", member.guild.id, channel.id)
                except discord.HTTPException:
                    LOG.warning("Temporary room cleanup failed.")
                return
        if before.channel and not before.channel.members and self.store.get("voice", member.guild.id, before.channel.id):
            await before.channel.delete()
            self.store.delete("voice", member.guild.id, before.channel.id)
