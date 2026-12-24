"""Bounded, unofficial AniList metadata client; no accounts or disk cache."""

import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import json
import math
import re
import time
import unicodedata

import aiohttp

ENDPOINT = "https://graphql.anilist.co"
MEDIA_TYPES = {"ANIME", "MANGA"}
SEASONS = {"WINTER", "SPRING", "SUMMER", "FALL"}
MAX_SELECTED = 20
MAX_RESULTS = 5
MAX_RESPONSE = 128 * 1024
CACHE_SIZE = 40
CACHE_TTL = 60
HORIZON = 15 * 60
# Provider titles are untrusted display text, never an alternate link source.
TITLE_LINK = re.compile(
    r"(?:[a-z][a-z0-9+.-]*://|mailto:|www[.。．｡]|"
    r"(?:[\w-]+[.。．｡])+[\w-]{2,}(?=/|\b)|(?:\d{1,3}\.){3}\d{1,3})[^\s]*",
    re.IGNORECASE,
)

# Explicit operations and variables only. Never add user/account fields or follow
# URLs found in an API response. Public links are composed from validated IDs.
MEDIA_FIELDS = """
  id type isAdult title { romaji english }
  nextAiringEpisode { id airingAt episode }
"""
LOOKUP = """
query Lookup($term: String!, $type: MediaType!) {
  Page(page: 1, perPage: 5) {
    media(search: $term, type: $type, isAdult: false) {
""" + MEDIA_FIELDS + """
    }
  }
}
"""
BY_ID = """
query ById($id: Int!, $type: MediaType!) {
  Page(page: 1, perPage: 1) {
    media(id: $id, type: $type, isAdult: false) {
""" + MEDIA_FIELDS + """
    }
  }
}
"""
DISCOVER = """
query Discover($type: MediaType!) {
  Page(page: 1, perPage: 5) {
    media(type: $type, isAdult: false, sort: TRENDING_DESC) {
""" + MEDIA_FIELDS + """
    }
  }
}
"""
SEASONAL = """
query Seasonal($season: MediaSeason!, $year: Int!) {
  Page(page: 1, perPage: 5) {
    media(type: ANIME, season: $season, seasonYear: $year,
          isAdult: false, sort: POPULARITY_DESC) {
""" + MEDIA_FIELDS + """
    }
  }
}
"""
SELECTED = """
query Selected($ids: [Int!]!) {
  Page(page: 1, perPage: 20) {
    media(id_in: $ids, type: ANIME, isAdult: false) {
""" + MEDIA_FIELDS + """
    }
  }
}
"""
PREMIERES = """
query Premieres($after: Int!, $before: Int!, $confirm: Boolean!, $ids: [Int!]!) {
  Page(page: 1, perPage: 20) {
    airingSchedules(episode: 1, airingAt_greater: $after,
                    airingAt_lesser: $before, sort: TIME) {
      id airingAt episode mediaId
      media { id type isAdult title { romaji english } }
    }
  }
  confirm: Page(page: 1, perPage: 20) @include(if: $confirm) {
    media(id_in: $ids, type: ANIME, isAdult: false) {
""" + MEDIA_FIELDS + """
    }
  }
}
"""


class AniListError(RuntimeError):
    """Public-safe failure; never include provider response or query text."""


class AniListUnavailable(AniListError):
    pass


class AniListRateLimited(AniListError):
    def __init__(self, retry_after):
        self.retry_after = max(1, math.ceil(retry_after))
        super().__init__("AniList is temporarily rate limited. Try again later.")


class AniListBlocked(AniListError):
    pass


def positive_int(value, upper=2**31 - 1):
    return type(value) is int and 0 < value <= upper


def clean_title(value):
    if not isinstance(value, str):
        return ""
    # Remove controls and direction overrides, collapse whitespace, prevent
    # Discord mentions/markdown links. Discord sender must also disable mentions.
    safe = "".join(" " if unicodedata.category(char).startswith("C") else char
                   for char in value[:500])
    safe = TITLE_LINK.sub("link omitted", " ".join(safe.split()))[:110].replace("@", "＠")
    return "".join("\\" + char if char in "\\`*_~|[]()<>#-+.!" else char for char in safe)


@dataclass(frozen=True)
class Airing:
    schedule_id: int
    media_id: int
    episode: int
    airing_at: int
    title: str


@dataclass(frozen=True)
class Media:
    id: int
    kind: str
    title: str
    next_airing: Airing | None = None

    @property
    def url(self):
        return f"https://anilist.co/{self.kind.lower()}/{self.id}"


@dataclass(frozen=True)
class ScheduleSnapshot:
    # Confirmed non-adult Media rows are independent of the future observations.
    # Retain the exact returned next-episode timestamp even if it passes during
    # the network request; an absent, adult, unknown or malformed row isn't a
    # permission to send an older observation.
    confirmed: tuple[Media, ...]
    events: tuple[Airing, ...]


def parse_airing(record, media_id, title):
    if not isinstance(record, dict):
        return None
    values = [record.get(key) for key in ("id", "episode", "airingAt")]
    if not all(positive_int(value) for value in values):
        return None
    return Airing(values[0], media_id, values[1], values[2], title)


def parse_media(record, expected):
    if (not isinstance(record, dict) or record.get("type") != expected
            or record.get("isAdult") is not False
            or not positive_int(record.get("id"))):
        return None
    titles = record.get("title")
    if not isinstance(titles, dict):
        return None
    title = clean_title(titles.get("english")) or clean_title(titles.get("romaji"))
    if not title:
        return None
    media_id = record["id"]
    next_airing = (parse_airing(record.get("nextAiringEpisode"), media_id, title)
                   if expected == "ANIME" else None)
    return Media(media_id, expected, title, next_airing)


class RateGate:
    """One process-wide rolling budget below AniList's degraded 30/min limit."""

    def __init__(self, monotonic=time.monotonic, wall_clock=time.time):
        self.monotonic = monotonic
        self.wall_clock = wall_clock
        self.lock = asyncio.Lock()
        self.sent = deque()
        self.paused_until = 0.0
        self.blocked = False
        self.budget = 20

    def check_block(self):
        if self.blocked:
            raise AniListBlocked("AniList access is paused; operator review required.")

    def admit(self):
        self.check_block()
        now = self.monotonic()
        while self.sent and self.sent[0] <= now - 60:
            self.sent.popleft()
        delay = self.paused_until - now
        if self.sent:
            delay = max(delay, self.sent[-1] + 3 - now)
        if len(self.sent) >= self.budget:
            # When the provider reduces its ceiling, wait enough for the
            # excess entries to expire instead of admitting another one.
            delay = max(delay, self.sent[len(self.sent) - self.budget] + 60 - now)
        if delay > 0:
            raise AniListRateLimited(delay)
        self.sent.append(now)

    @staticmethod
    def _number(value):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if math.isfinite(number) and number >= 0 else None

    def cooldown(self, headers, default=60):
        # Respect either documented delay or reset timestamp, whichever is
        # later. Do not cap a valid server-requested delay downwards.
        retry = self._number(headers.get("Retry-After"))
        if retry is None and headers.get("Retry-After"):
            try:
                retry = max(0, parsedate_to_datetime(headers["Retry-After"]).timestamp()
                            - self.wall_clock())
            except (ValueError, TypeError, OverflowError, OSError):
                pass
        reset = self._number(headers.get("X-RateLimit-Reset"))
        reset = None if reset is None else max(0, reset - self.wall_clock())
        supplied = [number for number in (retry, reset) if number is not None]
        delay = max(1, max(supplied)) if supplied else default
        self.paused_until = max(self.paused_until, self.monotonic() + delay)
        return AniListRateLimited(self.paused_until - self.monotonic())

    def observe(self, headers):
        limit = self._number(headers.get("X-RateLimit-Limit"))
        if limit is not None and limit >= 1:
            self.budget = min(self.budget, int(limit))
        remaining = self._number(headers.get("X-RateLimit-Remaining"))
        if remaining is not None and remaining <= 0:
            self.cooldown(headers)


GLOBAL_GATE = RateGate()


class AniListClient:
    """Own a dedicated no-cookie public API session; share one gate and cache."""

    def __init__(self, *, session=None, gate=None):
        self.gate = gate if gate is not None else GLOBAL_GATE
        self._session = session
        self._owns_session = session is None
        self._cache = OrderedDict()

    async def close(self):
        self._cache.clear()
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    def _session_for_request(self):
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10, connect=4, sock_read=5),
                cookie_jar=aiohttp.DummyCookieJar(), trust_env=False,
                headers={"User-Agent": "EvanescentBot/2 (unofficial AniList integration)",
                         "Accept": "application/json"})
        return self._session

    async def _request(self, query, variables):
        self.gate.admit()
        try:
            async with self._session_for_request().post(
                ENDPOINT, json={"query": query, "variables": variables},
                allow_redirects=False, timeout=aiohttp.ClientTimeout(total=10, connect=4, sock_read=5),
            ) as response:
                if response.status == 403:
                    self.gate.blocked = True
                    raise AniListBlocked("AniList access is paused; operator review required.")
                if response.status == 429:
                    raise self.gate.cooldown(response.headers)
                self.gate.observe(response.headers)
                if response.status >= 500:
                    self.gate.cooldown(response.headers, default=30)
                    raise AniListUnavailable("AniList is temporarily unavailable.")
                if response.status != 200 or response.content_type != "application/json":
                    raise AniListUnavailable("AniList is temporarily unavailable.")
                if response.content_length is not None and response.content_length > MAX_RESPONSE:
                    raise AniListUnavailable("AniList response was too large.")
                body = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE:
                        raise AniListUnavailable("AniList response was too large.")
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise AniListUnavailable("AniList returned an invalid response.")
                errors = payload.get("errors")
                if errors:
                    statuses = {str(item.get("status")) for item in errors
                                if isinstance(item, dict)} if isinstance(errors, list) else set()
                    if "403" in statuses:
                        self.gate.blocked = True
                        raise AniListBlocked("AniList access is paused; operator review required.")
                    if "429" in statuses:
                        raise self.gate.cooldown(response.headers)
                    raise AniListUnavailable("AniList is temporarily unavailable.")
                data = payload.get("data")
                if not isinstance(data, dict):
                    raise AniListUnavailable("AniList returned an invalid response.")
                return data
        except (aiohttp.ClientError, TimeoutError):
            self.gate.cooldown({}, default=30)
            raise AniListUnavailable("AniList is temporarily unavailable.") from None
        except (UnicodeError, ValueError):
            raise AniListUnavailable("AniList is temporarily unavailable.") from None

    @staticmethod
    def _page(data, field, maximum):
        page = data.get("Page")
        rows = page.get(field) if isinstance(page, dict) else None
        if not isinstance(rows, list):
            raise AniListUnavailable("AniList returned an invalid response.")
        return rows[:maximum]

    async def _get(self, query, variables, parse, *, cache=True):
        key = (query, json.dumps(variables, sort_keys=True))
        async with self.gate.lock:
            self.gate.check_block()
            now = self.gate.monotonic()
            for expired in [key for key, (expiry, _) in self._cache.items() if expiry <= now]:
                del self._cache[expired]
            if cache and key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key][1]
            value = parse(await self._request(query, variables))
            if cache:
                self._cache[key] = (self.gate.monotonic() + CACHE_TTL, value)
                while len(self._cache) > CACHE_SIZE:
                    self._cache.popitem(last=False)
            return value

    @classmethod
    def _parse_results(cls, data, kind, maximum):
        result = []
        for row in cls._page(data, "media", maximum):
            if not isinstance(row, dict) or type(row.get("isAdult")) is not bool:
                raise AniListUnavailable("AniList returned an invalid response.")
            if row["isAdult"]:
                continue  # A positive adult flag is never rendered.
            media = parse_media(row, kind)
            if media is None or (kind == "ANIME" and row.get("nextAiringEpisode") is not None
                                 and media.next_airing is None):
                raise AniListUnavailable("AniList returned an invalid response.")
            result.append(media)
        return tuple(result)

    async def lookup(self, kind, term):
        if not isinstance(kind, str) or kind not in MEDIA_TYPES or not isinstance(term, str):
            raise ValueError("Choose anime or manga and a title.")
        term = term.strip()
        if not 1 <= len(term) <= 100 or any(unicodedata.category(c).startswith("C") for c in term):
            raise ValueError("Enter a title of 1 to 100 characters.")
        return await self._get(LOOKUP, {"type": kind, "term": term},
                               lambda data: self._parse_results(data, kind, MAX_RESULTS))

    async def lookup_id(self, kind, media_id):
        if not isinstance(kind, str) or kind not in MEDIA_TYPES or not positive_int(media_id):
            raise ValueError("Choose anime or manga and a positive AniList media ID.")
        rows = await self._get(BY_ID, {"id": media_id, "type": kind},
                               lambda data: self._parse_results(data, kind, 1))
        if rows and rows[0].id != media_id:
            raise AniListUnavailable("AniList returned an invalid response.")
        return rows[0] if rows else None

    async def discover(self, kind):
        if not isinstance(kind, str) or kind not in MEDIA_TYPES:
            raise ValueError("Choose anime or manga.")
        return await self._get(DISCOVER, {"type": kind},
                               lambda data: self._parse_results(data, kind, MAX_RESULTS))

    async def seasonal(self, season, year):
        if not isinstance(season, str) or season not in SEASONS or type(year) is not int or not 1900 <= year <= 2100:
            raise ValueError("Choose a season and a year from 1900 to 2100.")
        return await self._get(SEASONAL, {"season": season, "year": year},
                               lambda data: self._parse_results(data, "ANIME", MAX_RESULTS))

    async def selected_schedule(self, ids, now):
        if not isinstance(ids, (list, tuple, set)):
            raise ValueError("Choose at most 20 anime IDs and a valid time.")
        if (not 1 <= len(ids) <= MAX_SELECTED or not all(positive_int(i) for i in ids)
                or not positive_int(now)):
            raise ValueError("Choose at most 20 anime IDs and a valid time.")
        ids = sorted(set(ids))
        # Selected anime only; one page of next episodes, no catalogue crawl.
        def parse(data):
            confirmed = tuple(media for media in self._parse_results(data, "ANIME", MAX_SELECTED)
                              if media.id in ids)
            return ScheduleSnapshot(confirmed, tuple(media.next_airing for media in confirmed
                                                     if media.next_airing is not None))
        return await self._get(SELECTED, {"ids": ids}, parse, cache=False)

    async def premieres(self, now, confirm_ids=()):
        if not positive_int(now) or not positive_int(now + HORIZON + 1):
            raise ValueError("Invalid schedule window.")
        if (not isinstance(confirm_ids, (list, tuple, set)) or len(confirm_ids) > MAX_SELECTED
                or not all(positive_int(item) for item in confirm_ids)):
            raise ValueError("Invalid previously observed anime IDs.")
        confirm_ids = sorted(set(confirm_ids))

        def parse(data):
            result = []
            for row in self._page(data, "airingSchedules", 20):
                if not isinstance(row, dict) or not isinstance(row.get("media"), dict):
                    raise AniListUnavailable("AniList returned an invalid response.")
                record = row["media"]
                if type(record.get("isAdult")) is not bool:
                    raise AniListUnavailable("AniList returned an invalid response.")
                if record["isAdult"]:
                    continue
                media = parse_media(record, "ANIME")
                if not media or media.id != row.get("mediaId"):
                    raise AniListUnavailable("AniList returned an invalid response.")
                event = parse_airing(row, media.id, media.title)
                if not event or event.episode != 1:
                    raise AniListUnavailable("AniList returned an invalid response.")
                if now < event.airing_at <= now + HORIZON:
                    result.append(event)
            confirmed = ()
            if confirm_ids:
                confirmed = tuple(media for media in self._parse_results(
                    {"Page": data.get("confirm")}, "ANIME", MAX_SELECTED)
                                  if media.id in confirm_ids)
            return ScheduleSnapshot(confirmed, tuple(result))

        # Confirm only previously observed premiere IDs in the same bounded
        # query, never fetch a second page or dump catalogue metadata.
        return await self._get(PREMIERES, {"after": now, "before": now + HORIZON + 1,
                                          "confirm": bool(confirm_ids), "ids": confirm_ids}, parse,
                               cache=False)


def render_results(results, now):
    lines = []
    for item in results[:MAX_RESULTS]:
        line = f"{item.title} — <{item.url}>"
        if item.next_airing and item.next_airing.airing_at > now:
            event = item.next_airing
            line += f"\nEpisode {event.episode} scheduled <t:{event.airing_at}:F>."
        lines.append(line)
    if not lines:
        return "No non-adult titles found."
    return "\n\n".join(lines) + "\n\nAniList metadata • scheduled airing is not streaming availability."
