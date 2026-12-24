"""Optional private warning review commands; explicit installation only."""

from dataclasses import dataclass
import sqlite3
from datetime import datetime
from typing import Literal

import discord
from discord import app_commands

from replies import send_reply
from warning_points_v2 import (
    MAX_CASE, MAX_EXPIRY, MAX_THRESHOLD, MAX_TIME, MAX_WEIGHT, MIN_EXPIRY,
    SCHEMA_VERSION, InvalidWarning, RevisionConflict, SchemaError, StaffAccess,
    Unavailable, WarningPolicy, WarningRef,
)


def snowflake(value):
    return type(value) is int and 0 < value < 2**64


def bounded(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


@dataclass(frozen=True)
class WarningConfig:
    """Fresh validated lease projection, not client input or persistent defaults."""

    policy: WarningPolicy
    reviewer_role_id: int
    default_weight: int

    def valid(self, guild_id):
        policy = self.policy
        return (
            isinstance(policy, WarningPolicy)
            and policy.guild == str(guild_id)
            and policy.enabled is True
            and type(policy.schema_version) is int
            and policy.schema_version == SCHEMA_VERSION
            and bounded(policy.revision, 1, MAX_CASE)
            and bounded(policy.activated_after, 1, MAX_TIME)
            and bounded(policy.max_weight, 1, MAX_WEIGHT)
            and bounded(policy.threshold, 1, MAX_THRESHOLD)
            and bounded(policy.expiry_seconds, MIN_EXPIRY, MAX_EXPIRY)
            and snowflake(self.reviewer_role_id)
            and self.reviewer_role_id != guild_id
            and bounded(self.default_weight, 1, policy.max_weight)
        )


class DiscordWarningAuthority:
    """Resolve the current member and roles with native Discord authority."""

    def __init__(self, bot, home_guild):
        if not snowflake(home_guild):
            raise ValueError("A valid home guild is required.")
        self.bot, self.home_guild = bot, home_guild

    async def staff(self, guild_id, actor_id, reviewer_role_id):
        if (guild_id != self.home_guild or not snowflake(actor_id)
                or not snowflake(reviewer_role_id) or reviewer_role_id == guild_id):
            return False
        try:
            guild = await self.bot.fetch_guild(guild_id, with_counts=False)
            if guild.id != guild_id or guild.get_role(reviewer_role_id) is None:
                return False
            member = await guild.fetch_member(actor_id)
            return (
                member.id == actor_id and member.guild.id == guild_id
                and member.guild_permissions.moderate_members is True
                and any(role.id == reviewer_role_id for role in member.roles)
            )
        except (discord.HTTPException, TimeoutError, OSError):
            return False


class WarningAdapter:
    """Use an injected validated lease and deny-only policy; never moderate."""

    def __init__(self, points, authority, *, home_guild, configuration=None,
                 allows=None, reply=send_reply):
        if not snowflake(home_guild):
            raise ValueError("A valid home guild is required.")
        self.points, self.authority = points, authority
        self.home_guild, self.configuration = home_guild, configuration
        self.allows, self.reply = allows, reply

    def active_config(self, guild_id):
        if guild_id != self.home_guild or not callable(self.configuration):
            return None
        try:
            config = self.configuration(guild_id)
            return config if isinstance(config, WarningConfig) and config.valid(guild_id) else None
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            return None

    async def _authorize(self, interaction, operation):
        guild_id = interaction.guild_id
        actor_id = interaction.user.id
        config = self.active_config(guild_id)
        if (config is None or not snowflake(actor_id)
                or interaction.permissions.moderate_members is not True
                or not callable(self.allows)):
            raise Unavailable("Warning review is unavailable.")
        if not await self.authority.staff(guild_id, actor_id, config.reviewer_role_id):
            raise Unavailable("Warning review is unavailable.")
        # A lease or restriction can change during the Discord permission fetch.
        # The synchronous verified policy gate is evaluated just before the core call.
        if config != self.active_config(guild_id):
            raise Unavailable("Warning review configuration changed.")
        try:
            allowed = self.allows(interaction, operation, config.policy.revision)
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            allowed = False
        if allowed is not True:
            raise Unavailable("Warning review is unavailable.")
        return StaffAccess(str(guild_id), str(actor_id), True, True), config

    async def _defer(self, interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

    async def _reply(self, interaction, message, *, warning=False):
        await self.reply(interaction, message, private=True, warning=warning,
                         title="Warning points")

    async def _run(self, interaction, operation, action):
        await self._defer(interaction)
        try:
            access, config = await self._authorize(interaction, operation)
            message = action(access, config.policy)
        except (Unavailable, SchemaError, sqlite3.Error, RuntimeError):
            return await self._reply(interaction, "Warning review is currently unavailable.", warning=True)
        except RevisionConflict:
            return await self._reply(interaction, "Read the current case revision and try again.", warning=True)
        except (InvalidWarning, ValueError):
            return await self._reply(interaction, "Warning reference or point change is invalid.", warning=True)
        await self._reply(interaction, message)

    @staticmethod
    def _ref(access, case_number, member):
        if member.guild.id != int(access.guild) or not snowflake(member.id):
            raise InvalidWarning("Invalid member.")
        return WarningRef(access.guild, case_number, str(member.id))

    @staticmethod
    def _point_text(point):
        if point is None:
            return "No score for this warning."
        return (f"Case #{point.ref.case_number} · {point.weight} points · {point.state}\n"
                f"Revision: {point.revision} · Expires <t:{point.expires_at}:R>")

    async def summary(self, interaction, member):
        def read(access, policy):
            ref = self._ref(access, 1, member)
            result = self.points.review(access, policy, ref.subject, limit=10)
            lines = [f"Current points: {result.total} / {result.threshold}",
                     "Review threshold met." if result.threshold_met else "Below review threshold.",
                     "Historical crossings (not an action queue):"]
            lines.extend(f"Case #{item.ref.case_number} · {item.points_before} → {item.points_after}"
                         for item in result.candidates)
            if not result.candidates:
                lines.append("None")
            return "\n".join(lines)
        await self._run(interaction, "warnings points", read)

    async def case(self, interaction, member, case_number):
        await self._run(interaction, "warnings case", lambda access, policy:
                        self._point_text(self.points.get(access, policy,
                                         self._ref(access, case_number, member))))

    async def correct(self, interaction, member, case_number, weight, revision, reason):
        await self._run(interaction, "warnings correct", lambda access, policy:
                        self._point_text(self.points.correct(access, policy,
                                         self._ref(access, case_number, member), weight=weight,
                                         expected_revision=revision, reason_code=reason)))

    async def void(self, interaction, member, case_number, revision, reason):
        await self._run(interaction, "warnings void", lambda access, policy:
                        self._point_text(self.points.void(access, policy,
                                         self._ref(access, case_number, member),
                                         expected_revision=revision, reason_code=reason)))

    async def record_applied(self, interaction, case_number, subject_id, *, expected_policy_revision):
        """Internal post-commit hook only; caller captures revision before V1 warning.

        Never expose as a command or run over prior cases. A skipped/failed point
        add must not roll back or re-run the successfully committed V1 warning.
        """
        try:
            access, config = await self._authorize(interaction, "warnings record")
            if (not bounded(expected_policy_revision, 1, MAX_CASE)
                    or config.policy.revision != expected_policy_revision
                    or not snowflake(subject_id) or not bounded(case_number, 1, MAX_CASE)):
                return None
            # Bind the freshly committed source to the trusted Discord interaction.
            # Do not score old cases even if the caller mistakenly replays a hook.
            row = self.points.db.execute(
                "SELECT actor, created FROM moderation_case WHERE guild=? AND number=?",
                (access.guild, case_number),
            ).fetchone()
            if row is None or row[0] != access.actor:
                return None
            started = interaction.created_at
            created = datetime.fromisoformat(row[1])
            now = self.points.clock()
            if (started.tzinfo is None or created.tzinfo is None
                    or not bounded(now, 1, MAX_TIME)
                    or not int(started.timestamp()) <= int(created.timestamp()) <= now
                    or now - int(started.timestamp()) > 120):
                return None
            ref = WarningRef(access.guild, case_number, str(subject_id))
            return self.points.add(access, config.policy, ref, weight=config.default_weight)
        except (Unavailable, InvalidWarning, RevisionConflict, SchemaError,
                ValueError, TypeError, AttributeError, sqlite3.Error, RuntimeError, OSError):
            return None


def group(adapter):
    """Construct static commands without sync, registration or schema changes."""
    warnings = app_commands.Group(name="warnings", description="Private staff warning point review")
    CaseNumber = app_commands.Range[int, 1, MAX_CASE]
    Weight = app_commands.Range[int, 1, MAX_WEIGHT]
    Reason = Literal["mistake", "staff_review", "policy_review", "source_error"]

    @warnings.command(name="points", description="View current points and historical review crossings")
    async def points(i: discord.Interaction, member: discord.Member):
        await adapter.summary(i, member)

    @warnings.command(name="case", description="View the score and revision of a warning")
    async def case(i: discord.Interaction, member: discord.Member, case_number: CaseNumber):
        await adapter.case(i, member, case_number)

    @warnings.command(name="correct", description="Correct a scored warning without changing the case")
    async def correct(i: discord.Interaction, member: discord.Member, case_number: CaseNumber,
                      weight: Weight, revision: CaseNumber, reason: Reason):
        await adapter.correct(i, member, case_number, weight, revision, reason)

    @warnings.command(name="void", description="Permanently void a scored warning")
    async def void(i: discord.Interaction, member: discord.Member, case_number: CaseNumber,
                   revision: CaseNumber, reason: Reason):
        await adapter.void(i, member, case_number, revision, reason)

    return warnings


def install_warning_group(tree, adapter):
    """Explicit home-only installation; caller owns sync and rollout gates."""
    guild = discord.Object(id=adapter.home_guild)
    built = group(adapter)
    if tree.get_command(built.name, guild=guild) is not None:
        raise ValueError("Warning command group already exists.")
    tree.add_command(built, guild=guild)
    return built
