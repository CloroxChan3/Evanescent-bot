"""Explicit-consent translation command."""

from typing import TYPE_CHECKING

import discord

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command(
        "translate", "Translate explicitly supplied text using configured provider"
    )
    async def translate(
        i: discord.Interaction, language: str, text: str, consent: bool
    ):
        if await runtime.check(i, "translation"):
            if not consent:
                return await runtime.send(
                    i,
                    "Text is sent to the configured translation provider. Set consent to true to continue.",
                )
            await runtime.translate(i, language, text)
