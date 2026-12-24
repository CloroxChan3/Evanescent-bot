"""Collect command payloads locally; never sync with Discord."""

import asyncio
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import discord

from main import EvanescentBot

HOME = 123456789012345671
PARTNERS = (123456789012345672, 123456789012345673)
# Reviewed baseline success reply audiences; error replies can be private.
PUBLIC_SUCCESS = frozenset(
    {
        "userinfo",
        "avatar",
        "banner",
        "serverinfo",
        "ping",
        "uptime",
        "timestamp",
        "help",
        "poll",
        "afk",
        "custom",
        "role-panel",
    }
)


async def snapshot():
    scenarios = (
        ("bridge-only", False, False, False),
        ("home", True, False, False),
        ("home-user-install", True, True, False),
        ("home-federation", True, False, True),
        ("home-user-install-federation", True, True, True),
    )
    result = {}
    for name, modules, user_install, federation in scenarios:
        env = {"EVANESCENT_USER_INSTALL": "1"} if user_install else {}
        with (
            patch.dict(os.environ, env, clear=True),
            tempfile.TemporaryDirectory() as temporary,
        ):
            bot = EvanescentBot(
                SimpleNamespace(),
                HOME,
                str(Path(temporary) / "synthetic.sqlite3") if modules else None,
                alert_targets=frozenset(PARTNERS) if federation else frozenset(),
                owner_discord_id=HOME + 10,
            )
            try:
                scopes = {"home": discord.Object(id=HOME), "global": None}
                scopes.update(
                    {
                        f"partner-{index}": discord.Object(id=partner)
                        for index, partner in enumerate(PARTNERS, start=1)
                    }
                )
                commands = {}
                for scope, guild in scopes.items():
                    entries = []
                    for command in bot.tree.get_commands(guild=guild):
                        payload = command.to_dict(bot.tree)
                        entries.append(
                            {
                                "payload": payload,
                                "success_reply": "public"
                                if command.name in PUBLIC_SUCCESS
                                else "private",
                            }
                        )
                    commands[scope] = sorted(
                        entries,
                        key=lambda entry: (
                            entry["payload"]["type"],
                            entry["payload"]["name"],
                        ),
                    )
                result[name] = commands
            finally:
                await bot.close()
    return result


if __name__ == "__main__":
    print(
        json.dumps(
            asyncio.run(snapshot()), ensure_ascii=False, indent=2, sort_keys=True
        )
    )
