"""Phase-one compatibility and configuration safety tests with no Discord network."""

import json
import math
import os
import tempfile
import time
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

from cogs.registry import FEATURES
from command_contract import PUBLIC_SUCCESS, snapshot
from configuration import MODULES, defaults
from main import EvanescentBot

GUILD = 123456789012345671
FIXTURE = Path(__file__).parent / "tests" / "command_contract_ca46540.json"


class CommandContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_payloads_match_exact_baseline_in_all_five_scenarios(self):
        self.assertEqual(await snapshot(), json.loads(FIXTURE.read_text()))

    async def test_registry_matches_tree_and_records_real_command_owners(self):
        expected = {
            "moderation": 12,
            "utilities": 11,
            "scheduled": 3,
            "custom": 3,
            "bookmarks": 3,
            "roles": 2,
            "tickets": 3,
            "translation": 1,
            "logging": 1,
            "automod": 0,
            "welcome": 0,
            "voice": 0,
            "feeds": 0,
        }
        with (
            patch.dict(os.environ, {"EVANESCENT_USER_INSTALL": "1"}, clear=True),
            tempfile.TemporaryDirectory() as tmp,
        ):
            bot = EvanescentBot(
                SimpleNamespace(), GUILD, str(Path(tmp) / "test.sqlite3")
            )
            try:
                runtime = bot.modules
                self.assertEqual(set(FEATURES), set(MODULES))
                self.assertEqual(
                    {feature.module_id for feature in FEATURES.values()}, set(MODULES)
                )
                records = runtime.registered_commands
                self.assertEqual(len(records), 43)
                home = [record for record in records if record.scope == "home"]
                self.assertEqual(
                    {key: sum(row.module_id == key for row in home) for key in MODULES},
                    expected,
                )
                global_records = [
                    record for record in records if record.scope == "global"
                ]
                self.assertEqual(
                    {(row.module_id, row.name) for row in global_records},
                    {
                        ("utilities", "my-ping"),
                        ("utilities", "my-avatar"),
                        ("bookmarks", "my-bookmarks"),
                        ("bookmarks", "Save private bookmark"),
                    },
                )
                self.assertEqual(
                    {row.name for row in records if row.public_success}, PUBLIC_SUCCESS
                )
                media = {
                    "link",
                    "storage",
                    "host-storage",
                    "host-invite",
                    "host-account",
                    "host-confirm",
                    "blog-channel",
                }
                for scope, guild in (("home", bot.guild), ("global", None)):
                    actual = {
                        (command.name, command.to_dict(bot.tree)["type"])
                        for command in bot.tree.get_commands(guild=guild)
                        if command.name not in media
                    }
                    owned = {
                        (record.name, record.command_type)
                        for record in records
                        if record.scope == scope
                    }
                    self.assertEqual(actual, owned)
                self.assertEqual(
                    len({(row.scope, row.name, row.command_type) for row in records}),
                    len(records),
                )
                for feature in FEATURES.values():
                    for hook in feature.facade_hooks:
                        self.assertTrue(
                            callable(getattr(runtime, hook)), (feature.module_id, hook)
                        )
                with self.assertRaises(FrozenInstanceError):
                    records[0].scope = "global"
                with self.assertRaises(TypeError):
                    FEATURES["untrusted"] = FEATURES["moderation"]
            finally:
                await bot.close()

    def test_failed_partial_registration_cannot_be_retried_on_same_instance(self):
        from modules import Modules

        runtime = Modules.__new__(Modules)
        runtime._registered_commands = None
        runtime._install_failed = False
        with patch(
            "modules.install_features", side_effect=RuntimeError("partial setup")
        ) as install:
            with self.assertRaisesRegex(RuntimeError, "partial setup"):
                runtime.install()
            with self.assertRaisesRegex(RuntimeError, "fresh bot instance"):
                runtime.install()
            install.assert_called_once_with(runtime)

    async def test_registration_is_idempotent_and_switches_never_sync(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            tempfile.TemporaryDirectory() as tmp,
        ):
            bot = EvanescentBot(
                SimpleNamespace(), GUILD, str(Path(tmp) / "test.sqlite3")
            )
            try:
                runtime = bot.modules
                original = tuple(bot.tree.get_commands(guild=bot.guild))
                records = runtime.registered_commands
                bot.tree.sync = AsyncMock()
                for key in MODULES:
                    runtime.config["modules"][key] = True
                    runtime.last_refresh = time.monotonic()
                    self.assertTrue(runtime.enabled(key))
                    runtime.install()
                    runtime.config["modules"][key] = False
                    self.assertFalse(runtime.enabled(key))
                    runtime.install()
                self.assertIs(records, runtime.registered_commands)
                self.assertEqual(
                    original, tuple(bot.tree.get_commands(guild=bot.guild))
                )
                self.assertTrue(
                    all(
                        before is after
                        for before, after in zip(
                            original, bot.tree.get_commands(guild=bot.guild)
                        )
                    )
                )
                bot.tree.sync.assert_not_awaited()
                self.assertEqual(bot.tree.get_commands(), [])
            finally:
                await bot.close()


class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.bot = EvanescentBot(
            SimpleNamespace(), GUILD, str(Path(self.temp.name) / "test.sqlite3")
        )
        self.runtime = self.bot.modules

    async def asyncTearDown(self):
        await self.bot.close()
        self.env.stop()
        self.temp.cleanup()

    def rows(self):
        return {row.module_id: row for row in self.runtime.catalog()}

    def test_catalog_distinguishes_configuration_and_freshness_without_mutating(self):
        config_before = defaults()
        self.assertEqual(self.runtime.config, config_before)
        self.assertTrue(
            all(
                row.status == "unavailable" and row.configured is None
                for row in self.rows().values()
            )
        )
        self.runtime.config["modules"]["utilities"] = True
        self.runtime.last_refresh = 1000
        with patch("cogs.core.time.monotonic", return_value=1089.999):
            rows = self.rows()
            self.assertTrue(
                rows["utilities"].configured and rows["utilities"].available
            )
            self.assertEqual(rows["utilities"].status, "available")
            self.assertEqual(rows["moderation"].status, "disabled")
            self.assertFalse(rows["moderation"].configured)
            self.assertTrue(self.runtime.enabled("utilities"))
        with patch("cogs.core.time.monotonic", return_value=1090):
            rows = self.rows()
            self.assertEqual(rows["utilities"].status, "stale")
            self.assertTrue(rows["utilities"].configured)
            self.assertFalse(rows["utilities"].available)
            self.assertFalse(self.runtime.enabled("utilities"))
            self.assertEqual(rows["moderation"].configured_label, "last known off")
        self.assertTrue(self.runtime.config["modules"]["utilities"])
        self.assertEqual(set(rows), set(MODULES))
        with self.assertRaises(FrozenInstanceError):
            rows["utilities"].status = "available"

    def test_unknown_invalid_and_future_configuration_fails_closed(self):
        self.runtime.last_refresh = time.monotonic()
        self.runtime.config["modules"]["utilities"] = True
        self.assertFalse(self.runtime.enabled("not-installed"))
        self.assertFalse(self.runtime.enabled([]))
        self.runtime.config["modules"]["moderation"] = 1
        self.assertFalse(self.runtime.enabled("utilities"))
        self.assertTrue(
            all(row.status == "unavailable" for row in self.rows().values())
        )
        self.runtime.config = None
        self.assertFalse(self.runtime.enabled("utilities"))
        self.assertIsNone(self.runtime.channel("log_channel"))
        self.assertIsNone(self.runtime.role("self_role"))
        self.runtime.config = defaults()
        self.runtime.config["modules"]["utilities"] = True
        for timestamp in (math.nan, math.inf, time.monotonic() + 100, 10**500, 0, None):
            self.runtime.last_refresh = timestamp
            self.assertFalse(self.runtime.enabled("utilities"))
            self.assertEqual(self.rows()["utilities"].status, "unavailable")

    async def test_public_help_preserves_legacy_prefix_and_only_safe_catalog_fields(
        self,
    ):
        self.runtime.send = AsyncMock()
        self.runtime.config["log_channel"] = "123456789012345699"
        self.runtime.config["words"] = "synthetic private filter term"
        self.runtime.config["modules"]["utilities"] = True
        self.runtime.last_refresh = time.monotonic()
        command = self.bot.tree.get_command("help", guild=self.bot.guild)
        await command.callback(SimpleNamespace(guild_id=GUILD))
        args = self.runtime.send.await_args.args
        text = args[1]
        self.assertTrue(
            text.startswith(
                "**Enabled modules:** utilities\n**Media:** /link, /storage"
            )
        )
        self.assertIn("General utilities: available (configured on)", text)
        self.assertIn("Moderation: disabled (configured off)", text)
        self.assertIn("permissions and service checks still apply", text)
        self.assertNotIn("123456789012345699", text)
        self.assertNotIn("synthetic private filter term", text)
        self.assertNotIn("/host", text)
        self.assertFalse(self.runtime.send.await_args.kwargs["private"])
        self.runtime.send.reset_mock()
        self.runtime.last_refresh -= 91
        await command.callback(SimpleNamespace(guild_id=GUILD))
        text = self.runtime.send.await_args.args[1]
        self.assertIn("**Enabled modules:** None", text)
        self.assertIn("General utilities: stale (last known on)", text)
        self.runtime.send.reset_mock()
        await command.callback(SimpleNamespace(guild_id=GUILD + 1))
        self.runtime.send.assert_not_awaited()

    async def test_invalid_refresh_disables_last_known_switches_until_valid_refresh(
        self,
    ):
        runtime = self.runtime
        self.bot.is_ready = MagicMock(return_value=True)
        self.bot.get_guild = MagicMock(return_value=object())

        class Response:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self):
                return None

        response = Response()
        response.json = AsyncMock()
        post = MagicMock(return_value=response)
        self.bot.bridge = SimpleNamespace(
            session=SimpleNamespace(post=post),
            origin="http://127.0.0.1:8000",
        )
        configured = defaults()
        configured["modules"]["utilities"] = True
        with patch.dict(os.environ, {"EVANESCENT_DISCORD_CONFIG_KEY": "synthetic"}):
            response.json.return_value = configured
            await runtime.refresh.coro(runtime)
            self.assertTrue(runtime.enabled("utilities"))
            post.assert_called_with(
                "http://127.0.0.1:8000/api/discord/v1/config/",
                json={"guild_id": str(GUILD)},
                headers={"Authorization": "Bearer synthetic"},
                allow_redirects=False,
            )
            # Transport loss keeps the valid config until its unchanged TTL.
            post.side_effect = aiohttp.ClientConnectionError()
            await runtime.refresh.coro(runtime)
            self.assertTrue(runtime.enabled("utilities"))
            post.side_effect = None
            response.json.return_value = {"modules": {"utilities": True}}
            await runtime.refresh.coro(runtime)
            self.assertFalse(runtime.enabled("utilities"))
            row = self.rows()["utilities"]
            self.assertEqual(row.status, "unavailable")
            self.assertTrue(row.configured)
            response.json.return_value = configured
            await runtime.refresh.coro(runtime)
            self.assertTrue(runtime.enabled("utilities"))
            response.status = 401
            await runtime.refresh.coro(runtime)
            self.assertFalse(runtime.enabled("utilities"))
            response.status = 200
            await runtime.refresh.coro(runtime)
            self.assertTrue(runtime.enabled("utilities"))
            for status, body in (
                (302, configured),
                (307, {"bad": True}),
                (201, configured),
            ):
                response.status = status
                response.json.return_value = body
                response.json.reset_mock()
                before = runtime.last_refresh
                await runtime.refresh.coro(runtime)
                self.assertEqual(runtime.last_refresh, before)
                self.assertFalse(runtime.enabled("utilities"))
                response.json.assert_not_awaited()
                response.status = 200
                response.json.return_value = configured
                await runtime.refresh.coro(runtime)
                self.assertTrue(runtime.enabled("utilities"))
            for failure in (
                TypeError("synthetic malformed type"),
                RecursionError("synthetic nested body"),
            ):
                before = runtime.last_refresh
                response.json.side_effect = failure
                await runtime.refresh.coro(runtime)
                self.assertFalse(runtime.enabled("utilities"))
                self.assertEqual(runtime.last_refresh, before)
                response.json.side_effect = None
                await runtime.refresh.coro(runtime)
                self.assertTrue(runtime.enabled("utilities"))
        # Missing credentials also fail closed rather than leaving old config active.
        await runtime.refresh.coro(runtime)
        self.assertFalse(runtime.enabled("utilities"))

    async def test_disallowed_cross_guild_and_invalid_config_prevent_command_side_effect(
        self,
    ):
        runtime = self.runtime
        runtime.send = AsyncMock()
        runtime.config["modules"]["moderation"] = True
        runtime.last_refresh = time.monotonic()
        runtime.apply_case = AsyncMock()
        command = self.bot.tree.get_command("ban", guild=self.bot.guild)
        await command.callback(SimpleNamespace(guild_id=GUILD + 1), object(), "test")
        runtime.apply_case.assert_not_awaited()
        runtime.send.assert_awaited_once()
        runtime.send.reset_mock()
        runtime.config["modules"]["unknown"] = True
        await command.callback(SimpleNamespace(guild_id=GUILD), object(), "test")
        runtime.apply_case.assert_not_awaited()
        runtime.send.assert_awaited_once()
