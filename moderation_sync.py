"""Mirror owner-private cases and process single-guild unban requests."""

import json

import aiohttp
import discord

from appeals import AppealBridgeError, SECRET, SNOWFLAKE


class ModerationWorker:
    def __init__(self, bot, cases, key):
        if not SECRET.fullmatch(key) or key in bot.bridge.keys.values():
            raise ValueError("Set a dedicated moderation dashboard API key.")
        self.bot = bot
        self.cases = cases
        self.key = key

    async def call(self, route, **data):
        bridge = self.bot.bridge
        try:
            async with bridge.session.post(
                f"{bridge.origin}/api/discord/v1/moderation/{route}/",
                data=json.dumps({"guild_id": str(self.bot.guild_id), **data},
                                ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
                allow_redirects=False,
            ) as response:
                if response.status not in {200, 201} or response.content_type != "application/json":
                    raise AppealBridgeError
                value = await response.json()
                if not isinstance(value, dict):
                    raise AppealBridgeError
                return value
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise AppealBridgeError from None

    async def run(self):
        guild = self.bot.guild_id
        for row in self.cases.pending_snapshots(guild):
            await self.call("record", number=row["number"], subject_id=row["subject"],
                            actor_id=row["actor"], action=row["action"], status=row["status"],
                            reason=row["reason"], created_at=row["created"], revision=row["revision"])
            self.cases.mark_snapshot(guild, row["number"], row["revision"])

        job = (await self.call("claim")).get("job")
        if job is None:
            return
        if not isinstance(job, dict) or set(job) != {"id", "receipt", "number", "subject_id"}:
            raise AppealBridgeError
        number, subject = job["number"], job["subject_id"]
        if (type(job["id"]) is not int or job["id"] < 1
                or not isinstance(job["receipt"], str) or not SECRET.fullmatch(job["receipt"])
                or type(number) is not int or number < 1 or not isinstance(subject, str)
                or not SNOWFLAKE.fullmatch(subject) or int(subject) >= 2**64):
            raise AppealBridgeError
        outcome = await self.unban(number, subject)
        await self.call("ack", id=job["id"], receipt=job["receipt"], outcome=outcome)

    async def unban(self, number, subject):
        guild_id = self.bot.guild_id
        case = self.cases.get(guild_id, number)
        if (not case or case["subject"] != str(subject) or case["action"] != "ban"
                or case["status"] != "applied"):
            return "stale"
        target = discord.Object(id=int(subject))
        try:
            guild = await self.bot.fetch_guild(guild_id, with_counts=False)
            if guild.id != guild_id:
                return "failed"
            entry = await guild.fetch_ban(target)
        except discord.NotFound:
            return "stale"
        except (discord.HTTPException, OSError, TimeoutError):
            return "failed"  # No state change was attempted.
        original = self.cases.original_reason(guild_id, number)
        if entry is None or entry.user.id != target.id or entry.reason != f"Case #{number}: {original}":
            return "stale"
        try:
            await guild.unban(target, reason=f"Reviewed Media moderation case #{number}")
        except discord.NotFound:
            return "stale"
        except discord.Forbidden:
            return "failed"
        except (discord.HTTPException, OSError, TimeoutError):
            return "uncertain"
        return "sent"
