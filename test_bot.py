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


class OwnerServiceScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_interaction_dispatch_uses_dedicated_scope(self):
        bridge = Bridge(None, "https://img.evanescent.cool", GUILD, "a" * 43, "b" * 43, "o" * 43)
        bridge.call = AsyncMock()
        actor = SimpleNamespace(guild_id=GUILD, user=SimpleNamespace(id=GUILD + 8))
        await bridge.member("storage", actor)
        bridge.call.assert_awaited_once_with("member", "storage", user_id=str(GUILD + 8))
        bridge.call.reset_mock()
        await bridge.owner("host", actor)
        bridge.call.assert_awaited_once_with("owner", "host", user_id=str(GUILD + 8))
        bridge.call.reset_mock()
        with self.assertRaisesRegex(Exception, "separate owner"):
            await bridge.member("host", actor)
        bridge.call.assert_not_awaited()

    async def test_missing_owner_key_never_falls_back_to_member(self):
        bridge = Bridge(None, "https://img.evanescent.cool", GUILD, "a" * 43, "b" * 43)
        bridge.call = AsyncMock()
        actor = SimpleNamespace(guild_id=GUILD, user=SimpleNamespace(id=GUILD + 8))
        with self.assertRaisesRegex(Exception, "not configured"):
            await bridge.owner("host", actor)
        bridge.call.assert_not_awaited()

    def test_duplicate_owner_key_is_rejected_for_every_service_scope(self):
        from main import validate_service_keys
        validate_service_keys(["a" * 43, "b" * 43, "", "", "", ""])
        valid = [c * 43 for c in "abocdm"]
        validate_service_keys(valid)
        for index in (0, 1, 3, 4, 5):
            colliding = valid[:]
            colliding[index] = valid[2]
            with self.assertRaises(SystemExit):
                validate_service_keys(colliding)


    async def test_wire_path_and_bearer_use_owner_key_only(self):
        from unittest.mock import MagicMock
        class Response:
            status = 200
            content_type = "application/json"

            async def json(self):
                return {}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False
        session = SimpleNamespace(post=MagicMock(return_value=Response()))
        bridge = Bridge(session, "http://127.0.0.1:8000", GUILD, "a" * 43, "b" * 43, "o" * 43)
        actor = SimpleNamespace(guild_id=GUILD, user=SimpleNamespace(id=GUILD + 8))
        await bridge.owner("host", actor)
        call = session.post.call_args
        self.assertEqual(call.args[0], "http://127.0.0.1:8000/api/discord/v1/owner/host/")
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer " + "o" * 43)
        self.assertFalse(call.kwargs["allow_redirects"])
        await bridge.member("storage", actor)
        call = session.post.call_args
        self.assertEqual(call.args[0], "http://127.0.0.1:8000/api/discord/v1/member/storage/")
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer " + "a" * 43)

    async def test_rate_limited_response_uses_only_safe_retry_header(self):
        from unittest.mock import MagicMock
        class Response:
            status = 429
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
        response = Response()
        session = SimpleNamespace(post=MagicMock(return_value=response))
        bridge = Bridge(session, "http://127.0.0.1:8000", GUILD, "a" * 43, "b" * 43, "o" * 43)
        response.headers = {"Retry-After": "45"}
        with self.assertRaisesRegex(Exception, "45 seconds"):
            await bridge.call("owner", "host")
        response.headers = {"Retry-After": "untrusted text"}
        with self.assertRaisesRegex(Exception, "Try again later") as error:
            await bridge.call("owner", "host")
        self.assertNotIn("untrusted", str(error.exception))
