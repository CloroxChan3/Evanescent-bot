"""Static groups and synthetic permission/reply/worker tests; no Discord sync."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, MagicMock

import discord
from discord import app_commands

from anilist import Airing, AniListBlocked, AniListRateLimited, Media, ScheduleSnapshot
from anilist_announcements import AnnouncementStore, Destination
from anilist_cog_v2 import (
    AIRING_DISPATCH_SETTING, ANILIST_CAPABILITIES, ANILIST_WORKER_ID,
    AniListAdapter, DiscordAniListAuthority, install_anilist_groups,
)

GUILD = 111111111111111111
CHANNEL = 222222222222222222
OTHER = 333333333333333333
ACTOR = 444444444444444444
BOT = 555555555555555555
NOW = 1_800_000_000


class Interaction:
    def __init__(self, guild=GUILD, actor=ACTOR):
        self.guild_id = guild
        self.user = SimpleNamespace(id=actor)
        self.response = SimpleNamespace(is_done=lambda: False, defer=AsyncMock())


class Client:
    def __init__(self):
        self.calls = []
        self.result = Media(7, "ANIME", "Synthetic anime",
                            Airing(8, 7, 2, NOW + 60, "Synthetic anime"))
        self.fail = None
        self.on_call = None
        self.schedule = ()
        self.closed = 0

    async def close(self):
        self.closed += 1

    def call(self, *args):
        self.calls.append(args)
        if self.on_call:
            self.on_call()
        if self.fail:
            raise self.fail
        return self.result

    async def lookup(self, *args):
        value = self.call("lookup", *args)
        return (value,) if value else ()

    async def lookup_id(self, *args):
        return self.call("lookup_id", *args)

    async def discover(self, *args):
        self.call("discover", *args)
        return ()

    async def seasonal(self, *args):
        self.call("seasonal", *args)
        return ()

    async def selected_schedule(self, ids, now):
        self.call("selected_schedule", tuple(ids), now)
        events = tuple(event for event in self.schedule if event.media_id in ids)
        return ScheduleSnapshot(tuple(Media(event.media_id, "ANIME", event.title, event)
                                      for event in events), events)

    async def premieres(self, now, confirm_ids=()):
        self.call("premieres", now)
        return ScheduleSnapshot((), ())


class Authority:
    def __init__(self):
        self.allowed = True
        self.dest_allowed = True
        self.manage_calls = []
        self.sent = []

    async def can_manage(self, guild, actor):
        self.manage_calls.append((guild, actor))
        return self.allowed

    async def destination(self, guild, channel):
        return Destination(guild, channel, True, self.dest_allowed)

    async def send(self, destination, content, *, allowed_mentions, active, authorize):
        if not active() or not await authorize() or not active():
            raise PermissionError
        assert not allowed_mentions.everyone and not allowed_mentions.roles and not allowed_mentions.users
        self.sent.append((destination, content))


class AdapterTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = AnnouncementStore(Path(self.directory.name) / "state.db", GUILD)
        self.client = Client()
        self.authority = Authority()
        self.reply = AsyncMock()
        self.active = True
        self.worker_local = True
        self.worker_authoritative = True
        self.denied = set()
        self.permits = []
        self.worker_calls = []
        self.now = NOW
        self.sleeping = asyncio.Event()
        self.wake = asyncio.Event()
        self.adapter = AniListAdapter(self.client, self.store, self.authority,
                                      home_guild=GUILD, enabled=lambda gid: self.active,
                                      capability_enabled=self.policy,
                                      worker_active=lambda gid: self.worker_local,
                                      worker_enabled=self.worker_policy,
                                      reply=self.reply, clock=lambda: self.now,
                                      monotonic=lambda: self.now - NOW + 1,
                                      sleep=self.sleep)
        self.i = Interaction()
        self.channel = SimpleNamespace(id=CHANNEL, guild=SimpleNamespace(id=GUILD))

    async def policy(self, interaction, capability, hard_allowed):
        self.permits.append((interaction.guild_id, capability, hard_allowed))
        return hard_allowed is True and capability not in self.denied

    async def worker_policy(self, guild_id):
        self.worker_calls.append(guild_id)
        return self.worker_authoritative

    async def sleep(self, interval):
        self.assertEqual(interval, 60)
        self.sleeping.set()
        await self.wake.wait()

    async def asyncTearDown(self):
        await self.adapter.close()
        self.directory.cleanup()

    async def test_static_guild_groups_and_options_no_global_or_sync(self):
        client = discord.Client(intents=discord.Intents.none())
        try:
            tree = app_commands.CommandTree(client)
            anime, manga = install_anilist_groups(tree, self.adapter)
            guild = discord.Object(id=GUILD)
            self.assertEqual({cmd.name for cmd in tree.get_commands(guild=guild)}, {"anime", "manga"})
            self.assertEqual(tree.get_commands(), [])
            self.assertEqual(tree.get_commands(guild=discord.Object(id=OTHER)), [])
            self.assertEqual({cmd.name for cmd in anime.commands},
                             {"search", "discover", "next", "season", "follow", "unfollow",
                              "list", "premieres"})
            self.assertEqual({cmd.name for cmd in manga.commands}, {"search", "discover"})
            self.assertEqual({f"anilist.{group.name}-{cmd.name}" for group in (anime, manga)
                              for cmd in group.commands}, ANILIST_CAPABILITIES)
            self.assertEqual([p.name for p in anime.get_command("follow").parameters],
                             ["channel", "media_id"])
            self.assertEqual([p.name for p in anime.get_command("season").parameters],
                             ["season", "year"])
            self.assertEqual([p.name for p in manga.get_command("search").parameters], ["title"])
            with self.assertRaises(ValueError):
                install_anilist_groups(tree, self.adapter)
            await manga.get_command("search").callback(self.i, "sample")
            self.assertEqual(self.client.calls, [("lookup", "MANGA", "sample")])
        finally:
            await client.close()

    async def test_default_off_wrong_guild_and_stale_config_do_not_call_api(self):
        off = AniListAdapter(self.client, self.store, self.authority,
                             home_guild=GUILD, reply=self.reply)
        await off.search(self.i, "ANIME", "title")
        await self.adapter.search(Interaction(OTHER), "ANIME", "title")
        self.active = False
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.authority.manage_calls, [])
        self.assertTrue(all(call.kwargs["private"] for call in self.reply.await_args_list))
        self.assertTrue(all(call.kwargs["warning"] for call in self.reply.await_args_list))

    async def test_lookup_next_season_and_rate_warning_ephemeral(self):
        await self.adapter.search(self.i, "ANIME", "title")
        self.i.response.defer.assert_awaited_with(ephemeral=True)
        self.assertTrue(self.reply.await_args.kwargs["private"])
        self.assertIn("not streaming availability", self.reply.await_args.args[1])
        await self.adapter.next(self.i, 7)
        self.assertIn("Episode 2 scheduled", self.reply.await_args.args[1])
        await self.adapter.seasonal(self.i, "WINTER", 2027)
        self.assertEqual(self.client.calls[-1], ("seasonal", "WINTER", 2027))
        self.client.fail = AniListRateLimited(77)
        await self.adapter.search(self.i, "MANGA", "title")
        self.assertIn("77 seconds", self.reply.await_args.args[1])
        self.assertTrue(self.reply.await_args.kwargs["private"])
        self.assertTrue(self.reply.await_args.kwargs["warning"])

    async def test_lookup_disabled_during_provider_await_suppresses_results(self):
        self.client.on_call = lambda: setattr(self, "active", False)
        await self.adapter.search(self.i, "ANIME", "title")
        self.assertIn("disabled", self.reply.await_args.args[1])
        self.assertNotIn("Synthetic", self.reply.await_args.args[1])

    @skipUnless(os.getenv("EVANESCENT_TEST_ANILIST_SCHEMA3_FIXTURE"),
                "Exact reviewed schema-3 Media shared fixture required")
    async def test_wire3_shared_fixture_exact_anilist_catalog_and_worker_default(self):
        fixture = Path(os.environ["EVANESCENT_TEST_ANILIST_SCHEMA3_FIXTURE"]).read_bytes()
        self.assertEqual(hashlib.sha256(fixture).hexdigest(),
                         "9f56c10a04d9fea23283ba736a010ef139ceee392e8bfe683d04f4e1ee96ed51")
        data = json.loads(fixture)
        self.assertEqual(data["catalog_digest"],
                         "c5a6e4a4adce71a32342e7ac535d96931d9eca6f1e91557b242af94de8ccf121")
        ack, desired = data["ack"], data["envelope"]["desired"]
        self.assertEqual(ack["schema"], 3)
        self.assertEqual({command for command in ack["supported_commands"]
                          if command.startswith("anilist.")}, ANILIST_CAPABILITIES)
        self.assertIn(ANILIST_WORKER_ID, ack["supported_workers"])
        self.assertNotIn(ANILIST_WORKER_ID, ack["supported_commands"])
        self.assertEqual(desired["modules"]["anilist"], {
            "enabled": False, "settings": {AIRING_DISPATCH_SETTING: False}
        })
        self.assertEqual(ack["modules"]["anilist"]["state"], "disabled")

    async def test_all_static_capabilities_independently_gate_command_and_private_reply(self):
        await self.adapter.search(self.i, "ANIME", "title")
        await self.adapter.search(self.i, "MANGA", "title")
        await self.adapter.discover(self.i, "ANIME")
        await self.adapter.discover(self.i, "MANGA")
        await self.adapter.next(self.i, 7)
        await self.adapter.seasonal(self.i, "WINTER", 2027)
        await self.adapter.follow(self.i, self.channel, 7)
        await self.adapter.premieres(self.i, self.channel, True)
        await self.adapter.subscriptions(self.i, self.channel)
        await self.adapter.unfollow(self.i, self.channel, 7)
        self.assertEqual({item[1] for item in self.permits}, ANILIST_CAPABILITIES)
        self.assertTrue(all(item[0] == GUILD and item[2] is True for item in self.permits))
        self.assertTrue(all(call.kwargs["private"] for call in self.reply.await_args_list))

    async def test_capability_default_denied_and_native_denial_cannot_be_overridden(self):
        off = AniListAdapter(self.client, self.store, self.authority, home_guild=GUILD,
                             enabled=lambda _: True, reply=self.reply)
        await off.search(self.i, "ANIME", "title")
        self.assertEqual(self.client.calls, [])
        self.authority.allowed = False
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertEqual(self.permits, [])
        self.authority.allowed = True
        self.denied.add("anilist.anime-follow")
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertEqual(self.client.calls, [])
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))
        self.denied.add("anilist.anime-search")
        await self.adapter.search(self.i, "ANIME", "title")
        self.assertEqual(self.client.calls, [])
        await self.adapter.search(self.i, "MANGA", "title")
        self.assertEqual(self.client.calls, [("lookup", "MANGA", "title")])

    async def test_command_denied_after_metadata_await_or_native_permission_revoked(self):
        self.client.on_call = lambda: self.denied.add("anilist.anime-follow")
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))
        self.client.on_call = None
        self.denied.clear()
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)

        async def revoke_native(interaction, capability, hard_allowed):
            self.authority.allowed = False
            return True

        self.adapter.capability_enabled = revoke_native
        await self.adapter.unfollow(self.i, self.channel, 7)
        self.assertEqual(self.store.preference(GUILD, CHANNEL).selected, (7,))
        # Scope is still denied even with a granting callback.
        await self.adapter.subscriptions(Interaction(OTHER), self.channel)
        self.assertTrue(self.reply.await_args.kwargs["warning"])

    async def test_final_remote_proof_cannot_preserve_revoked_native_manager(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        calls = 0

        async def revoke_on_final(interaction, capability, hard_allowed):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.authority.allowed = False
            return True

        self.adapter.capability_enabled = revoke_on_final
        await self.adapter.unfollow(self.i, self.channel, 7)
        self.assertEqual(calls, 2)
        self.assertEqual(self.store.preference(GUILD, CHANNEL).selected, (7,))
        self.assertTrue(self.reply.await_args.kwargs["warning"])

    async def test_final_remote_proof_cannot_preserve_revoked_destination(self):
        calls = 0

        async def revoke_on_final(interaction, capability, hard_allowed):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.authority.dest_allowed = False
            return True

        self.adapter.capability_enabled = revoke_on_final
        await self.adapter.premieres(self.i, self.channel, True)
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))

    async def test_follow_denies_non_manager_and_other_guild_or_destination(self):
        self.authority.allowed = False
        await self.adapter.follow(self.i, self.channel, 7)
        self.authority.allowed = True
        await self.adapter.follow(self.i, SimpleNamespace(id=CHANNEL, guild=SimpleNamespace(id=OTHER)), 7)
        self.authority.dest_allowed = False
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertEqual(self.client.calls, [])
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))

    async def test_follow_rechecks_authority_after_provider_and_stale_config(self):
        self.client.on_call = lambda: setattr(self.authority, "allowed", False)
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertEqual(len(self.authority.manage_calls), 2)
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))
        self.authority.allowed = True
        self.client.on_call = lambda: setattr(self, "active", False)
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))

    async def test_follow_unfollow_premiere_list_all_admin_private(self):
        await self.adapter.follow(self.i, self.channel, 7)
        self.assertEqual(self.store.preference(GUILD, CHANNEL).selected, (7,))
        await self.adapter.premieres(self.i, self.channel, True)
        await self.adapter.subscriptions(self.i, self.channel)
        self.assertIn("Selected anime IDs: 7", self.reply.await_args.args[1])
        self.assertIn("Premiere digest: On", self.reply.await_args.args[1])
        await self.adapter.unfollow(self.i, self.channel, 7)
        self.assertEqual(self.store.preference(GUILD, CHANNEL).selected, ())
        await self.adapter.premieres(self.i, self.channel, False)
        self.assertIsNone(self.store.preference(GUILD, CHANNEL))
        self.assertTrue(all(call.kwargs["private"] for call in self.reply.await_args_list))

    async def test_channel_prefs_revision_cas(self):
        self.store.configure(GUILD, CHANNEL, [1], False, now=NOW, authorized=True)
        old = self.store.preference(GUILD, CHANNEL)
        self.store.configure(GUILD, CHANNEL, [2], False, now=NOW + 1, authorized=True,
                             expected_revision=old.revision)
        with self.assertRaises(ValueError):
            self.store.configure(GUILD, CHANNEL, [3], False, now=NOW + 1, authorized=True,
                                 expected_revision=old.revision)
        self.assertEqual(self.store.preference(GUILD, CHANNEL).selected, (2,))

    async def test_live_tick_rechecks_preference_at_send_boundary(self):
        await self.adapter.follow(self.i, self.channel, 7)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60

        async def revoke(destination, content, *, allowed_mentions, active, authorize):
            self.store.configure(GUILD, CHANNEL, [], False, now=self.now, authorized=True)
            self.assertFalse(active())
            raise PermissionError

        self.authority.send = revoke
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.authority.sent, [])
        self.assertEqual(self.store.db.execute("SELECT state FROM anilist_claims").fetchone(),
                         ("uncertain",))

    async def test_actorless_worker_local_switch_remote_authority_and_no_history_on_reenable(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.worker_local = False
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.worker_calls, [])
        self.worker_local = True
        self.worker_authoritative = False
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.client.calls, [])
        self.worker_authoritative = True
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60
        self.worker_authoritative = False
        self.assertEqual(await self.adapter.tick(), 0)
        self.worker_authoritative = True
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.authority.sent, [])
        self.assertEqual(self.permits, [])
        self.assertTrue(all(guild == GUILD for guild in self.worker_calls))

    async def test_worker_authority_rejected_during_poll_clears_observation(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.client.on_call = lambda: setattr(self, "worker_authoritative", False)
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertFalse(self.adapter.dispatcher.pending["selected"])
        self.client.on_call = None
        self.worker_authoritative = True
        self.now += 60
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.authority.sent, [])

    async def test_worker_rechecks_remote_authority_at_last_send_boundary(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60

        async def revoke(destination, content, *, allowed_mentions, active, authorize):
            self.worker_authoritative = False
            self.assertFalse(await authorize())
            self.worker_authoritative = True
            self.assertFalse(await authorize())  # latches this tick closed
            self.assertFalse(active())
            raise PermissionError

        self.authority.send = revoke
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.authority.sent, [])
        self.assertEqual(self.store.db.execute("SELECT state FROM anilist_claims").fetchone(),
                         ("uncertain",))

    async def test_worker_rechecks_destination_after_remote_authority_before_claim(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60
        calls = 0

        async def revoke_destination(guild):
            nonlocal calls
            calls += 1
            if calls == 3:
                self.authority.dest_allowed = False
            return True

        self.adapter.worker_enabled = revoke_destination
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(self.authority.sent, [])
        self.assertIsNone(self.store.db.execute("SELECT state FROM anilist_claims").fetchone())

    async def test_worker_revoked_during_final_destination_lookup_cannot_claim(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60
        entered, resume = asyncio.Event(), asyncio.Event()
        calls = 0

        async def destination(guild, channel):
            nonlocal calls
            calls += 1
            if calls == 2:
                entered.set()
                await resume.wait()
            return Destination(guild, channel, True, True)

        self.authority.destination = destination
        task = asyncio.create_task(self.adapter.tick())
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            self.worker_authoritative = False
            resume.set()
            self.assertEqual(await asyncio.wait_for(task, timeout=1), 0)
        finally:
            resume.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(self.authority.sent, [])
        self.assertIsNone(self.store.db.execute("SELECT state FROM anilist_claims").fetchone())
        self.assertFalse(self.adapter.dispatcher.pending["selected"])

    async def test_local_revocation_seen_during_send_latches_tick_even_if_reenabled(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60

        async def revoke(destination, content, *, allowed_mentions, active, authorize):
            self.worker_local = False
            self.assertFalse(active())
            self.worker_local = True
            self.assertFalse(active())
            self.assertFalse(await authorize())
            raise PermissionError

        self.authority.send = revoke
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertFalse(self.adapter.dispatcher.pending["selected"])
        self.assertIsNone(self.adapter.dispatcher._last_tick)

    async def test_supervised_worker_starts_once_after_ack_and_closes_owned_state(self):
        self.worker_authoritative = False
        self.assertFalse(await self.adapter.start())
        self.assertIsNone(self.adapter._worker_task)
        self.worker_authoritative = True
        first, second = await asyncio.gather(self.adapter.start(), self.adapter.start())
        self.assertTrue(first and second)
        await asyncio.wait_for(self.sleeping.wait(), timeout=1)
        task = self.adapter._worker_task
        self.assertIsNotNone(task)
        self.assertTrue(await self.adapter.start())
        self.assertIs(task, self.adapter._worker_task)
        await self.adapter.close()
        self.assertTrue(task.done())
        self.assertEqual(self.client.closed, 1)
        self.assertFalse(await self.adapter.start())

    async def test_403_worker_terminal_until_explicit_operator_recreation(self):
        self.store.configure(GUILD, CHANNEL, [7], False, now=NOW, authorized=True)
        self.client.fail = AniListBlocked("blocked")
        self.assertTrue(await self.adapter.start())
        task = self.adapter._worker_task
        await asyncio.wait_for(task, timeout=1)
        self.assertFalse(await self.adapter.start())
        self.assertIs(task, self.adapter._worker_task)
        self.assertEqual(len(self.client.calls), 1)

    async def test_live_tick_uses_config_authority_and_no_mentions(self):
        await self.adapter.follow(self.i, self.channel, 7)
        self.client.schedule = [Airing(9, 7, 3, NOW + 60, "Synthetic")]
        self.assertEqual(await self.adapter.tick(), 0)
        self.now += 60
        self.assertEqual(await self.adapter.tick(), 1)
        self.assertEqual(len(self.authority.sent), 1)
        self.active = False
        self.now += 60
        self.assertEqual(await self.adapter.tick(), 0)
        self.assertEqual(len(self.authority.sent), 1)


class DiscordAuthorityTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = SimpleNamespace(id=GUILD, owner_id=ACTOR,
                                     fetch_member=AsyncMock(), fetch_channel=AsyncMock())
        self.actor = SimpleNamespace(id=ACTOR, guild=self.guild,
                                     guild_permissions=SimpleNamespace(manage_guild=False))
        self.guild.fetch_member.return_value = self.actor
        self.bot = SimpleNamespace(user=SimpleNamespace(id=BOT),
                                   fetch_guild=AsyncMock(return_value=self.guild))
        self.authority = DiscordAniListAuthority(self.bot, GUILD)

    async def test_native_owner_manage_server_and_wrong_actor(self):
        self.assertTrue(await self.authority.can_manage(GUILD, ACTOR))
        self.guild.owner_id = OTHER
        self.assertFalse(await self.authority.can_manage(GUILD, ACTOR))
        self.actor.guild_permissions.manage_guild = True
        self.assertTrue(await self.authority.can_manage(GUILD, ACTOR))
        self.actor.id = OTHER
        self.assertFalse(await self.authority.can_manage(GUILD, ACTOR))
        calls = self.bot.fetch_guild.await_count
        self.assertFalse(await self.authority.can_manage(OTHER, ACTOR))
        self.assertEqual(self.bot.fetch_guild.await_count, calls)

    async def test_channel_resolution_and_send_recheck(self):
        self.actor.id = BOT
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = CHANNEL
        channel.guild = self.guild
        channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True)
        channel.send = AsyncMock()
        self.guild.fetch_channel.return_value = channel
        target = await self.authority.destination(GUILD, CHANNEL)
        self.assertEqual(target, Destination(GUILD, CHANNEL, True, True))
        authorize = AsyncMock(return_value=True)
        await self.authority.send(target, "Synthetic notice", allowed_mentions=None,
                                  active=lambda: True, authorize=authorize)
        self.assertTrue(channel.send.await_args.kwargs["suppress_embeds"])
        self.assertFalse(channel.send.await_args.kwargs["allowed_mentions"].everyone)
        with self.assertRaises(PermissionError):
            await self.authority.send(target, "Synthetic notice", allowed_mentions=None,
                                      active=lambda: False, authorize=authorize)
        authorize.return_value = False
        with self.assertRaises(PermissionError):
            await self.authority.send(target, "Synthetic notice", allowed_mentions=None,
                                      active=lambda: True, authorize=authorize)
        async def revoke_then_allow():
            channel.permissions_for.return_value.send_messages = False
            return True

        with self.assertRaises(PermissionError):
            await self.authority.send(target, "Synthetic notice", allowed_mentions=None,
                                      active=lambda: True, authorize=revoke_then_allow)
        self.assertIsNone(await self.authority.destination(GUILD, CHANNEL))
        self.assertEqual(channel.send.await_count, 1)

    async def test_worker_revoked_during_final_channel_resolution_cannot_send(self):
        self.actor.id = BOT
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = CHANNEL
        channel.guild = self.guild
        channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True)
        channel.send = AsyncMock()
        entered, resume = asyncio.Event(), asyncio.Event()
        allowed = True

        async def fetch_channel(channel_id):
            entered.set()
            await resume.wait()
            return channel

        async def authorize():
            return allowed

        self.guild.fetch_channel.side_effect = fetch_channel
        task = asyncio.create_task(self.authority.send(
            Destination(GUILD, CHANNEL, True, True), "Synthetic notice",
            allowed_mentions=None, active=lambda: True, authorize=authorize))
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            allowed = False
            resume.set()
            with self.assertRaises(PermissionError):
                await asyncio.wait_for(task, timeout=1)
        finally:
            resume.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        channel.send.assert_not_awaited()
