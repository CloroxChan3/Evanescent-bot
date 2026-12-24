"""Trusted async Discord evidence resolver; no registration or permission grants."""
import asyncio
from dataclasses import dataclass
import math
import re
import time

import discord

from config_runtime_v2 import (
    AppliedSnapshot, InvocationEvidence, MAX_INVOCATION_EVIDENCE_SECONDS, PreparedSnapshot,
)
from policy_v2 import ActorContext, ResolvedTargets, TargetReference, MAX_RULES

WIRE_SCHEMA = 3
_MAX_ROLE_COUNT = 250
_MAX_TARGETS_PER_KIND = 50
_CAPABILITY = re.compile(r"[a-z][a-z0-9-]{0,31}\.[a-z][a-z0-9-]{0,31}", re.ASCII)
_OPTION = re.compile(r"[a-z0-9_-]{1,32}", re.ASCII)
_TARGET_KINDS = {"roles": "role", "members": "member", "channels": "channel", "threads": "thread"}
_CHANNEL_TYPES = (discord.TextChannel, discord.VoiceChannel, discord.StageChannel,
                  discord.ForumChannel)
_PERMISSION_FLOOR = {
    "moderation.ban": "ban_members", "moderation.kick": "kick_members",
    "moderation.timeout": "moderate_members", "moderation.warn": "moderate_members",
    "moderation.history": "moderate_members", "moderation.cases": "moderate_members",
    "moderation.case": "moderate_members", "moderation.case-edit": "moderate_members",
    "moderation.purge": "manage_messages", "moderation.slowmode": "manage_channels",
    "moderation.lock": "manage_roles", "moderation.unlock": "manage_roles",
    "roles.role-panel": "manage_roles", "scheduled.schedule": "manage_guild",
    "custom.custom-set": "manage_guild", "custom.custom-delete": "manage_guild",
}
_ACTOR_MANAGE_ONLY = frozenset({
    "anilist.anime-follow", "anilist.anime-unfollow", "anilist.anime-list",
    "anilist.anime-premieres",
})
_PERMISSIONS = frozenset(_PERMISSION_FLOOR.values()) | {"manage_guild"}
_TARGET_REQUIRED = frozenset({"moderation.ban", "moderation.kick",
                              "moderation.timeout", "moderation.warn"})


class EvidenceUnavailable(ValueError):
    """Incomplete trusted context; details must not be exposed to members."""


def _snowflake(value):
    return type(value) is int and 10**16 <= value < 2**64


def _text_id(value):
    return (type(value) is str and 17 <= len(value) <= 20 and value.isascii()
            and value.isdigit() and value[0] != "0" and _snowflake(int(value)))


def _capability(value):
    return type(value) is str and _CAPABILITY.fullmatch(value) is not None


@dataclass(frozen=True)
class CommandBinding:
    capability: str
    name: str
    command_type: int = 1
    option_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class ComponentBinding:
    capability: str
    custom_id: str


def _binding_key(binding):
    if (type(binding) is not CommandBinding or not _capability(binding.capability)
            or type(binding.name) is not str or not 1 <= len(binding.name) <= 100
            or any(ord(ch) < 32 for ch in binding.name)
            or type(binding.command_type) is not int or binding.command_type not in {1, 2, 3}
            or type(binding.option_path) is not tuple or len(binding.option_path) > 2
            or not all(type(name) is str and _OPTION.fullmatch(name)
                       for name in binding.option_path)
            or (binding.command_type != 1 and binding.option_path)):
        raise EvidenceUnavailable("Invalid trusted command mapping.")
    return (binding.command_type, binding.name, binding.option_path)


def _command_key(data):
    if (type(data) is not dict or type(data.get("type")) is not int
            or data["type"] not in {1, 2, 3} or type(data.get("name")) is not str):
        raise EvidenceUnavailable("Invalid interaction command.")
    path = []
    node = data
    while True:
        options = node.get("options", [])
        if (type(options) is not list or len(options) > 25
                or not all(type(option) is dict and type(option.get("type")) is int
                           and 1 <= option["type"] <= 11 for option in options)):
            raise EvidenceUnavailable("Invalid command options.")
        children = [option for option in options if option["type"] in (1, 2)]
        if not children:
            if node.get("type") == 2 and path:
                raise EvidenceUnavailable("Group has no subcommand.")
            break
        if (data["type"] != 1 or len(options) != 1 or len(children) != 1
                or len(path) >= 2 or (path and (node.get("type") != 2 or children[0]["type"] != 1))):
            raise EvidenceUnavailable("Invalid subcommand path.")
        node = children[0]
        name = node.get("name")
        if type(name) is not str or not _OPTION.fullmatch(name):
            raise EvidenceUnavailable("Invalid subcommand name.")
        path.append(name)
    if data["type"] != 1 and options:
        raise EvidenceUnavailable("Context command options are invalid.")
    return data["type"], data["name"], tuple(path)


def _clock_value(value):
    try:
        return type(value) in {int, float} and math.isfinite(value) and value >= 0
    except (OverflowError, ValueError):
        return False


def _role_signature(role):
    if (not isinstance(role, discord.Role) or not _snowflake(role.id)
            or type(role.position) is not int or role.position < 0
            or type(role.managed) is not bool
            or not isinstance(role.permissions, discord.Permissions)):
        raise EvidenceUnavailable("Role cannot be verified.")
    return role.id, role.position, role.permissions.value, role.managed


class _Resolution:
    """A per-invocation REST view; never retained or reused across interactions."""

    def __init__(self, guild, roles, bot_id):
        self.guild = guild
        self.roles = roles
        self.bot_id = bot_id
        self.members = {}
        self.channels = {}
        self.parents = {}

    def _same_guild(self, obj):
        # SDK REST objects fetched via the authoritative Guild share that exact
        # Guild instance; a different cached object is not a substitute.
        return getattr(obj, "guild", None) is self.guild

    async def member(self, member_id):
        if member_id in self.members:
            return self.members[member_id]
        fetched = await self.guild.fetch_member(member_id)
        if (not isinstance(fetched, discord.Member) or not self._same_guild(fetched)
                or fetched.id != member_id or not _snowflake(member_id)
                or type(fetched.bot) is not bool):
            raise EvidenceUnavailable("Member cannot be verified.")
        self.members[member_id] = fetched
        return fetched

    def member_roles(self, member):
        # discord.py 2.7.1 Member.roles silently omits unresolved cached IDs.
        # The REST Member._roles SnowflakeList is the complete wire role list.
        raw = getattr(member, "_roles", None)
        if type(raw) is not discord.utils.SnowflakeList:
            raise EvidenceUnavailable("Complete member roles unavailable.")
        ids = list(raw)
        if (len(ids) >= _MAX_ROLE_COUNT or len(set(ids)) != len(ids)
                or not all(_snowflake(role_id) for role_id in ids)):
            raise EvidenceUnavailable("Invalid member role evidence.")
        ids = frozenset({self.guild.id, *ids})
        for role_id in ids:
            authoritative = self.roles.get(role_id)
            cached = self.guild.get_role(role_id)
            if (authoritative is None or cached is None
                    or not self._same_guild(cached)
                    or _role_signature(authoritative) != _role_signature(cached)):
                # SDK permissions_for uses the Guild's roles. Verify the
                # detached REST guild's role records before trusting them.
                raise EvidenceUnavailable("Guild roles changed during resolution.")
        return ids

    async def channel(self, channel_id):
        if channel_id in self.channels:
            return self.channels[channel_id]
        fetched = await self.guild.fetch_channel(channel_id)
        if (not isinstance(fetched, (*_CHANNEL_TYPES, discord.Thread))
                or not self._same_guild(fetched) or fetched.id != channel_id
                or not _snowflake(channel_id)):
            raise EvidenceUnavailable("Channel or thread cannot be verified.")
        self.channels[channel_id] = fetched
        return fetched

    async def parent(self, thread):
        if not _snowflake(thread.parent_id) or thread.parent_id == thread.id:
            raise EvidenceUnavailable("Thread parent unavailable.")
        parent = await self.channel(thread.parent_id)
        if not isinstance(parent, (discord.TextChannel, discord.ForumChannel)):
            raise EvidenceUnavailable("Thread parent type unavailable.")
        self.parents[thread.id] = parent
        return parent

    @staticmethod
    async def _private_thread_access(thread, member, signed, fresh):
        if thread.type != discord.ChannelType.private_thread:
            return
        if signed.manage_threads is True and fresh.manage_threads is True:
            return
        membership = await thread.fetch_member(member.id)
        if (not isinstance(membership, discord.ThreadMember) or membership.id != member.id
                or membership.thread_id != thread.id or membership.parent is not thread):
            raise EvidenceUnavailable("Private thread membership unavailable.")

    async def permissions(self, channel, parent, member, signed, permissions):
        # Threads inherit from their live parent. Intersect REST parent
        # permissions with the interaction's native thread permissions;
        # never grant a permission derived only from the parent.
        permission_channel = parent if parent is not None else channel
        fresh = permission_channel.permissions_for(member)
        if (not isinstance(signed, discord.Permissions) or not isinstance(fresh, discord.Permissions)
                or any(getattr(signed, perm, None) is not True
                       or getattr(fresh, perm, None) is not True for perm in permissions)):
            raise EvidenceUnavailable("Current native permission unavailable.")
        if isinstance(channel, discord.Thread):
            if channel.type not in {discord.ChannelType.public_thread,
                                    discord.ChannelType.private_thread, discord.ChannelType.news_thread}:
                raise EvidenceUnavailable("Unknown thread type.")
            await self._private_thread_access(channel, member, signed, fresh)

    async def target_reference(self, kind, id):
        target_id = int(id)
        if kind == "role":
            if target_id not in self.roles:
                raise EvidenceUnavailable("Role target is missing.")
        elif kind == "member":
            await self.member(target_id)
        else:
            channel = await self.channel(target_id)
            if kind == "thread":
                if not isinstance(channel, discord.Thread):
                    raise EvidenceUnavailable("Expected a thread target.")
                await self.parent(channel)
            elif isinstance(channel, discord.Thread):
                raise EvidenceUnavailable("Expected a channel target.")
        return TargetReference(kind, id)


class DiscordEvidenceResolver:
    """Resolve actual configured-home-guild commands via fresh Discord REST."""

    def __init__(self, *, mode, bot, guild_id, bindings, component_bindings=(),
                 clock=time.monotonic):
        if (type(mode) is not str or mode != "v2" or not _snowflake(guild_id)
                or not callable(getattr(bot, "fetch_guild", None)) or not callable(clock)
                or type(bindings) is not tuple or not 1 <= len(bindings) <= 256
                or type(component_bindings) is not tuple or len(component_bindings) > 32):
            raise EvidenceUnavailable("Invalid trusted Discord resolver configuration.")
        commands = {}
        for binding in bindings:
            key = _binding_key(binding)
            if key in commands or binding.capability in commands.values():
                raise EvidenceUnavailable("Duplicate trusted command binding.")
            commands[key] = binding.capability
        components = {}
        for binding in component_bindings:
            if (type(binding) is not ComponentBinding or not _capability(binding.capability)
                    or binding.capability not in commands.values()
                    or type(binding.custom_id) is not str or not 1 <= len(binding.custom_id) <= 100
                    or binding.custom_id in components):
                raise EvidenceUnavailable("Invalid trusted component binding.")
            components[binding.custom_id] = binding.capability
        self._bot = bot
        self._guild_id = guild_id
        self._commands = commands
        self._components = components
        self._clock = clock

    def _bound(self, interaction, capability):
        if (not isinstance(interaction, discord.Interaction) or not _capability(capability)
                or not _snowflake(interaction.id) or interaction.guild_id != self._guild_id
                or not isinstance(interaction.guild, discord.Guild)
                or interaction.guild.id != self._guild_id or not _snowflake(interaction.channel_id)
                or not isinstance(interaction.user, discord.Member)
                or interaction.user.guild.id != self._guild_id or not _snowflake(interaction.user.id)
                or interaction.user.bot is not False):
            raise EvidenceUnavailable("Interaction is outside the verified home context.")
        if interaction.type == discord.InteractionType.application_command:
            bound = self._commands.get(_command_key(interaction.data))
        elif interaction.type == discord.InteractionType.component:
            data = interaction.data
            if (type(data) is not dict or type(data.get("component_type")) is not int
                    or data["component_type"] != 2 or type(data.get("custom_id")) is not str):
                raise EvidenceUnavailable("Unsupported component.")
            bound = self._components.get(data["custom_id"])
        else:
            raise EvidenceUnavailable("Unsupported interaction type.")
        if bound != capability:
            raise EvidenceUnavailable("Interaction capability does not match registered mapping.")

    def _snapshot_rules(self, snapshot, capability, started):
        if (type(snapshot) is not AppliedSnapshot or type(snapshot.prepared) is not PreparedSnapshot
                or not _clock_value(snapshot.prepared.deadline)
                or started >= snapshot.prepared.deadline):
            raise EvidenceUnavailable("Current applied configuration unavailable.")
        envelope = snapshot.prepared.envelope()
        if (type(envelope.get("schema")) is not int or envelope["schema"] != WIRE_SCHEMA
                or envelope.get("guild_id") != str(self._guild_id)
                or type(snapshot.prepared.revision) is not int or snapshot.prepared.revision < 1
                or type(envelope.get("revision")) is not int
                or envelope["revision"] != snapshot.prepared.revision
                or type(snapshot.prepared.digest) is not str
                or re.fullmatch(r"[0-9a-f]{64}", snapshot.prepared.digest, re.ASCII) is None
                or envelope.get("digest") != snapshot.prepared.digest):
            raise EvidenceUnavailable("Wrong applied configuration.")
        denies = envelope["desired"]["command_denies"]
        if type(denies) is not dict:
            raise EvidenceUnavailable("Unvalidated command rules.")
        if capability not in denies:
            return ()
        row = denies[capability]
        if type(row) is not dict or set(row) != set(_TARGET_KINDS):
            raise EvidenceUnavailable("Unvalidated deny dimensions.")
        targets = []
        for plural, kind in _TARGET_KINDS.items():
            ids = row[plural]
            if (type(ids) is not list or len(ids) > _MAX_TARGETS_PER_KIND
                    or not all(_text_id(id) for id in ids) or len(set(ids)) != len(ids)):
                raise EvidenceUnavailable("Unvalidated target references.")
            targets.extend((kind, id) for id in ids)
        if len(targets) > MAX_RULES:
            raise EvidenceUnavailable("Unvalidated target count.")
        return tuple(targets)

    async def _resolve(self, interaction, capability, snapshot, started, perm, target):
        self._bound(interaction, capability)
        targets = self._snapshot_rules(snapshot, capability, started)
        actor_id = interaction.user.id
        bot_user = self._bot.user
        if not isinstance(bot_user, discord.ClientUser) or not _snowflake(bot_user.id):
            raise EvidenceUnavailable("Bot identity unavailable.")
        if actor_id == bot_user.id:
            raise EvidenceUnavailable("Bot cannot invoke as a member.")
        guild = await self._bot.fetch_guild(self._guild_id, with_counts=False)
        if (not isinstance(guild, discord.Guild) or guild.id != self._guild_id
                or not _snowflake(guild.owner_id)):
            raise EvidenceUnavailable("Authoritative home guild unavailable.")
        fetched_roles = await guild.fetch_roles()
        if type(fetched_roles) is not list or not 1 <= len(fetched_roles) <= _MAX_ROLE_COUNT:
            raise EvidenceUnavailable("Authoritative guild roles unavailable.")
        roles = {}
        for role in fetched_roles:
            role_id, *_ = _role_signature(role)
            if role.guild is not guild or role_id in roles:
                raise EvidenceUnavailable("Invalid authoritative guild roles.")
            roles[role_id] = role
        if guild.id not in roles:
            raise EvidenceUnavailable("Default role unavailable.")
        view = _Resolution(guild, roles, bot_user.id)
        async with asyncio.TaskGroup() as group:
            actor_job = group.create_task(view.member(actor_id))
            bot_job = group.create_task(view.member(bot_user.id))
            channel_job = group.create_task(view.channel(interaction.channel_id))
        member, bot_member, channel = actor_job.result(), bot_job.result(), channel_job.result()
        if member.bot is not False or bot_member.bot is not True:
            raise EvidenceUnavailable("Authoritative actor type does not match.")
        actor_roles = view.member_roles(member)
        bot_roles = view.member_roles(bot_member)
        parent = await view.parent(channel) if isinstance(channel, discord.Thread) else None

        if perm is not None and (type(perm) is not str or perm not in _PERMISSIONS):
            raise EvidenceUnavailable("Unknown native permission guard.")
        floor = _PERMISSION_FLOOR.get(capability)
        required = {value for value in (perm, floor) if value is not None}
        actor_only = capability in _ACTOR_MANAGE_ONLY
        if actor_only:
            required.add("manage_guild")
        actor_perms = required | {"view_channel"}
        # AniList management's original hard guard requires only the actor's
        # Manage Server and a separate bot destination-send check. Never
        # require the bot's Manage Server privilege for this feature.
        bot_perms = (required - {"manage_guild"} if actor_only else required) | {"view_channel"}
        async with asyncio.TaskGroup() as group:
            group.create_task(view.permissions(channel, parent, member, interaction.permissions, actor_perms))
            group.create_task(view.permissions(channel, parent, bot_member, interaction.app_permissions, bot_perms))

        if target is None and capability in _TARGET_REQUIRED:
            raise EvidenceUnavailable("Moderation target unavailable.")
        if target is not None:
            # Mutating moderation remains unsupported by the V2 consumer.
            # If later reviewed for activation, bind the target to the exact
            # native member option; no arbitrary caller-supplied substitute.
            if capability not in _TARGET_REQUIRED or interaction.type != discord.InteractionType.application_command:
                raise EvidenceUnavailable("Target-bearing capability unavailable.")
            options = interaction.data.get("options", [])
            selected = [option for option in options if option.get("name") == "member"]
            if (len(selected) != 1 or selected[0]["type"] != 6
                    or not _text_id(selected[0].get("value"))
                    or not isinstance(target, discord.Member)
                    or str(target.id) != selected[0]["value"]):
                raise EvidenceUnavailable("Native target does not match selected member.")
            if (not isinstance(target, discord.Member) or target.guild.id != self._guild_id
                    or not _snowflake(target.id)
                    or target.id in {actor_id, bot_user.id, guild.owner_id}):
                raise EvidenceUnavailable("Invalid moderation target.")
            fresh_target = await view.member(target.id)
            target_roles = view.member_roles(fresh_target)
            target_top = max(roles[id] for id in target_roles)
            actor_top = max(roles[id] for id in actor_roles)
            bot_top = max(roles[id] for id in bot_roles)
            if (not target_top < bot_top
                    or (actor_id != guild.owner_id and not target_top < actor_top)):
                raise EvidenceUnavailable("Current moderation hierarchy denies this target.")

        # Resolve all relevant configured references, including nonmatching
        # members/roles; missing or deleted ones quarantine the capability.
        limit = asyncio.Semaphore(8)

        async def reference(kind, id):
            async with limit:
                return await view.target_reference(kind, id)

        async with asyncio.TaskGroup() as group:
            jobs = [group.create_task(reference(kind, id)) for kind, id in targets]
        resolved = frozenset(job.result() for job in jobs)
        now = self._clock()
        if (not _clock_value(now) or not 0 <= now - started < MAX_INVOCATION_EVIDENCE_SECONDS
                or now >= snapshot.prepared.deadline):
            raise EvidenceUnavailable("Invocation observation expired.")
        context = ActorContext(str(guild.id), str(member.id),
                               frozenset(str(id) for id in actor_roles), str(channel.id),
                               "thread" if parent is not None else "channel",
                               str(parent.id) if parent is not None else None,
                               snapshot.prepared.revision, True)
        refs = ResolvedTargets(str(guild.id), snapshot.prepared.revision, resolved, True)
        return InvocationEvidence(str(interaction.id), capability, started, context, refs)

    async def resolve(self, interaction, capability, snapshot, *, perm=None, target=None):
        """Complete current evidence or None; never substitutes for hard authorization."""
        try:
            started = self._clock()
            if not _clock_value(started):
                return None
            # All observations (including the oldest REST view) expire from
            # request start. A slow/rate-limited resolver never grants.
            async with asyncio.timeout(4.5):
                return await self._resolve(interaction, capability, snapshot, started, perm, target)
        except Exception:
            return None
