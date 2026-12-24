"""Synthetic public API/clock/transport tests. No external HTTP or Discord."""

import asyncio
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest

from anilist import (
    AniListBlocked, AniListClient, AniListRateLimited, AniListUnavailable,
    Airing, CACHE_SIZE, ENDPOINT, MAX_RESPONSE, Media, RateGate, ScheduleSnapshot, render_results,
)
from anilist_announcements import (
    AiringDispatcher, AnnouncementStore, Destination, MAX_CLAIMS,
)

GUILD = 111111111111111111
CHANNEL = 222222222222222222
OTHER = 333333333333333333
START = 1_800_000_000


class Clock:
    def __init__(self):
        self.now = START
        self.mono = 1_000

    def wall(self):
        return self.now

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.now += seconds
        self.mono += seconds


def media(media_id=1, *, kind="ANIME", adult=False, title="Sample anime", event=None):
    return {"id": media_id, "type": kind, "isAdult": adult,
            "title": {"english": title, "romaji": None}, "nextAiringEpisode": event}


class Response:
    def __init__(self, payload=None, *, status=200, headers=None, raw=None,
                 content_type="application/json", declared=None):
        self.status = status
        self.headers = headers or {}
        self.content_type = content_type
        self.content_length = declared
        self.raw = raw if raw is not None else json.dumps(payload).encode()
        self.content = self

    async def iter_chunked(self, count):
        for offset in range(0, len(self.raw), count):
            yield self.raw[offset:offset + count]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None


def results(*items):
    return Response({"data": {"Page": {"media": list(items)}}})


class Session:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("Unexpected network call")
        return self.responses.pop(0)


class ClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = Clock()
        self.gate = RateGate(self.clock.monotonic, self.clock.wall)

    def client(self, *responses):
        session = Session(*responses)
        return AniListClient(session=session, gate=self.gate), session

    async def test_lookup_uses_variables_and_renders_bounded_no_mentions(self):
        name = 'Title " ) { malicious }'
        client, session = self.client(results(
            media(1, title="@everyone <@123> [link](https://bad.test)" + "a" * 500),
            media(2, adult=True), media(3, event={"id": 90, "episode": 7, "airingAt": START + 60})))
        rows = await client.lookup("ANIME", name)
        self.assertEqual([row.id for row in rows], [1, 3])
        url, options = session.calls[0]
        self.assertEqual(url, ENDPOINT)
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["json"]["variables"], {"term": name, "type": "ANIME"})
        self.assertNotIn(name, options["json"]["query"])
        rendered = render_results(rows, START)
        self.assertNotIn("@everyone", rendered)
        self.assertNotIn("<@123>", rendered)
        self.assertIn("Episode 7 scheduled", rendered)
        self.assertIn("not streaming availability", rendered)
        self.assertLess(len(rendered), 2000)

    async def test_provider_titles_neutralize_links_invites_and_list_markers(self):
        client, _ = self.client(results(media(title="- example discord.gg/Invite https://bad.test "
                                                       "www.fake.test 127.0.0.1")))
        rendered = render_results(await client.lookup("ANIME", "title"), START)
        self.assertTrue(rendered.startswith("\\- "))
        for raw in ("discord.gg", "bad.test", "www.fake", "127.0.0.1"):
            self.assertNotIn(raw, rendered)
        self.assertIn("https://anilist.co/anime/1", rendered)

    async def test_empty_distinguished_from_malformed_and_adult_unknown(self):
        client, _ = self.client(results(), results({"id": 1}), results(media(adult=None)))
        self.assertEqual(await client.lookup("ANIME", "not found"), ())
        self.assertIn("No non-adult", render_results((), START))
        for term in ("broken", "unknown"):
            self.clock.advance(3)
            with self.assertRaises(AniListUnavailable):
                await client.lookup("ANIME", term)

    async def test_403_latches_across_clients_even_cache(self):
        client, session = self.client(results(media()), Response(status=403))
        await client.lookup("ANIME", "first")
        self.clock.advance(3)
        with self.assertRaises(AniListBlocked):
            await client.lookup("ANIME", "second")
        with self.assertRaises(AniListBlocked):
            await client.lookup("ANIME", "first")
        another, second = self.client(results(media()))
        with self.assertRaises(AniListBlocked):
            await another.discover("MANGA")
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(second.calls, [])

    async def test_retry_after_and_reset_respected_without_retry(self):
        client, session = self.client(Response(
            status=429, headers={"Retry-After": "20", "X-RateLimit-Reset": str(START + 50)}),
            results(media()))
        with self.assertRaises(AniListRateLimited) as error:
            await client.discover("ANIME")
        self.assertEqual(error.exception.retry_after, 50)
        self.clock.advance(20)
        with self.assertRaises(AniListRateLimited):
            await client.discover("ANIME")
        self.clock.advance(30)
        self.assertEqual(len(await client.discover("ANIME")), 1)
        self.assertEqual(len(session.calls), 2)

    async def test_graphql_429_respects_cooldown_and_partial_data_not_used(self):
        client, session = self.client(Response({"data": {"Page": {"media": [media()]}},
                                                "errors": [{"status": 429}]}))
        with self.assertRaises(AniListRateLimited):
            await client.discover("ANIME")
        self.clock.advance(3)
        with self.assertRaises(AniListRateLimited):
            await client.discover("ANIME")
        self.assertEqual(len(session.calls), 1)

    async def test_empty_budget_headers_pause_subsequent_queries(self):
        first = results(media())
        first.headers = {"X-RateLimit-Limit": "10", "X-RateLimit-Remaining": "0",
                         "X-RateLimit-Reset": str(START + 70)}
        client, session = self.client(first, results(media()))
        self.assertTrue(await client.discover("ANIME"))
        self.assertEqual(self.gate.budget, 10)
        self.clock.advance(3)
        with self.assertRaises(AniListRateLimited):
            await client.lookup("ANIME", "new")
        self.assertEqual(len(session.calls), 1)

    async def test_one_process_gate_serializes_clients(self):
        a, sa = self.client(results(media()))
        b, sb = self.client(results(media()))
        values = await asyncio.gather(a.discover("ANIME"), b.discover("ANIME"), return_exceptions=True)
        self.assertEqual(sum(isinstance(item, AniListRateLimited) for item in values), 1)
        self.assertEqual(len(sa.calls) + len(sb.calls), 1)

    async def test_cache_expires_and_only_fixed_size_page(self):
        client, session = self.client(results(*[media(i) for i in range(1, 8)]),
                                      results(media(8)))
        self.assertEqual(len(await client.lookup("ANIME", "title")), 5)
        self.assertEqual(len(await client.lookup("ANIME", "title")), 5)
        self.assertEqual(len(session.calls), 1)
        self.clock.advance(60)
        self.assertEqual((await client.lookup("ANIME", "title"))[0].id, 8)
        self.assertEqual(len(session.calls), 2)

    async def test_cache_stays_bounded_if_clock_and_gate_are_separate(self):
        # Entries are always at most CACHE_SIZE; at normal cadence TTL is tighter.
        client, session = self.client(*[results(media()) for _ in range(CACHE_SIZE + 1)])
        for i in range(CACHE_SIZE + 1):
            # Gate still uses test clock; bypass sent-window only to exercise cache
            # capacity independently, never in production.
            self.gate.sent.clear()
            await client.lookup("ANIME", "title" + str(i))
        self.assertEqual(len(client._cache), CACHE_SIZE)
        self.assertEqual(len(session.calls), CACHE_SIZE + 1)

    async def test_response_limit_wrong_content_type_redirect_and_malformed_json(self):
        client, session = self.client(
            Response(raw=b"x" * (MAX_RESPONSE + 1)),
            Response(content_type="text/html"),
            Response(status=302),
            Response(raw=b"{"))
        for i in range(4):
            self.clock.advance(3)
            with self.assertRaises(AniListUnavailable):
                await client.lookup("ANIME", f"title{i}")
        self.assertEqual(len(session.calls), 4)

    async def test_discovery_manga_season_and_selected_episodes(self):
        client, session = self.client(results(media(kind="MANGA")), results(media()),
                                      results(media(1, event={"id": 5, "episode": 2, "airingAt": START + 66}),
                                              media(2, event={"id": 6, "episode": 3, "airingAt": START + 66})))
        self.assertEqual((await client.discover("MANGA"))[0].kind, "MANGA")
        self.clock.advance(3)
        await client.seasonal("WINTER", 2027)
        self.clock.advance(3)
        selected = await client.selected_schedule([1], START)
        self.assertEqual([event.media_id for event in selected.events], [1])
        self.assertEqual(session.calls[-1][1]["json"]["variables"], {"ids": [1]})

    async def test_premiere_query_fixed_window_and_nonadult(self):
        eligible = {"id": 5, "episode": 1, "airingAt": START + 60,
                    "mediaId": 1, "media": media(1)}
        adult = dict(eligible, media=media(1, adult=True))
        client, session = self.client(Response({"data": {"Page": {"airingSchedules": [eligible, adult]}}}))
        snapshot = await client.premieres(START)
        self.assertEqual(len(snapshot.events), 1)
        self.assertEqual(snapshot.confirmed, ())
        self.assertEqual(session.calls[0][1]["json"]["variables"],
                         {"after": START, "before": START + 901, "confirm": False, "ids": []})

    async def test_premiere_confirm_only_prior_ids_and_preserve_past_replacements(self):
        replacement = {"id": 55, "episode": 1, "airingAt": START - 4}
        client, session = self.client(Response({"data": {"Page": {"airingSchedules": []},
                    "confirm": {"media": [media(1, event=replacement), media(2, adult=True),
                                            media(3, event=replacement)]}}}))
        snapshot = await client.premieres(START, [1, 2])
        self.assertEqual([item.id for item in snapshot.confirmed], [1])
        self.assertEqual(snapshot.confirmed[0].next_airing.airing_at, START - 4)
        self.assertEqual(session.calls[0][1]["json"]["variables"],
                         {"after": START, "before": START + 901, "confirm": True, "ids": [1, 2]})

    async def test_lookup_id_and_next_schedule(self):
        event = {"id": 20, "episode": 12, "airingAt": START + 86400}
        client, session = self.client(results(media(17, event=event)), results())
        found = await client.lookup_id("ANIME", 17)
        self.assertEqual(found.next_airing.airing_at, START + 86400)
        self.assertEqual(session.calls[0][1]["json"]["variables"], {"id": 17, "type": "ANIME"})
        self.clock.advance(3)
        self.assertIsNone(await client.lookup_id("MANGA", 18))

    async def test_server_outage_cools_down_without_retry(self):
        client, session = self.client(Response(status=503), results(media()))
        with self.assertRaises(AniListUnavailable):
            await client.discover("ANIME")
        self.clock.advance(3)
        with self.assertRaises(AniListRateLimited):
            await client.discover("ANIME")
        self.clock.advance(27)
        self.assertTrue(await client.discover("ANIME"))
        self.assertEqual(len(session.calls), 2)

    async def test_rate_budget_and_spacing(self):
        for _ in range(20):
            self.gate.admit()
            with self.assertRaises(AniListRateLimited):
                self.gate.admit()
            self.clock.advance(3)
        self.gate.admit()
        self.assertEqual(len(self.gate.sent), 20)
        # A reduced provider limit does not permit immediate bursts.
        self.gate.budget = 5
        self.clock.advance(3)
        with self.assertRaises(AniListRateLimited):
            self.gate.admit()

    async def test_bad_inputs_never_call_http(self):
        client, session = self.client()
        for call in (client.lookup("ANIME", ""), client.lookup("ANIME", "a" * 101),
                     client.lookup("OTHER", "title"), client.seasonal("NO", 2020),
                     client.selected_schedule(range(1, 22), START)):
            with self.assertRaises(ValueError):
                await call
        self.assertEqual(session.calls, [])

    async def test_production_session_has_no_cookie_or_proxy_auth(self):
        client = AniListClient(gate=self.gate)
        session = client._session_for_request()
        try:
            self.assertFalse(session.trust_env)
            self.assertNotIn("Authorization", session.headers)
            self.assertEqual(type(session.cookie_jar).__name__, "DummyCookieJar")
        finally:
            await client.close()
        self.assertTrue(session.closed)


class Schedule:
    def __init__(self, selected=(), premieres=()):
        self.selected = list(selected)
        self.premiere_events = list(premieres)
        self.calls = []
        self.failure = False

    async def selected_schedule(self, ids, now):
        self.calls.append(("selected", ids))
        if self.failure:
            raise AniListUnavailable("degraded")
        matching = tuple(e for e in self.selected if e.media_id in ids)
        confirmed = tuple(Media(e.media_id, "ANIME", e.title, e) for e in matching)
        return ScheduleSnapshot(confirmed, matching)

    async def premieres(self, now, confirm_ids=()):
        self.calls.append(("premieres", now))
        if self.failure:
            raise AniListUnavailable("degraded")
        confirmed = tuple(Media(e.media_id, "ANIME", e.title, e)
                          for e in self.premiere_events if e.media_id in confirm_ids)
        return ScheduleSnapshot(confirmed, tuple(e for e in self.premiere_events if e.airing_at > now))


class DispatcherTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = Clock()
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "announce.sqlite3"
        self.store = AnnouncementStore(self.path, GUILD)
        self.active = True
        self.messages = []
        self.event = Airing(10, 1, 2, START + 60, "Sample title")
        self.schedule = Schedule([self.event])
        self.dispatcher = self.make_dispatcher()

    def tearDown(self):
        self.store.close()
        self.directory.cleanup()

    def make_dispatcher(self):
        return AiringDispatcher(self.schedule, self.store,
                                clock=self.clock.wall, monotonic=self.clock.monotonic)

    def subscribe(self, selected=(1,), premieres=False, channel=CHANNEL):
        return self.store.configure(GUILD, channel, selected, premieres, now=self.clock.now - 1,
                                    authorized=True)

    async def resolve(self, guild, channel):
        return Destination(guild, channel, True, True)

    async def send(self, destination, message, *, allowed_mentions, still_allowed):
        self.assertTrue(still_allowed())
        self.messages.append((destination, message))
        self.assertFalse(allowed_mentions.everyone)
        self.assertFalse(allowed_mentions.users)
        self.assertFalse(allowed_mentions.roles)
        self.assertFalse(allowed_mentions.replied_user)

    async def tick(self, **kwargs):
        return await self.dispatcher.tick(kwargs.pop("guild_id", GUILD),
                                          enabled=kwargs.pop("enabled", lambda _: self.active),
                                          resolve_channel=kwargs.pop("resolve_channel", self.resolve),
                                          send=kwargs.pop("send", self.send), **kwargs)

    async def test_optin_future_observation_single_delivery_and_restart_dedup(self):
        self.subscribe()
        self.assertEqual(await self.tick(), 0)
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 1)
        self.assertIn("not streaming availability", self.messages[0][1].lower())
        # Re-open persistent state, then simulate revised provider schedule ID.
        self.store.close()
        self.store = AnnouncementStore(self.path, GUILD)
        self.dispatcher = self.make_dispatcher()
        self.schedule.selected = [Airing(11, 1, 2, self.clock.now + 60, "Same episode")]
        await self.tick()
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(len(self.messages), 1)

    async def test_uncertain_does_not_retry_after_restart(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)

        async def uncertain(*_, **__):
            raise TimeoutError

        self.assertEqual(await self.tick(send=uncertain), 0)
        self.assertEqual(self.store.db.execute("SELECT state FROM anilist_claims").fetchone(),
                         ("uncertain",))
        self.store.close()
        self.store = AnnouncementStore(self.path, GUILD)
        self.dispatcher = self.make_dispatcher()
        self.schedule.selected = [Airing(12, 1, 2, self.clock.now + 60, "Same episode")]
        await self.tick()
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])

    async def test_process_crash_claim_is_not_replayed(self):
        pref = self.subscribe()
        self.clock.advance(60)
        self.assertEqual(self.store.claim(GUILD, pref, [self.event], "selected", now=self.clock.now),
                         (self.event,))
        self.store.close()
        self.store = AnnouncementStore(self.path, GUILD)
        self.dispatcher = self.make_dispatcher()
        self.schedule.selected = [Airing(12, 1, 2, self.clock.now + 60, "Same episode")]
        await self.tick()
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])

    async def test_no_backfill_new_subscription_restart_and_stale_observation(self):
        self.clock.advance(120)
        self.subscribe()
        self.assertEqual(await self.tick(), 0)
        self.schedule.selected = [Airing(12, 1, 3, self.clock.now + 60, "Future")]
        self.clock.advance(60)
        # Same clock as airing; a new process never observed it in future.
        self.dispatcher = self.make_dispatcher()
        self.assertEqual(await self.tick(), 0)
        self.schedule.selected = [Airing(13, 1, 4, self.clock.now + 120, "Future")]
        self.clock.advance(60)
        await self.tick()
        self.clock.advance(240)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])

    async def test_preference_change_does_not_inherit_observation(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(10)
        self.store.configure(GUILD, CHANNEL, [1, 2], False, authorized=True, now=self.clock.now)
        self.clock.advance(50)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])

    async def test_no_config_permission_wrong_home_or_module_disabled(self):
        self.assertEqual(await self.tick(), 0)
        self.subscribe()
        self.active = False
        self.assertEqual(await self.tick(), 0)
        self.active = True
        self.assertEqual(await self.tick(guild_id=OTHER), 0)
        self.assertEqual(await self.tick(enabled=True), 0)
        self.assertEqual(self.schedule.calls, [])
        with self.assertRaises(ValueError):
            self.store.configure(GUILD, CHANNEL, [1], False, now=START)
        with self.assertRaises(ValueError):
            self.store.configure(OTHER, CHANNEL, [1], False, now=START, authorized=True)

    async def test_wrong_destination_or_revoke_during_resolve_no_send(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)

        async def wrong(guild, channel):
            return Destination(OTHER, channel, True, True)

        self.assertEqual(await self.tick(resolve_channel=wrong), 0)
        self.schedule.selected = [Airing(11, 1, 3, self.clock.now + 120, "Future")]
        self.clock.advance(60)
        await self.tick()
        self.clock.advance(60)

        async def revoke(guild, channel):
            self.active = False
            return Destination(guild, channel, True, True)

        self.assertEqual(await self.tick(resolve_channel=revoke), 0)
        self.assertEqual(self.messages, [])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM anilist_claims").fetchone(), (0,))

    async def test_preference_revoked_while_resolving_channel(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)

        async def changed(guild, channel):
            self.store.configure(guild, channel, [2], False, now=self.clock.now, authorized=True)
            return Destination(guild, channel, True, True)

        self.assertEqual(await self.tick(resolve_channel=changed), 0)
        self.assertEqual(self.messages, [])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM anilist_claims").fetchone(), (0,))

    async def test_preference_revoked_after_claim_before_actual_send(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)

        async def revoked(destination, message, *, allowed_mentions, still_allowed):
            self.store.configure(GUILD, CHANNEL, [], False, now=self.clock.now, authorized=True)
            self.assertFalse(still_allowed())
            raise PermissionError

        self.assertEqual(await self.tick(send=revoked), 0)
        self.assertEqual(self.messages, [])
        self.assertEqual(self.store.db.execute("SELECT state FROM anilist_claims").fetchone(),
                         ("uncertain",))

    async def test_selected_episode_rescheduled_outside_horizon_is_not_announced(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)
        self.schedule.selected = [Airing(10, 1, 2, self.clock.now + 86400, "Moved to tomorrow")]
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])
        self.assertFalse(self.dispatcher.pending["selected"])

    async def test_selected_reclassified_adult_missing_or_unknown_never_announces(self):
        # Real parser and dispatcher: first non-adult schedule, then a changed,
        # absent, or unknown classification from the authoritative current query.
        for i, second in enumerate((results(media(1, adult=True)), results(),
                                    results(media(1, adult=None)),
                                    results(media(1, event=None)))):
            self.clock.now = START
            self.clock.mono = 1000
            self.subscribe()
            event = {"id": 10 + i, "episode": 2, "airingAt": START + 60}
            session = Session(results(media(1, event=event)), second)
            client = AniListClient(session=session, gate=RateGate(self.clock.monotonic, self.clock.wall))
            self.dispatcher = AiringDispatcher(client, self.store,
                                               clock=self.clock.wall, monotonic=self.clock.monotonic)
            self.assertEqual(await self.tick(), 0)
            self.clock.advance(60)
            if i == 2:
                with self.assertRaises(AniListUnavailable):
                    await self.tick()
            else:
                self.assertEqual(await self.tick(), 0)
            self.assertEqual(self.messages, [])
            self.assertEqual(self.store.claim_count(GUILD), 0)

    async def test_premiere_reclassified_or_missing_confirmation_never_announces(self):
        self.subscribe(selected=(), premieres=True)
        initial = {"id": 77, "episode": 1, "airingAt": START + 60, "mediaId": 2,
                   "media": media(2)}
        session = Session(Response({"data": {"Page": {"airingSchedules": [initial]}}}),
                          Response({"data": {"Page": {"airingSchedules": []},
                                    "confirm": {"media": [media(2, adult=True)]}}}))
        client = AniListClient(session=session, gate=RateGate(self.clock.monotonic, self.clock.wall))
        self.dispatcher = AiringDispatcher(client, self.store,
                                           clock=self.clock.wall, monotonic=self.clock.monotonic)
        await self.tick()
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(session.calls[-1][1]["json"]["variables"]["ids"], [2])
        self.assertEqual(self.messages, [])

    async def test_reschedule_timestamp_passing_during_api_response_drops_old_notice(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)
        replacement = Airing(10, 1, 2, START + 62, "New time")

        async def delayed(ids, now):
            self.assertEqual(now, START + 60)
            self.clock.advance(3)
            return ScheduleSnapshot((Media(1, "ANIME", replacement.title, replacement),),
                                    (replacement,))

        self.schedule.selected_schedule = delayed
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])
        self.assertEqual(self.store.claim_count(GUILD), 0)

    async def test_uncertain_one_channel_does_not_block_other_destinations(self):
        self.subscribe()
        self.subscribe(channel=OTHER)
        await self.tick()
        self.clock.advance(60)
        callbacks = []

        async def partial(destination, message, *, allowed_mentions, still_allowed):
            callbacks.append(still_allowed)
            if destination.channel_id == CHANNEL:
                raise TimeoutError("private synthetic detail")
            await self.send(destination, message, allowed_mentions=allowed_mentions,
                            still_allowed=still_allowed)

        with self.assertLogs("anilist_announcements", level="WARNING") as logged:
            self.assertEqual(await self.tick(send=partial), 1)
        self.assertEqual(logged.output, [
            "WARNING:anilist_announcements:AniList announcement delivery uncertain (1 claims); no retry."
        ])
        self.assertNotIn("private synthetic detail", logged.output[0])
        self.assertNotIn(str(CHANNEL), logged.output[0])
        self.assertNotIn(self.event.title, logged.output[0])
        self.assertEqual([message[0].channel_id for message in self.messages], [OTHER])
        self.assertEqual(dict(self.store.db.execute("SELECT channel,state FROM anilist_claims")),
                         {str(CHANNEL): "uncertain", str(OTHER): "sent"})
        self.store.configure(GUILD, CHANNEL, [], False, now=self.clock.now, authorized=True)
        self.assertFalse(callbacks[0]())
        self.assertTrue(callbacks[1]())

    async def test_reschedule_and_api_failure_drop_old_notice(self):
        self.subscribe()
        await self.tick()
        self.clock.advance(60)
        self.schedule.selected = [Airing(10, 1, 2, self.clock.now + 60, "Rescheduled")]
        self.assertEqual(await self.tick(), 0)
        self.clock.advance(60)
        self.schedule.failure = True
        with self.assertRaises(AniListUnavailable):
            await self.tick()
        self.clock.advance(60)
        self.schedule.failure = False
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.messages, [])

    async def test_premiere_digest_does_not_duplicate_selected_and_is_bounded(self):
        self.subscribe(premieres=True)
        self.schedule.selected = [Airing(10, 1, 1, START + 120, "Selected premiere")]
        self.schedule.premiere_events = [
            Airing(20 + i, i, 1, START + 150, f"Premiere {i}") for i in range(1, 9)
        ]
        await self.tick()  # selected
        self.clock.advance(60)
        await self.tick()  # premiere observation
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 1)
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 5)
        self.assertNotIn("Premiere 1 •", self.messages[-1][1])
        self.assertEqual(self.messages[-1][1].count("• Episode"), 5)
        self.assertLess(len(self.messages[-1][1]), 2000)

    async def test_claim_capacity_fails_closed_without_eviction(self):
        self.subscribe()
        with self.store.db:
            self.store.db.executemany("INSERT INTO anilist_claims VALUES (?,?,1,'sent')",
                                      [(str(CHANNEL), i + 100) for i in range(MAX_CLAIMS)])
        await self.tick()
        self.clock.advance(60)
        self.assertEqual(await self.tick(), 0)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM anilist_claims").fetchone(),
                         (MAX_CLAIMS,))
        self.assertEqual(self.store.claim_status(GUILD),
                         {"used": MAX_CLAIMS, "limit": MAX_CLAIMS, "at_capacity": True})

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions only")
    async def test_state_created_private_and_symlink_refused(self):
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        link = self.path.parent / "alias.db"
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            AnnouncementStore(link, GUILD)
        unprivate = self.path.parent / "unprivate.db"
        unprivate.touch(mode=0o644)
        unprivate.chmod(0o644)
        with self.assertRaises(ValueError):
            AnnouncementStore(unprivate, GUILD)

    async def test_configuration_limits_and_idempotent_activation(self):
        pref = self.subscribe()
        self.clock.advance(1)
        self.assertEqual(self.subscribe(), pref)
        with self.assertRaises(ValueError):
            self.subscribe(selected=tuple(range(2, 22)), channel=OTHER)
        self.store.configure(GUILD, CHANNEL, [], False, authorized=True, now=self.clock.now)
        self.assertFalse(self.store.preferences(GUILD))
        self.store.close()
        with self.assertRaises(ValueError):
            AnnouncementStore(self.path, OTHER)
        self.store = AnnouncementStore(self.path, GUILD)


if __name__ == "__main__":
    unittest.main()
