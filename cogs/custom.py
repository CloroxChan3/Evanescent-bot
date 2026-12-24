"""Administrator-defined text commands."""

import re
from typing import TYPE_CHECKING

import discord

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command("custom-set", "Save an administrator-defined text response")
    async def custom_set(i: discord.Interaction, name: str, text: str):
        if await runtime.check(i, "custom", "manage_guild"):
            if not re.fullmatch(r"[a-z0-9_-]{1,32}", name):
                return await runtime.send(
                    i, "Use up to 32 lowercase letters, digits, underscores or hyphens."
                )
            runtime.store.put("custom", i.guild_id, name, text[:1000])
            await runtime.send(i, "Response saved.")

    @registrar.command("custom", "Run a saved text response", public_success=True)
    async def custom(i: discord.Interaction, name: str):
        if await runtime.check(i, "custom"):
            response = runtime.store.get("custom", i.guild_id, name)
            if response is None:
                await runtime.send(i, "Unknown command.", warning=True)
            else:
                await runtime.send(i, response, private=False)

    @registrar.command("custom-delete", "Remove a custom response")
    async def custom_delete(i: discord.Interaction, name: str):
        if await runtime.check(i, "custom", "manage_guild"):
            runtime.store.delete("custom", i.guild_id, name)
            await runtime.send(i, "Removed.")
