"""Synthetic command and post-warning hook boundary tests."""

from dataclasses import replace
from datetime import datetime, timezone
import sqlite3
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

import discord
from discord import app_commands

from moderation import ModerationCases
from test_warning_points_v2 import BASE, GUILD, MEMBER, ACTOR, POLICY, new_source
from warning_points_v2 import WarningPoints, install_schema
from warning_cog_v2 import (
    DiscordWarningAuthority, WarningAdapter, WarningConfig, install_warning_group,
)

HOME = int(GUILD)
ROLE = 999


class WarningAdapterTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.cases = ModerationCases(self.db)
        install_schema(self.db)
        self.now = BASE + 2
        self.points = WarningPoints(self.db, clock=lambda: self.now)
        self.config = WarningConfig(POLICY, ROLE, 2)
        self.authority = NS(staff=AsyncMock(return_value=True))
        self.reply = AsyncMock()
        self.allowed = True
        self.adapter = WarningAdapter(self.points, self.authority, home_guild=HOME,
            configuration=lambda guild: self.config,
            allows=lambda interaction, op, rev: self.allowed,
            reply=self.reply)
        self.interaction = NS(guild_id=HOME, user=NS(id=int(ACTOR)),
            permissions=NS(moderate_members=True),
            response=NS(is_done=lambda: False, defer=AsyncMock()),
            created_at=datetime.fromtimestamp(BASE + 1, timezone.utc))
        self.member = NS(id=int(MEMBER), guild=NS(id=HOME))
        self.ref = new_source(self.cases)

    async def record(self, revision=1, subject=int(MEMBER)):
        return await self.adapter.record_applied(self.interaction, self.ref.case_number,
                                                 subject, expected_policy_revision=revision)

    async def test_record_and_private_command_flow(self):
        point = await self.record()
        self.assertEqual(point, await self.record())
        self.assertEqual(point.weight, 2)
        await self.adapter.summary(self.interaction, self.member)
        self.assertIn("Current points: 2", self.reply.call_args.args[1])
        self.assertTrue(self.reply.call_args.kwargs["private"])
        await self.adapter.case(self.interaction, self.member, self.ref.case_number)
        self.assertIn("Revision: 1", self.reply.call_args.args[1])
        await self.adapter.correct(self.interaction, self.member, self.ref.case_number,
                                   5, 1, "mistake")
        self.assertIn("Revision: 2", self.reply.call_args.args[1])
        await self.adapter.summary(self.interaction, self.member)
        self.assertIn("Review threshold met.", self.reply.call_args.args[1])
        await self.adapter.void(self.interaction, self.member, self.ref.case_number,
                                2, "staff_review")
        self.assertIn("· void", self.reply.call_args.args[1])
        await self.adapter.summary(self.interaction, self.member)
        self.assertIn("Current points: 0", self.reply.call_args.args[1])
        self.assertTrue(all(call.kwargs["private"] for call in self.reply.call_args_list))
        self.assertTrue(all(call.kwargs["ephemeral"] for call in
                            self.interaction.response.defer.call_args_list))
        self.assertEqual(self.cases.get(GUILD, self.ref.case_number)["reason"], "Synthetic warning")

    async def test_disabled_missing_invalid_role_native_or_deny(self):
        original = self.config
        for config in (None, replace(original, reviewer_role_id=HOME),
                       replace(original, default_weight=101),
                       replace(original, policy=replace(POLICY, enabled=False))):
            self.config = config
            self.assertIsNone(await self.record())
            await self.adapter.summary(self.interaction, self.member)
            self.assertTrue(self.reply.call_args.kwargs["warning"])
        self.config = original
        self.interaction.permissions.moderate_members = False
        self.assertIsNone(await self.record())
        self.interaction.permissions.moderate_members = True
        self.allowed = False
        self.assertIsNone(await self.record())
        self.allowed = True
        self.authority.staff.return_value = False
        self.assertIsNone(await self.record())
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM warning_points_v2_point").fetchone()[0], 0)

    async def test_wrong_guild_actor_member_revision_and_age(self):
        self.interaction.guild_id += 1
        self.assertIsNone(await self.record())
        self.interaction.guild_id = HOME
        self.interaction.user.id = 888
        self.assertIsNone(await self.record())
        self.interaction.user.id = int(ACTOR)
        self.assertIsNone(await self.record(revision=2))
        self.assertIsNone(await self.record(subject=888))
        self.interaction.created_at = datetime.fromtimestamp(BASE + 2, timezone.utc)
        self.assertIsNone(await self.record())
        self.interaction.created_at = datetime.fromtimestamp(BASE + 1, timezone.utc)
        self.now = BASE + 122
        self.assertIsNone(await self.record())
        self.member.guild.id = 888
        await self.adapter.summary(self.interaction, self.member)
        self.assertTrue(self.reply.call_args.kwargs["warning"])

    async def test_config_changes_while_fetching_authority(self):
        async def staff(*args):
            self.config = replace(self.config, policy=replace(POLICY, revision=2))
            return True
        self.authority.staff.side_effect = staff
        self.assertIsNone(await self.record())
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM warning_points_v2_point").fetchone()[0], 0)

    async def test_correction_requires_current_revision(self):
        await self.record()
        await self.adapter.correct(self.interaction, self.member, self.ref.case_number,
                                   3, 2, "mistake")
        self.assertTrue(self.reply.call_args.kwargs["warning"])
        await self.adapter.case(self.interaction, self.member, self.ref.case_number)
        self.assertIn("Revision: 1", self.reply.call_args.args[1])

    async def test_group_installs_only_home_and_callback_uses_adapter(self):
        client = discord.Client(intents=discord.Intents.none())
        tree = app_commands.CommandTree(client)
        group = install_warning_group(tree, self.adapter)
        self.assertEqual({c.name for c in group.commands}, {"points", "case", "correct", "void"})
        self.assertIsNone(tree.get_command("warnings"))
        self.assertIs(tree.get_command("warnings", guild=discord.Object(id=HOME)), group)
        with self.assertRaises(ValueError):
            install_warning_group(tree, self.adapter)
        await group.get_command("points").callback(self.interaction, self.member)
        self.assertIn("Current points:", self.reply.call_args.args[1])
        await client.close()

    async def test_native_permission_and_current_role_required_no_owner_bypass(self):
        guild = NS(id=HOME, owner_id=int(ACTOR), get_role=lambda role: NS(id=role))
        member = NS(id=int(ACTOR), guild=guild, guild_permissions=NS(moderate_members=True),
                    roles=[NS(id=ROLE)])
        guild.fetch_member = AsyncMock(return_value=member)
        bot = NS(fetch_guild=AsyncMock(return_value=guild))
        authority = DiscordWarningAuthority(bot, HOME)
        self.assertTrue(await authority.staff(HOME, int(ACTOR), ROLE))
        member.roles = []
        self.assertFalse(await authority.staff(HOME, int(ACTOR), ROLE))
        member.roles = [NS(id=ROLE)]
        member.guild_permissions.moderate_members = False
        self.assertFalse(await authority.staff(HOME, int(ACTOR), ROLE))
        member.guild_permissions.moderate_members = True
        self.assertFalse(await authority.staff(HOME, int(ACTOR), HOME))
        self.assertFalse(await authority.staff(HOME+1, int(ACTOR), ROLE))
        guild.fetch_member.side_effect = TimeoutError()
        self.assertFalse(await authority.staff(HOME, int(ACTOR), ROLE))
