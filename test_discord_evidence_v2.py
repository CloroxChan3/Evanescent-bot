"""Mock-only tests of the trusted Discord resolver."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

from config_runtime_v2 import AppliedSnapshot, PreparedSnapshot
from discord_evidence_v2 import CommandBinding, ComponentBinding, DiscordEvidenceResolver

GUILD = 123456789012345671
ACTOR, BOT, TARGET, OWNER, CHANNEL, THREAD, ROLE, BOT_ROLE, LOW, INVOCATION = range(
    GUILD + 1, GUILD + 11
)
CAP = 'utilities.ping'
DIGEST = 'a' * 64


def snow(value):
    return str(value)


class SyntheticDiscord:
    """A detached guild and distinct signed interaction; no Discord I/O."""
    def __init__(self):
        self.now = 100.0
        self.guild = MagicMock(spec=discord.Guild)
        self.guild.id, self.guild.owner_id = GUILD, OWNER
        self.roles = {}
        for id, position in ((GUILD, 0), (ROLE, 2), (BOT_ROLE, 3), (LOW, 1)):
            self.roles[id] = discord.Role(
                guild=self.guild, state=SimpleNamespace(),
                data={'id': snow(id), 'name': 'synthetic', 'permissions': '8',
                      'position': position, 'managed': False, 'color': 0,
                      'hoist': False, 'mentionable': False},
            )
        self.guild.fetch_roles = AsyncMock(side_effect=lambda: list(self.roles.values()))
        self.guild.get_role.side_effect = self.roles.get
        self.members = {}

        for id, role, bot in ((ACTOR, ROLE, False), (BOT, BOT_ROLE, True),
                              (TARGET, LOW, False)):
            member = MagicMock(spec=discord.Member)
            member.id, member.guild, member.bot = id, self.guild, bot
            member._roles = discord.utils.SnowflakeList([role])
            self.members[id] = member
        self.guild.fetch_member = AsyncMock(side_effect=self.members.__getitem__)
        self.channel = MagicMock(spec=discord.TextChannel)
        self.channel.id, self.channel.guild = CHANNEL, self.guild
        self.channel.permissions_for.return_value = discord.Permissions.all()
        self.thread = MagicMock(spec=discord.Thread)
        self.thread.id, self.thread.guild = THREAD, self.guild
        self.thread.parent_id, self.thread.type = CHANNEL, discord.ChannelType.public_thread

        def get_thread_member(id):
            member = MagicMock(spec=discord.ThreadMember)
            member.id, member.thread_id, member.parent = id, THREAD, self.thread
            return member

        self.thread.fetch_member = AsyncMock(side_effect=get_thread_member)
        self.channels = {CHANNEL: self.channel, THREAD: self.thread}
        self.guild.fetch_channel = AsyncMock(side_effect=self.channels.__getitem__)
        client = MagicMock(spec=discord.ClientUser)
        client.id = BOT
        self.bot = SimpleNamespace(user=client, fetch_guild=AsyncMock(return_value=self.guild))
        self.interaction = MagicMock(spec=discord.Interaction)
        self.interaction.id, self.interaction.guild_id = INVOCATION, GUILD
        self.interaction.guild, self.interaction.channel_id = self.guild, CHANNEL
        self.interaction.user = self.members[ACTOR]
        self.interaction.type = discord.InteractionType.application_command
        self.interaction.data = {'type': 1, 'name': 'ping'}
        self.interaction.permissions = discord.Permissions.all()
        self.interaction.app_permissions = discord.Permissions.all()
        self.resolver = DiscordEvidenceResolver(
            mode='v2', bot=self.bot, guild_id=GUILD, clock=lambda: self.now,
            bindings=(CommandBinding(CAP, 'ping'),
                      CommandBinding('moderation.ban', 'ban'),
                      CommandBinding('anilist.anime-follow', 'anime', option_path=('follow',)),
                      CommandBinding('bookmarks.bookmark-message', 'Bookmark message', 3)),
            component_bindings=(ComponentBinding(CAP, 'safe-ping'),),
        )

    @staticmethod
    def snapshot(cap=CAP, rules=None, deadline=190, revision=4, guild=GUILD):
        denies = {cap: rules} if rules is not None else {}
        value = {'schema': 3, 'guild_id': snow(guild), 'revision': revision,
                 'digest': DIGEST, 'desired': {'command_denies': denies}}
        return AppliedSnapshot(PreparedSnapshot(
            json.dumps(value).encode(), revision, DIGEST, deadline), ())

    async def resolve(self, cap=CAP, snapshot=None, **kwargs):
        return await self.resolver.resolve(self.interaction, cap,
                                           snapshot or self.snapshot(cap), **kwargs)


class DiscordEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fx = SyntheticDiscord()

    async def test_complete_authoritative_context(self):
        fx = self.fx
        row = {'roles': [snow(LOW)], 'members': [snow(TARGET)],
               'channels': [snow(CHANNEL)], 'threads': [snow(THREAD)]}
        evidence = await fx.resolve(snapshot=fx.snapshot(rules=row))
        self.assertIsNotNone(evidence)
        self.assertEqual((evidence.interaction_id, evidence.capability, evidence.observed_at),
                         (snow(INVOCATION), CAP, 100))
        self.assertEqual(evidence.context.role_ids, frozenset({snow(GUILD), snow(ROLE)}))
        self.assertEqual(evidence.context.member_id, snow(ACTOR))
        self.assertEqual(evidence.context.guild_id, snow(GUILD))
        self.assertEqual(evidence.context.revision, 4)
        self.assertTrue(evidence.context.verified and evidence.resolved.verified)
        self.assertEqual(len(evidence.resolved.references), 4)
        fx.bot.fetch_guild.assert_awaited_once_with(GUILD, with_counts=False)
        fx.guild.fetch_member.assert_any_await(TARGET)

    async def test_group_and_context_command_binding(self):
        fx = self.fx
        fx.interaction.data = {'type': 1, 'name': 'anime',
                               'options': [{'type': 1, 'name': 'follow'}]}
        self.assertIsNotNone(await fx.resolve('anilist.anime-follow'))
        fx.interaction.data['options'][0]['name'] = 'unfollow'
        self.assertIsNone(await fx.resolve('anilist.anime-follow'))
        fx.interaction.data = {'type': 3, 'name': 'Bookmark message'}
        self.assertIsNotNone(await fx.resolve('bookmarks.bookmark-message'))

    async def test_component_binding_exact(self):
        fx = self.fx
        fx.interaction.type = discord.InteractionType.component
        fx.interaction.data = {'component_type': 2, 'custom_id': 'safe-ping'}
        self.assertIsNotNone(await fx.resolve())
        fx.interaction.data['custom_id'] = 'foreign-ping'
        self.assertIsNone(await fx.resolve())

    async def test_wrong_guild_dm_or_wrong_capability(self):
        fx = self.fx
        self.assertIsNone(await fx.resolve('moderation.ban'))
        fx.interaction.guild_id = None
        self.assertIsNone(await fx.resolve())
        fx.interaction.guild_id = GUILD + 500
        self.assertIsNone(await fx.resolve())
        fx.bot.fetch_guild.assert_not_awaited()

    async def test_signed_or_rest_permission_missing(self):
        fx = self.fx
        fx.interaction.permissions = discord.Permissions.none()
        self.assertIsNone(await fx.resolve())
        fx.interaction.permissions = discord.Permissions.all()
        fx.channel.permissions_for.return_value = discord.Permissions.none()
        self.assertIsNone(await fx.resolve())
        fx.guild.fetch_roles.assert_awaited()

    async def test_missing_role_target_or_actor_role_fails_closed(self):
        fx = self.fx
        row = {'roles': [snow(LOW)], 'members': [], 'channels': [], 'threads': []}
        del fx.roles[LOW]
        self.assertIsNone(await fx.resolve(snapshot=fx.snapshot(rules=row)))
        del fx.roles[ROLE]
        self.assertIsNone(await fx.resolve())

    async def test_deleted_member_foreign_channel_and_wrong_kind(self):
        fx = self.fx
        row = {'roles': [], 'members': [snow(TARGET)], 'channels': [], 'threads': []}
        del fx.members[TARGET]
        self.assertIsNone(await fx.resolve(snapshot=fx.snapshot(rules=row)))
        row = {'roles': [], 'members': [], 'channels': [snow(THREAD)], 'threads': []}
        self.assertIsNone(await fx.resolve(snapshot=fx.snapshot(rules=row)))
        fx.channel.guild = object()
        self.assertIsNone(await fx.resolve())

    async def test_thread_parent_and_private_membership(self):
        fx = self.fx
        fx.interaction.channel_id = THREAD
        evidence = await fx.resolve()
        self.assertIsNotNone(evidence)
        self.assertEqual(evidence.context.parent_channel_id, snow(CHANNEL))
        self.assertEqual(evidence.context.channel_kind, 'thread')
        fx.thread.type = discord.ChannelType.private_thread
        fx.interaction.permissions.update(manage_threads=False)
        self.assertIsNotNone(await fx.resolve())
        fx.thread.fetch_member.assert_any_await(ACTOR)
        fx.thread.fetch_member.side_effect = KeyError('deleted')
        self.assertIsNone(await fx.resolve())
        fx.thread.parent_id = GUILD + 999
        self.assertIsNone(await fx.resolve())

    async def test_moderation_hierarchy_both_sides(self):
        fx = self.fx
        fx.interaction.data = {'type': 1, 'name': 'ban',
                               'options': [{'type': 6, 'name': 'member', 'value': snow(TARGET)}]}
        self.assertIsNone(await fx.resolve('moderation.ban'))
        self.assertIsNotNone(await fx.resolve('moderation.ban', target=fx.members[TARGET]))
        fx.interaction.data['options'][0]['value'] = snow(BOT)
        self.assertIsNone(await fx.resolve('moderation.ban', target=fx.members[TARGET]))
        fx.interaction.data['options'][0]['value'] = snow(TARGET)
        fx.members[TARGET]._roles = discord.utils.SnowflakeList([ROLE])
        self.assertIsNone(await fx.resolve('moderation.ban', target=fx.members[TARGET]))
        fx.guild.owner_id = ACTOR
        self.assertIsNotNone(await fx.resolve('moderation.ban', target=fx.members[TARGET]))
        fx.members[TARGET]._roles = discord.utils.SnowflakeList([BOT_ROLE])
        self.assertIsNone(await fx.resolve('moderation.ban', target=fx.members[TARGET]))

    async def test_anilist_native_permission_no_extra_bot_privilege(self):
        fx = self.fx
        fx.interaction.data = {'type': 1, 'name': 'anime',
                              'options': [{'type': 1, 'name': 'follow'}]}
        fx.interaction.app_permissions.update(manage_guild=False)
        self.assertIsNotNone(await fx.resolve('anilist.anime-follow', perm='manage_guild'))
        fx.interaction.permissions.update(manage_guild=False)
        self.assertIsNone(await fx.resolve('anilist.anime-follow', perm='manage_guild'))

    async def test_failed_fetch_cancels_sibling_tasks_before_return(self):
        fx = self.fx
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def fetch(id):
            if id == ACTOR:
                await entered.wait()
                raise KeyError("deleted")
            entered.set()
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.set()

        fx.guild.fetch_member.side_effect = fetch
        self.assertIsNone(await fx.resolve())
        self.assertTrue(entered.is_set())
        self.assertTrue(cancelled.is_set())

    async def test_expiry_and_snapshot_identity(self):
        fx = self.fx
        self.assertIsNone(await fx.resolve(snapshot=fx.snapshot(deadline=100)))
        self.assertIsNone(await fx.resolve(snapshot=fx.snapshot(guild=GUILD + 500)))
        def roles():
            fx.now = 105
            return list(fx.roles.values())
        fx.guild.fetch_roles.side_effect = roles
        self.assertIsNone(await fx.resolve())
        fx.guild.fetch_roles.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
