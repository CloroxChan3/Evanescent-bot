"""Private reporting to the configured moderation log."""

from typing import TYPE_CHECKING

import discord

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.context_menu(name="Report message")
    async def report(i: discord.Interaction, message: discord.Message):
        if await runtime.check(i, "logging"):
            await runtime.defer(i)
            sent = await runtime.log(f"Report by {i.user.id}: {message.jump_url}")
            await runtime.send(
                i, "Report submitted." if sent else "Report could not be delivered."
            )
