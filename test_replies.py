import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from main import EvanescentBot
from replies import BLUE, FOOTER, WARNING, reply_embed, send_reply

GUILD = 123456789012345671
OWNER = 123456789012345673


def interaction(name, *, done=False, embeds=True, guild=GUILD):
    return SimpleNamespace(
        command=SimpleNamespace(name=name),
        guild_id=guild,
        user=SimpleNamespace(id=OWNER),
        app_permissions=SimpleNamespace(embed_links=embeds),
        response=SimpleNamespace(is_done=lambda: done, send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.bridge = SimpleNamespace(member=AsyncMock(), owner=AsyncMock())
        self.bot = EvanescentBot(self.bridge, GUILD, self.temp.name + "/state.sqlite3",
                                owner_discord_id=OWNER)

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
        self.bridge.owner.return_value = {
            "operation": "invite", "invite_url": "https://example.invalid/invite/private",
        }
        await self.call("host-confirm", ctx, code="12345678")
        result = ctx.followup.send.await_args.kwargs
        self.assertTrue(result["ephemeral"])
        self.assertIn("/invite/private", result["embed"].description)
        self.assertNotIn("12345678", result["embed"].description)
        ctx.response.send_message.assert_not_awaited()

    async def test_owner_commands_refuse_other_ids_before_any_media_call(self):
        commands = {
            "host-storage": {}, "host-invite": {"email": "a@example.invalid"},
            "host-account": {"member_id": 1, "operation": SimpleNamespace(value="delete")},
            "host-confirm": {"code": "12345678"}, "blog-channel": {"destination": None},
        }
        for name, args in commands.items():
            ctx = interaction(name)
            ctx.user.id = OWNER + 1
            await self.call(name, ctx, **args)
            message = ctx.response.send_message.await_args.kwargs
            self.assertTrue(message["ephemeral"])
        self.bridge.member.assert_not_awaited()
        self.bridge.owner.assert_not_awaited()

    async def test_owner_role_override_stays_inside_home_server_and_bot_hierarchy(self):
        module = self.bot.modules
        module.last_refresh = time.monotonic()
        module.config["modules"]["moderation"] = True
        module.send = AsyncMock()
        ctx = interaction("ban")
        actor = MagicMock(spec=discord.Member)
        actor.id, actor.top_role = OWNER, 1
        ctx.user = actor
        ctx.guild = SimpleNamespace(owner_id=OWNER + 9, me=SimpleNamespace(top_role=5))
        ctx.permissions = discord.Permissions.none()
        ctx.app_permissions = discord.Permissions(ban_members=True)
        self.bot._connection.user = SimpleNamespace(id=OWNER + 10)
        target = SimpleNamespace(id=OWNER + 11, top_role=3)
        self.assertTrue(await module.check(ctx, "moderation", "ban_members", target))
        ctx.app_permissions = discord.Permissions.none()
        self.assertFalse(await module.check(ctx, "moderation", "ban_members", target))
        ctx.app_permissions = discord.Permissions(ban_members=True)
        target.top_role = 5
        self.assertFalse(await module.check(ctx, "moderation", "ban_members", target))
        target.top_role = 3
        ctx.guild_id += 1
        self.assertFalse(await module.check(ctx, "moderation", "ban_members", target))
        ctx.guild_id = GUILD
        module.config["modules"]["moderation"] = False
        self.assertFalse(await module.check(ctx, "moderation", "ban_members", target))

    async def test_missing_owner_configuration_disables_owner_commands(self):
        self.bot.owner_discord_id = None
        ctx = interaction("host-storage")
        await self.call("host-storage", ctx)
        self.bridge.member.assert_not_awaited()
        self.bridge.owner.assert_not_awaited()
        self.assertTrue(ctx.response.send_message.await_args.kwargs["ephemeral"])

    async def test_picker_defaults_hide_media_but_list_other_commands(self):
        media = {"link", "storage", "host-storage", "host-invite", "host-account",
                 "host-confirm", "blog-channel"}
        commands = self.bot.tree.get_commands(guild=self.bot.guild)
        self.assertTrue(media <= {cmd.name for cmd in commands})
        for command in commands:
            if command.name in media:
                self.assertEqual(command.default_permissions.value, 0)
            else:
                self.assertIsNone(command.default_permissions, command.name)

    async def test_public_poll_keeps_native_voting_and_adds_an_embed(self):
        self.bot.modules.last_refresh = time.monotonic()
        self.bot.modules.config["modules"]["utilities"] = True
        ctx = interaction("poll")
        await self.call("poll", ctx, question="Pick one?", first="Blue", second="Green")
        kwargs = ctx.response.send_message.await_args.kwargs
        self.assertFalse(kwargs["ephemeral"])
        self.assertEqual(kwargs["embed"].title, "Server poll")
        self.assertEqual(len(kwargs["poll"].answers), 2)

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
