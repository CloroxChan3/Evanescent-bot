"""Opt-in schema-three configuration consumer and capability boundary.

The synchronous policy engine runs off the Discord event loop. Transport and
current Discord evidence are asynchronous and independently checked. Existing
V1 event/worker paths remain unavailable in V2 until individually adapted.
"""

import asyncio
import logging
import math
import threading
import time
from pathlib import Path

from anilist import AniListClient
from anilist_announcements import AnnouncementStore
from anilist_cog_v2 import AniListAdapter, DiscordAniListAuthority, install_anilist_groups
from cogs.core import ModuleStatus
from config_runtime_v2 import ConfigRuntimeV2, MAX_INVOCATION_EVIDENCE_SECONDS
from configuration import MODULES
from media_contract import bot_configuration_v2 as wire
from policy_config_adapter_v2 import MediaPolicyCatalog
from policy_v2 import CapabilityCatalog

LOG = logging.getLogger(__name__)
CONTEXT_IDS = {"Bookmark message": "bookmark-message", "Report message": "report-message"}
ANILIST_COMMANDS = frozenset(f"anilist.{name}" for name in wire.HOME_COMMANDS["anilist"])
# These callbacks have no awaited side effect after the native + V2 boundary
# (until the final Discord reply). Complex moderation, workers, role buttons,
# tickets, provider calls and global user-install paths remain blocked.
LEGACY_COMMANDS = frozenset({
    "utilities.userinfo", "utilities.avatar", "utilities.serverinfo", "utilities.ping",
    "utilities.uptime", "utilities.timestamp", "utilities.help", "utilities.afk",
    "utilities.afk-status", "bookmarks.bookmark-message", "bookmarks.bookmarks",
    "bookmarks.bookmark-delete", "custom.custom", "custom.custom-set", "custom.custom-delete",
    "moderation.history", "moderation.cases", "moderation.case",
})
SUPPORTED_COMMANDS = LEGACY_COMMANDS | ANILIST_COMMANDS
SUPPORTED_MODULES = frozenset(name.split(".", 1)[0] for name in SUPPORTED_COMMANDS)
SUPPORTED_WORKERS = frozenset({"anilist.airing-dispatch"})
CATALOG = MediaPolicyCatalog(
    CapabilityCatalog(frozenset(wire.COMMAND_IDS)), frozenset(wire.MODULE_IDS),
    schema=wire.SCHEMA, wire_digest=wire.catalog_digest(),
    supported_modules=SUPPORTED_MODULES, supported_commands=SUPPORTED_COMMANDS,
    supported_workers=SUPPORTED_WORKERS,
)
wire.supported_capabilities(sorted(SUPPORTED_MODULES), sorted(SUPPORTED_COMMANDS), sorted(SUPPORTED_WORKERS))


def statuses(prepared):
    """Report implemented paths, not gateway health or provider availability."""
    result = {}
    for name, row in prepared.envelope()["desired"]["modules"].items():
        if not row["enabled"]:
            state, reason = "disabled", "disabled"
        elif name not in SUPPORTED_MODULES:
            state, reason = "unsupported", "unsupported_module"
        else:
            state, reason = "active", "none"
        result[name] = {"state": state, "reason": reason}
    return result


class V2Consumer:
    """Single explicit V2 lease. No implicit V1 downgrade or lease takeover."""

    def __init__(self, bot, transport, resolver, state_path, *, clock=time.monotonic,
                 anilist_factory=None):
        self.bot, self.transport, self.resolver = bot, transport, resolver
        self.state_path, self.clock = Path(state_path), clock
        self.anilist_factory = anilist_factory
        self.engine = None
        self.binding = None
        self.acknowledged = None
        self.anilist = None
        self._loop = None
        self._refresh_task = None
        self._lock = asyncio.Lock()
        self._commands = {}
        self._public_success = frozenset()
        self._closed = False
        self._ack_sequence = 0
        self._refresh_fault = False
        self._bridge_lock = threading.Lock()
        self._bridge_futures = set()

    def _bridge(self, coroutine):
        """Only invoked by the off-loop policy engine; never block Discord I/O."""
        started = threading.Event()

        async def only_while_open():
            started.set()
            if self._closed:
                coroutine.close()
                raise RuntimeError("V2 consumer is closed.")
            return await coroutine

        with self._bridge_lock:
            if self._closed or self._loop is None or self._loop.is_closed():
                coroutine.close()
                raise RuntimeError("V2 consumer is closed.")
            wrapper = only_while_open()
            try:
                future = asyncio.run_coroutine_threadsafe(wrapper, self._loop)
                self._bridge_futures.add(future)
            except BaseException:
                wrapper.close()
                coroutine.close()
                raise
        # A cancelled submission may never enter the wrapper; close the
        # not-yet-awaited coroutine in that case too.
        def close_unscheduled(_):
            if not started.is_set():
                coroutine.close()
            with self._bridge_lock:
                self._bridge_futures.discard(future)

        future.add_done_callback(close_unscheduled)
        try:
            return future.result(timeout=10)
        except BaseException:
            future.cancel()
            raise

    def _poll(self, request):
        expected = {"schema": wire.SCHEMA, "guild_id": str(self.bot.guild_id),
                    "instance_id": self.binding.instance_id, "lease_epoch": self.binding.lease_epoch,
                    "catalog_digest": wire.catalog_digest()}
        if request != expected:
            raise RuntimeError("V2 poll does not match the current binding.")
        return self._bridge(self.transport.poll(self.binding))

    def _authority(self, revision, digest):
        return self._bridge(self.transport.confirm_authority(self.binding, revision, digest))

    def _register_commands(self):
        """Map actual installed command objects to the canonical manifest."""
        tree, guild = self.bot.tree, self.bot.guild
        records = self.bot.modules.registered_commands
        mapping = {}
        public_success = set()
        for record in records:
            if record.scope != "home":
                raise RuntimeError("V2 cannot register unmanaged global module commands.")
            cap = f"{record.module_id}.{CONTEXT_IDS.get(record.name, record.name)}"
            command = tree.get_command(record.name, guild=guild, type=self._command_type(record.command_type))
            if cap in mapping or command is None:
                raise RuntimeError("V2 feature registration does not match its manifest.")
            mapping[cap] = command
            if record.public_success:
                public_success.add(cap)
        from discord import app_commands
        for group_name in ("anime", "manga"):
            group = tree.get_command(group_name, guild=guild)
            if not isinstance(group, app_commands.Group):
                raise RuntimeError("V2 AniList group is missing.")
            for command in group.commands:
                cap = f"anilist.{group_name}-{command.name}"
                if cap in mapping or not isinstance(command, app_commands.Command):
                    raise RuntimeError("V2 AniList registration is ambiguous.")
                mapping[cap] = command
        if set(mapping) != wire.COMMAND_IDS:
            raise RuntimeError("V2 feature catalog does not match Media.")
        self._commands = mapping
        self._public_success = frozenset(public_success)
        if self.resolver is None:
            from discord_evidence_v2 import CommandBinding, DiscordEvidenceResolver
            bindings = []
            for cap, command in mapping.items():
                if cap.startswith("anilist."):
                    bindings.append(CommandBinding(cap, command.parent.name, option_path=(command.name,)))
                else:
                    kind = getattr(command, "type", self._command_type(1))
                    bindings.append(CommandBinding(cap, command.name, command_type=kind.value))
            self.resolver = DiscordEvidenceResolver(mode="v2", bot=self.bot, guild_id=self.bot.guild_id, bindings=tuple(bindings), clock=self.clock)

    @staticmethod
    def _command_type(value):
        import discord
        return discord.AppCommandType(value)

    def _adapter(self):
        if self.anilist_factory is not None:
            return self.anilist_factory(self)
        directory = self.state_path.parent / "anilist-v2"
        if directory.is_symlink():
            raise RuntimeError("Use a private AniList state directory.")
        store = AnnouncementStore(directory / "subscriptions.sqlite3", self.bot.guild_id)
        try:
            return AniListAdapter(
                AniListClient(), store, DiscordAniListAuthority(self.bot, self.bot.guild_id),
                home_guild=self.bot.guild_id, enabled=self.enabled,
                capability_enabled=self.permit_anilist, worker_active=self.worker_active,
                worker_enabled=self.worker_enabled,
            )
        except BaseException:
            store.close()
            raise

    async def initialize(self):
        """Acquire and apply current compatible config before a Discord tree sync."""
        self._loop = asyncio.get_running_loop()
        # Validate and construct all local dependencies before acquiring the
        # server lease. A failed local registration cannot fence another bot.
        self.anilist = self._adapter()
        install_anilist_groups(self.bot.tree, self.anilist)
        self._register_commands()
        self.binding = await self.transport.acquire_lease()
        self.engine = ConfigRuntimeV2(
            mode="v2", catalog=CATALOG, guild_id=str(self.bot.guild_id),
            instance_id=self.binding.instance_id, lease_epoch=self.binding.lease_epoch,
            last_ack_sequence=0, transport=self._poll, validate_envelope=wire.validate_envelope,
            validate_ack=wire.validate_ack, authority=self._authority,
            status_resolver=statuses, clock=self.clock,
        )
        if not await self.refresh():
            raise RuntimeError("V2 startup requires a current acknowledged compatible configuration.")

    async def refresh(self):
        """Disable execution while refreshing; require confirmed ack before reopening."""
        async with self._lock:
            self.acknowledged = None
            if self._closed or self.engine is None:
                return False
            try:
                result = await asyncio.to_thread(self.engine.refresh)
                if not result.applied:
                    return False
                ack = await asyncio.to_thread(self.engine.take_acknowledgement)
                snapshot = self.engine.local_snapshot()
                if ack is None or snapshot is None:
                    return False
                accepted = await self.transport.acknowledge(
                    self.binding, ack, expected=snapshot.prepared.envelope(), last_sequence=self._ack_sequence,
                )
                if accepted != {"schema": wire.SCHEMA, "revision": ack["revision"],
                                "sequence": ack["sequence"], "accepted": True}:
                    return False
                self._ack_sequence = ack["sequence"]
                if self.engine.local_snapshot() is not snapshot or self._closed:
                    return False
                self.acknowledged = snapshot
                if self._refresh_fault:
                    LOG.info("V2 configuration recovered with a current acknowledgement.")
                self._refresh_fault = False
                return True
            except Exception:
                return False
            finally:
                if self.acknowledged is None:
                    self.engine.invalidate()
                    if not self._closed and not self._refresh_fault:
                        LOG.warning("V2 configuration unavailable; optional commands blocked.")
                        self._refresh_fault = True

    def _local(self):
        if self._closed or self.engine is None or self.acknowledged is None:
            return None
        snapshot = self.engine.local_snapshot()
        return snapshot if snapshot is self.acknowledged else None

    def enabled(self, guild_id):
        snapshot = self._local()
        return guild_id == self.bot.guild_id and snapshot is not None and snapshot.module_active("anilist")

    def worker_active(self, guild_id):
        snapshot = self._local()
        return (guild_id == self.bot.guild_id and self.bot.is_ready() and snapshot is not None and snapshot.module_active("anilist")
                and snapshot.prepared.envelope()["desired"]["modules"]["anilist"]["settings"]["airing_dispatch"] is True)

    async def worker_enabled(self, guild_id):
        if not self.worker_active(guild_id):
            return False
        snapshot = self._local()
        checked = await asyncio.to_thread(self.engine.current_snapshot)
        return checked is snapshot and self._local() is snapshot and self.worker_active(guild_id)

    async def permit(self, interaction, capability, *, hard_allowed, perm=None, target=None):
        snapshot = self._local()
        if (hard_allowed is not True or snapshot is None or capability not in SUPPORTED_COMMANDS
                or getattr(interaction, "guild_id", None) != self.bot.guild_id
                or getattr(interaction, "command", None) is not self._commands.get(capability)
                or not snapshot.module_active(capability.split(".", 1)[0])):
            return False
        try:
            evidence = await self.resolver.resolve(interaction, capability, snapshot,
                                                   perm=perm, target=target)
            decision = await asyncio.to_thread(
                self.engine.permit, capability, hard_allowed=True,
                interaction_id=str(interaction.id), evidence=evidence,
            )
            # The event loop can resume late even after the pure thread-side
            # final check; reject expired invocation evidence before effects.
            now = self.clock()
            return (decision.allowed is True and evidence is not None and math.isfinite(now)
                    and 0 <= now - evidence.observed_at < MAX_INVOCATION_EVIDENCE_SECONDS
                    and self._local() is snapshot)
        except Exception:
            LOG.warning("V2 command evidence or policy unavailable.")
            return False

    def legacy_capability(self, interaction, module):
        command = getattr(interaction, "command", None)
        return next((name for name, value in self._commands.items()
                     if value is command and name.startswith(f"{module}.")), None)

    def legacy_ready(self, interaction, module):
        """Metadata-only denial before native role/hierarchy checks; never grants access."""
        snapshot = self._local()
        cap = self.legacy_capability(interaction, module)
        return snapshot is not None and cap in SUPPORTED_COMMANDS and snapshot.module_active(module)

    async def begin_response(self, interaction, module):
        """Meet Discord response timing while preserving private denials/public success.

        A public-success command gets a brief private initial message, not a
        deferred public reply. Its eventual followup can be public or private.
        """
        if interaction.response.is_done():
            return
        capability = self.legacy_capability(interaction, module)
        if capability in self._public_success:
            interaction.extras["evanescent_v2_pending"] = True
            await interaction.response.send_message("Checking access…", ephemeral=True)
        else:
            await interaction.response.defer(ephemeral=True)

    async def permit_legacy(self, interaction, module, *, perm=None, target=None):
        capability = self.legacy_capability(interaction, module)
        return await self.permit(interaction, capability, hard_allowed=True, perm=perm, target=target)

    async def permit_anilist(self, interaction, capability, hard_allowed):
        manager = capability in {"anilist.anime-follow", "anilist.anime-unfollow", "anilist.anime-list", "anilist.anime-premieres"}
        return await self.permit(interaction, capability, hard_allowed=hard_allowed, perm="manage_guild" if manager else None)

    def catalog(self):
        """Public, non-authorizing catalog. No private settings or role IDs."""
        snapshot = self._local()
        rows = []
        for name in wire.MODULE_IDS:
            label = MODULES.get(name, name.replace("_", " ").title())
            desired = snapshot.prepared.envelope()["desired"]["modules"][name]["enabled"] if snapshot else None
            if snapshot is None:
                status = "unavailable"
            elif not desired:
                status = "disabled"
            elif name not in SUPPORTED_MODULES:
                status = "unsupported"
            elif name == "anilist":
                status = "available"
            else:
                status = "partial" if any(c.startswith(name + ".") and c not in SUPPORTED_COMMANDS for c in wire.COMMAND_IDS) else "available"
            rows.append(ModuleStatus(name, label, desired, status))
        return tuple(rows)

    async def _run(self):
        while not self._closed:
            await asyncio.sleep(30)
            if await self.refresh():
                await self.gateway_ready()

    async def start(self):
        if self._refresh_task is not None:
            raise RuntimeError("V2 consumer already started.")
        self._refresh_task = asyncio.create_task(self._run(), name="evanescent-v2-config")
        self._refresh_task.add_done_callback(self._refresh_stopped)
        await self.gateway_ready()

    def _refresh_stopped(self, task):
        if not task.cancelled():
            task.exception()  # retrieve any exception without exposing its contents
        if not self._closed:
            self.acknowledged = None
            if self.engine is not None:
                self.engine.invalidate()
            LOG.warning("V2 configuration refresh stopped; operator review required.")

    async def gateway_ready(self):
        """Start eligible delivery directly on gateway readiness (idempotent adapter)."""
        if self._closed or self.anilist is None or not self.bot.is_ready():
            return
        try:
            await self.anilist.start()
        except Exception:
            LOG.warning("AniList worker could not start; configuration refresh continues.")

    async def close(self):
        with self._bridge_lock:
            if self._closed:
                return
            self._closed = True
            futures = tuple(self._bridge_futures)
        self.acknowledged = None
        if self.engine:
            self.engine.invalidate()
        for future in futures:
            future.cancel()
        if self._refresh_task:
            self._refresh_task.cancel()
            await asyncio.gather(self._refresh_task, return_exceptions=True)
        if self.anilist:
            await self.anilist.close()
