"""Isolated V2 group adapter. No import-time registration or background tasks.

Install only through an explicitly approved V2 home-guild feature registrar.
The default config gate is off; the current v1 tree and settings are unchanged.
"""

import asyncio
import logging
import time
from typing import Literal

import discord
from discord import app_commands

from anilist import AniListBlocked, AniListError, AniListRateLimited, positive_int, render_results
from anilist_announcements import AiringDispatcher, Destination, POLL_INTERVAL, snowflake
from replies import send_reply


LOGGER = logging.getLogger(__name__)
ANILIST_CAPABILITIES = frozenset({
    "anilist.anime-search", "anilist.manga-search", "anilist.anime-discover",
    "anilist.manga-discover", "anilist.anime-season", "anilist.anime-next",
    "anilist.anime-follow", "anilist.anime-unfollow", "anilist.anime-list",
    "anilist.anime-premieres",
})
AIRING_DISPATCH_SETTING = "airing_dispatch"
ANILIST_WORKER_ID = "anilist.airing-dispatch"


class DiscordAniListAuthority:
    """Recheck native Discord owner/Manage Server and target-channel permissions."""

    def __init__(self, bot, home_guild):
        if not snowflake(home_guild):
            raise ValueError("A valid home guild is required.")
        self.bot, self.home_guild = bot, home_guild

    async def _guild(self, guild_id):
        if guild_id != self.home_guild:
            return None
        guild = await self.bot.fetch_guild(guild_id, with_counts=False)
        return guild if guild.id == guild_id else None

    async def can_manage(self, guild_id, actor_id):
        if not snowflake(actor_id):
            return False
        try:
            guild = await self._guild(guild_id)
            if guild is None:
                return False
            member = await guild.fetch_member(actor_id)
            return (member.id == actor_id and member.guild.id == guild_id
                    and (member.id == guild.owner_id or member.guild_permissions.manage_guild))
        except (discord.HTTPException, TimeoutError, OSError):
            return False

    async def _channel(self, guild_id, channel_id):
        if not snowflake(channel_id):
            return None
        try:
            guild = await self._guild(guild_id)
            if guild is None or self.bot.user is None:
                return None
            member = await guild.fetch_member(self.bot.user.id)
            channel = await guild.fetch_channel(channel_id)
            if (not isinstance(channel, discord.TextChannel) or channel.id != channel_id
                    or channel.guild.id != guild_id or member.guild.id != guild_id
                    or member.id != self.bot.user.id):
                return None
            perms = channel.permissions_for(member)
            return channel if perms.view_channel and perms.send_messages else None
        except (discord.HTTPException, TimeoutError, OSError):
            return None

    async def destination(self, guild_id, channel_id):
        channel = await self._channel(guild_id, channel_id)
        return Destination(guild_id, channel_id, True, True) if channel else None

    async def send(self, destination, content, *, allowed_mentions, active, authorize):
        # Recheck both independently: actual destination permissions and the
        # fresh actorless Media worker authority. No policy can grant native access.
        if not active() or await authorize() is not True or not active():
            raise PermissionError("Announcement destination no longer available.")
        channel = await self._channel(destination.guild_id, destination.channel_id)
        if (channel is None or channel.id != destination.channel_id
                or channel.guild.id != destination.guild_id or not active()
                or await authorize() is not True or not active()):
            raise PermissionError("Announcement destination no longer available.")
        # Final Media proof follows every Discord lookup. Discord itself
        # authoritatively enforces native access when the send is attempted.
        await channel.send(content, allowed_mentions=discord.AllowedMentions.none(),
                           suppress_embeds=True)


class AniListAdapter:
    """Async callbacks use injected, freshness-validated local configuration."""

    def __init__(self, client, store, authority, *, home_guild, enabled=None,
                 capability_enabled=None, worker_active=None, worker_enabled=None,
                 reply=send_reply, clock=time.time, monotonic=time.monotonic,
                 sleep=asyncio.sleep):
        if not snowflake(home_guild) or store.home_guild != home_guild:
            raise ValueError("Home guild state mismatch.")
        self.client, self.store, self.authority = client, store, authority
        self.home_guild = home_guild
        self.enabled = enabled
        self.capability_enabled = capability_enabled
        self.worker_active = worker_active
        self.worker_enabled = worker_enabled
        self.reply = reply
        self.clock = clock
        self.sleep = sleep
        self.dispatcher = AiringDispatcher(client, store, clock=clock, monotonic=monotonic)
        self._lifecycle_lock = asyncio.Lock()
        self._tick_lock = asyncio.Lock()
        self._worker_task = None
        self._worker_started = False
        self._closed = False

    def active(self, guild_id):
        try:
            return (not self._closed and guild_id == self.home_guild
                    and callable(self.enabled) and self.enabled(guild_id) is True)
        except Exception:
            return False

    async def _reply(self, interaction, text, *, warning=False):
        # All lookup and management responses are private until a separate
        # public-success policy is approved. The shared formatter suppresses mentions.
        await self.reply(interaction, text, private=True, warning=warning)

    async def _check(self, interaction):
        if not self.active(interaction.guild_id):
            await self._reply(interaction, "This module is disabled or unavailable.", warning=True)
            return False
        return True

    async def _permit(self, interaction, capability):
        # Hard home/native checks precede this call. The injected V2 runtime
        # freshly resolves actor policy & the acknowledged revision; never
        # infer authority from a cached previous successful invocation.
        allowed = False
        if (capability in ANILIST_CAPABILITIES and self.active(interaction.guild_id)
                and callable(self.capability_enabled)):
            try:
                allowed = await asyncio.wait_for(
                    self.capability_enabled(interaction, capability, True), timeout=10)
            except Exception:
                allowed = False
        if allowed is not True or not self.active(interaction.guild_id):
            await self._reply(interaction, "This command is disabled or unavailable.", warning=True)
            return False
        return True

    @staticmethod
    async def _defer(interaction):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)

    async def _error(self, interaction, error):
        if isinstance(error, AniListBlocked):
            text = "AniList access is paused for operator review."
        elif isinstance(error, AniListRateLimited):
            # Do not expose unbounded numeric provider headers in a reply.
            text = (f"AniList is busy. Try again in about {error.retry_after} seconds."
                    if error.retry_after <= 3600 else "AniList is busy. Try again later.")
        elif isinstance(error, AniListError):
            text = "AniList is temporarily unavailable. Try again later."
        else:
            text = str(error) if isinstance(error, ValueError) else "Couldn't complete that request."
        await self._reply(interaction, text, warning=True)

    async def _lookup(self, interaction, capability, operation):
        if not await self._check(interaction):
            return
        await self._defer(interaction)
        if not await self._permit(interaction, capability):
            return
        try:
            result = await operation()
        except (AniListError, ValueError) as error:
            return await self._error(interaction, error)
        if not await self._permit(interaction, capability):
            return
        await self._reply(interaction, render_results(result, int(self.clock())))

    async def search(self, interaction, kind, title):
        capability = ({"ANIME": "anilist.anime-search", "MANGA": "anilist.manga-search"}.get(kind)
                      if isinstance(kind, str) else None)
        await self._lookup(interaction, capability, lambda: self.client.lookup(kind, title))

    async def discover(self, interaction, kind):
        capability = ({"ANIME": "anilist.anime-discover", "MANGA": "anilist.manga-discover"}.get(kind)
                      if isinstance(kind, str) else None)
        await self._lookup(interaction, capability, lambda: self.client.discover(kind))

    async def seasonal(self, interaction, season, year):
        await self._lookup(interaction, "anilist.anime-season",
                           lambda: self.client.seasonal(season, year))

    async def next(self, interaction, media_id):
        capability = "anilist.anime-next"
        if not await self._check(interaction):
            return
        await self._defer(interaction)
        if not await self._permit(interaction, capability):
            return
        try:
            media = await self.client.lookup_id("ANIME", media_id)
        except (AniListError, ValueError) as error:
            return await self._error(interaction, error)
        if not await self._permit(interaction, capability):
            return
        now = int(self.clock())
        if media is None:
            text = "No non-adult anime found for that AniList ID."
        elif media.next_airing is None or media.next_airing.airing_at <= now:
            text = (f"{media.title} — <{media.url}>\nNo future airing time is currently listed. "
                    "Check AniList later.")
        else:
            text = render_results((media,), now)
        await self._reply(interaction, text)

    async def _manager(self, interaction, channel, capability, *, needs_send=False, final=False):
        if not await self._check(interaction):
            return False
        if (getattr(channel, "guild", None) is None or channel.guild.id != self.home_guild
                or not snowflake(getattr(channel, "id", None))
                or not snowflake(getattr(interaction.user, "id", None))):
            await self._reply(interaction, "Choose a home-guild text channel.", warning=True)
            return False
        # Native Discord checks precede policy. On a final operation, also
        # re-fetch native evidence after the last remote proof: revocation
        # while that proof is in flight must not authorize SQLite I/O.
        for _ in range(2 if final else 1):
            if not self.active(interaction.guild_id):
                await self._reply(interaction, "This module is disabled or unavailable.", warning=True)
                return False
            if not await self.authority.can_manage(self.home_guild, interaction.user.id):
                await self._reply(interaction, "Only the server owner or Manage Server may change this.",
                                  warning=True)
                return False
            if needs_send:
                destination = await self.authority.destination(self.home_guild, channel.id)
                if not AiringDispatcher._destination_matches(destination, self.home_guild, channel.id):
                    await self._reply(interaction, "The bot cannot send to that text channel.", warning=True)
                    return False
            if not await self._permit(interaction, capability):
                return False
        if final:
            if needs_send:
                destination = await self.authority.destination(self.home_guild, channel.id)
                if not AiringDispatcher._destination_matches(destination, self.home_guild, channel.id):
                    await self._reply(interaction, "The bot cannot send to that text channel.", warning=True)
                    return False
            if not await self.authority.can_manage(self.home_guild, interaction.user.id):
                await self._reply(interaction, "Only the server owner or Manage Server may change this.",
                                  warning=True)
                return False
            if not self.active(interaction.guild_id):
                await self._reply(interaction, "This module is disabled or unavailable.", warning=True)
                return False
        return True

    async def follow(self, interaction, channel, media_id):
        if not await self._check(interaction):
            return
        await self._defer(interaction)
        if not await self._manager(interaction, channel, "anilist.anime-follow", needs_send=True):
            return
        try:
            media = await self.client.lookup_id("ANIME", media_id)
        except (AniListError, ValueError) as error:
            return await self._error(interaction, error)
        if not media:
            return await self._reply(interaction, "No non-adult anime found for that AniList ID.",
                                     warning=True)
        if not await self._manager(interaction, channel, "anilist.anime-follow",
                                   needs_send=True, final=True):
            return
        try:
            old = self.store.preference(self.home_guild, channel.id)
            ids = sorted(set(old.selected if old else ()) | {media.id})
            self.store.configure(self.home_guild, channel.id, ids, old.premieres if old else False,
                                 now=int(self.clock()), authorized=True,
                                 expected_revision=old.revision if old else None)
        except ValueError as error:
            return await self._error(interaction, error)
        await self._reply(interaction, f"Selected anime ID {media.id} for future scheduled notices.")

    async def unfollow(self, interaction, channel, media_id):
        if not await self._check(interaction):
            return
        await self._defer(interaction)
        if not await self._manager(interaction, channel, "anilist.anime-unfollow", final=True):
            return
        if not positive_int(media_id):
            return await self._reply(interaction, "Choose a positive AniList media ID.", warning=True)
        try:
            old = self.store.preference(self.home_guild, channel.id)
            if old:
                ids = [item for item in old.selected if item != media_id]
                self.store.configure(self.home_guild, channel.id, ids, old.premieres,
                                     now=int(self.clock()), authorized=True,
                                     expected_revision=old.revision)
        except ValueError as error:
            return await self._error(interaction, error)
        await self._reply(interaction, f"Anime ID {media_id} is not selected for future notices.")

    async def premieres(self, interaction, channel, enabled):
        if not await self._check(interaction):
            return
        await self._defer(interaction)
        if type(enabled) is not bool:
            return await self._reply(interaction, "Choose on or off for the premiere digest.", warning=True)
        if not await self._manager(interaction, channel, "anilist.anime-premieres",
                                   needs_send=enabled, final=True):
            return
        try:
            old = self.store.preference(self.home_guild, channel.id)
            self.store.configure(self.home_guild, channel.id, old.selected if old else [], enabled,
                                 now=int(self.clock()), authorized=True,
                                 expected_revision=old.revision if old else None)
        except ValueError as error:
            return await self._error(interaction, error)
        await self._reply(interaction, f"Future premiere digest {'enabled' if enabled else 'disabled'}.")

    async def subscriptions(self, interaction, channel):
        if not await self._check(interaction):
            return
        await self._defer(interaction)
        if not await self._manager(interaction, channel, "anilist.anime-list", final=True):
            return
        try:
            pref = self.store.preference(self.home_guild, channel.id)
        except ValueError as error:
            return await self._error(interaction, error)
        ids = ", ".join(str(item) for item in pref.selected) if pref and pref.selected else "None"
        digest = "On" if pref and pref.premieres else "Off"
        await self._reply(interaction, f"Selected anime IDs: {ids}\nPremiere digest: {digest}")

    def _worker_local(self, guild_id):
        # Actorless worker gate; never apply user/role policy to a background job.
        # The local accessor verifies the fresh acknowledged revision and both
        # module and strict airing_dispatch setting. It cannot perform HTTP.
        try:
            return (self.active(guild_id) and callable(self.worker_active)
                    and self.worker_active(guild_id) is True)
        except Exception:
            return False

    async def _worker_allowed(self):
        if not self._worker_local(self.home_guild) or not callable(self.worker_enabled):
            return False
        try:
            allowed = await asyncio.wait_for(self.worker_enabled(self.home_guild), timeout=10)
        except Exception:
            return False
        return allowed is True and self._worker_local(self.home_guild)

    async def tick(self):
        async with self._tick_lock:
            return await self._tick_once()

    async def _tick_once(self):
        revoked = False

        async def authorize():
            nonlocal revoked
            if revoked or not await self._worker_allowed():
                revoked = True
                return False
            return True

        def active(guild_id):
            nonlocal revoked
            if revoked or not self._worker_local(guild_id):
                revoked = True
                return False
            return True

        if not await authorize():
            self.dispatcher.reset()
            return 0

        async def resolve(guild_id, channel_id):
            if guild_id != self.home_guild or not await authorize():
                return None
            destination = await self.authority.destination(guild_id, channel_id)
            if not AiringDispatcher._destination_matches(destination, guild_id, channel_id):
                return None
            if not await authorize():
                return None
            # The destination may have changed during the remote proof.
            destination = await self.authority.destination(guild_id, channel_id)
            if (not AiringDispatcher._destination_matches(destination, guild_id, channel_id)
                    or not active(guild_id) or not await authorize() or not active(guild_id)):
                return None
            # No further destination await before the durable claim.
            return destination

        async def send(destination, content, *, allowed_mentions, still_allowed):
            await self.authority.send(destination, content, allowed_mentions=allowed_mentions,
                                      active=still_allowed, authorize=authorize)

        delivered = await self.dispatcher.tick(self.home_guild, enabled=active,
                                               resolve_channel=resolve, send=send)
        # Discard observations if authority changed during polling, including
        # ticks with no due event/destination lookup. A single rejected proof
        # latches this tick closed, even if a newer revision arrives mid-cycle.
        if not await authorize():
            self.dispatcher.reset()
        return delivered

    async def _run(self):
        while not self._closed:
            try:
                await self.tick()
            except AniListBlocked:
                self.dispatcher.reset()
                LOGGER.warning("AniList worker paused; operator review required.")
                return  # No automatic restart after a 403.
            except AniListError:
                # Rate/outage state is held by the client; do not replay a notice.
                pass
            except Exception:
                self.dispatcher.reset()
                LOGGER.warning("AniList worker paused; operator review required.")
                return
            await self.sleep(POLL_INTERVAL)

    async def start(self):
        """One worker per adapter; call only after a compatible revision ACK."""
        async with self._lifecycle_lock:
            if self._closed or not await self._worker_allowed():
                return False
            if self._worker_started:
                return self._worker_task is not None and not self._worker_task.done()
            self._worker_started = True
            self._worker_task = asyncio.create_task(self._run(), name="anilist-airing-worker")
            return True

    async def close(self):
        """Stop the supervised task before closing its owned HTTP/SQLite state."""
        async with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
            task = self._worker_task
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    LOGGER.warning("AniList worker stopped; operator review required.")
            async with self._tick_lock:
                self.dispatcher.reset()
                try:
                    await self.client.close()
                finally:
                    self.store.close()


def groups(adapter):
    """Create the static slash-command groups without installing or syncing."""
    anime = app_commands.Group(name="anime", description="Find unofficial AniList anime metadata")
    manga = app_commands.Group(name="manga", description="Find unofficial AniList manga metadata")
    MediaId = app_commands.Range[int, 1, 2**31 - 1]
    Year = app_commands.Range[int, 1900, 2100]

    @anime.command(name="search", description="Find anime by title")
    async def anime_search(i: discord.Interaction, title: str):
        await adapter.search(i, "ANIME", title)

    @manga.command(name="search", description="Find manga by title")
    async def manga_search(i: discord.Interaction, title: str):
        await adapter.search(i, "MANGA", title)

    @anime.command(name="discover", description="Discover currently trending anime")
    async def anime_discover(i: discord.Interaction):
        await adapter.discover(i, "ANIME")

    @manga.command(name="discover", description="Discover currently trending manga")
    async def manga_discover(i: discord.Interaction):
        await adapter.discover(i, "MANGA")

    @anime.command(name="next", description="Find the next scheduled anime airing")
    async def next_airing(i: discord.Interaction, media_id: MediaId):
        await adapter.next(i, media_id)

    @anime.command(name="season", description="See popular anime by season")
    async def season(i: discord.Interaction, season: Literal["WINTER", "SPRING", "SUMMER", "FALL"],
                     year: Year):
        await adapter.seasonal(i, season, year)

    @anime.command(name="follow", description="Select an anime ID for future channel notices")
    async def follow(i: discord.Interaction, channel: discord.TextChannel, media_id: MediaId):
        await adapter.follow(i, channel, media_id)

    @anime.command(name="unfollow", description="Remove an anime from future channel notices")
    async def unfollow(i: discord.Interaction, channel: discord.TextChannel, media_id: MediaId):
        await adapter.unfollow(i, channel, media_id)

    @anime.command(name="premieres", description="Choose a future premiere digest for a text channel")
    async def premieres(i: discord.Interaction, channel: discord.TextChannel, enabled: bool):
        await adapter.premieres(i, channel, enabled)

    @anime.command(name="list", description="List selected anime IDs and premiere preferences")
    async def subscriptions(i: discord.Interaction, channel: discord.TextChannel):
        await adapter.subscriptions(i, channel)

    return anime, manga


def install_anilist_groups(tree, adapter):
    """Future V2 registry calls this explicit installer; never syncs itself."""
    guild = discord.Object(id=adapter.home_guild)
    built = groups(adapter)
    if any(tree.get_command(group.name, guild=guild) is not None for group in built):
        raise ValueError("AniList command group already exists.")
    installed = []
    try:
        for group in built:
            tree.add_command(group, guild=guild)
            installed.append(group)
    except BaseException:
        for group in installed:
            tree.remove_command(group.name, guild=guild)
        raise
    return tuple(installed)
