import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from main import Bridge, EvanescentBot, allowed_channel

GUILD = 123456789012345671
CHANNEL = 123456789012345674
MESSAGE = 123456789012345676


class FakeTextChannel:
    def __init__(self, send=True, guild=GUILD):
        self.guild = SimpleNamespace(id=guild, me=object())
        self.rights = SimpleNamespace(view_channel=True, send_messages=send, embed_links=True)
        self.send = AsyncMock(return_value=SimpleNamespace(id=MESSAGE))

    def permissions_for(self, _member):
        return self.rights


class DiscordBotTests(unittest.IsolatedAsyncioTestCase):
    def test_channel_must_belong_to_server_and_have_all_permissions(self):
        with patch("main.discord.TextChannel", FakeTextChannel):
            channel = FakeTextChannel()
            self.assertTrue(allowed_channel(channel, GUILD, channel.guild.me))
            self.assertFalse(allowed_channel(channel, GUILD + 1, channel.guild.me))
            channel.rights.embed_links = False
            self.assertFalse(allowed_channel(channel, GUILD, channel.guild.me))

    async def test_interaction_from_other_server_never_calls_api(self):
        bridge = Bridge(None, "https://img.evanescent.cool", GUILD, "a", "b")
        bridge.call = AsyncMock()
        with self.assertRaisesRegex(Exception, "configured server"):
            await bridge.member("host", SimpleNamespace(guild_id=GUILD + 1))
        bridge.call.assert_not_awaited()

    async def run_delivery(self, channel):
        row = {
            "id": 8,
            "receipt": "r" * 43,
            "channel_id": str(CHANNEL),
            "title": "@everyone",
            "summary": "An update",
            "url": "https://blog.evanescent.cool/posts/test/",
        }
        result = {"title": row["title"], "summary": row["summary"], "url": row["url"]}
        steps = [{"announcement": row}]
        if channel.rights.send_messages:
            steps.append(result)
        bridge = SimpleNamespace(call=AsyncMock(side_effect=[*steps, {}]))
        bot = EvanescentBot(bridge, GUILD)
        bot.fetch_channel = AsyncMock(return_value=channel)
        with patch("main.discord.TextChannel", FakeTextChannel):
            await EvanescentBot.announce.coro(bot)
        await bot.close()
        return bridge.call.await_args.kwargs

    async def test_missing_channel_permission_records_failure_without_sending(self):
        channel = FakeTextChannel(send=False)
        self.assertEqual((await self.run_delivery(channel))["outcome"], "failed")
        channel.send.assert_not_awaited()

    async def test_announcement_disables_mentions_and_records_message(self):
        channel = FakeTextChannel()
        result = await self.run_delivery(channel)
        self.assertEqual(result["outcome"], "sent")
        self.assertEqual(result["message_id"], str(MESSAGE))
        supplied = channel.send.await_args.kwargs
        self.assertEqual(supplied["allowed_mentions"].to_dict(), {"parse": []})
        self.assertEqual(supplied["embed"].url, "https://blog.evanescent.cool/posts/test/")

    async def test_unknown_delivery_is_not_retried(self):
        channel = FakeTextChannel()
        channel.send.side_effect = TimeoutError()
        result = await self.run_delivery(channel)
        self.assertEqual(result["outcome"], "uncertain")
        channel.send.assert_awaited_once()

    async def test_bad_claim_does_not_reach_discord(self):
        bridge = SimpleNamespace(call=AsyncMock(return_value={"announcement": ["invalid"]}))
        bot = EvanescentBot(bridge, GUILD)
        bot.fetch_channel = AsyncMock()
        await EvanescentBot.announce.coro(bot)
        bot.fetch_channel.assert_not_awaited()
        await bot.close()

    async def test_canceled_notice_does_not_send(self):
        from main import BridgeError

        row = {"id": 4, "receipt": "r" * 43, "channel_id": str(CHANNEL)}
        bridge = SimpleNamespace(
            call=AsyncMock(
                side_effect=[
                    {"announcement": row},
                    BridgeError("Canceled."),
                    {},
                ]
            )
        )
        bot = EvanescentBot(bridge, GUILD)
        channel = FakeTextChannel()
        bot.fetch_channel = AsyncMock(return_value=channel)
        with patch("main.discord.TextChannel", FakeTextChannel):
            await EvanescentBot.announce.coro(bot)
        channel.send.assert_not_awaited()
        await bot.close()
