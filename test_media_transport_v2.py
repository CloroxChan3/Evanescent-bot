"""Mock-only private Media transport contract tests."""
import asyncio
import copy
import gzip
import hashlib
import json
import unittest

import aiohttp
from multidict import CIMultiDict

from media_transport_v2 import MediaConfigTransportV2, MediaTransportError

GUILD = "123456789012345671"
INSTANCE = "a" * 32
CATALOG = "c" * 64
ORIGIN = "http://127.0.0.1:18419"
SCOPE_KEYS = {name: char * 43 for name, char in zip(
    ("member", "publisher", "owner", "config", "appeal", "moderation"), "ABCDEF",
)}


def wire(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


class FakeContent:
    def __init__(self, body):
        self.body = body
        self.read_calls = 0

    async def iter_chunked(self, size):
        self.read_calls += 1
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]


_DEFAULT_LENGTH = object()


class FakeResponse:
    def __init__(self, body=b"{}", status=200, *, content_type="application/json",
                 content_length=_DEFAULT_LENGTH, delay=0, headers=()):
        self.status = status
        self.headers = CIMultiDict(headers)
        self.content_type = content_type
        self.content_length = len(body) if content_length is _DEFAULT_LENGTH else content_length
        self.content = FakeContent(body)
        self.delay = delay

    async def __aenter__(self):
        if self.delay:
            await asyncio.sleep(self.delay)
        return self

    async def __aexit__(self, *_):
        return False


class FakeSession:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.trust_env = False
        self.auth = None
        self._default_proxy = None
        self._default_proxy_auth = None
        self.headers = {}
        self.cookie_jar = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.handler(url, kwargs)


class ContractStub:
    """Strict small fixture; production injects the exact vendored Media validator."""

    SCHEMA = 3
    LEASE_SECONDS = 90
    MAX_POLL_BYTES = 2048
    MAX_ACK_BYTES = 8192
    MAX_ENVELOPE_BYTES = 64 * 1024 + 2048
    MAX_REVISION = 2**53 - 1

    @staticmethod
    def catalog_digest():
        return CATALOG

    @staticmethod
    def desired_digest(value):
        return hashlib.sha256(wire(value)).hexdigest()

    @staticmethod
    def validate_lease_request(value, *, guild_id):
        if value["guild_id"] != guild_id:
            raise ValueError
        return dict(value)

    @staticmethod
    def validate_poll(value, *, guild_id, instance_id, lease_epoch):
        if (value["guild_id"], value["instance_id"], value["lease_epoch"]) != (
            guild_id, instance_id, lease_epoch,
        ):
            raise ValueError
        return dict(value)

    @classmethod
    def validate_envelope(cls, value, *, guild_id, instance_id, lease_epoch,
                          min_revision=1, previous_digest=None):
        if (value["guild_id"], value["instance_id"], value["lease_epoch"]) != (
            guild_id, instance_id, lease_epoch,
        ) or value["revision"] < min_revision:
            raise ValueError
        if value["revision"] == min_revision and previous_digest is not None:
            if value["digest"] != previous_digest:
                raise ValueError
        if value["digest"] != cls.desired_digest(value["desired"]):
            raise ValueError
        return copy.deepcopy(value)

    @staticmethod
    def validate_ack(report, *, expected, last_sequence, lease_current):
        if lease_current is not True or report["sequence"] <= last_sequence:
            raise ValueError
        if set(report) != {"schema", "guild_id", "instance_id", "lease_epoch", "revision",
                           "digest", "catalog_digest", "sequence", "supported_modules",
                           "supported_commands", "supported_workers", "modules"}:
            raise ValueError
        if any(report[key] != expected[key] for key in (
            "schema", "guild_id", "instance_id", "lease_epoch", "revision", "digest", "catalog_digest"
        )):
            raise ValueError
        return copy.deepcopy(report)


def envelope(revision=4, epoch=2):
    desired = {"schema": 3, "modules": {}, "command_denies": {}}
    return {"schema": 3, "guild_id": GUILD, "instance_id": INSTANCE, "lease_epoch": epoch,
            "revision": revision, "digest": ContractStub.desired_digest(desired),
            "catalog_digest": CATALOG, "lease_seconds": 90, "desired": desired}


def report(expected):
    value = {k: expected[k] for k in ("schema", "guild_id", "instance_id", "lease_epoch",
                                       "revision", "digest", "catalog_digest")}
    return {**value, "sequence": 1, "supported_modules": [], "supported_commands": [],
            "supported_workers": [], "modules": {}}


class Harness:
    def __init__(self):
        self.expected = envelope()
        self.hook = None
        self.session = FakeSession(self.respond)
        self.transport = self.make()

    def make(self, **kwargs):
        return MediaConfigTransportV2(**{
            "mode": "v2", "session": self.session, "origin": ORIGIN, "guild_id": GUILD,
            "instance_id": INSTANCE, "config_key": SCOPE_KEYS["config"], "contract": ContractStub,
            **kwargs,
        })

    def respond(self, url, request):
        data = json.loads(request["data"])
        endpoint = url.split("/")[-2]
        if self.hook:
            answer = self.hook(endpoint, data)
            if answer is not None:
                return answer
        if endpoint == "lease":
            return FakeResponse(wire({**data, "lease_epoch": self.expected["lease_epoch"]}))
        if endpoint == "poll":
            return FakeResponse(wire(self.expected))
        if endpoint == "authority":
            return FakeResponse(wire({**data, "current": True}))
        if endpoint == "ack":
            return FakeResponse(wire({"schema": 3, "revision": data["revision"],
                                      "sequence": data["sequence"], "accepted": True}))
        raise AssertionError("Unknown synthetic endpoint")


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_private_config_transport_endpoints(self):
        h = Harness()
        binding = await h.transport.acquire_lease()
        self.assertEqual(binding.lease_epoch, 2)
        self.assertEqual(json.loads(await h.transport.poll(binding)), h.expected)
        proof = await h.transport.confirm_authority(binding, 4, h.expected["digest"])
        self.assertTrue(proof.verified_current)
        self.assertEqual(proof.revision, 4)
        receipt = await h.transport.acknowledge(binding, report(h.expected), expected=h.expected,
                                                 last_sequence=0)
        self.assertEqual(receipt, {"schema": 3, "revision": 4, "sequence": 1, "accepted": True})
        endpoints = [url.split("/")[-2] for url, _ in h.session.calls]
        self.assertEqual(endpoints, ["lease", "poll", "authority", "authority", "ack"])
        for url, kwargs in h.session.calls:
            self.assertTrue(url.startswith(ORIGIN + "/api/discord/v1/config/v2/"))
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer " + SCOPE_KEYS["config"])
            self.assertEqual(kwargs["headers"]["Content-Type"], "application/json")
            self.assertIs(kwargs["allow_redirects"], False)
            self.assertIsNone(kwargs["proxy"])
            self.assertIs(kwargs["auto_decompress"], False)
            self.assertEqual(kwargs["headers"]["Accept-Encoding"], "identity")

    async def test_construction_scope_origin_mode_session_fail_closed(self):
        h = Harness()
        for override in ({"mode": "v1"}, {"origin": "https://img.evanescent.cool/path"},
                         {"origin": "http://localhost:18419"}, {"origin": "http://127.0.0.1:99999"},
                         {"origin": "https://evil.invalid"}, {"timeout_seconds": float("inf")},
                         {"config_key": "invalid"}, {"config_key": ""},
                         {"config_key": {"member": SCOPE_KEYS["member"]}}):
            with self.subTest(override=list(override)), self.assertRaises(MediaTransportError):
                h.make(**override)
        h.session.trust_env = True
        with self.assertRaises(MediaTransportError):
            h.make()
        h.session.trust_env = False
        h.session.headers["Authorization"] = "synthetic"
        with self.assertRaises(MediaTransportError):
            h.make()
        self.assertEqual(h.session.calls, [])
        # The transport constructor cannot receive credentials for any other scope.
        with self.assertRaises(TypeError):
            h.make(scope_keys=SCOPE_KEYS)

    async def test_proxy_and_compression_fail_before_body_read(self):
        h = Harness()
        for field, value in (("_default_proxy", "http://127.0.0.1:1"),
                             ("_default_proxy_auth", object())):
            setattr(h.session, field, value)
            with self.assertRaises(MediaTransportError):
                h.make()
            with self.assertRaises(MediaTransportError):
                await h.transport.acquire_lease()
            setattr(h.session, field, None)
        self.assertEqual(h.session.calls, [])
        # Real pinned aiohttp session, constructed locally without sending.
        async with aiohttp.ClientSession(proxy="http://127.0.0.1:1") as session:
            with self.assertRaises(MediaTransportError):
                h.make(session=session)
        for headers in ((("Content-Encoding", "gzip"),),
                        (("Content-Encoding", "identity"), ("content-encoding", "gzip")),
                        (("Content-Encoding", "br"),)):
            response = FakeResponse(gzip.compress(b"x" * 100000), headers=headers)
            h.hook = lambda *_: response
            with self.assertRaises(MediaTransportError) as raised:
                await h.transport.acquire_lease()
            self.assertEqual(raised.exception.reason, "unexpected-content-encoding")
            self.assertEqual(response.content.read_calls, 0)

    async def test_invalid_lease_response_identity_schema_and_types(self):
        for changes in ({"schema": 2}, {"lease_epoch": True}, {"guild_id": "123456789012345672"},
                        {"instance_id": "b"*32}, {"catalog_digest": "d"*64}, {"unknown": 0}):
            h = Harness()
            h.hook = lambda endpoint, data: FakeResponse(wire({**data, "lease_epoch": 2, **changes}))
            with self.subTest(changes=changes), self.assertRaises(MediaTransportError):
                await h.transport.acquire_lease()
            self.assertEqual(len(h.session.calls), 1)

    async def test_unexpected_status_does_not_read_response_or_redirect(self):
        for status in (201, 302, 401, 403, 404, 409, 429, 500):
            h = Harness()
            response = FakeResponse(b"synthetic-untrusted-body", status=status)
            h.hook = lambda *_: response
            with self.subTest(status=status), self.assertRaises(MediaTransportError) as raised:
                await h.transport.acquire_lease()
            self.assertEqual(raised.exception.status, status)
            self.assertNotIn("synthetic-untrusted-body", str(raised.exception))
            self.assertEqual(response.content.read_calls, 0)
            self.assertEqual(len(h.session.calls), 1)

    async def test_duplicate_json_invalid_encoding_and_size(self):
        for response in (FakeResponse(b'{"schema":3,"schema":2}'), FakeResponse(b'\xff'),
                         FakeResponse(b'{"x":NaN}'), FakeResponse(b"x"*2049),
                         FakeResponse(b"x"*2049, content_length=None),
                         FakeResponse(b"{}", content_type="text/html")):
            h = Harness()
            h.hook = lambda *_: response
            with self.subTest(response=response), self.assertRaises(MediaTransportError):
                await h.transport.acquire_lease()

    async def test_poll_revision_floor_and_digest_changes_denied(self):
        h = Harness()
        binding = await h.transport.acquire_lease()
        with self.assertRaises(MediaTransportError):
            await h.transport.poll(binding, min_revision=5)
        with self.assertRaises(MediaTransportError):
            await h.transport.poll(binding, min_revision=4, previous_digest="0"*64)
        for changes in ({"revision": True}, {"lease_seconds": 120},
                        {"lease_epoch": 3}, {"schema": 2}, {"catalog_digest": "d"*64},
                        {"digest": "0"*64}, {"unknown": False}):
            h.hook = lambda endpoint, data: FakeResponse(wire({**h.expected, **changes}))
            with self.subTest(changes=changes), self.assertRaises(MediaTransportError):
                await h.transport.poll(binding)

    async def test_authority_requires_exact_current_response_and_new_request(self):
        h = Harness()
        binding = await h.transport.acquire_lease()
        for changes in ({"current": 1}, {"current": False}, {"revision": 5},
                        {"digest": "0"*64}, {"lease_epoch": 3}, {"unknown": 1}):
            h.hook = lambda endpoint, data: FakeResponse(wire({**data, "current": True, **changes}))
            with self.subTest(changes=changes), self.assertRaises(MediaTransportError):
                await h.transport.confirm_authority(binding, 4, h.expected["digest"])
        h.hook = None
        before = len(h.session.calls)
        await h.transport.confirm_authority(binding, 4, h.expected["digest"])
        await h.transport.confirm_authority(binding, 4, h.expected["digest"])
        self.assertEqual(len(h.session.calls), before + 2)

    async def test_ack_requires_valid_report_and_exact_receipt(self):
        h = Harness()
        binding = await h.transport.acquire_lease()
        invalid = {**report(h.expected), "scope_keys": []}
        with self.assertRaises(MediaTransportError):
            await h.transport.acknowledge(binding, invalid, expected=h.expected, last_sequence=0)
        self.assertNotIn("/ack/", " ".join(url for url, _ in h.session.calls))
        for changes in ({"accepted": 1}, {"accepted": False}, {"sequence": 2},
                        {"revision": 6}, {"unknown": True}):
            h.hook = lambda endpoint, data: (FakeResponse(wire({
                "schema": 3, "revision": 4, "sequence": 1, "accepted": True, **changes,
            })) if endpoint == "ack" else None)
            with self.subTest(changes=changes), self.assertRaises(MediaTransportError):
                await h.transport.acknowledge(binding, report(h.expected),
                                             expected=h.expected, last_sequence=0)

    async def test_new_lease_fences_old_binding(self):
        h = Harness()
        old = await h.transport.acquire_lease()
        h.expected = envelope(epoch=3)
        new = await h.transport.acquire_lease()
        self.assertEqual(new.lease_epoch, 3)
        before = len(h.session.calls)
        with self.assertRaises(MediaTransportError):
            await h.transport.poll(old)
        self.assertEqual(len(h.session.calls), before)

    async def test_bounded_timeout_and_sanitized_transport_exception(self):
        h = Harness()
        fast = h.make(timeout_seconds=0.001)
        h.hook = lambda *_: FakeResponse(b"{}", delay=0.05)
        with self.assertRaises(MediaTransportError):
            await fast.acquire_lease()

        def fail(*_):
            raise RuntimeError("synthetic " + SCOPE_KEYS["config"])

        h.session.handler = fail
        with self.assertRaises(MediaTransportError) as raised:
            await h.transport.acquire_lease()
        self.assertNotIn(SCOPE_KEYS["config"], str(raised.exception))
        self.assertNotIn(ORIGIN, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
