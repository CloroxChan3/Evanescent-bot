"""Exercise the actual V2 entrypoint offline with the exact Media wire contract."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from config_runtime_v2 import InvocationEvidence
from main import EvanescentBot
from media_contract import bot_configuration_v2 as wire
from policy_config_adapter_v2 import CurrentMediaLease
from policy_v2 import ActorContext, ResolvedTargets, TargetReference
from test_anilist_cog_v2 import ACTOR, CHANNEL, GUILD, NOW, OTHER
from v2_consumer import CATALOG, SUPPORTED_COMMANDS, SUPPORTED_MODULES, SUPPORTED_WORKERS, V2Consumer

INSTANCE = "a" * 32
EPOCH = 4
ROLE = "666666666666666666"


def deny(**ids):
    return {key: ids.get(key, []) for key in wire.DENY_KINDS}


class MediaFixture:
    """Independent synthetic committed server, not a bot snapshot echo."""

    def __init__(self, clock, guild_id=GUILD):
        self.clock = clock
        self.guild_id = guild_id
        self.desired = wire.defaults()
        self.revision = 1
        self.expires = clock() + wire.LEASE_SECONDS
        self.calls = []
        self.sequence = 0
        self.reports = []
        self.return_fault = None
        self.ack_fault = False
        self.ack_response_lost = False
        self.lease_fault = False

    def commit(self):
        self.desired = wire.validate_desired(self.desired)
        self.revision += 1

    async def acquire_lease(self):
        self.calls.append("lease")
        if self.lease_fault:
            raise RuntimeError("Synthetic lease conflict.")
        return SimpleNamespace(instance_id=INSTANCE, lease_epoch=EPOCH,
                               guild_id=str(self.guild_id), catalog_digest=wire.catalog_digest())

    def envelope(self):
        return wire.envelope(self.desired, guild_id=str(self.guild_id), instance_id=INSTANCE,
                             lease_epoch=EPOCH, revision=self.revision)

    async def poll(self, binding):
        self.calls.append("poll")
        assert binding.instance_id == INSTANCE and binding.lease_epoch == EPOCH
        if self.clock() >= self.expires:
            raise RuntimeError("Lease expired.")
        self.expires = self.clock() + wire.LEASE_SECONDS
        envelope = self.envelope()
        if self.return_fault:
            envelope.update(self.return_fault)
        return json.dumps(envelope).encode()

    async def confirm_authority(self, binding, revision, digest):
        self.calls.append("authority")
        envelope = self.envelope()
        request = {key: envelope[key] for key in ("schema", "guild_id", "instance_id", "lease_epoch", "catalog_digest", "revision", "digest")}
        request.update(revision=revision, digest=digest)
        if self.clock() >= self.expires:
            raise RuntimeError("Lease expired.")
        wire.validate_authority(request, expected=envelope)
        return CurrentMediaLease(str(self.guild_id), INSTANCE, EPOCH, revision, digest, True)

    async def acknowledge(self, binding, report, *, expected, last_sequence):
        self.calls.append("ack")
        if self.ack_fault:
            raise RuntimeError("Indeterminate acknowledgement.")
        self.reports.append(wire.validate_ack(report, expected=self.envelope(),
                                              last_sequence=self.sequence, lease_current=True))
        self.sequence = report["sequence"]
        if self.ack_response_lost:
            raise RuntimeError("Accepted acknowledgement response lost.")
        return {"schema": wire.SCHEMA, "revision": self.revision, "sequence": self.sequence, "accepted": True}


class ResolverFixture:
    def __init__(self, clock):
        self.clock = clock
        self.allowed = True
        self.age = 0
        self.roles = frozenset({str(GUILD)})

    async def resolve(self, interaction, capability, snapshot, *, perm=None, target=None):
        if not self.allowed:
            return None
        revision = snapshot.prepared.revision
        return InvocationEvidence(
            str(interaction.id), capability, self.clock() - self.age,
            ActorContext(str(GUILD), str(ACTOR), self.roles, str(CHANNEL), "channel", None, revision, True),
            ResolvedTargets(str(GUILD), revision, frozenset({TargetReference("role", ROLE)}), True),
        )


class GroupFixture:
    """Only registration lifecycle mocked; AniList callbacks independently tested."""
    home_guild = GUILD
    start = AsyncMock()
    close = AsyncMock()

    def __init__(self):
        for name in ("search", "discover", "next", "seasonal", "follow", "unfollow", "premieres", "subscriptions"):
            setattr(self, name, AsyncMock())


class SharedContractTests(TestCase):
    def test_exact_vendored_fixture_hash_and_contract(self):
        root = Path(__file__).resolve().parent
        for filename, digest in {
            "media_contract/bot_configuration.py": "b797c4ca31d9fa5ec883e700db528bf934d8dc0e6d0fbef8752fc6b065c741a0",
            "media_contract/bot_configuration_v2.py": "6d75f3ec1c659c7172a17106c241534f0fa6c02bc4b1a2a64d0a95cc63ece803",
            "tests/bot_config_v2_shared_fixture.json": "9f56c10a04d9fea23283ba736a010ef139ceee392e8bfe683d04f4e1ee96ed51",
        }.items():
            self.assertEqual(hashlib.sha256((root / filename).read_bytes()).hexdigest(), digest)
        fixture = json.loads((root / "tests/bot_config_v2_shared_fixture.json").read_text())
        self.assertEqual(CATALOG.digest(), fixture["catalog_digest"])
        self.assertEqual(len(CATALOG.modules), 18)
        self.assertEqual(len(CATALOG.capabilities.ids), 49)
        envelope = fixture["envelope"]
        self.assertEqual(wire.validate_envelope(envelope, guild_id=envelope["guild_id"],
                         instance_id=envelope["instance_id"], lease_epoch=envelope["lease_epoch"]), envelope)
        self.assertEqual(wire.validate_ack(fixture["ack"], expected=envelope, last_sequence=0,
                         lease_current=True), fixture["ack"])
        self.assertEqual(wire.validate_authority(fixture["authority_request"], expected=envelope),
                         fixture["authority_request"])
        self.assertTrue(SUPPORTED_COMMANDS <= wire.COMMAND_IDS)
        self.assertFalse(SUPPORTED_MODULES & set(wire.RESERVED_MODULES))


class V2EntryTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {"EVANESCENT_USER_INSTALL": "1"}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.now = NOW
        self.transport = MediaFixture(lambda: self.now)
        self.resolver = ResolverFixture(lambda: self.now)
        self.group = GroupFixture()
        self.group.start = AsyncMock()
        self.group.close = AsyncMock()
        path = Path(self.directory.name) / "bot.sqlite3"
        self.bot = EvanescentBot(SimpleNamespace(), GUILD, str(path), config_mode="v2",
            v2_factory=lambda bot: V2Consumer(bot, self.transport, self.resolver, path,
                clock=lambda: self.now, anilist_factory=lambda _: self.group))
        self.addAsyncCleanup(self.bot.close)
        self.consumer = self.bot.v2_consumer
        self.bot.tree.sync = AsyncMock()
        self.bot.is_ready = Mock(return_value=True)
        self.bot.announce.start = Mock()
        self.bot.modules.refresh.start = Mock()
        self.bot.modules.dispatch.start = Mock()
        self.bot.modules.feeds.start = Mock()
        self.bot.modules.appeals = object()
        self.bot.modules.moderation_sync = object()
        self.bot.modules.check_appeals.start = Mock()
        self.bot.modules.sync_moderation.start = Mock()
        self.bot.modules.send = AsyncMock()

    def interaction(self, name="ping", guild=GUILD):
        return SimpleNamespace(guild_id=guild, id=CHANNEL+2, user=SimpleNamespace(id=ACTOR),
                               command=self.bot.tree.get_command(name, guild=self.bot.guild), extras={},
                               response=SimpleNamespace(is_done=lambda: False, send_message=AsyncMock(), defer=AsyncMock()),
                               delete_original_response=AsyncMock())

    async def test_setup_syncs_only_after_exact_ack_and_preserves_protected_worker(self):
        async def sync(**kwargs):
            self.assertIsNotNone(self.consumer.acknowledged)
            self.assertEqual(self.transport.reports[-1]["supported_commands"], sorted(SUPPORTED_COMMANDS))
        self.bot.tree.sync.side_effect = sync
        await self.bot.setup_hook()
        self.assertEqual(self.bot.tree.sync.await_count, 2)
        self.bot.announce.start.assert_called_once()
        self.bot.modules.refresh.start.assert_not_called()
        self.bot.modules.dispatch.start.assert_not_called()
        self.bot.modules.feeds.start.assert_not_called()
        self.bot.modules.check_appeals.start.assert_called_once()
        self.bot.modules.sync_moderation.start.assert_called_once()
        self.assertEqual(set(self.consumer._commands), wire.COMMAND_IDS)
        self.assertEqual(len(self.bot.tree.get_commands()), 0)
        self.assertEqual(self.transport.reports[-1]["supported_workers"], sorted(SUPPORTED_WORKERS))
        self.assertTrue(all(row["state"] == "disabled" for row in self.transport.reports[-1]["modules"].values()))
        i = self.interaction()
        await i.command.callback(i)
        self.assertTrue(self.bot.modules.send.await_args.kwargs["warning"])
        self.assertFalse(await self.consumer.worker_enabled(GUILD))

    async def test_actual_ping_and_policy_revoke_freshness_denials(self):
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        await self.bot.setup_hook()
        i = self.interaction()
        await i.command.callback(i)
        self.assertFalse(self.bot.modules.send.await_args.kwargs["private"])
        i.response.send_message.assert_awaited_once_with("Checking access…", ephemeral=True)
        self.resolver.allowed = False
        await i.command.callback(i)
        self.assertTrue(self.bot.modules.send.await_args.kwargs["warning"])
        self.resolver.allowed = True
        self.resolver.age = 5
        await i.command.callback(i)
        self.assertTrue(self.bot.modules.send.await_args.kwargs["warning"])
        self.resolver.age = 0
        self.transport.desired["command_denies"]["utilities.ping"] = deny(roles=[ROLE])
        self.transport.commit()
        await i.command.callback(i)
        self.assertTrue(self.bot.modules.send.await_args.kwargs["warning"])
        self.assertTrue(await self.consumer.refresh())
        self.resolver.roles = frozenset({str(GUILD), ROLE})
        await i.command.callback(i)
        self.assertTrue(self.bot.modules.send.await_args.kwargs["warning"])
        self.resolver.roles = frozenset({str(GUILD)})
        await i.command.callback(i)
        self.assertFalse(self.bot.modules.send.await_args.kwargs["private"])
        self.now += wire.LEASE_SECONDS
        await i.command.callback(i)
        self.assertTrue(self.bot.modules.send.await_args.kwargs["warning"])
        self.assertEqual(self.bot.tree.sync.await_count, 2)

    async def test_disabled_unsupported_commands_and_invalid_catalog_closed(self):
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        self.transport.desired["modules"]["tickets"]["enabled"] = True
        await self.bot.setup_hook()
        self.assertEqual(self.transport.reports[-1]["modules"]["tickets"]["state"], "unsupported")
        self.assertFalse(await self.consumer.permit_legacy(self.interaction("poll"), "utilities"))
        self.assertFalse(await self.consumer.permit_legacy(self.interaction("ping", OTHER), "utilities"))
        self.transport.return_fault = {"schema": 2}
        self.assertFalse(await self.consumer.refresh())
        self.assertFalse(await self.consumer.permit_legacy(self.interaction(), "utilities"))
        self.bot.modules.refresh.start.assert_not_called()
        self.assertFalse(self.bot.modules.enabled("utilities"))

    async def test_v2_startup_rejects_schema_catalog_lease_or_ack_failures_without_sync(self):
        self.transport.return_fault = {"catalog_digest": "0" * 64}
        with self.assertRaises(RuntimeError):
            await self.bot.setup_hook()
        self.bot.tree.sync.assert_not_awaited()
        self.bot.announce.start.assert_not_called()
        self.bot.modules.refresh.start.assert_not_called()

    async def test_ack_uncertainty_and_worker_setting_gate(self):
        self.transport.desired["modules"]["anilist"]["enabled"] = True
        await self.bot.setup_hook()
        self.assertTrue(self.consumer.enabled(GUILD))
        self.assertFalse(await self.consumer.worker_enabled(GUILD))
        self.transport.desired["modules"]["anilist"]["settings"]["airing_dispatch"] = True
        self.transport.commit()
        self.assertTrue(await self.consumer.refresh())
        self.assertTrue(await self.consumer.worker_enabled(GUILD))
        self.transport.ack_fault = True
        self.assertFalse(await self.consumer.refresh())
        self.assertFalse(self.consumer.enabled(GUILD))
        self.assertFalse(await self.consumer.worker_enabled(GUILD))

    async def test_actual_native_evidence_resolver_and_real_callback(self):
        from test_discord_evidence_v2 import SyntheticDiscord, GUILD as NATIVE_GUILD, ROLE as NATIVE_ROLE
        fixture = SyntheticDiscord()
        fixture.now = self.now
        server = MediaFixture(lambda: fixture.now, guild_id=NATIVE_GUILD)
        server.desired["modules"]["utilities"]["enabled"] = True
        path = Path(self.directory.name) / "native.sqlite3"
        group = GroupFixture()
        group.home_guild = NATIVE_GUILD
        group.start = AsyncMock()
        group.close = AsyncMock()
        bot = EvanescentBot(SimpleNamespace(), NATIVE_GUILD, str(path), config_mode="v2",
              v2_factory=lambda b: V2Consumer(b, server, None, path,
                  clock=lambda: fixture.now, anilist_factory=lambda _: group))
        self.addAsyncCleanup(bot.close)
        bot.tree.sync = AsyncMock()
        bot.announce.start = Mock()
        bot.is_ready = Mock(return_value=True)
        bot.fetch_guild = fixture.bot.fetch_guild
        bot._connection.user = fixture.bot.user
        bot.modules.send = AsyncMock()
        await bot.setup_hook()
        i = fixture.interaction
        i.command = bot.tree.get_command("ping", guild=bot.guild)
        i.response = SimpleNamespace(is_done=lambda: False, send_message=AsyncMock(), defer=AsyncMock())
        i.extras = {}
        await i.command.callback(i)
        self.assertFalse(bot.modules.send.await_args.kwargs["private"])
        fixture.bot.fetch_guild.assert_awaited()
        server.desired["command_denies"]["utilities.ping"] = deny(roles=[str(NATIVE_ROLE)])
        server.commit()
        self.assertTrue(await bot.v2_consumer.refresh())
        await i.command.callback(i)
        self.assertTrue(bot.modules.send.await_args.kwargs["warning"])
        fixture.interaction.data = {"type": 1, "name": "uptime"}
        await i.command.callback(i)
        self.assertTrue(bot.modules.send.await_args.kwargs["warning"])

    async def test_real_anilist_group_under_schema_three_and_revision_gate(self):
        from anilist_cog_v2 import AniListAdapter
        from anilist_announcements import AnnouncementStore
        from test_anilist_cog_v2 import Authority, Client, Interaction
        provider, replies = Client(), AsyncMock()
        store = AnnouncementStore(Path(self.directory.name) / "anilist.sqlite3", GUILD)
        self.consumer.anilist_factory = lambda c: AniListAdapter(
            provider, store, Authority(), home_guild=GUILD, enabled=c.enabled,
            capability_enabled=c.permit_anilist, worker_active=c.worker_active,
            worker_enabled=c.worker_enabled, reply=replies, clock=lambda: self.now,
            monotonic=lambda: self.now,
        )
        await self.bot.setup_hook()
        command = self.bot.tree.get_command("anime", guild=self.bot.guild).get_command("search")
        self.assertEqual([p.name for p in command.parameters], ["title"])
        i = Interaction()
        i.id = CHANNEL + 2
        # Exercise all ten actual registered AniList group callbacks while
        # disabled. No provider or manager-side mutation can precede the gate.
        import inspect
        for cap, grouped in self.consumer._commands.items():
            if not cap.startswith("anilist."):
                continue
            with self.subTest(capability=cap):
                i.command = grouped
                params = list(inspect.signature(grouped.callback).parameters.values())[1:]
                await grouped.callback(i, *(object() for _ in params))
                self.assertTrue(replies.await_args.kwargs["warning"])
        self.assertEqual(provider.calls, [])
        i.command = command
        self.transport.desired["modules"]["anilist"]["enabled"] = True
        self.transport.commit()
        self.assertTrue(await self.consumer.refresh())
        await command.callback(i, "synthetic")
        self.assertEqual(len(provider.calls), 1)
        self.assertTrue(replies.await_args.kwargs["private"])
        self.assertFalse(replies.await_args.kwargs["warning"])
        self.transport.desired["command_denies"]["anilist.anime-search"] = deny(roles=[ROLE])
        self.transport.commit()
        self.assertTrue(await self.consumer.refresh())
        self.resolver.roles = frozenset({str(GUILD), ROLE})
        await command.callback(i, "synthetic")
        self.assertEqual(len(provider.calls), 1)
        self.assertTrue(replies.await_args.kwargs["warning"])
        self.resolver.roles = frozenset({str(GUILD)})
        def revoke():
            self.transport.desired["modules"]["anilist"]["enabled"] = False
            self.transport.commit()
        provider.on_call = revoke
        await command.callback(i, "synthetic")
        self.assertEqual(len(provider.calls), 2)
        self.assertTrue(replies.await_args.kwargs["warning"])
        self.assertFalse(self.consumer.enabled(GUILD))
        self.assertEqual(self.bot.tree.sync.await_count, 2)

    async def test_real_scoped_transport_with_exact_media_wire_and_entrypoint(self):
        from media_transport_v2 import MediaConfigTransportV2
        from test_media_transport_v2 import FakeResponse, FakeSession, ORIGIN, SCOPE_KEYS

        self.transport.desired["modules"]["utilities"]["enabled"] = True
        server = self.transport
        def respond(url, options):
            self.assertFalse(options["allow_redirects"])
            self.assertEqual(options["headers"]["Authorization"], "Bearer " + SCOPE_KEYS["config"])
            body = wire.decode_json(options["data"], wire.MAX_ACK_BYTES)
            endpoint = url.rstrip("/").split("/")[-1]
            try:
                if endpoint == "lease":
                    request = wire.validate_lease_request(body, guild_id=str(GUILD))
                    response = {**request, "lease_epoch": EPOCH}
                elif endpoint == "poll":
                    wire.validate_poll(body, guild_id=str(GUILD), instance_id=INSTANCE, lease_epoch=EPOCH)
                    response = server.envelope()
                    if server.return_fault:
                        response.update(server.return_fault)
                elif endpoint == "authority":
                    response = {**wire.validate_authority(body, expected=server.envelope()), "current": True}
                elif endpoint == "ack":
                    server.reports.append(wire.validate_ack(body, expected=server.envelope(),
                                          last_sequence=server.sequence, lease_current=True))
                    server.sequence = body["sequence"]
                    response = {"schema": wire.SCHEMA, "revision": server.revision,
                                "sequence": server.sequence, "accepted": True}
                else:
                    self.fail("unexpected transport path")
            except wire.ContractError:
                return FakeResponse(b"{}", status=409)
            return FakeResponse(json.dumps(response).encode())

        session = FakeSession(respond)
        self.consumer.transport = MediaConfigTransportV2(mode="v2", session=session, origin=ORIGIN,
            guild_id=str(GUILD), instance_id=INSTANCE, config_key=SCOPE_KEYS["config"], contract=wire)
        await self.bot.setup_hook()
        i = self.interaction()
        self.assertTrue(await self.consumer.permit_legacy(i, "utilities"))
        self.assertGreaterEqual(sum(url.endswith("/authority/") for url, _ in session.calls), 5)
        self.assertTrue(all("/api/discord/v1/config/v2/" in url for url, _ in session.calls))
        server.desired["modules"]["utilities"]["enabled"] = False
        server.commit()
        self.assertFalse(await self.consumer.permit_legacy(i, "utilities"))
        self.assertTrue(await self.consumer.refresh())
        self.assertFalse(await self.consumer.permit_legacy(i, "utilities"))

    async def test_same_revision_refresh_and_lost_ack_sequence_recovery(self):
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        await self.bot.setup_hook()
        first = self.transport.reports[-1]
        self.assertTrue(await self.consumer.refresh())
        self.assertEqual(self.transport.reports[-1]["revision"], first["revision"])
        self.assertEqual(self.transport.sequence, first["sequence"] + 1)
        self.transport.ack_response_lost = True
        self.assertFalse(await self.consumer.refresh())
        lost = self.transport.sequence
        self.assertFalse(await self.consumer.permit_legacy(self.interaction(), "utilities"))
        self.transport.ack_response_lost = False
        self.assertTrue(await self.consumer.refresh())
        self.assertEqual(self.transport.sequence, lost + 1)
        self.assertTrue(await self.consumer.permit_legacy(self.interaction(), "utilities"))

    async def test_event_loop_resuming_after_evidence_cutoff_denies(self):
        import asyncio
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        await self.bot.setup_hook()
        original = asyncio.to_thread
        async def delay_result(function, *args, **kwargs):
            result = await original(function, *args, **kwargs)
            if function == self.consumer.engine.permit:
                self.now += 5
            return result
        with patch("v2_consumer.asyncio.to_thread", side_effect=delay_result):
            self.assertFalse(await self.consumer.permit_legacy(self.interaction(), "utilities"))

    async def test_response_ack_precedes_slow_policy_and_real_followup_visibility(self):
        from modules import Modules
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        self.transport.desired["modules"]["bookmarks"]["enabled"] = True
        await self.bot.setup_hook()
        self.bot.modules.send = Modules.send.__get__(self.bot.modules)
        original = self.resolver.resolve
        async def ordered(interaction, *args, **kwargs):
            self.assertTrue(interaction.response.is_done())
            return await original(interaction, *args, **kwargs)
        self.resolver.resolve = ordered
        def actual(name):
            i = self.interaction(name)
            done = False
            async def initial(*args, **kwargs):
                nonlocal done
                self.assertTrue(kwargs["ephemeral"])
                done = True
            i.response = SimpleNamespace(is_done=lambda: done, send_message=AsyncMock(side_effect=initial),
                                         defer=AsyncMock(side_effect=initial))
            i.followup = SimpleNamespace(send=AsyncMock())
            i.app_permissions = SimpleNamespace(embed_links=True)
            return i
        i = actual("ping")
        await i.command.callback(i)
        i.response.send_message.assert_awaited_once()
        self.assertFalse(i.followup.send.await_args.kwargs["ephemeral"])
        i.delete_original_response.assert_awaited_once()
        self.resolver.allowed = False
        i = actual("ping")
        await i.command.callback(i)
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        i.delete_original_response.assert_awaited_once()
        self.resolver.allowed = True
        i = actual("bookmarks")
        await i.command.callback(i)
        i.response.defer.assert_awaited_once_with(ephemeral=True)
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        i.delete_original_response.assert_not_awaited()

    async def test_unexpected_refresh_task_stop_immediately_closes_gate(self):
        import asyncio
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        await self.bot.setup_hook()
        self.consumer._refresh_task.cancel()
        await asyncio.gather(self.consumer._refresh_task, return_exceptions=True)
        self.assertIsNone(self.consumer.acknowledged)
        self.assertFalse(await self.consumer.permit_legacy(self.interaction(), "utilities"))

    async def test_close_cancels_inflight_thread_bridge(self):
        import asyncio
        await self.bot.setup_hook()
        entered, finished = asyncio.Event(), asyncio.Event()
        async def waiting():
            try:
                entered.set()
                await asyncio.Event().wait()
            finally:
                finished.set()
        task = asyncio.create_task(asyncio.to_thread(self.consumer._bridge, waiting()))
        await entered.wait()
        await self.consumer.close()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(finished.wait(), timeout=1)
        self.assertFalse(self.consumer._bridge_futures)

    async def test_every_legacy_home_callback_reaches_explicit_guard(self):
        import inspect
        await self.bot.setup_hook()
        runtime = self.bot.modules
        runtime.check = AsyncMock(return_value=False)
        runtime.send.reset_mock()
        seen = set()
        for record in runtime.registered_commands:
            with self.subTest(command=record.name):
                command = self.bot.tree.get_command(record.name, guild=self.bot.guild,
                    type=self.consumer._command_type(record.command_type))
                i = SimpleNamespace(guild_id=GUILD, command=command)
                parameters = list(inspect.signature(command.callback).parameters.values())[1:]
                runtime.check.reset_mock()
                # Any access to an argument before checking capability fails.
                await command.callback(i, *(object() for _ in parameters))
                runtime.check.assert_awaited_once()
                self.assertEqual(runtime.check.await_args.args[:2], (i, record.module_id))
                seen.add(record.name)
        self.assertEqual(len(seen), 39)
        runtime.send.assert_not_awaited()

    async def test_shutdown_drains_sdk_ingress_before_gateway_and_store_close(self):
        import asyncio
        import discord
        from discord import app_commands
        await self.bot.setup_hook()
        await self.bot._async_setup_hook()
        entered_command, entered_event = asyncio.Event(), asyncio.Event()
        order = []
        async def protected_command(tree, interaction):
            try:
                entered_command.set()
                await asyncio.Event().wait()
            finally:
                tree.client.modules.store.get("synthetic", GUILD, "key")
                order.append("command drained")
        async def protected_event():
            try:
                entered_event.set()
                await asyncio.Event().wait()
            finally:
                self.bot.modules.store.get("synthetic", GUILD, "key")
                order.append("event drained")
        self.bot.on_synthetic_protected = protected_event
        original_gateway = discord.Client.close
        original_store = self.bot.modules.store.close
        async def gateway_close(bot):
            order.append("gateway closed")
            await original_gateway(bot)
        def store_close():
            order.append("store closed")
            original_store()
        self.bot.modules.store.close = Mock(side_effect=store_close)
        i = self.interaction("host-storage")
        with patch.object(app_commands.CommandTree, "_call", protected_command), patch.object(discord.Client, "close", gateway_close):
            task = asyncio.create_task(self.bot.tree._call(i))
            self.bot.dispatch("synthetic_protected")
            await entered_command.wait()
            await entered_event.wait()
            await self.bot.close()
            self.assertTrue(task.done())
            self.assertEqual(set(order[:2]), {"command drained", "event drained"})
            self.assertEqual(order[2:], ["gateway closed", "store closed"])
            # SDK parser may already have queued a command when the gateway
            # closes. The interceptor refuses it; dispatch refuses new events.
            await self.bot.tree._call(i)
            self.bot.dispatch("synthetic_protected")
            self.assertEqual(len(order), 4)

    async def test_sdk_finally_cleans_transient_on_command_exception(self):
        import asyncio
        from discord import app_commands
        await self.bot.setup_hook()
        i = self.interaction()
        async def broken(tree, interaction):
            interaction.extras["evanescent_v2_pending"] = True
            raise RuntimeError("synthetic command failure")
        with patch.object(app_commands.CommandTree, "_call", broken):
            with self.assertRaises(RuntimeError):
                await asyncio.create_task(self.bot.tree._call(i))
        i.delete_original_response.assert_awaited_once()
        self.assertNotIn("evanescent_v2_pending", i.extras)

    async def test_reply_exception_still_cleans_only_transient_original(self):
        from modules import Modules
        await self.bot.setup_hook()
        i = self.interaction()
        self.bot.modules.send = Modules.send.__get__(self.bot.modules)
        with patch("modules.send_reply", new=AsyncMock(side_effect=RuntimeError("synthetic reply failure"))):
            with self.assertRaises(RuntimeError):
                await self.bot.modules.send(i, "No transient", private=True)
            i.delete_original_response.assert_not_awaited()
            i.extras["evanescent_v2_pending"] = True
            with self.assertRaises(RuntimeError):
                await self.bot.modules.send(i, "Transient", private=False)
            i.delete_original_response.assert_awaited_once()
            self.assertNotIn("evanescent_v2_pending", i.extras)

    async def test_protected_worker_cancellation_drains_before_state_close(self):
        import asyncio
        await self.bot.setup_hook()
        entered = asyncio.Event()
        cleaned = asyncio.Event()
        async def protected_worker():
            try:
                entered.set()
                await asyncio.Event().wait()
            finally:
                # An existing protected worker can finish its state handling
                # during cancellation. Do not close SQLite underneath it.
                self.bot.modules.store.get("synthetic", GUILD, "key")
                cleaned.set()
        task = asyncio.create_task(protected_worker())
        await entered.wait()
        self.bot.modules.check_appeals.get_task = Mock(return_value=task)
        self.bot.modules.check_appeals.cancel = Mock(side_effect=task.cancel)
        await self.bot.close()
        self.assertTrue(cleaned.is_set())
        self.assertTrue(task.done())
        self.assertTrue(self.consumer._closed)

    async def test_closed_bridge_refuses_and_closes_unscheduled_coroutine(self):
        import inspect
        await self.consumer.close()
        async def work():
            self.fail("closed runtime must not schedule work")
        coroutine = work()
        with self.assertRaises(RuntimeError):
            await __import__("asyncio").to_thread(self.consumer._bridge, coroutine)
        self.assertEqual(inspect.getcoroutinestate(coroutine), inspect.CORO_CLOSED)

    async def test_unsupported_precheck_and_partial_help(self):
        self.transport.desired["modules"]["utilities"]["enabled"] = True
        self.transport.desired["modules"]["moderation"]["enabled"] = True
        await self.bot.setup_hook()
        i = self.interaction("ban")
        # Unsupported command returns generic denial without touching invalid
        # target hierarchy or permissions from the synthetic interaction.
        self.assertFalse(await self.bot.modules.check(i, "moderation", "ban_members", object()))
        self.assertIn("disabled or unavailable", self.bot.modules.send.await_args.args[1])
        i = self.interaction("help")
        await i.command.callback(i)
        self.assertIn("moderation (partial)", self.bot.modules.send.await_args.args[1])
        self.assertNotIn(ROLE, self.bot.modules.send.await_args.args[1])

    async def test_local_adapter_failure_does_not_acquire_lease(self):
        self.consumer.anilist_factory = Mock(side_effect=RuntimeError("local failure"))
        with self.assertRaises(RuntimeError):
            await self.bot.setup_hook()
        self.assertEqual(self.transport.calls, [])
        self.bot.tree.sync.assert_not_awaited()

    async def test_ack_after_acquisition_fails_closed_and_closes_adapter(self):
        self.transport.ack_fault = True
        with self.assertRaises(RuntimeError):
            await self.bot.setup_hook()
        self.assertIn("lease", self.transport.calls)
        self.assertTrue(self.consumer._closed)
        self.group.close.assert_awaited_once()
        self.assertIsNone(self.consumer.acknowledged)
        self.bot.tree.sync.assert_not_awaited()

    async def test_gateway_ready_starts_worker_directly_without_another_poll(self):
        self.bot.is_ready.return_value = False
        await self.bot.setup_hook()
        self.group.start.assert_not_awaited()
        prior_polls = self.transport.calls.count("poll")
        self.bot.is_ready.return_value = True
        await self.bot.on_ready()
        self.group.start.assert_awaited_once()
        self.assertEqual(self.transport.calls.count("poll"), prior_polls)

    async def test_explicit_lease_conflict_does_not_fall_back(self):
        self.transport.lease_fault = True
        with self.assertRaises(RuntimeError):
            await self.bot.setup_hook()
        self.bot.tree.sync.assert_not_awaited()
        self.bot.modules.refresh.start.assert_not_called()
