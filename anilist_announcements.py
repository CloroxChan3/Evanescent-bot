"""Opt-in scheduled airing notices, not streaming release notifications.

Only channel preferences, selected IDs and bounded delivery claims are written
to SQLite. Airing metadata stays in memory and is discarded on disable/restart.
"""

import asyncio
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import secrets
import stat
import sqlite3
import time

import discord

from anilist import Airing, AniListError, HORIZON, MAX_SELECTED, Media, ScheduleSnapshot, positive_int

MAX_CHANNELS = 5
MAX_CLAIMS = 8192
POLL_INTERVAL = 60
FRESHNESS = 180
GRACE = 120
MAX_DIGEST = 5
_UNSET = object()
LOGGER = logging.getLogger(__name__)


def snowflake(value):
    return type(value) is int and 10**16 <= value < 2**64


@dataclass(frozen=True)
class Preference:
    channel_id: int
    selected: tuple[int, ...]
    premieres: bool
    since: int
    revision: str


@dataclass(frozen=True)
class Destination:
    guild_id: int
    channel_id: int
    text_channel: bool
    can_send: bool


class AnnouncementStore:
    """Use a dedicated local state file, never a cache of API metadata.

    Configure only via an authorized home-guild management action. Claims are
    permanent until the operator explicitly replaces the state; full storage
    disables new deliveries instead of evicting dedup IDs and replaying episodes.
    """

    def __init__(self, path, home_guild):
        if not snowflake(home_guild):
            raise ValueError("A valid home guild is required.")
        self.home_guild = home_guild
        path = Path(path)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            parent_stat = path.parent.stat()
            if parent_stat.st_uid != os.geteuid() or stat.S_IMODE(parent_stat.st_mode) & 0o077:
                raise ValueError("Use a service-private state directory.")
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                existing = path.lstat()
                if (not stat.S_ISREG(existing.st_mode) or existing.st_uid != os.geteuid()
                        or stat.S_IMODE(existing.st_mode) & 0o077):
                    raise ValueError("Use a private regular state file.") from None
            else:
                os.close(fd)
        elif path.is_symlink():
            raise ValueError("Use a private regular state file.")
        # On Windows the operator must configure appropriate directory/file ACLs.
        self.db = sqlite3.connect(path, timeout=5)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS anilist_settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS anilist_channels (
                channel TEXT PRIMARY KEY, selected TEXT NOT NULL,
                premieres INTEGER NOT NULL CHECK(premieres IN (0,1)),
                since INTEGER NOT NULL, revision TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS anilist_claims (
                channel TEXT NOT NULL, media INTEGER NOT NULL, episode INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('claimed','sent','uncertain')),
                PRIMARY KEY(channel,media,episode)
            );
        """)
        try:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("INSERT OR IGNORE INTO anilist_settings VALUES ('guild',?)",
                            (str(home_guild),))
            row = self.db.execute("SELECT value FROM anilist_settings WHERE key='guild'").fetchone()
            if row != (str(home_guild),):
                raise ValueError("State belongs to another home guild.")
            self.db.commit()
        except BaseException:
            self.db.rollback()
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def _check_guild(self, guild_id):
        if not snowflake(guild_id) or guild_id != self.home_guild:
            raise ValueError("Announcements are restricted to the configured home guild.")

    @staticmethod
    def _decode(row):
        try:
            channel, selected, premieres, since, revision = row
            ids = tuple(json.loads(selected))
            channel = int(channel)
            if (not snowflake(channel) or not all(positive_int(item) for item in ids)
                    or len(ids) > MAX_SELECTED or len(set(ids)) != len(ids)
                    or premieres not in (0, 1) or not positive_int(since)
                    or not isinstance(revision, str) or len(revision) != 32
                    or (not ids and not premieres)):
                raise ValueError
            return Preference(channel, ids, bool(premieres), since, revision)
        except (ValueError, TypeError, OverflowError):
            raise ValueError("Invalid announcement state; operator review required.") from None

    def preferences(self, guild_id):
        self._check_guild(guild_id)
        rows = self.db.execute(
            "SELECT channel,selected,premieres,since,revision FROM anilist_channels ORDER BY channel LIMIT ?",
            (MAX_CHANNELS + 1,)).fetchall()
        prefs = tuple(self._decode(row) for row in rows)
        if len(prefs) > MAX_CHANNELS or len({i for pref in prefs for i in pref.selected}) > MAX_SELECTED:
            raise ValueError("Announcement configuration exceeds its bounds.")
        return prefs

    def _get(self, channel_id):
        row = self.db.execute(
            "SELECT channel,selected,premieres,since,revision FROM anilist_channels WHERE channel=?",
            (str(channel_id),)).fetchone()
        return self._decode(row) if row else None

    def preference(self, guild_id, channel_id):
        self._check_guild(guild_id)
        if not snowflake(channel_id):
            raise ValueError("Invalid channel.")
        return self._get(channel_id)

    def claim_count(self, guild_id):
        self._check_guild(guild_id)
        return self.db.execute("SELECT COUNT(*) FROM anilist_claims").fetchone()[0]

    def claim_status(self, guild_id):
        used = self.claim_count(guild_id)
        return {"used": used, "limit": MAX_CLAIMS, "at_capacity": used >= MAX_CLAIMS}

    def configure(self, guild_id, channel_id, selected, premieres, *, now, authorized=False,
                  expected_revision=_UNSET):
        self._check_guild(guild_id)
        if authorized is not True or not snowflake(channel_id) or type(premieres) is not bool:
            raise ValueError("An authorized home-guild channel setting is required.")
        if not isinstance(selected, (list, tuple)) or len(selected) > MAX_SELECTED or not all(
                positive_int(i) for i in selected) or not positive_int(now):
            raise ValueError("Choose up to 20 public anime IDs.")
        selected = tuple(sorted(set(selected)))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self._get(channel_id)
            if expected_revision is not _UNSET and expected_revision != (old.revision if old else None):
                raise ValueError("Channel preferences changed. Try again.")
            if old and old.selected == selected and old.premieres == premieres:
                self.db.commit()
                return old  # Repeated dashboard polling must not reset activation.
            others = [pref for pref in self.preferences(guild_id) if pref.channel_id != channel_id]
            union = {item for pref in others for item in pref.selected} | set(selected)
            if not selected and not premieres:
                self.db.execute("DELETE FROM anilist_channels WHERE channel=?", (str(channel_id),))
                result = None
            else:
                if len(others) >= MAX_CHANNELS or len(union) > MAX_SELECTED:
                    raise ValueError("The shared channel or selected-show limit is reached.")
                # Reset activation on actual preference change; never replay history.
                since = max(now, old.since) if old else now
                revision = secrets.token_hex(16)
                self.db.execute("INSERT OR REPLACE INTO anilist_channels VALUES (?,?,?,?,?)",
                                (str(channel_id), json.dumps(selected), int(premieres), since, revision))
                result = Preference(channel_id, selected, premieres, since, revision)
            self.db.commit()
            return result
        except BaseException:
            self.db.rollback()
            raise

    def claim(self, guild_id, pref, events, source, *, now):
        self._check_guild(guild_id)
        if source not in {"selected", "premieres"} or not positive_int(now) or len(events) > MAX_DIGEST:
            raise ValueError("Invalid announcement claim.")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self._get(pref.channel_id) != pref:
                self.db.commit()
                return ()
            count = self.db.execute("SELECT COUNT(*) FROM anilist_claims").fetchone()[0]
            claimed = []
            for event in events:
                if (not isinstance(event, Airing)
                        or not all(positive_int(value) for value in
                                   (event.schedule_id, event.media_id, event.episode, event.airing_at))
                        or not pref.since < event.airing_at <= now
                        or now - event.airing_at > GRACE):
                    continue
                if source == "selected" and event.media_id not in pref.selected:
                    continue
                if source == "premieres" and (not pref.premieres or event.episode != 1
                                                or event.media_id in pref.selected):
                    continue
                if count >= MAX_CLAIMS:
                    break  # Never evict a claim to make a replay possible.
                inserted = self.db.execute("INSERT OR IGNORE INTO anilist_claims VALUES (?,?,?,'claimed')",
                                           (str(pref.channel_id), event.media_id, event.episode))
                if inserted.rowcount == 1:
                    claimed.append(event)
                    count += 1
            self.db.commit()  # durable before the first network side effect
            return tuple(claimed)
        except BaseException:
            self.db.rollback()
            raise

    def finish(self, guild_id, channel_id, events, state):
        self._check_guild(guild_id)
        if state not in {"sent", "uncertain"}:
            raise ValueError("Invalid delivery state.")
        with self.db:
            self.db.executemany("UPDATE anilist_claims SET state=? WHERE channel=? AND media=? AND episode=?"
                                " AND state='claimed'",
                                [(state, str(channel_id), event.media_id, event.episode)
                                 for event in events])


@dataclass(frozen=True)
class Observed:
    event: Airing
    observed_at: int
    prefs: tuple[Preference, ...]


def render_airings(events, source):
    heading = "Scheduled anime premieres" if source == "premieres" else "Scheduled anime airing"
    lines = [
        f"{event.title} • Episode {event.episode} • <t:{event.airing_at}:F>\n"
        f"<https://anilist.co/anime/{event.media_id}>"
        for event in events[:MAX_DIGEST]
    ]
    return (heading + "\n\n" + "\n\n".join(lines)
            + "\n\nPreviously listed AniList schedule; times may change. Not streaming availability.")


class AiringDispatcher:
    """One serialized worker; call tick at most once per minute.

    Query selected and premieres on alternating ticks when both are enabled.
    A previously observed future event may be sent just after scheduled time,
    only following a fresh successful query. A failed poll drops its snapshot.
    """

    def __init__(self, client, store, *, clock=time.time, monotonic=time.monotonic):
        self.client = client
        self.store = store
        self.clock = clock
        self.monotonic = monotonic
        self.lock = asyncio.Lock()
        self.pending = {"selected": {}, "premieres": {}}
        self._last_source = "premieres"
        self._last_tick = None
        self._previous_clock = None

    def reset(self):
        self.pending = {"selected": {}, "premieres": {}}
        self._last_source = "premieres"
        self._last_tick = None
        self._previous_clock = None

    @staticmethod
    def _confirm_delivery(event, confirmed, reported):
        media = confirmed.get(event.media_id)
        if not isinstance(media, Media) or media.kind != "ANIME" or media.next_airing is None:
            return False
        replacement = media.next_airing
        if replacement.media_id != event.media_id or replacement.episode < event.episode:
            return False
        # A same-episode timestamp may have changed and already elapsed during
        # the API call. Check all observed replacements, not only future rows.
        if replacement.episode == event.episode and replacement.airing_at != event.airing_at:
            return False
        key = (event.media_id, event.episode)
        if key in reported:
            current = reported[key]
            if current is None or current.airing_at != event.airing_at:
                return False
        return True

    @staticmethod
    def _destination_matches(dest, guild_id, channel_id):
        return (isinstance(dest, Destination) and dest.guild_id == guild_id
                and dest.channel_id == channel_id and dest.text_channel is True and dest.can_send is True)

    async def tick(self, guild_id, *, enabled=None, resolve_channel, send):
        # The future cog supplies a synchronous, validated, freshness-checked
        # local config getter. A stale boolean snapshot isn't authorization.
        def active():
            return callable(enabled) and enabled(guild_id) is True

        async with self.lock:
            if guild_id != self.store.home_guild or not snowflake(guild_id) or not active():
                self.reset()
                return 0
            wall = int(self.clock())
            mono = self.monotonic()
            if not positive_int(wall) or (self._previous_clock is not None and wall < self._previous_clock):
                self.reset()
                return 0  # A backwards jump must not enable old notices.
            self._previous_clock = wall
            if self._last_tick is not None and mono < self._last_tick + POLL_INTERVAL:
                return 0
            self._last_tick = mono
            prefs = self.store.preferences(guild_id)
            ids = sorted({item for pref in prefs for item in pref.selected})
            digest = any(pref.premieres for pref in prefs)
            if not ids:
                self.pending["selected"].clear()
            if not digest:
                self.pending["premieres"].clear()
            if not ids and not digest:
                self.reset()
                return 0
            source = ("selected" if ids and (not digest or self._last_source == "premieres")
                      else "premieres")
            self._last_source = source
            previous = self.pending[source]
            self.pending[source] = {}
            try:
                result = (await self.client.selected_schedule(ids, wall) if source == "selected"
                          else await self.client.premieres(wall, sorted({
                              observation.event.media_id for observation in previous.values()
                          })))
            except AniListError:
                # Fail closed: old observations are not retried after outages.
                self.pending[source].clear()
                raise
            now = int(self.clock())
            if not active():
                self.reset()
                return 0
            if now < wall or now - wall > 30 or not positive_int(now):
                return 0
            if not isinstance(result, ScheduleSnapshot):
                raise ValueError("Invalid schedule snapshot.")
            confirmed = {}
            for media in result.confirmed[:MAX_SELECTED]:
                if not isinstance(media, Media) or media.kind != "ANIME":
                    continue
                if media.id in confirmed and confirmed[media.id] != media:
                    confirmed[media.id] = None
                elif media.id not in confirmed:
                    confirmed[media.id] = media
            reported = {}
            for event in result.events[:MAX_SELECTED]:
                if (isinstance(event, Airing)
                        and (event.media_id in ids if source == "selected" else event.episode == 1)):
                    key = (event.media_id, event.episode)
                    # Retain replacement timestamps even if they passed during
                    # the request. Ambiguous duplicate rows fail closed.
                    if key in reported and reported[key] != event:
                        reported[key] = None
                    elif key not in reported:
                        reported[key] = event
            future = {key: event for key, event in reported.items()
                      if event is not None and now < event.airing_at <= wall + HORIZON}
            self.pending[source] = {
                key: Observed(event, now, prefs) for key, event in future.items()
            }
            sent = 0
            for pref in prefs:
                if source == "premieres" and not pref.premieres:
                    continue
                eligible = []
                for key, observation in previous.items():
                    event = observation.event
                    # If the provider still reports this episode as future,
                    # treat any changed timestamp as rescheduled, never send old.
                    if (key not in future and self._confirm_delivery(event, confirmed, reported)
                            and pref in observation.prefs and pref.since <= observation.observed_at < event.airing_at <= now
                            and now - observation.observed_at <= FRESHNESS
                            and now - event.airing_at <= GRACE
                            and (event.media_id in pref.selected if source == "selected"
                                 else event.media_id not in pref.selected)):
                        eligible.append(event)
                eligible.sort(key=lambda e: (e.airing_at, e.media_id, e.episode))
                if not eligible:
                    continue
                try:
                    destination = await resolve_channel(guild_id, pref.channel_id)
                except (discord.HTTPException, TimeoutError, OSError):
                    continue
                if not active():
                    self.reset()
                    return sent
                if not self._destination_matches(destination, guild_id, pref.channel_id):
                    continue
                claimed = self.store.claim(guild_id, pref, eligible[:MAX_DIGEST], source,
                                           now=int(self.clock()))
                if not claimed:
                    continue
                # No automatic retry, even if the send outcome is uncertain.
                def still_allowed(pref=pref, claimed=claimed):
                    latest = int(self.clock())
                    return (active() and self.store.preference(guild_id, pref.channel_id) == pref
                            and all(0 <= latest - event.airing_at <= GRACE for event in claimed))

                try:
                    await send(destination, render_airings(claimed, source),
                               allowed_mentions=discord.AllowedMentions.none(),
                               still_allowed=still_allowed)
                except Exception:
                    # Claim is already durable; a channel delivery error must
                    # not prevent other opted-in destinations from receiving.
                    self.store.finish(guild_id, pref.channel_id, claimed, "uncertain")
                    LOGGER.warning("AniList announcement delivery uncertain (%d claims); no retry.",
                                   len(claimed))
                    continue
                except BaseException:
                    # Cancellation/shutdown remains interruptible.
                    self.store.finish(guild_id, pref.channel_id, claimed, "uncertain")
                    LOGGER.warning("AniList announcement delivery interrupted (%d claims); no retry.",
                                   len(claimed))
                    raise
                else:
                    self.store.finish(guild_id, pref.channel_id, claimed, "sent")
                    sent += len(claimed)
            return sent
