"""Private home and opt-in user-install bookmarks."""

from typing import TYPE_CHECKING

import discord
from discord import app_commands

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    if registrar.user_install:

        @registrar.user_context_menu(name="Save private bookmark")
        @app_commands.allowed_installs(guilds=False, users=True)
        @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
        async def universal_bookmark(i: discord.Interaction, message: discord.Message):
            if runtime.enabled("bookmarks"):
                runtime.store.put("bookmark", i.user.id, message.id, message.jump_url)
                await runtime.send(i, "Bookmark saved privately.")
            else:
                await runtime.send(i, "Bookmarks are disabled.")

        @registrar.user_command(
            name="my-bookmarks", description="View your bookmarks anywhere"
        )
        @app_commands.allowed_installs(guilds=False, users=True)
        @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
        async def my_bookmarks(i: discord.Interaction):
            if runtime.enabled("bookmarks"):
                await runtime.send(
                    i,
                    "\n".join(
                        f"{k}: {v}"
                        for k, v in runtime.store.items("bookmark", i.user.id)[-10:]
                    )
                    or "No bookmarks.",
                )
            else:
                await runtime.send(i, "Bookmarks are disabled.")

    @registrar.context_menu(name="Bookmark message")
    async def bookmark(i: discord.Interaction, message: discord.Message):
        if await runtime.check(i, "bookmarks"):
            runtime.store.put("bookmark", i.user.id, message.id, message.jump_url)
            await runtime.send(i, "Bookmark saved privately.")

    @registrar.command("bookmarks", "View your private message bookmarks")
    async def bookmarks(i: discord.Interaction):
        if await runtime.check(i, "bookmarks"):
            await runtime.send(
                i,
                "\n".join(
                    f"{k}: {v}"
                    for k, v in runtime.store.items("bookmark", i.user.id)[-10:]
                )
                or "No bookmarks.",
            )

    @registrar.command("bookmark-delete", "Remove a private bookmark")
    async def bookmark_delete(i: discord.Interaction, message_id: str):
        if await runtime.check(i, "bookmarks"):
            runtime.store.delete("bookmark", i.user.id, message_id)
            await runtime.send(i, "Removed.")
