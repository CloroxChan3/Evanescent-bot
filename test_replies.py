import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from main import EvanescentBot
from replies import BLUE, FOOTER, WARNING, reply_embed, send_reply

GUILD = 123456789012345671


def interaction(name, *, done=False, embeds=True, guild=GUILD):
    return SimpleNamespace(
        command=SimpleNamespace(name=name),
        guild_id=guild,
        app_permissions=SimpleNamespace(embed_links=embeds),
        response=SimpleNamespace(is_done=lambda: done, send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.bridge = SimpleNamespace(member=AsyncMock())
        self.bot = EvanescentBot(self.bridge, GUILD, self.temp.name + "/state.sqlite3")

    async def asyncTearDown(self):
        await self.bot.close()
        self.temp.cleanup()

    async def call(self, name, ctx, **kwargs):
        command = self.bot.tree.get_command(name, guild=self.bot.guild)
        await command.callback(ctx, **kwargs)

    async def test_public_ping_is_an_embed(self):
        self.bot.modules.last_refresh = time.monotonic()
        self.bot.modules.config["modules"]["utilities"] = True
        ctx = interaction("ping")
        await self.call("ping", ctx)
        result = ctx.response.send_message.await_args.kwargs
        self.assertFalse(result["ephemeral"])
        self.assertEqual(result["embed"].title, "Bot latency")
        self.assertEqual(result["embed"].footer.text, FOOTER)
        self.assertEqual(result["allowed_mentions"].to_dict()["parse"], [])

    async def test_disabled_ping_is_a_private_warning(self):
        ctx = interaction("ping")
        await self.call("ping", ctx)
        result = ctx.response.send_message.await_args.kwargs
        self.assertTrue(result["ephemeral"])
        self.assertEqual(result["embed"].colour.value, WARNING)

    async def test_member_storage_is_private_even_without_embed_permission(self):
        ctx = interaction("storage", done=True, embeds=False)
        self.bridge.member.return_value = {"used_bytes": 4, "limit_bytes": 10, "free_bytes": 6}
        await self.call("storage", ctx)
        ctx.response.defer.assert_awaited_once_with(ephemeral=True)
        result = ctx.followup.send.await_args.kwargs
        self.assertTrue(result["ephemeral"])
        self.assertEqual(result["embed"].title, "Your Media storage")

    async def test_owner_invite_secret_stays_in_private_followup(self):
        ctx = interaction("host-confirm", done=True)
        self.bridge.member.return_value = {
            "operation": "invite", "invite_url": "https://example.invalid/invite/private",
        }
        await self.call("host-confirm", ctx, code="12345678")
        result = ctx.followup.send.await_args.kwargs
        self.assertTrue(result["ephemeral"])
        self.assertIn("/invite/private", result["embed"].description)
        self.assertNotIn("12345678", result["embed"].description)
        ctx.response.send_message.assert_not_awaited()

    async def test_public_text_fallback_never_pings(self):
        ctx = interaction("help", embeds=False)
        await send_reply(ctx, "@everyone " * 500, private=False)
        args, kwargs = ctx.response.send_message.await_args
        self.assertLessEqual(len(args[0]), 1900)
        self.assertFalse(kwargs["ephemeral"])
        self.assertEqual(kwargs["allowed_mentions"].to_dict()["parse"], [])

    async def test_private_bookmarks_do_not_become_public(self):
        self.bot.modules.last_refresh = time.monotonic()
        self.bot.modules.config["modules"]["bookmarks"] = True
        ctx = interaction("bookmarks")
        ctx.user = SimpleNamespace(id=100)
        await self.call("bookmarks", ctx)
        self.assertTrue(ctx.response.send_message.await_args.kwargs["ephemeral"])

    def test_card_limits(self):
        ctx = interaction("help")
        embed = reply_embed(ctx, "a" * 9000, title="b" * 999)
        self.assertLessEqual(len(embed), 6000)
        self.assertEqual(len(embed.title), 256)
        self.assertLessEqual(len(embed.description), 4096)
        self.assertEqual(embed.colour.value, BLUE)
