"""Moderation command registration and channel lock controls."""

import re
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command("ban", "Ban a member")
    async def ban(i: discord.Interaction, member: discord.Member, reason: str):
        if await runtime.check(i, "moderation", "ban_members", member):
            await runtime.apply_case(
                i,
                member,
                "ban",
                reason,
                lambda audit_reason: member.ban(
                    reason=audit_reason, delete_message_seconds=0
                ),
            )

    @registrar.command("kick", "Kick a member")
    async def kick(i: discord.Interaction, member: discord.Member, reason: str):
        if await runtime.check(i, "moderation", "kick_members", member):
            await runtime.apply_case(
                i,
                member,
                "kick",
                reason,
                lambda audit_reason: member.kick(reason=audit_reason),
            )

    @registrar.command("timeout", "Timeout a member; zero minutes removes it")
    async def timeout(
        i: discord.Interaction,
        member: discord.Member,
        minutes: app_commands.Range[int, 0, 40320],
        reason: str,
    ):
        if await runtime.check(i, "moderation", "moderate_members", member):
            await runtime.defer(i)
            await member.timeout(
                timedelta(minutes=minutes) if minutes else None, reason=reason[:400]
            )
            await runtime.log(
                f"Timeout: {member.id}, {minutes} minutes, by {i.user.id}"
            )
            await runtime.send(i, "Timeout updated.")

    @registrar.command("warn", "Record a moderation warning")
    async def warn(i: discord.Interaction, member: discord.Member, reason: str):
        if await runtime.check(i, "moderation", "moderate_members", member):
            await runtime.apply_case(i, member, "warn", reason)

    @registrar.command("history", "View recent moderation cases for a member")
    async def history(i: discord.Interaction, member: discord.Member):
        if not await runtime.check(i, "moderation", "moderate_members"):
            return
        current = runtime.cases.list(i.guild_id, member.id)
        legacy = runtime.store.items("warning", member.id)[-10:]
        lines = runtime.case_lines(current)
        lines += [
            f"Legacy warning · {discord.utils.escape_markdown(row['reason'][:150])}"
            for _, row in reversed(legacy)
        ]
        await runtime.send(i, "\n".join(lines) or "No cases for this member.")

    @registrar.command("cases", "List moderation cases, including departed members")
    async def cases(
        i: discord.Interaction,
        user_id: str = "",
        before: app_commands.Range[int, 1] | None = None,
    ):
        if not await runtime.check(i, "moderation", "moderate_members"):
            return
        user_id = user_id.strip()
        if user_id and not re.fullmatch(r"[1-9][0-9]{16,19}", user_id):
            return await runtime.send(i, "Enter a Discord user ID.", warning=True)
        rows = runtime.cases.list(i.guild_id, user_id or None, before=before or 2**53)
        if not rows:
            return await runtime.send(i, "No matching cases.")
        lines = runtime.case_lines(rows)
        if len(rows) == 10:
            lines.append(f"Use before: {rows[-1]['number']} to see older cases.")
        await runtime.send(i, "\n".join(lines), title="Moderation cases")

    @registrar.command("case", "View a moderation case and its latest reason edits")
    async def case(i: discord.Interaction, number: app_commands.Range[int, 1]):
        if not await runtime.check(i, "moderation", "moderate_members"):
            return
        row = runtime.cases.get(i.guild_id, number)
        if row is None:
            return await runtime.send(i, "Case not found in this server.", warning=True)
        edits = runtime.cases.edits(i.guild_id, number)[:4]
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
        await runtime.send(i, "\n".join(lines), title=f"Moderation case #{number}")

    @registrar.command(
        "case-edit", "Correct a reason without overwriting its edit history"
    )
    async def case_edit(
        i: discord.Interaction, number: app_commands.Range[int, 1], reason: str
    ):
        if not await runtime.check(i, "moderation", "moderate_members"):
            return
        try:
            changed = runtime.cases.revise(
                guild=i.guild_id,
                number=number,
                editor=i.user.id,
                reason=reason,
                supervisor=(
                    runtime.bot.is_home_owner(i)
                    or i.permissions.manage_guild
                    or i.user.id == i.guild.owner_id
                ),
            )
        except (LookupError, PermissionError, ValueError) as exc:
            return await runtime.send(i, str(exc), warning=True)
        await runtime.send(
            i,
            "Reason updated. The original is still in the audit history."
            if changed
            else "That reason is already saved.",
            title=f"Case #{number}",
        )

    @registrar.command("purge", "Delete recent messages in this channel")
    async def purge(i: discord.Interaction, count: app_commands.Range[int, 1, 100]):
        if await runtime.check(i, "moderation", "manage_messages") and isinstance(
            i.channel, discord.TextChannel
        ):
            await i.response.defer(ephemeral=True)
            messages = await i.channel.purge(limit=count, check=lambda m: not m.pinned)
            await runtime.log(
                f"Purge: {len(messages)} messages in {i.channel_id} by {i.user.id}"
            )
            await runtime.send(i, f"Deleted {len(messages)} messages.")

    @registrar.command("slowmode", "Set channel slowmode in seconds")
    async def slowmode(
        i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]
    ):
        if await runtime.check(i, "moderation", "manage_channels") and isinstance(
            i.channel, discord.TextChannel
        ):
            await runtime.defer(i)
            await i.channel.edit(slowmode_delay=seconds)
            await runtime.send(i, "Slowmode updated.")

    async def lock_channel(i, locked):
        if not await runtime.check(i, "moderation", "manage_roles") or not isinstance(
            i.channel, discord.TextChannel
        ):
            return
        await runtime.defer(i)
        overwrite = i.channel.overwrites_for(i.guild.default_role)
        previous = runtime.store.get("lock", i.guild_id, i.channel_id)
        if locked and previous is None:
            previous_send = overwrite.send_messages
            overwrite.send_messages = False
        elif not locked and previous is not None:
            overwrite.send_messages = previous["send"]
        else:
            return await runtime.send(i, "Already locked or no bot-managed lock.")
        await i.channel.set_permissions(i.guild.default_role, overwrite=overwrite)
        if locked:
            runtime.store.put("lock", i.guild_id, i.channel_id, {"send": previous_send})
        else:
            runtime.store.delete("lock", i.guild_id, i.channel_id)
        await runtime.send(
            i, "Channel overwrite updated. Explicit role allowances can still apply."
        )

    @registrar.command("lock", "Lock the default role's send permission")
    async def lock(i: discord.Interaction):
        await lock_channel(i, True)

    @registrar.command("unlock", "Restore the previous default-role send permission")
    async def unlock(i: discord.Interaction):
        await lock_channel(i, False)
