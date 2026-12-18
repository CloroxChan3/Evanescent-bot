import asyncio
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

import discord

from federation import AlertError, AlertStore, Federation, moderator_only, shareable_reason
from main import EvanescentBot
from moderation import ModerationCases

HOME, PARTNER, OTHER = 100000000000000001, 100000000000000002, 100000000000000003


class FederationTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        cases = ModerationCases(self.db)
        self.number = cases.begin(guild=HOME, subject=2, actor=3, action="ban",
                                  reason="PRIVATE case evidence")
        cases.finish(HOME, self.number, "applied")
        self.feature = Federation.__new__(Federation)
        self.feature.source = HOME
        self.feature.cases = cases
        self.store = self.feature.store = AlertStore(self.db)
        self.channel = SimpleNamespace(id=6, send=AsyncMock())
        self.moderator = SimpleNamespace(guild_permissions=discord.Permissions(ban_members=True))
        self.feature.fresh_guild = AsyncMock(side_effect=lambda n: SimpleNamespace(
            id=n, owner_id=n+5, fetch_member=AsyncMock(return_value=self.moderator)))
        self.feature.intake = AsyncMock(return_value=self.channel)
        self.interaction = SimpleNamespace(id=8, guild_id=HOME, user=SimpleNamespace(id=3),
                                           permissions=SimpleNamespace(ban_members=True))
        self.store.set_consent(HOME, PARTNER, HOME+5)

    async def send(self):
        await self.feature.send_case(self.interaction, target=PARTNER, case_number=self.number,
                                     public_reason="Repeated spam")

    def accept(self):
        self.store.set_consent(HOME, PARTNER, PARTNER+5, self.channel.id)

    async def test_both_owners_required_and_revocation_clears_both(self):
        with self.assertRaisesRegex(AlertError, "Both current"):
            await self.send()
        self.accept()
        self.store.revoke(HOME, PARTNER)
        self.accept()
        with self.assertRaisesRegex(AlertError, "Both current"):
            await self.send()
        self.channel.send.assert_not_awaited()

    async def test_owner_change_prevents_sharing(self):
        self.store.set_consent(HOME, PARTNER, PARTNER+100, self.channel.id)
        with self.assertRaisesRegex(AlertError, "Both current"):
            await self.send()

    async def test_no_sharing_from_another_guild_or_without_permission(self):
        self.accept()
        self.interaction.guild_id = OTHER
        with self.assertRaisesRegex(AlertError, "home-server moderators"):
            await self.send()
        self.interaction.guild_id = HOME
        self.interaction.permissions.ban_members = False
        with self.assertRaisesRegex(AlertError, "home-server moderators"):
            await self.send()
        self.channel.send.assert_not_awaited()

    async def test_rechecks_moderator_rights(self):
        self.accept()
        self.moderator.guild_permissions = discord.Permissions.none()
        with self.assertRaisesRegex(AlertError, "no longer have permission"):
            await self.send()
        self.channel.send.assert_not_awaited()

    async def test_revocation_during_permission_check(self):
        self.accept()
        async def verify(*_):
            self.store.revoke(HOME, PARTNER)
            return self.channel
        self.feature.intake.side_effect = verify
        with self.assertRaisesRegex(AlertError, "Both current"):
            await self.send()
        self.channel.send.assert_not_awaited()

    async def test_success_shares_only_explicit_reason_without_mentions_or_embeds(self):
        self.accept()
        await self.send()
        (message,), opts = self.channel.send.call_args
        self.assertIn("Repeated spam", message)
        self.assertNotIn("PRIVATE", message)
        self.assertEqual(opts["allowed_mentions"].to_dict(), {"parse": []})
        self.assertTrue(opts["suppress_embeds"])
        self.assertEqual(opts["nonce"], "8")
        self.assertEqual(self.db.execute("select status from alert_audit").fetchone(), ("sent",))
        with self.assertRaisesRegex(AlertError, "already attempted"):
            await self.send()
        self.channel.send.assert_awaited_once()

    async def test_uncertain_delivery_is_not_retried_even_after_storage_reopen(self):
        self.accept()
        self.channel.send.side_effect = TimeoutError
        with self.assertRaisesRegex(AlertError, "could not be verified"):
            await self.send()
        self.feature.store = AlertStore(self.db)
        with self.assertRaisesRegex(AlertError, "already attempted"):
            await self.send()
        self.channel.send.assert_awaited_once()
        self.assertEqual(self.db.execute("select status from alert_audit").fetchone(), ("unverified",))


class AlertConfigurationTests(TestCase):
    def test_unsafe_reason_patterns(self):
        for text in ("@", "http://example.net", "  ", "x"*201, "foo\u202e"):
            with self.subTest(text=text), self.assertRaises(AlertError):
                shareable_reason(text)

    def test_acl_rejects_public_or_unknown_allow(self):
        channel = Mock()
        channel.guild.default_role = Mock()
        channel.guild.owner_id = 2
        channel.permissions_for.return_value = discord.Permissions(view_channel=True, send_messages=True)
        member = SimpleNamespace(id=1)
        channel.overwrites_for.return_value = discord.PermissionOverwrite()
        self.assertFalse(moderator_only(channel, member))
        channel.overwrites_for.return_value = discord.PermissionOverwrite(view_channel=False)
        channel.overwrites = {discord.Object(id=3): discord.PermissionOverwrite(view_channel=True)}
        self.assertFalse(moderator_only(channel, member))
        channel.overwrites = {discord.Object(id=1): discord.PermissionOverwrite(view_channel=True)}
        self.assertTrue(moderator_only(channel, member))

    def test_partner_tree_has_only_receiver_commands(self):
        async def inspect():
            with tempfile.TemporaryDirectory() as folder:
                async with EvanescentBot(Mock(), HOME, Path(folder) / "state.sqlite3",
                                         alert_targets=frozenset({PARTNER})) as bot:
                    for guild, expected in (
                        (PARTNER, {"alert-intake", "alert-opt-out"}),
                        (OTHER, set()),
                    ):
                        found = bot.tree.get_commands(guild=discord.Object(id=guild))
                        self.assertEqual({command.name for command in found}, expected)
                    found = bot.tree.get_commands(guild=discord.Object(id=HOME))
                    share = next(command for command in found if command.name == "alert-share")
                    self.assertEqual([param.name for param in share.parameters],
                                     ["target_server_id", "case_number", "public_reason", "confirm"])
                    self.assertTrue(share.default_permissions.ban_members)
                    self.assertEqual(bot.tree.get_commands(), [])
        asyncio.run(inspect())
