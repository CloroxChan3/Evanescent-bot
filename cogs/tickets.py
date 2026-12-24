"""Private support ticket entry points."""

import io
from typing import TYPE_CHECKING

import discord

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command("ticket", "Open a private support ticket")
    async def ticket(i: discord.Interaction):
        if not await runtime.check(i, "tickets"):
            return
        category = runtime.channel("ticket_category")
        if not isinstance(category, discord.CategoryChannel):
            return await runtime.send(i, "No ticket category is configured.")
        await runtime.defer(i)
        async with runtime.ticket_locks[i.user.id]:
            await runtime.open_ticket(i, category)

    @registrar.command(
        "ticket-transcript", "Export the messages you can see in this ticket"
    )
    async def transcript(i: discord.Interaction):
        if not await runtime.check(i, "tickets"):
            return
        owner = next(
            (
                u
                for u, c in runtime.store.items("ticket", i.guild_id)
                if c == str(i.channel_id)
            ),
            None,
        )
        if (
            owner is None
            or not i.permissions.read_message_history
            or not i.permissions.view_channel
        ):
            return await runtime.send(i, "This is not a ticket you can read.")
        if not runtime.bot.intents.message_content:
            return await runtime.send(
                i, "Message Content intent is required for transcripts."
            )
        await i.response.defer(ephemeral=True)
        lines = []
        async for message in i.channel.history(limit=500):
            lines.append(
                f"{message.created_at.isoformat()} {message.author.id}: {message.clean_content}"
            )
        payload = "\n".join(reversed(lines)).encode("utf-8")
        await runtime.send(
            i,
            "Latest 500 ticket messages; attachments are not included.",
            file=discord.File(io.BytesIO(payload), filename="ticket.txt"),
        )

    @registrar.command("ticket-close", "Close a ticket channel")
    async def close_ticket(i: discord.Interaction):
        if not await runtime.check(i, "tickets"):
            return
        owner = next(
            (
                u
                for u, c in runtime.store.items("ticket", i.guild_id)
                if c == str(i.channel_id)
            ),
            None,
        )
        if owner is None or (
            owner != str(i.user.id) and not i.permissions.manage_channels
        ):
            return await runtime.send(i, "Not your ticket.")
        await runtime.send(i, "Closing ticket.")
        await i.channel.delete(reason="Support ticket closed")
        runtime.store.delete("ticket", i.guild_id, owner)
