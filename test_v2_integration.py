"""Synthetic integration boundary tests, never called by normal V1 startup.

Set EVANESCENT_TEST_MEDIA_CONTRACT_ROOT to the exact reviewed Media host
prototype directory to exercise its real validator with the actual bot tree.
AniList remains a separate, test-only group: the current Media contract
explicitly reserves that module off and does not authorize its capabilities.
"""

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, patch

import discord

from anilist_announcements import AnnouncementStore
from anilist_cog_v2 import AniListAdapter, install_anilist_groups
from config_runtime_v2 import ConfigRuntimeV2, InvocationEvidence
from configuration import MODULES
from main import EvanescentBot
from policy_config_adapter_v2 import (
    CurrentMediaLease,
    MediaPolicyCatalog,
    evaluate_media_capability,
)
from policy_v2 import ActorContext, CapabilityCatalog, ResolvedTargets, TargetReference
from test_anilist_cog_v2 import (
    ACTOR,
    CHANNEL,
    GUILD,
    NOW,
    OTHER,
    Authority,
    Client,
    Interaction,
)
from warning_points_v2 import (
    InvalidWarning,
    SchemaError,
    StaffAccess,
    Unavailable,
    WarningPoints,
    WarningPolicy,
    WarningRef,
    install_schema,
)

# Exact reviewed first-party Media source only: this is not a runtime plug-in loader.
MEDIA_ROOT = os.environ.get("EVANESCENT_TEST_MEDIA_CONTRACT_ROOT")
MEDIA_HASHES = {
    "bot_configuration.py": "b797c4ca31d9fa5ec883e700db528bf934d8dc0e6d0fbef8752fc6b065c741a0",
    "bot_configuration_v2.py": "28da5dc265d7d4ad79c1fd529d6359f4cfb8849f8676f1899b48c1c0cb3a0c1c",
}
RESERVED = frozenset({"reports", "modmail", "anilist"})
CONTEXT_IDS = {
    "Bookmark message": "bookmark-message",
    "Report message": "report-message",
}
INSTANCE = "a" * 32
EPOCH = 3
ROLE = "666666666666666666"


def verified_media_contract(root):
    """Load two hash-pinned files in a temporary test package, not the bot runtime."""
    directory = Path(root).resolve()
    for filename, expected in MEDIA_HASHES.items():
        if hashlib.sha256((directory / filename).read_bytes()).hexdigest() != expected:
            raise AssertionError(
                "The Media prototype is not the reviewed contract snapshot."
            )
    package_name = "_evanescent_reviewed_media_contract"
    package = ModuleType(package_name)
    package.__path__ = [str(directory)]
    module_names = [package_name]
    sys.modules[package_name] = package
    original_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        for filename in MEDIA_HASHES:
            name = f"{package_name}.{Path(filename).stem}"
            spec = importlib.util.spec_from_file_location(name, directory / filename)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            module_names.append(name)
            spec.loader.exec_module(module)
            setattr(package, Path(filename).stem, module)
        return package.bot_configuration_v2
    finally:
        sys.dont_write_bytecode = original_bytecode
        for name in reversed(module_names):
            sys.modules.pop(name, None)


def canonical_capability(record):
    if record.scope != "home":
        raise ValueError(
            "Only home-managed command capabilities are in the V2 policy catalog."
        )
    if record.command_type == discord.AppCommandType.chat_input.value:
        slug = record.name
    elif record.command_type == discord.AppCommandType.message.value:
        slug = CONTEXT_IDS[record.name]
    else:
        raise ValueError("Unrecognized registered command type.")
    return f"{record.module_id}.{slug}"


class SyntheticMediaAuthority:
    """An independent mock committed revision/lease; never infer current from a cache."""

    def __init__(self, contract, clock, desired):
        self.contract, self.clock = contract, clock
        self.revision = 1
        self.commit(desired, initial=True)

    def commit(self, desired, *, initial=False):
        self.desired = self.contract.validate_desired(desired)
        if not initial:
            self.revision += 1
        self.digest = self.contract.desired_digest(self.desired)
        self.expires = self.clock() + self.contract.LEASE_SECONDS

    def envelope(self):
        return self.contract.envelope(
            self.desired,
            guild_id=str(GUILD),
            instance_id=INSTANCE,
            lease_epoch=EPOCH,
            revision=self.revision,
        )

    def lease(self):
        return CurrentMediaLease(
            str(GUILD),
            INSTANCE,
            EPOCH,
            self.revision,
            self.digest,
            self.clock() < self.expires,
        )

    def validate(self, value):
        checked = self.contract.validate_envelope(
            value,
            guild_id=str(GUILD),
            instance_id=INSTANCE,
            lease_epoch=EPOCH,
            min_revision=self.revision,
            previous_digest=self.digest,
        )
        if checked["revision"] != self.revision:
            raise self.contract.ContractError("Snapshot not independently current.")
        return checked


def deny(**values):
    return {
        kind: values.get(kind, [])
        for kind in ("roles", "channels", "threads", "members")
    }


class SyntheticBotCase(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"EVANESCENT_USER_INSTALL": "1"}, clear=True)
        self.env.start()
        self.bot = EvanescentBot(
            SimpleNamespace(),
            GUILD,
            str(Path(self.directory.name) / "v1.sqlite3"),
            owner_discord_id=ACTOR,
        )
        self.runtime = self.bot.modules
        self.runtime.send = AsyncMock()
        self.bot.tree.sync = AsyncMock()
        self.now = NOW
        self.addAsyncCleanup(self.finish_bot)

    async def finish_bot(self):
        await self.bot.close()
        self.env.stop()
        self.directory.cleanup()

    def catalog(self):
        records = [r for r in self.runtime.registered_commands if r.scope == "home"]
        ids = frozenset(canonical_capability(record) for record in records)
        self.assertEqual(len(records), len(ids))
        return MediaPolicyCatalog(CapabilityCatalog(ids), frozenset(MODULES) | RESERVED)


@skipUnless(
    MEDIA_ROOT,
    "Run with the exact reviewed Media contract path for cross-contract rehearsal.",
)
class CurrentContractIntegrationTests(SyntheticBotCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.contract = verified_media_contract(MEDIA_ROOT)
        self.desired = self.contract.defaults()
        self.desired["modules"]["utilities"]["enabled"] = True
        self.desired["modules"]["moderation"]["enabled"] = True
        self.authority = SyntheticMediaAuthority(
            self.contract, lambda: self.now, self.desired
        )
        self.catalogue = self.catalog()
        self.validated = self.authority.validate(self.authority.envelope())

    def config_runtime(self, *, status_overrides=None, transport_override=None):
        """Actual isolated runtime with reviewed validators and independent mock authority."""

        def transport(poll):
            self.contract.validate_poll(
                poll, guild_id=str(GUILD), instance_id=INSTANCE, lease_epoch=EPOCH
            )
            return (
                transport_override()
                if transport_override
                else json.dumps(self.authority.envelope()).encode()
            )

        def assess(prepared):
            status = {
                name: (
                    {"state": "active", "reason": "none"}
                    if row["enabled"]
                    else {"state": "disabled", "reason": "disabled"}
                )
                for name, row in prepared.envelope()["desired"]["modules"].items()
            }
            status.update(status_overrides or {})
            return status

        return ConfigRuntimeV2(
            mode="v2",
            catalog=self.catalogue,
            guild_id=str(GUILD),
            instance_id=INSTANCE,
            lease_epoch=EPOCH,
            last_ack_sequence=0,
            transport=transport,
            validate_envelope=self.contract.validate_envelope,
            validate_ack=self.contract.validate_ack,
            authority=self.authority.lease,
            status_resolver=assess,
            clock=lambda: self.now,
        )

    async def test_config_runtime_real_ping_callback_and_ack_gate(self):
        import time

        config = self.config_runtime()
        self.assertFalse(config.optional_module_ready("utilities"))
        self.assertTrue(config.refresh().applied)
        ack = config.take_acknowledgement()
        self.assertEqual(
            self.contract.validate_ack(
                ack,
                expected=self.authority.envelope(),
                last_sequence=0,
                lease_current=True,
            )["sequence"],
            1,
        )
        self.assertIsNone(config.take_acknowledgement())
        runtime = self.runtime
        runtime.config["modules"]["utilities"] = True
        runtime.last_refresh = time.monotonic()
        command = self.bot.tree.get_command("ping", guild=self.bot.guild)
        record = next(
            row
            for row in runtime.registered_commands
            if row.scope == "home" and row.name == command.name
        )
        capability = canonical_capability(record)
        native = runtime.check
        targets = ()
        age = 0
        bound_id = str(CHANNEL + 2)
        interaction = SimpleNamespace(
            id=int(bound_id),
            guild_id=GUILD,
            user=SimpleNamespace(id=ACTOR),
            command=command,
        )

        async def checked(i, module, perm=None, target=None):
            allowed = await native(i, module, perm, target)
            if not allowed:
                return False
            assert i.command is command and module == record.module_id
            proof = InvocationEvidence(
                bound_id,
                capability,
                self.now - age,
                self.actor(),
                self.resolved(*targets),
            )
            decision = config.permit(
                capability,
                hard_allowed=allowed,
                interaction_id=str(i.id),
                evidence=proof,
            )
            if not decision.allowed:
                await runtime.send(i, "This command is unavailable.", warning=True)
            return decision.allowed

        # Test-only composition of actual callback and V2 decision. V1 startup does not install this.
        runtime.check = checked
        await command.callback(interaction)
        self.assertFalse(runtime.send.await_args.kwargs["private"])
        age = 5
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        age = 0
        interaction.id += 1
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        interaction.id = int(bound_id)
        self.desired["command_denies"][capability] = deny(roles=[ROLE])
        self.authority.commit(self.desired)
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        self.assertTrue(config.refresh().applied)
        self.assertEqual(config.take_acknowledgement()["sequence"], 2)
        targets = (TargetReference("role", ROLE),)
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        self.desired["command_denies"] = {}
        self.authority.commit(self.desired)
        self.assertTrue(config.refresh().applied)
        targets = ()
        await command.callback(interaction)
        self.assertFalse(runtime.send.await_args.kwargs["private"])
        self.now += 90
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        self.assertFalse(config.optional_module_ready("utilities"))
        self.assertIsNone(config.take_acknowledgement())
        self.bot.tree.sync.assert_not_awaited()

    def test_runtime_rejects_invalid_contract_and_blocks_readiness(self):
        config = self.config_runtime(
            status_overrides={
                "utilities": {"state": "blocked", "reason": "missing_permission"}
            }
        )
        self.assertTrue(config.refresh().applied)
        self.assertFalse(config.optional_module_ready("utilities"))
        self.assertEqual(
            config.take_acknowledgement()["modules"]["utilities"]["state"], "blocked"
        )
        payload = self.authority.envelope()
        payload["desired"]["modules"]["anilist"]["enabled"] = True
        invalid = self.config_runtime(
            transport_override=lambda: json.dumps(payload).encode()
        )
        self.assertFalse(invalid.refresh().applied)
        self.assertFalse(invalid.optional_module_ready("anilist"))
        self.assertIsNone(invalid.take_acknowledgement())

    def test_actual_home_capabilities_match_independent_media_catalog(self):
        self.assertEqual(self.catalogue.capabilities.ids, self.contract.COMMAND_IDS)
        self.assertEqual(self.catalogue.modules, frozenset(self.contract.MODULE_IDS))
        self.assertEqual(self.catalogue.digest(), self.contract.catalog_digest())
        self.assertEqual(len(self.catalogue.capabilities.ids), 39)
        self.assertFalse(
            any(
                key.startswith(("anilist.", "reports.", "modmail."))
                for key in self.catalogue.capabilities.ids
            )
        )
        self.assertEqual(len(self.bot.tree.get_commands()), 4)
        self.assertNotIn(
            "anime",
            {
                command.name
                for command in self.bot.tree.get_commands(guild=self.bot.guild)
            },
        )

    def actor(self, revision=None):
        return ActorContext(
            str(GUILD),
            str(ACTOR),
            frozenset({str(GUILD), ROLE}),
            str(CHANNEL),
            "channel",
            None,
            revision or self.authority.revision,
            True,
        )

    def resolved(self, *targets):
        return ResolvedTargets(
            str(GUILD), self.authority.revision, frozenset(targets), True
        )

    def decision(self, capability, *, hard_allowed=True, context=None, resolved=None):
        return evaluate_media_capability(
            capability,
            hard_allowed=hard_allowed,
            validated_envelope=self.validated,
            catalog=self.catalogue,
            lease=self.authority.lease(),
            context=context if context is not None else self.actor(),
            resolved=resolved if resolved is not None else self.resolved(),
        )

    async def test_actual_ping_callback_is_narrowed_by_validated_current_policy(self):
        runtime = self.runtime
        # Existing native configuration remains V1; this isolated test adapter
        # composes its actual guard with the independent validated V2 decision.
        runtime.config["modules"]["utilities"] = True
        import time

        runtime.last_refresh = time.monotonic()
        command = self.bot.tree.get_command("ping", guild=self.bot.guild)
        record = next(
            row
            for row in runtime.registered_commands
            if row.scope == "home" and row.name == command.name
        )
        capability = canonical_capability(record)
        native = runtime.check
        references = self.resolved()

        async def checked(interaction, module, perm=None, target=None):
            allowed = await native(interaction, module, perm, target)
            if not allowed:
                return False
            # Test adapter is tied to this actual registered capability, not a
            # Discord user-supplied command or arbitrary alias.
            assert interaction.command is command and module == record.module_id
            decision = self.decision(
                capability, hard_allowed=allowed, resolved=references
            )
            if not decision.allowed:
                await runtime.send(
                    interaction, "This command is unavailable.", warning=True
                )
            return decision.allowed

        runtime.check = checked
        interaction = SimpleNamespace(
            guild_id=GUILD, user=SimpleNamespace(id=ACTOR), command=command
        )
        await command.callback(interaction)
        self.assertFalse(runtime.send.await_args.kwargs["private"])
        runtime.send.reset_mock()
        # Changing authoritative policy without accepting the new snapshot
        # cannot keep an old no-deny decision alive.
        self.desired["command_denies"][capability] = deny(roles=[ROLE])
        self.authority.commit(self.desired)
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        self.validated = self.authority.validate(self.authority.envelope())
        references = self.resolved(TargetReference("role", ROLE))
        self.assertEqual(
            self.decision(capability, resolved=references).reason, "policy-denied"
        )
        runtime.send.reset_mock()
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        self.assertNotIn(ROLE, runtime.send.await_args.args[1])
        self.desired["command_denies"] = {}
        self.authority.commit(self.desired)
        self.validated = self.authority.validate(self.authority.envelope())
        references = self.resolved()
        self.now += 90
        await command.callback(interaction)
        self.assertTrue(runtime.send.await_args.kwargs["warning"])
        self.assertEqual(self.decision(capability).reason, "policy-unavailable")
        self.assertFalse(self.decision("moderation.ban", hard_allowed=False).allowed)
        self.bot.tree.sync.assert_not_awaited()

    def test_current_contract_cannot_enable_reserved_features_or_authorize_aliases(
        self,
    ):
        for key in RESERVED:
            desired = self.contract.defaults()
            desired["modules"][key]["enabled"] = True
            with self.assertRaises(self.contract.ContractError):
                self.contract.validate_desired(desired)
        desired = self.contract.defaults()
        desired["command_denies"]["anilist.anime-search"] = deny(roles=[ROLE])
        with self.assertRaises(self.contract.ContractError):
            self.contract.validate_desired(desired)
        self.assertFalse(self.decision("anilist.anime-search").allowed)
        self.assertFalse(self.decision("alias-run").allowed)

    async def test_test_only_anilist_installer_respects_current_reserved_off_contract(
        self,
    ):
        store = AnnouncementStore(Path(self.directory.name) / "anilist.sqlite3", GUILD)
        self.addCleanup(store.close)
        client = Client()
        config = self.config_runtime()
        self.assertTrue(config.refresh().applied)
        self.assertFalse(config.optional_module_ready("anilist"))
        adapter = AniListAdapter(
            client,
            store,
            Authority(),
            home_guild=GUILD,
            reply=self.runtime.send,
            enabled=lambda guild: (
                guild == GUILD and config.optional_module_ready("anilist")
            ),
            clock=lambda: self.now,
            monotonic=lambda: self.now - NOW + 1,
        )
        anime, manga = install_anilist_groups(self.bot.tree, adapter)
        self.assertEqual({group.name for group in (anime, manga)}, {"anime", "manga"})
        await anime.get_command("search").callback(Interaction(), "Synthetic")
        await manga.get_command("search").callback(Interaction(), "Synthetic")
        self.assertEqual(client.calls, [])
        self.assertTrue(self.runtime.send.await_args.kwargs["private"])
        self.assertTrue(self.runtime.send.await_args.kwargs["warning"])
        self.assertEqual(len(self.bot.tree.get_commands()), 4)
        self.assertEqual(self.bot.tree.get_commands(guild=discord.Object(id=OTHER)), [])
        self.bot.tree.sync.assert_not_awaited()

    def test_warning_schema_and_explicit_activation_remain_separate_review_only(self):
        runtime = self.runtime
        runtime.apply_case = AsyncMock()
        db = runtime.store.db
        before = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        points = WarningPoints(db, clock=lambda: self.now)
        self.assertEqual(
            before,
            {
                row[0]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            },
        )
        active = WarningPolicy(
            str(GUILD),
            enabled=True,
            revision=self.authority.revision,
            activated_after=NOW,
            max_weight=5,
            threshold=3,
            expiry_seconds=120,
        )
        staff = StaffAccess(str(GUILD), str(ACTOR), may_review=True, may_manage=True)
        with self.assertRaises(SchemaError):
            points.review(staff, active, str(OTHER))
        # No new warning commands or policies are installed from a V2 envelope.
        self.assertFalse(self.decision("moderation.warning-points").allowed)
        install_schema(db)
        with patch(
            "moderation.utc_now",
            return_value=datetime.fromtimestamp(NOW - 1, timezone.utc).isoformat(
                timespec="seconds"
            ),
        ):
            old = runtime.cases.begin(
                guild=GUILD,
                subject=OTHER,
                actor=ACTOR,
                action="warn",
                reason="Synthetic old warning",
            )
        self.now += 2
        with patch(
            "moderation.utc_now",
            return_value=datetime.fromtimestamp(self.now, timezone.utc).isoformat(
                timespec="seconds"
            ),
        ):
            new = runtime.cases.begin(
                guild=GUILD,
                subject=OTHER,
                actor=ACTOR,
                action="warn",
                reason="Synthetic new warning",
            )
        with self.assertRaises(InvalidWarning):
            points.add(staff, active, WarningRef(str(GUILD), old, str(OTHER)), weight=3)
        with self.assertRaises(Unavailable):
            points.add(
                staff,
                replace(active, enabled=False),
                WarningRef(str(GUILD), new, str(OTHER)),
                weight=3,
            )
        original = runtime.cases.get(GUILD, new)
        ref = WarningRef(str(GUILD), new, str(OTHER))
        points.add(staff, active, ref, weight=3)
        points.add(staff, active, ref, weight=3)
        review = points.review(staff, active, str(OTHER))
        self.assertEqual(review.total, 3)
        self.assertEqual(len(review.candidates), 1)
        self.assertEqual(runtime.cases.get(GUILD, new), original)
        runtime.apply_case.assert_not_awaited()
        runtime.send.assert_not_awaited()
        self.bot.tree.sync.assert_not_awaited()


class StandaloneAniListGroupIntegrationTests(SyntheticBotCase):
    async def test_test_only_groups_preserve_original_home_commands_and_future_mock_gate(
        self,
    ):
        # This is an explicitly simulated future feature gate, not an accepted
        # current Media config. It exercises the adapter independently.
        store = AnnouncementStore(Path(self.directory.name) / "anilist.sqlite3", GUILD)
        self.addCleanup(store.close)
        client, authority = Client(), Authority()
        old_commands = tuple(self.bot.tree.get_commands(guild=self.bot.guild))
        old_globals = tuple(self.bot.tree.get_commands())
        valid = {"enabled": False, "expires": self.now + 90}
        # The isolated test grants only the explicitly exercised future
        # command IDs. It does not stand in for real applied/ACKed Media policy.
        future_policy = AsyncMock(side_effect=lambda interaction, capability, hard: (
            interaction.guild_id == GUILD and hard is True
            and capability in {"anilist.manga-search", "anilist.anime-follow"}
        ))
        adapter = AniListAdapter(
            client,
            store,
            authority,
            home_guild=GUILD,
            reply=self.runtime.send,
            capability_enabled=future_policy,
            enabled=lambda guild: (
                guild == GUILD
                and valid.get("enabled") is True
                and type(valid.get("expires")) is int
                and self.now < valid["expires"]
            ),
            clock=lambda: self.now,
            monotonic=lambda: self.now - NOW + 1,
        )
        anime, manga = install_anilist_groups(self.bot.tree, adapter)
        self.assertEqual(
            tuple(
                c
                for c in self.bot.tree.get_commands(guild=self.bot.guild)
                if c.name not in {"anime", "manga"}
            ),
            old_commands,
        )
        self.assertEqual(tuple(self.bot.tree.get_commands()), old_globals)
        self.assertEqual(self.bot.tree.get_commands(guild=discord.Object(id=OTHER)), [])
        # Current V1 registry still knows no AniList feature even inside this harness.
        self.assertFalse(self.runtime.enabled("anilist"))
        await anime.get_command("search").callback(Interaction(), "synthetic")
        self.assertEqual(client.calls, [])
        valid["enabled"] = 1
        await anime.get_command("search").callback(Interaction(), "synthetic")
        self.assertEqual(client.calls, [])
        valid["enabled"] = True
        await manga.get_command("search").callback(Interaction(), "synthetic")
        self.assertEqual(client.calls, [("lookup", "MANGA", "synthetic")])
        self.assertTrue(self.runtime.send.await_args.kwargs["private"])
        channel = SimpleNamespace(id=CHANNEL, guild=SimpleNamespace(id=GUILD))
        authority.allowed = False
        await anime.get_command("follow").callback(Interaction(), channel, 7)
        self.assertIsNone(store.preference(GUILD, CHANNEL))
        authority.allowed = True
        await anime.get_command("follow").callback(Interaction(), channel, 7)
        self.assertEqual(store.preference(GUILD, CHANNEL).selected, (7,))
        self.now += 91
        call_count = len(client.calls)
        await anime.get_command("search").callback(Interaction(), "synthetic")
        await anime.get_command("follow").callback(Interaction(OTHER), channel, 7)
        self.assertEqual(len(client.calls), call_count)
        self.bot.tree.sync.assert_not_awaited()
        self.assertTrue(
            all(call.kwargs["private"] for call in self.runtime.send.await_args_list)
        )
