"""Opt-in server commands. Permission checks run at execution time."""
import asyncio
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import logging
import io
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks

from appeals import AppealBridgeError, AppealWorker
from configuration import defaults, validate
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
                bot, self.cases, os.getenv("EVANESCENT_DISCORD_OWNER_ID", ""), appeals_key,
            )
        if moderation_key:
            if moderation_key in {appeals_key, os.getenv("EVANESCENT_DISCORD_CONFIG_KEY")}:
                raise ValueError("Use a separate moderation dashboard API key.")
            self.moderation_sync = ModerationWorker(bot, self.cases, moderation_key)
        self.config = defaults()
        self.last_refresh = 0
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
        return time.monotonic() - self.last_refresh < 90 and self.config["modules"][module]

    def channel(self, key):
        guild = self.guild
        return guild.get_channel(int(self.config[key])) if guild and self.config[key] else None

    def role(self, key):
        guild = self.guild
        role = guild.get_role(int(self.config[key])) if guild and self.config[key] else None
        if (role and not role.is_default() and not role.managed and guild.me
                and role < guild.me.top_role and role.permissions.value == 0
                and not any(channel.overwrites_for(role).pair()[0].value for channel in guild.channels)):
            return role
        return None

    async def send(self, interaction, message, **options):
        await send_reply(interaction, message, **options)

    async def check(self, interaction, module, perm=None, target=None):
        if interaction.guild_id != self.bot.guild_id or not self.enabled(module):
            await self.send(interaction, "This module is disabled or unavailable.", warning=True)
            return False
        if perm and (not isinstance(interaction.user, discord.Member)
                     or not getattr(interaction.permissions, perm, False)
                     or not getattr(interaction.app_permissions, perm, False)):
            await self.send(interaction, "You and the bot need the required channel permission.", warning=True)
            return False
        if target is not None:
            actor, guild = interaction.user, interaction.guild
            if (target.id in {actor.id, guild.owner_id, self.bot.user.id}
                    or (actor.id != guild.owner_id and target.top_role >= actor.top_role)
                    or target.top_role >= guild.me.top_role):
                await self.send(interaction, "That member is outside your or the bot's role hierarchy.", warning=True)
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

    def install(self):
        tree, guild = self.bot.tree, self.bot.guild
        def command(name, description):
            return tree.command(name=name, description=description, guild=guild)

        @command("ban", "Ban a member")
        @app_commands.default_permissions(ban_members=True)
        async def ban(i: discord.Interaction, member: discord.Member, reason: str):
            if await self.check(i, "moderation", "ban_members", member):
                await self.apply_case(
                    i, member, "ban", reason,
                    lambda audit_reason: member.ban(reason=audit_reason, delete_message_seconds=0),
                )

        @command("kick", "Kick a member")
        @app_commands.default_permissions(kick_members=True)
        async def kick(i: discord.Interaction, member: discord.Member, reason: str):
            if await self.check(i, "moderation", "kick_members", member):
                await self.apply_case(
                    i, member, "kick", reason, lambda audit_reason: member.kick(reason=audit_reason)
                )

        @command("timeout", "Timeout a member; zero minutes removes it")
        @app_commands.default_permissions(moderate_members=True)
        async def timeout(i: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 0, 40320], reason: str):
            if await self.check(i, "moderation", "moderate_members", member):
                await self.defer(i)
                await member.timeout(timedelta(minutes=minutes) if minutes else None, reason=reason[:400])
                await self.log(f"Timeout: {member.id}, {minutes} minutes, by {i.user.id}")
                await self.send(i, "Timeout updated.")

        @command("warn", "Record a moderation warning")
        @app_commands.default_permissions(moderate_members=True)
        async def warn(i: discord.Interaction, member: discord.Member, reason: str):
            if await self.check(i, "moderation", "moderate_members", member):
                await self.apply_case(i, member, "warn", reason)

        @command("history", "View recent moderation cases for a member")
        @app_commands.default_permissions(moderate_members=True)
        async def history(i: discord.Interaction, member: discord.Member):
            if not await self.check(i, "moderation", "moderate_members"):
                return
            current = self.cases.list(i.guild_id, member.id)
            legacy = self.store.items("warning", member.id)[-10:]
            lines = self.case_lines(current)
            lines += [f"Legacy warning · {discord.utils.escape_markdown(row['reason'][:150])}"
                      for _, row in reversed(legacy)]
            await self.send(i, "\n".join(lines) or "No cases for this member.")

        @command("cases", "List moderation cases, including departed members")
        @app_commands.default_permissions(moderate_members=True)
        async def cases(i: discord.Interaction, user_id: str = "",
                        before: app_commands.Range[int, 1] | None = None):
            if not await self.check(i, "moderation", "moderate_members"):
                return
            user_id = user_id.strip()
            if user_id and not re.fullmatch(r"[1-9][0-9]{16,19}", user_id):
                return await self.send(i, "Enter a Discord user ID.", warning=True)
            rows = self.cases.list(i.guild_id, user_id or None, before=before or 2**53)
            if not rows:
                return await self.send(i, "No matching cases.")
            lines = self.case_lines(rows)
            if len(rows) == 10:
                lines.append(f"Use before: {rows[-1]['number']} to see older cases.")
            await self.send(i, "\n".join(lines), title="Moderation cases")

        @command("case", "View a moderation case and its latest reason edits")
        @app_commands.default_permissions(moderate_members=True)
        async def case(i: discord.Interaction, number: app_commands.Range[int, 1]):
            if not await self.check(i, "moderation", "moderate_members"):
                return
            row = self.cases.get(i.guild_id, number)
            if row is None:
                return await self.send(i, "Case not found in this server.", warning=True)
            edits = self.cases.edits(i.guild_id, number)[:4]
            lines = [
                f"**Action:** {row['action']} ({row['status']})",
                f"**User ID:** {row['subject']} · **Moderator ID:** {row['actor']}",
                f"**Reason:** {discord.utils.escape_markdown(row['reason'])}",
            ]
            if edits:
                lines.append("**Latest reason edits**")
                lines.extend(
                    f"{edit['created'][:10]} · {edit['editor']} · "
                    f"{discord.utils.escape_markdown(edit['previous'])} → "
                    f"{discord.utils.escape_markdown(edit['replacement'])}"
                    for edit in edits
                )
            await self.send(i, "\n".join(lines), title=f"Moderation case #{number}")

        @command("case-edit", "Correct a reason without overwriting its edit history")
        @app_commands.default_permissions(moderate_members=True)
        async def case_edit(i: discord.Interaction, number: app_commands.Range[int, 1], reason: str):
            if not await self.check(i, "moderation", "moderate_members"):
                return
            try:
                changed = self.cases.revise(
                    guild=i.guild_id, number=number, editor=i.user.id, reason=reason,
                    supervisor=i.permissions.manage_guild or i.user.id == i.guild.owner_id,
                )
            except (LookupError, PermissionError, ValueError) as exc:
                return await self.send(i, str(exc), warning=True)
            await self.send(i, "Reason updated. The original is still in the audit history."
                            if changed else "That reason is already saved.", title=f"Case #{number}")

        @command("purge", "Delete recent messages in this channel")
        @app_commands.default_permissions(manage_messages=True)
        async def purge(i: discord.Interaction, count: app_commands.Range[int, 1, 100]):
            if await self.check(i, "moderation", "manage_messages") and isinstance(i.channel, discord.TextChannel):
                await i.response.defer(ephemeral=True)
                messages = await i.channel.purge(limit=count, check=lambda m: not m.pinned)
                await self.log(f"Purge: {len(messages)} messages in {i.channel_id} by {i.user.id}")
                await self.send(i, f"Deleted {len(messages)} messages.")

        @command("slowmode", "Set channel slowmode in seconds")
        @app_commands.default_permissions(manage_channels=True)
        async def slowmode(i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]):
            if await self.check(i, "moderation", "manage_channels") and isinstance(i.channel, discord.TextChannel):
                await self.defer(i)
                await i.channel.edit(slowmode_delay=seconds)
                await self.send(i, "Slowmode updated.")

        async def lock_channel(i, locked):
            if not await self.check(i, "moderation", "manage_roles") or not isinstance(i.channel, discord.TextChannel):
                return
            await self.defer(i)
            overwrite = i.channel.overwrites_for(i.guild.default_role)
            previous = self.store.get("lock", i.guild_id, i.channel_id)
            if locked and previous is None:
                previous_send = overwrite.send_messages
                overwrite.send_messages = False
            elif not locked and previous is not None:
                overwrite.send_messages = previous["send"]
            else:
                return await self.send(i, "Already locked or no bot-managed lock.")
            await i.channel.set_permissions(i.guild.default_role, overwrite=overwrite)
            if locked:
                self.store.put("lock", i.guild_id, i.channel_id, {"send": previous_send})
            else:
                self.store.delete("lock", i.guild_id, i.channel_id)
            await self.send(i, "Channel overwrite updated. Explicit role allowances can still apply.")

        @command("lock", "Lock the default role's send permission")
        @app_commands.default_permissions(manage_roles=True)
        async def lock(i: discord.Interaction):
            await lock_channel(i, True)

        @command("unlock", "Restore the previous default-role send permission")
        @app_commands.default_permissions(manage_roles=True)
        async def unlock(i: discord.Interaction):
            await lock_channel(i, False)

        @command("userinfo", "View basic member information")
        async def userinfo(i: discord.Interaction, user: discord.User):
            if await self.check(i, "utilities"):
                await self.send(i, f"{user} • ID {user.id} • created <t:{int(user.created_at.timestamp())}:D>",
                                private=False, thumbnail=str(user.display_avatar.url))

        @command("avatar", "View a profile avatar")
        async def avatar(i: discord.Interaction, user: discord.User):
            if await self.check(i, "utilities"):
                await self.send(i, f"Avatar for {user}.", title="Discord avatar",
                                private=False, image=str(user.display_avatar.url))

        @command("banner", "View a profile banner")
        async def banner(i: discord.Interaction, user: discord.User):
            if await self.check(i, "utilities"):
                await self.defer(i)
                full = await self.bot.fetch_user(user.id)
                await self.send(i, f"Banner for {full}." if full.banner else "No profile banner.",
                                image=str(full.banner.url) if full.banner else None)

        @command("serverinfo", "View server information and statistics")
        async def serverinfo(i: discord.Interaction):
            if await self.check(i, "utilities"):
                g = i.guild
                await self.send(i, f"{g.name} • {g.member_count} members • {len(g.channels)} channels • {len(g.roles)} roles",
                                private=False)

        @command("ping", "Check bot latency")
        async def ping(i: discord.Interaction):
            if await self.check(i, "utilities"):
                await self.send(i, f"{self.bot.latency * 1000:.0f} ms", private=False)

        @command("uptime", "Check how long the bot has been running")
        async def uptime(i: discord.Interaction):
            if await self.check(i, "utilities"):
                await self.send(i, str(timedelta(seconds=int(time.monotonic()-self.started))), private=False)

        @command("timestamp", "Create a Discord timestamp from an ISO 8601 date")
        async def timestamp(i: discord.Interaction, date: str):
            if await self.check(i, "utilities"):
                try:
                    dt = datetime.fromisoformat(date)
                    if dt.tzinfo is None:
                        raise ValueError
                    stamp = f"<t:{int(dt.timestamp())}:F>"
                    await self.send(i, f"{stamp}\n`{stamp}`", private=False)
                except (ValueError, OverflowError):
                    await self.send(i, "Use an ISO date with offset, e.g. 2026-12-18T10:00:00-05:00.")

        # Global user-install commands deliberately never expose server or website administration.
        if os.getenv("EVANESCENT_USER_INSTALL") == "1":
            @tree.command(name="my-ping", description="Check bot latency anywhere")
            @app_commands.allowed_installs(guilds=False, users=True)
            @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
            async def my_ping(i: discord.Interaction):
                if self.enabled("utilities"):
                    await self.send(i, f"{self.bot.latency * 1000:.0f} ms")
                else:
                    await self.send(i, "Utilities are disabled.")

            @tree.command(name="my-avatar", description="View your Discord avatar anywhere")
            @app_commands.allowed_installs(guilds=False, users=True)
            @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
            async def my_avatar(i: discord.Interaction):
                if self.enabled("utilities"):
                    await self.send(i, "Your current profile picture.", title="Discord avatar",
                                    image=str(i.user.display_avatar.url))
                else:
                    await self.send(i, "Utilities are disabled.", warning=True)

            @tree.context_menu(name="Save private bookmark")
            @app_commands.allowed_installs(guilds=False, users=True)
            @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
            async def universal_bookmark(i: discord.Interaction, message: discord.Message):
                if self.enabled("bookmarks"):
                    self.store.put("bookmark", i.user.id, message.id, message.jump_url)
                    await self.send(i, "Bookmark saved privately.")
                else:
                    await self.send(i, "Bookmarks are disabled.")

            @tree.command(name="my-bookmarks", description="View your bookmarks anywhere")
            @app_commands.allowed_installs(guilds=False, users=True)
            @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
            async def my_bookmarks(i: discord.Interaction):
                if self.enabled("bookmarks"):
                    await self.send(i, "\n".join(f"{k}: {v}" for k,v in self.store.items("bookmark", i.user.id)[-10:]) or "No bookmarks.")
                else:
                    await self.send(i, "Bookmarks are disabled.")

        @command("help", "List enabled modules")
        async def help_command(i: discord.Interaction):
            if i.guild_id == self.bot.guild_id:
                enabled = ", ".join(key for key in self.config["modules"] if self.enabled(key))
                await self.send(
                    i, f"**Enabled modules:** {enabled or 'None'}\n**Media:** /link, /storage",
                    private=False,
                )

        @command("poll", "Create a two-option poll")
        async def poll(i: discord.Interaction, question: str, first: str, second: str):
            if await self.check(i, "utilities"):
                p = discord.Poll(question=question[:300], duration=timedelta(hours=24))
                p.add_answer(text=first[:55])
                p.add_answer(text=second[:55])
                await i.response.send_message(poll=p, allowed_mentions=NO_MENTIONS)

        @command("afk", "Set or clear your AFK status")
        async def afk(i: discord.Interaction, reason: str = ""):
            if await self.check(i, "utilities"):
                if reason:
                    self.afk[i.user.id] = reason[:150]
                else:
                    self.afk.pop(i.user.id, None)
                await self.send(i, "AFK status updated.")

        @command("afk-status", "Check a member's AFK status")
        async def afk_status(i: discord.Interaction, member: discord.Member):
            if await self.check(i, "utilities"):
                await self.send(i, self.afk.get(member.id, "Not marked AFK."))

        @command("remind", "Schedule a personal DM reminder")
        async def remind(i: discord.Interaction, minutes: app_commands.Range[int, 1, 43200], text: str):
            if await self.check(i, "scheduled"):
                if sum(job.get("user") == str(i.user.id) for _, job in self.store.items("job", self.bot.guild_id)) >= 20:
                    return await self.send(i, "You can have at most 20 pending reminders.")
                key = uuid.uuid4().hex
                self.store.put("job", self.bot.guild_id, key, {"due": time.time()+minutes*60, "user": str(i.user.id), "text": text[:1000]})
                await self.send(i, f"Reminder scheduled: {key}")

        @command("schedule", "Schedule a one-time channel announcement")
        @app_commands.default_permissions(manage_guild=True)
        async def schedule(i: discord.Interaction, channel: discord.TextChannel, minutes: app_commands.Range[int, 1, 43200], text: str, repeat_minutes: app_commands.Range[int, 60, 43200] | None = None):
            if await self.check(i, "scheduled", "manage_guild") and channel.permissions_for(i.user).send_messages:
                key = uuid.uuid4().hex
                self.store.put("job", self.bot.guild_id, key, {"due": time.time()+minutes*60, "channel": str(channel.id), "actor": str(i.user.id), "text": text[:1000], "repeat": repeat_minutes})
                await self.send(i, f"Announcement scheduled: {key}")

        @command("cancel-schedule", "Cancel your scheduled job or a server announcement")
        async def cancel(i: discord.Interaction, job_id: str):
            if await self.check(i, "scheduled"):
                job = self.store.get("job", self.bot.guild_id, job_id)
                if job and (job.get("user") == str(i.user.id) or (job.get("channel") and i.permissions.manage_guild)):
                    self.store.delete("job", self.bot.guild_id, job_id)
                    return await self.send(i, "Canceled.")
                await self.send(i, "Job not found or not yours.")

        @command("custom-set", "Save an administrator-defined text response")
        @app_commands.default_permissions(manage_guild=True)
        async def custom_set(i: discord.Interaction, name: str, text: str):
            if await self.check(i, "custom", "manage_guild"):
                if not re.fullmatch(r"[a-z0-9_-]{1,32}", name):
                    return await self.send(i, "Use up to 32 lowercase letters, digits, underscores or hyphens.")
                self.store.put("custom", i.guild_id, name, text[:1000])
                await self.send(i, "Response saved.")

        @command("custom", "Run a saved text response")
        async def custom(i: discord.Interaction, name: str):
            if await self.check(i, "custom"):
                response = self.store.get("custom", i.guild_id, name)
                if response is None:
                    await self.send(i, "Unknown command.", warning=True)
                else:
                    await self.send(i, response, private=False)

        @command("custom-delete", "Remove a custom response")
        @app_commands.default_permissions(manage_guild=True)
        async def custom_delete(i: discord.Interaction, name: str):
            if await self.check(i, "custom", "manage_guild"):
                self.store.delete("custom", i.guild_id, name)
                await self.send(i, "Removed.")

        @tree.context_menu(name="Bookmark message", guild=guild)
        async def bookmark(i: discord.Interaction, message: discord.Message):
            if await self.check(i, "bookmarks"):
                self.store.put("bookmark", i.user.id, message.id, message.jump_url)
                await self.send(i, "Bookmark saved privately.")

        @command("bookmarks", "View your private message bookmarks")
        async def bookmarks(i: discord.Interaction):
            if await self.check(i, "bookmarks"):
                await self.send(i, "\n".join(f"{k}: {v}" for k,v in self.store.items("bookmark", i.user.id)[-10:]) or "No bookmarks.")

        @command("bookmark-delete", "Remove a private bookmark")
        async def bookmark_delete(i: discord.Interaction, message_id: str):
            if await self.check(i, "bookmarks"):
                self.store.delete("bookmark", i.user.id, message_id)
                await self.send(i, "Removed.")

        @command("role", "Toggle the self-service role")
        async def role(i: discord.Interaction):
            if await self.check(i, "roles"):
                await self.toggle_role(i)

        @command("role-panel", "Post a self-service role button")
        @app_commands.default_permissions(manage_roles=True)
        async def panel(i: discord.Interaction):
            if await self.check(i, "roles", "manage_roles"):
                await self.send(i, "Use the button to add or remove the role.", title="Choose your role",
                                private=False, view=self.role_view())

        @command("ticket", "Open a private support ticket")
        async def ticket(i: discord.Interaction):
            if not await self.check(i, "tickets"):
                return
            category = self.channel("ticket_category")
            if not isinstance(category, discord.CategoryChannel):
                return await self.send(i, "No ticket category is configured.")
            await self.defer(i)
            async with self.ticket_locks[i.user.id]:
                await self.open_ticket(i, category)

        @command("ticket-transcript", "Export the messages you can see in this ticket")
        async def transcript(i: discord.Interaction):
            if not await self.check(i, "tickets"):
                return
            owner = next((u for u,c in self.store.items("ticket", i.guild_id) if c == str(i.channel_id)), None)
            if owner is None or not i.permissions.read_message_history or not i.permissions.view_channel:
                return await self.send(i, "This is not a ticket you can read.")
            if not self.bot.intents.message_content:
                return await self.send(i, "Message Content intent is required for transcripts.")
            await i.response.defer(ephemeral=True)
            lines = []
            async for message in i.channel.history(limit=500):
                lines.append(f"{message.created_at.isoformat()} {message.author.id}: {message.clean_content}")
            payload = "\n".join(reversed(lines)).encode("utf-8")
            await self.send(i, "Latest 500 ticket messages; attachments are not included.",
                            file=discord.File(io.BytesIO(payload), filename="ticket.txt"))

        @command("ticket-close", "Close a ticket channel")
        async def close_ticket(i: discord.Interaction):
            if not await self.check(i, "tickets"):
                return
            owner = next((u for u,c in self.store.items("ticket", i.guild_id) if c == str(i.channel_id)), None)
            if owner is None or (owner != str(i.user.id) and not i.permissions.manage_channels):
                return await self.send(i, "Not your ticket.")
            await self.send(i, "Closing ticket.")
            await i.channel.delete(reason="Support ticket closed")
            self.store.delete("ticket", i.guild_id, owner)

        @command("translate", "Translate explicitly supplied text using configured provider")
        async def translate(i: discord.Interaction, language: str, text: str, consent: bool):
            if await self.check(i, "translation"):
                if not consent:
                    return await self.send(i, "Text is sent to the configured translation provider. Set consent to true to continue.")
                await self.translate(i, language, text)

        @tree.context_menu(name="Report message", guild=guild)
        async def report(i: discord.Interaction, message: discord.Message):
            if await self.check(i, "logging"):
                await self.defer(i)
                sent = await self.log(f"Report by {i.user.id}: {message.jump_url}")
                await self.send(i, "Report submitted." if sent else "Report could not be delivered.")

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
        key = os.getenv("EVANESCENT_DISCORD_CONFIG_KEY", "")
        if not key or not self.bot.is_ready() or not self.guild:
            return
        try:
            async with self.bot.bridge.session.post(
                f"{self.bot.bridge.origin}/api/discord/v1/config/",
                json={"guild_id": str(self.bot.guild_id)}, headers={"Authorization": f"Bearer {key}"},
                allow_redirects=False,
            ) as response:
                response.raise_for_status()
                self.config = validate(await response.json())
                self.last_refresh = time.monotonic()
        except (aiohttp.ClientError, ValueError, TimeoutError):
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
