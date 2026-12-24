"""Self-service role commands; role validation stays in the runtime."""

from typing import TYPE_CHECKING

import discord

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command("role", "Toggle the self-service role")
    async def role(i: discord.Interaction):
        if await runtime.check(i, "roles"):
            await runtime.toggle_role(i)

    @registrar.command(
        "role-panel", "Post a self-service role button", public_success=True
    )
    async def panel(i: discord.Interaction):
        if await runtime.check(i, "roles", "manage_roles"):
            await runtime.send(
                i,
                "Use the button to add or remove the role.",
                title="Choose your role",
                private=False,
                view=runtime.role_view(),
            )
