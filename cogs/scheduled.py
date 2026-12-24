"""Personal reminders and administrator-managed announcements."""

import time
import uuid
from typing import TYPE_CHECKING

import discord
from discord import app_commands

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command("remind", "Schedule a personal DM reminder")
    async def remind(
        i: discord.Interaction, minutes: app_commands.Range[int, 1, 43200], text: str
    ):
        if await runtime.check(i, "scheduled"):
            if (
                sum(
                    job.get("user") == str(i.user.id)
                    for _, job in runtime.store.items("job", runtime.bot.guild_id)
                )
                >= 20
            ):
                return await runtime.send(
                    i, "You can have at most 20 pending reminders."
                )
            key = uuid.uuid4().hex
            runtime.store.put(
                "job",
                runtime.bot.guild_id,
                key,
                {
                    "due": time.time() + minutes * 60,
                    "user": str(i.user.id),
                    "text": text[:1000],
                },
            )
            await runtime.send(i, f"Reminder scheduled: {key}")

    @registrar.command("schedule", "Schedule a one-time channel announcement")
    async def schedule(
        i: discord.Interaction,
        channel: discord.TextChannel,
        minutes: app_commands.Range[int, 1, 43200],
        text: str,
        repeat_minutes: app_commands.Range[int, 60, 43200] | None = None,
    ):
        if (
            await runtime.check(i, "scheduled", "manage_guild")
            and channel.permissions_for(i.user).send_messages
        ):
            key = uuid.uuid4().hex
            runtime.store.put(
                "job",
                runtime.bot.guild_id,
                key,
                {
                    "due": time.time() + minutes * 60,
                    "channel": str(channel.id),
                    "actor": str(i.user.id),
                    "text": text[:1000],
                    "repeat": repeat_minutes,
                },
            )
            await runtime.send(i, f"Announcement scheduled: {key}")

    @registrar.command(
        "cancel-schedule", "Cancel your scheduled job or a server announcement"
    )
    async def cancel(i: discord.Interaction, job_id: str):
        if await runtime.check(i, "scheduled"):
            job = runtime.store.get("job", runtime.bot.guild_id, job_id)
            if job and (
                job.get("user") == str(i.user.id)
                or (job.get("channel") and i.permissions.manage_guild)
            ):
                runtime.store.delete("job", runtime.bot.guild_id, job_id)
                return await runtime.send(i, "Canceled.")
            await runtime.send(i, "Job not found or not yours.")
