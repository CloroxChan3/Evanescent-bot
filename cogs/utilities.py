"""Public home utilities and opt-in private user utilities."""

import asyncio
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands

if TYPE_CHECKING:
    from modules import Modules

    from .core import Registrar


def register(runtime: "Modules", registrar: "Registrar") -> None:
    @registrar.command("userinfo", "View basic member information", public_success=True)
    async def userinfo(i: discord.Interaction, user: discord.User):
        if await runtime.check(i, "utilities"):
            await runtime.send(
                i,
                f"{user} • ID {user.id} • created <t:{int(user.created_at.timestamp())}:D>",
                private=False,
                thumbnail=str(user.display_avatar.url),
            )

    @registrar.command("avatar", "View a profile avatar", public_success=True)
    async def avatar(i: discord.Interaction, user: discord.User):
        if await runtime.check(i, "utilities"):
            await runtime.send(
                i,
                f"Avatar for {user}.",
                title="Discord avatar",
                private=False,
                image=str(user.display_avatar.url),
            )

    @registrar.command("banner", "View a profile banner", public_success=True)
    async def banner(i: discord.Interaction, user: discord.User):
        if await runtime.check(i, "utilities"):
            try:
                full = await asyncio.wait_for(
                    runtime.bot.fetch_user(user.id), timeout=1.5
                )
            except (discord.HTTPException, TimeoutError):
                return await runtime.send(
                    i, "Couldn't load that banner. Try again.", warning=True
                )
            await runtime.send(
                i,
                f"Banner for {full}." if full.banner else "No profile banner.",
                private=False,
                image=str(full.banner.url) if full.banner else None,
            )

    @registrar.command(
        "serverinfo", "View server information and statistics", public_success=True
    )
    async def serverinfo(i: discord.Interaction):
        if await runtime.check(i, "utilities"):
            g = i.guild
            await runtime.send(
                i,
                f"{g.name} • {g.member_count} members • {len(g.channels)} channels • {len(g.roles)} roles",
                private=False,
            )

    @registrar.command("ping", "Check bot latency", public_success=True)
    async def ping(i: discord.Interaction):
        if await runtime.check(i, "utilities"):
            await runtime.send(i, f"{runtime.bot.latency * 1000:.0f} ms", private=False)

    @registrar.command(
        "uptime", "Check how long the bot has been running", public_success=True
    )
    async def uptime(i: discord.Interaction):
        if await runtime.check(i, "utilities"):
            await runtime.send(
                i,
                str(timedelta(seconds=int(time.monotonic() - runtime.started))),
                private=False,
            )

    @registrar.command(
        "timestamp",
        "Create a Discord timestamp from an ISO 8601 date",
        public_success=True,
    )
    async def timestamp(i: discord.Interaction, date: str):
        if await runtime.check(i, "utilities"):
            try:
                dt = datetime.fromisoformat(date)
                if dt.tzinfo is None:
                    raise ValueError
                stamp = f"<t:{int(dt.timestamp())}:F>"
                await runtime.send(i, f"{stamp}\n`{stamp}`", private=False)
            except (ValueError, OverflowError):
                await runtime.send(
                    i, "Use an ISO date with offset, e.g. 2026-12-18T10:00:00-05:00."
                )

    if registrar.user_install:

        @registrar.user_command(
            name="my-ping", description="Check bot latency anywhere"
        )
        @app_commands.allowed_installs(guilds=False, users=True)
        @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
        async def my_ping(i: discord.Interaction):
            if runtime.enabled("utilities"):
                await runtime.send(i, f"{runtime.bot.latency * 1000:.0f} ms")
            else:
                await runtime.send(i, "Utilities are disabled.")

        @registrar.user_command(
            name="my-avatar", description="View your Discord avatar anywhere"
        )
        @app_commands.allowed_installs(guilds=False, users=True)
        @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
        async def my_avatar(i: discord.Interaction):
            if runtime.enabled("utilities"):
                await runtime.send(
                    i,
                    "Your current profile picture.",
                    title="Discord avatar",
                    image=str(i.user.display_avatar.url),
                )
            else:
                await runtime.send(i, "Utilities are disabled.", warning=True)

    @registrar.command("help", "List enabled modules", public_success=True)
    async def help_command(i: discord.Interaction):
        if i.guild_id == runtime.bot.guild_id:
            if getattr(runtime.bot, "config_mode", "v1") == "v2" and not await runtime.check(i, "utilities"):
                return
            rows = runtime.catalog()
            enabled = ", ".join(
                f"{row.module_id} (partial)" if row.status == "partial" else row.module_id
                for row in rows if row.available or row.status == "partial"
            )
            catalog = "\n".join(
                f"• {row.label}: {row.status} ({row.configured_label})" for row in rows
            )
            await runtime.send(
                i,
                f"**Enabled modules:** {enabled or 'None'}\n**Media:** /link, /storage"
                f"\n\n**Module catalog**\n{catalog}\n"
                "Available means enabled with fresh settings; permissions and service checks still apply.",
                private=False,
            )

    @registrar.command("poll", "Create a two-option poll", public_success=True)
    async def poll(i: discord.Interaction, question: str, first: str, second: str):
        if await runtime.check(i, "utilities"):
            p = discord.Poll(question=question[:300], duration=timedelta(hours=24))
            p.add_answer(text=first[:55])
            p.add_answer(text=second[:55])
            await runtime.send(
                i,
                "Vote below. The poll stays open for 24 hours.",
                title="Server poll",
                private=False,
                poll=p,
            )

    @registrar.command("afk", "Set or clear your AFK status", public_success=True)
    async def afk(i: discord.Interaction, reason: str = ""):
        if await runtime.check(i, "utilities"):
            if reason:
                runtime.afk[i.user.id] = reason[:150]
            else:
                runtime.afk.pop(i.user.id, None)
            await runtime.send(i, "AFK status updated.", private=False)

    @registrar.command("afk-status", "Check a member's AFK status")
    async def afk_status(i: discord.Interaction, member: discord.Member):
        if await runtime.check(i, "utilities"):
            await runtime.send(i, runtime.afk.get(member.id, "Not marked AFK."))
