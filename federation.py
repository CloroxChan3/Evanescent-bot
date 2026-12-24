"""Owner-approved, one-way moderation alerts. Never acts on destination members."""
from datetime import datetime, timedelta, timezone
from functools import wraps
import re
import unicodedata

import discord
from discord import app_commands

from configuration import ID
from replies import NO_MENTIONS, send_reply

UNSAFE_TEXT = re.compile(r"https?\s*:|www\.|discord\.(?:gg|com)/|@|<|>", re.I)


class AlertError(Exception):
    pass


def guild_id(value):
    if not ID.fullmatch(value) or int(value) >= 2**64:
        raise AlertError("Enter a valid Discord server ID.")
    return int(value)


def targets_from_env(value, source):
    targets = frozenset(guild_id(item.strip()) for item in value.split(",")) if value else frozenset()
    if source in targets or len(targets) > 10:
        raise AlertError("Choose up to 10 distinct target servers other than the home server.")
    return targets


def shareable_reason(value):
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    if (not 1 <= len(value) <= 200 or UNSAFE_TEXT.search(value)
            or any(unicodedata.category(char).startswith("C") for char in value)):
        raise AlertError("Write a plain-text reason, 1–200 characters, without links or mentions.")
    return discord.utils.escape_markdown(value)


def moderator_only(channel, bot_member):
    # Fail closed: explicitly private, with view grants limited to staff roles and this bot.
    if channel.overwrites_for(channel.guild.default_role).view_channel is not False:
        return False
    for principal, overwrite in channel.overwrites.items():
        if overwrite.view_channel is not True:
            continue
        if isinstance(principal, discord.Role):
            staff = principal.permissions.ban_members or principal.permissions.moderate_members
            bot_role = principal.tags and principal.tags.bot_id == bot_member.id
            if staff or bot_role:
                continue
        elif principal.id in {bot_member.id, channel.guild.owner_id}:
            continue
        return False
    perms = channel.permissions_for(bot_member)
    return perms.view_channel and perms.send_messages


class AlertStore:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS alert_consent (
                source TEXT, target TEXT, direction TEXT, owner TEXT NOT NULL, channel TEXT,
                PRIMARY KEY (source, target, direction));
            CREATE TABLE IF NOT EXISTS alert_audit (
                source TEXT, target TEXT, case_number INTEGER, actor TEXT NOT NULL,
                channel TEXT NOT NULL, status TEXT NOT NULL, attempted TEXT NOT NULL,
                PRIMARY KEY (source, target, case_number));
        """)

    def set_consent(self, source, target, owner, channel=None):
        direction = "receive" if channel is not None else "send"
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO alert_consent VALUES (?, ?, ?, ?, ?)",
                            (str(source), str(target), direction, str(owner),
                             str(channel) if channel is not None else None))

    def revoke(self, source, target):
        # Reset both votes, so re-enabling always requires both current owners.
        with self.db:
            self.db.execute("DELETE FROM alert_consent WHERE source=? AND target=?",
                            (str(source), str(target)))

    def receive_channel(self, source, target, source_owner, target_owner):
        votes = {direction: (owner, channel) for direction, owner, channel in self.db.execute(
            "SELECT direction, owner, channel FROM alert_consent WHERE source=? AND target=?",
            (str(source), str(target)),
        )}
        if (votes.get("send") == (str(source_owner), None)
                and votes.get("receive", (None,))[0] == str(target_owner)):
            return int(votes["receive"][1])
        raise AlertError("Both current server owners must opt in.")

    def reserve(self, source, target, case_number, actor, channel):
        pair = (str(source), str(target))
        now = datetime.now(timezone.utc)
        with self.db:
            count, = self.db.execute(
                "SELECT count(*) FROM alert_audit WHERE source=? AND target=? AND attempted>=?",
                (*pair, (now - timedelta(minutes=10)).isoformat()),
            ).fetchone()
            if count >= 5:
                raise AlertError("This server pair has reached its alert limit. Try again later.")
            if not self.db.execute(
                "INSERT OR IGNORE INTO alert_audit VALUES (?, ?, ?, ?, ?, 'unverified', ?)",
                (*pair, case_number, str(actor), str(channel), now.isoformat()),
            ).rowcount:
                raise AlertError("This case was already attempted for that server. No duplicate sent.")

    def finish(self, source, target, case_number, status):
        with self.db:
            self.db.execute(
                "UPDATE alert_audit SET status=? WHERE source=? AND target=? AND case_number=?",
                (status, str(source), str(target), case_number),
            )


class Federation:
    def __init__(self, bot, cases, targets):
        self.bot = bot
        self.cases = cases
        self.source = bot.guild_id
        self.targets = targets
        self.store = AlertStore(cases.db)
        self.install()

    async def fresh_guild(self, identifier):
        try:
            return await self.bot.fetch_guild(identifier, with_counts=False)
        except (discord.HTTPException, TimeoutError):
            raise AlertError("Could not verify that server. Nothing was sent.") from None

    async def intake(self, guild, channel_id):
        try:
            channel = await guild.fetch_channel(channel_id)
            member = await guild.fetch_member(self.bot.user.id)
        except (discord.HTTPException, discord.InvalidData, TimeoutError):
            raise AlertError("Could not verify the destination. Nothing was sent.") from None
        rights = member.guild_permissions
        if rights.administrator or rights.ban_members or rights.kick_members:
            raise AlertError("Remove Administrator, Ban Members, and Kick Members from the receiving bot.")
        if (not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id
                or not moderator_only(channel, member)):
            raise AlertError("Choose a private text channel with view access limited to moderators.")
        return channel

    async def owner_guild(self, interaction):
        if interaction.guild_id not in self.targets | {self.source}:
            raise AlertError("This server is not configured for federation.")
        if interaction.guild_id == self.source and not self.bot.is_home_owner(interaction):
            raise AlertError("Only the configured home-server owner can change consent.")
        guild = await self.fresh_guild(interaction.guild_id)
        if interaction.user.id != guild.owner_id:
            raise AlertError("Only the current server owner can change consent.")
        return guild

    def target(self, value):
        target = guild_id(value)
        if target not in self.targets:
            raise AlertError("That server is not configured for alerts.")
        return target

    async def send_case(self, interaction, *, target, case_number, public_reason):
        if interaction.guild_id != self.source or not interaction.permissions.ban_members:
            raise AlertError("Only home-server moderators with Ban Members can share.")
        reason = shareable_reason(public_reason)
        case = self.cases.get(self.source, case_number)
        if case is None or case["action"] != "ban" or case["status"] != "applied":
            raise AlertError("Choose a successfully applied home-server ban case.")
        source = await self.fresh_guild(self.source)
        try:
            moderator = await source.fetch_member(interaction.user.id)
        except (discord.HTTPException, TimeoutError):
            raise AlertError("Could not verify the source moderator. Nothing was sent.") from None
        if not moderator.guild_permissions.ban_members:
            raise AlertError("You no longer have permission to share cases.")
        destination = await self.fresh_guild(target)
        channel_id = self.store.receive_channel(self.source, target, source.owner_id,
                                                destination.owner_id)
        channel = await self.intake(destination, channel_id)
        # Consent may have changed while Discord was verifying permissions.
        if self.store.receive_channel(self.source, target, source.owner_id,
                                      destination.owner_id) != channel.id:
            raise AlertError("The configured channel changed. Nothing was sent.")
        self.store.reserve(self.source, target, case_number, interaction.user.id, channel.id)
        message = (f"Moderation alert from server `{self.source}` · {case['created']} UTC\n"
                   f"User ID: `{case['subject']}` · Action: local ban\n"
                   f"Shared reason: {reason}\n"
                   "For review only. No action was taken in this server.")
        try:
            # discord.py uses enforce_nonce for its own transport retries.
            await channel.send(message, allowed_mentions=NO_MENTIONS, suppress_embeds=True,
                               nonce=str(interaction.id))
        except (discord.Forbidden, discord.NotFound):
            self.store.finish(self.source, target, case_number, "failed")
            raise AlertError("Discord rejected delivery. No repeat will be attempted.") from None
        except (discord.HTTPException, TimeoutError):
            raise AlertError("Delivery could not be verified. No repeat will be attempted.") from None
        self.store.finish(self.source, target, case_number, "sent")

    def install(self):
        tree = self.bot.tree
        home = discord.Object(id=self.source)
        partners = [discord.Object(id=target) for target in sorted(self.targets)]

        def command(name, description, *, guilds):
            def register(callback):
                @wraps(callback)
                async def handle(interaction, **values):
                    await interaction.response.defer(ephemeral=True)
                    try:
                        message = await callback(interaction, **values)
                    except AlertError as exc:
                        await send_reply(interaction, str(exc), warning=True)
                    else:
                        await send_reply(interaction, message)
                return tree.command(name=name, description=description, guilds=guilds)(handle)
            return register

        @command("alert-opt-in", "Owner: allow sharing selected ban cases to a server", guilds=[home])
        async def opt_in(interaction: discord.Interaction, target_server_id: str):
            owner = await self.owner_guild(interaction)
            if owner.id != self.source:
                raise AlertError("Only the home server can opt in to send.")
            self.store.set_consent(self.source, self.target(target_server_id), owner.owner_id)
            return "Sending allowed once the receiving owner opts in. Nothing is shared automatically."

        @command("alert-intake", "Owner: opt in with a private moderation channel", guilds=partners)
        async def opt_in_receive(interaction: discord.Interaction, channel: discord.TextChannel):
            owner = await self.owner_guild(interaction)
            if owner.id not in self.targets:
                raise AlertError("This server is not configured to receive alerts.")
            await self.intake(owner, channel.id)
            self.store.set_consent(self.source, owner.id, owner.owner_id, channel.id)
            return "Intake saved. Both owners must opt in; alerts never take moderation actions."

        @command("alert-opt-out", "Owner: revoke both servers’ consent to relay alerts",
                 guilds=[home, *partners])
        async def opt_out(interaction: discord.Interaction, target_server_id: str = ""):
            owner = await self.owner_guild(interaction)
            if owner.id == self.source:
                target = self.target(target_server_id)
            elif target_server_id:
                raise AlertError("Omit the target when opting out from the receiving server.")
            else:
                target = owner.id
            self.store.revoke(self.source, target)
            return "Consent revoked. Alerts already sent or in flight cannot be recalled."

        @command("alert-share", "Review and relay an applied ban with a new shareable reason",
                 guilds=[home])
        @app_commands.describe(public_reason="Write a new reason safe to share. No private details.",
                               confirm="Set to True to send the reason and user ID to another server.")
        async def share(interaction: discord.Interaction, target_server_id: str, case_number: int,
                        public_reason: str, confirm: bool):
            if not confirm:
                raise AlertError("Nothing sent. Set confirm to True only if the reason is safe to share.")
            await self.send_case(interaction, target=self.target(target_server_id),
                                 case_number=case_number, public_reason=public_reason)
            return "Alert sent. No moderation action was taken in the receiving server."
