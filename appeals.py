"""Export applied ban references and notify the configured owner privately."""
import re
from urllib.parse import urlsplit

import aiohttp
import discord

from replies import NO_MENTIONS, reply_embed

SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}")
SECRET = re.compile(r"[A-Za-z0-9_-]{43}")
NOTICE_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")
REVIEW_PATH = re.compile(r"/admin/appeals/[A-Za-z0-9_-]{1,100}/")
PUBLIC_HOST = "img.evanescent.cool"


class AppealBridgeError(Exception):
    """An appeal operation did not receive a valid website response."""


def safe_review_url(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return (parsed.scheme == "https" and parsed.netloc == PUBLIC_HOST
            and not parsed.query and not parsed.fragment
            and REVIEW_PATH.fullmatch(parsed.path) is not None)


class AppealWorker:
    def __init__(self, bot, store, owner_id, key):
        keys = bot.bridge.keys.values()
        if not SNOWFLAKE.fullmatch(owner_id) or not SECRET.fullmatch(key) or key in keys:
            raise ValueError("Set a dedicated appeal API key and one Discord notification owner.")
        self.bot = bot
        self.store = store
        self.owner_id = int(owner_id)
        self.key = key

    async def call(self, action, **data):
        bridge = self.bot.bridge
        try:
            async with bridge.session.post(
                f"{bridge.origin}/api/discord/v1/appeals/{action}/",
                json={"guild_id": str(self.bot.guild_id), **data},
                headers={"Authorization": f"Bearer {self.key}"},
                allow_redirects=False,
            ) as response:
                if response.status not in {200, 201} or response.content_type != "application/json":
                    raise AppealBridgeError
                result = await response.json()
                if not isinstance(result, dict):
                    raise AppealBridgeError
                return result
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise AppealBridgeError from None

    async def run(self):
        for case in self.store.ban_exports(self.bot.guild_id):
            await self.call("case", case_number=case["number"], subject_id=case["subject"],
                            issuer_id=case["actor"], applied_at=case["applied_at"])
            self.store.mark_ban_exported(self.bot.guild_id, case["number"])

        notice = (await self.call("claim")).get("notification")
        if notice is None:
            return
        if not isinstance(notice, dict) or set(notice) != {"id", "receipt", "url", "case_number"}:
            raise AppealBridgeError
        notice_id, receipt, link, number = (
            notice["id"], notice["receipt"], notice["url"], notice["case_number"]
        )
        if (type(notice_id) not in {str, int} or not NOTICE_ID.fullmatch(str(notice_id))
                or not isinstance(receipt, str) or not SECRET.fullmatch(receipt)
                or (number is not None and (type(number) is not int or number < 1))
                or not safe_review_url(link)):
            raise AppealBridgeError

        outcome = await self.notify_owner(number, link)
        await self.call("ack", id=notice_id, receipt=receipt, outcome=outcome)

    async def notify_owner(self, number, link):
        try:
            user = await self.bot.fetch_user(self.owner_id)
        except (discord.HTTPException, OSError, TimeoutError):
            return "failed"  # The send was never attempted.
        if user.id != self.owner_id:
            return "failed"
        label = f"Open case #{number} in Media" if number is not None else "Open the appeal in Media"
        embed = reply_embed(
            None, f"[{label}]({link})", title="Ban appeal ready for review",
        )
        try:
            await user.send(embed=embed, allowed_mentions=NO_MENTIONS)
        except (discord.Forbidden, discord.NotFound):
            return "failed"
        except (discord.HTTPException, OSError, TimeoutError):
            return "uncertain"  # Never resend a DM Discord may already have accepted.
        return "sent"
