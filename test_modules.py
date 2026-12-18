import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from configuration import defaults, validate
from main import EvanescentBot
from store import Store

GUILD = 123456789012345671


class ConfigTests(unittest.TestCase):
    def test_default_off(self):
        self.assertFalse(any(validate(defaults())["modules"].values()))

    def test_rejects_unknown_fields_and_url(self):
        invalid = defaults()
        invalid["rss_feed"] = "http://127.0.0.1/admin"
        with self.assertRaises(ValueError):
            validate(invalid)
        invalid = defaults()
        invalid["modules"]["unknown"] = True
        with self.assertRaises(ValueError):
            validate(invalid)

    def test_sqlite_persistence_and_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = temp + "/state.sqlite3"
            store = Store(path)
            store.put("bookmark", 1, "a", "private")
            self.assertIsNone(store.get("bookmark", 2, "a"))
            store.close()
            store = Store(path)
            self.assertEqual(store.get("bookmark", 1, "a"), "private")
            store.delete("bookmark", 1, "a")
            self.assertEqual(store.items("bookmark", 1), [])
            store.close()


class ModuleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.bot = EvanescentBot(SimpleNamespace(), GUILD, self.temp.name + "/state.sqlite3")
        self.modules = self.bot.modules

    async def asyncTearDown(self):
        await self.bot.close()
        self.temp.cleanup()

    async def test_new_commands_registered_and_config_expiration(self):
        self.assertGreaterEqual(len(self.bot.tree.get_commands(guild=self.bot.guild)), 40)
        self.modules.config["modules"]["moderation"] = True
        self.modules.last_refresh = time.monotonic() - 91
        self.assertFalse(self.modules.enabled("moderation"))
        self.modules.last_refresh = time.monotonic()
        self.assertTrue(self.modules.enabled("moderation"))

    async def test_other_guild_and_disabled_are_rejected(self):
        self.modules.send = AsyncMock()
        self.assertFalse(await self.modules.check(SimpleNamespace(guild_id=GUILD), "moderation"))
        self.modules.config["modules"]["utilities"] = True
        self.modules.last_refresh = time.monotonic()
        self.assertFalse(await self.modules.check(SimpleNamespace(guild_id=GUILD+1), "utilities"))
        self.assertTrue(await self.modules.check(SimpleNamespace(guild_id=GUILD), "utilities"))

    async def test_member_without_guild_permissions_rejected(self):
        self.modules.send = AsyncMock()
        self.modules.config["modules"]["moderation"] = True
        self.modules.last_refresh = time.monotonic()
        interaction = SimpleNamespace(guild_id=GUILD, user=object())
        self.assertFalse(await self.modules.check(interaction, "moderation", "ban_members"))

    async def test_unconfigured_logging_not_reported_as_success(self):
        self.assertFalse(await self.modules.log("test"))
