"""Trusted CONFIG-only transport for the product-V2, wire-schema-3 service.

The session is injected; importing or constructing this object performs no
network operation. Do not use it in a legacy-mode worker.
"""
import asyncio
from dataclasses import dataclass
import json
import math
import re
from urllib.parse import urlsplit

import aiohttp

from policy_config_adapter_v2 import CurrentMediaLease

WIRE_SCHEMA = 3
LEASE_SECONDS = 90
MAX_REVISION = 2**53 - 1
MAX_POLL_BYTES = 2048
MAX_ACK_BYTES = 8192
MAX_ENVELOPE_BYTES = 64 * 1024 + 2048
_PREFIX = "/api/discord/v1/config/v2/"
_KEY = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
_SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}", re.ASCII)
_INSTANCE = re.compile(r"[0-9a-f]{32}", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)


class MediaTransportError(RuntimeError):
    """Sanitized transport failure; no response body or credential is retained."""

    def __init__(self, reason, status=None):
        self.reason = reason
        self.status = status
        super().__init__(f"V2 configuration service: {reason}.")


def _hex(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _id(value):
    return _hex(_SNOWFLAKE, value) and int(value) < 2**64


def _revision(value, minimum=1):
    return type(value) is int and minimum <= value <= MAX_REVISION


def _origin(value):
    if type(value) is str and value == "https://img.evanescent.cool":
        return value
    if type(value) is not str or not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", value):
        raise MediaTransportError("invalid-origin")
    try:
        parsed = urlsplit(value)
        if not 1 <= parsed.port <= 65535:
            raise ValueError
    except (ValueError, TypeError):
        raise MediaTransportError("invalid-origin") from None
    return value


def _canonical(value, limit):
    try:
        raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, OverflowError, RecursionError):
        raise MediaTransportError("invalid-json") from None
    if not 0 < len(raw) <= limit:
        raise MediaTransportError("body-limit")
    return raw


def _decode(raw, limit):
    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        raise MediaTransportError("body-limit")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise MediaTransportError("duplicate-json-field")
            result[key] = value
        return result

    def constant(_):
        raise MediaTransportError("invalid-number")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    except MediaTransportError:
        raise
    except (UnicodeError, ValueError, RecursionError, OverflowError):
        raise MediaTransportError("invalid-json") from None


def _timeout(value):
    try:
        return type(value) in {int, float} and math.isfinite(value) and 0 < value <= 5
    except (OverflowError, ValueError):
        return False


def _session_safe(session):
    # Pass a trusted TLS-verifying session with no proxy environment/default
    # auth or cookies. Reject changes to those properties before each request.
    try:
        return (session.trust_env is False and session.auth is None
                # Pinned aiohttp 3.14.5: proxy=None falls back to these defaults.
                and session._default_proxy is None and session._default_proxy_auth is None
                and not any(str(header).casefold() in {"authorization", "cookie", "proxy-authorization"}
                            for header in session.headers)
                and len(session.cookie_jar) == 0
                and callable(session.post))
    except (AttributeError, TypeError, ValueError):
        return False


@dataclass(frozen=True)
class LeaseBinding:
    guild_id: str
    instance_id: str
    lease_epoch: int
    catalog_digest: str


class MediaConfigTransportV2:
    """Fixed origin and CONFIG bearer, exact schema, no redirect or fallback."""

    def __init__(self, *, mode, session, origin, guild_id, instance_id, config_key,
                 contract, timeout_seconds=3.0):
        if (type(mode) is not str or mode != "v2" or not _id(guild_id)
                or not _hex(_INSTANCE, instance_id)
                or not _hex(_KEY, config_key)
                or not _timeout(timeout_seconds)
                or not _session_safe(session)):
            raise MediaTransportError("invalid-transport-configuration")
        try:
            if (type(contract.SCHEMA) is not int or contract.SCHEMA != WIRE_SCHEMA
                    or contract.LEASE_SECONDS != LEASE_SECONDS
                    or contract.MAX_POLL_BYTES != MAX_POLL_BYTES
                    or contract.MAX_ACK_BYTES != MAX_ACK_BYTES
                    or contract.MAX_ENVELOPE_BYTES != MAX_ENVELOPE_BYTES
                    or contract.MAX_REVISION != MAX_REVISION):
                raise MediaTransportError("incompatible-contract")
            catalog_digest = contract.catalog_digest()
            if (not _hex(_DIGEST, catalog_digest)
                    or not all(callable(getattr(contract, name, None)) for name in (
                        "validate_lease_request", "validate_poll", "validate_envelope",
                        "validate_ack", "desired_digest",
                    ))):
                raise MediaTransportError("incompatible-contract")
        except MediaTransportError:
            raise
        except Exception:
            raise MediaTransportError("incompatible-contract") from None
        self._session = session
        self._origin = _origin(origin)
        self._guild_id = guild_id
        self._instance_id = instance_id
        self._config_key = config_key
        self._contract = contract
        self._catalog_digest = catalog_digest
        self._timeout = timeout_seconds
        self._binding = None
        self._lease_lock = asyncio.Lock()

    def _config_metadata(self):
        return {"schema": WIRE_SCHEMA, "guild_id": self._guild_id,
                "instance_id": self._instance_id, "catalog_digest": self._catalog_digest}

    def _binding_metadata(self, binding):
        if (type(binding) is not LeaseBinding or binding != self._binding
                or not _revision(binding.lease_epoch)):
            raise MediaTransportError("lease-unavailable")
        return {**self._config_metadata(), "lease_epoch": binding.lease_epoch}

    @staticmethod
    def _same_fields(value, expected):
        return (type(value) is dict and set(value) == set(expected)
                and all(type(value[field]) is type(expected[field])
                        and value[field] == expected[field] for field in expected))

    async def _post(self, endpoint, payload, request_limit, response_limit):
        if endpoint not in {"lease", "poll", "authority", "ack"}:
            raise MediaTransportError("invalid-endpoint")
        if not _session_safe(self._session):
            raise MediaTransportError("session-unavailable")
        raw = _canonical(payload, request_limit)
        headers = {"Authorization": f"Bearer {self._config_key}",
                   "Content-Type": "application/json", "Accept": "application/json",
                   "Accept-Encoding": "identity"}
        try:
            async with asyncio.timeout(self._timeout):
                async with self._session.post(
                    self._origin + _PREFIX + endpoint + "/", data=raw, headers=headers,
                    allow_redirects=False, proxy=None, auto_decompress=False,
                    timeout=aiohttp.ClientTimeout(total=self._timeout),
                ) as response:
                    status = response.status
                    if type(status) is not int or status != 200:
                        safe_status = status if type(status) is int and 100 <= status <= 599 else None
                        reason = {
                            401: "authentication-denied", 403: "scope-denied",
                            404: "disabled-or-unavailable", 409: "stale-or-conflicted",
                            429: "rate-limited",
                        }.get(safe_status, "unexpected-response")
                        raise MediaTransportError(reason, safe_status)
                    encodings = response.headers.getall("Content-Encoding", [])
                    if len(encodings) > 1 or (encodings and encodings[0].strip().casefold() != "identity"):
                        raise MediaTransportError("unexpected-content-encoding")
                    if response.content_type != "application/json":
                        raise MediaTransportError("unexpected-content-type")
                    size = response.content_length
                    if size is not None and (type(size) is not int or not 0 < size <= response_limit):
                        raise MediaTransportError("body-limit")
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(8192):
                        if type(chunk) is not bytes or len(data) + len(chunk) > response_limit:
                            raise MediaTransportError("body-limit")
                        data.extend(chunk)
                    return _decode(bytes(data), response_limit)
        except MediaTransportError:
            raise
        except Exception:
            # Never expose aiohttp errors, server content, URL or request headers.
            raise MediaTransportError("request-unavailable") from None

    async def acquire_lease(self):
        async with self._lease_lock:
            self._binding = None
            request = self._config_metadata()
            try:
                normal = self._contract.validate_lease_request(request, guild_id=self._guild_id)
                if not self._same_fields(normal, request):
                    raise MediaTransportError("invalid-lease-request")
                response = await self._post("lease", request, MAX_POLL_BYTES, MAX_POLL_BYTES)
                if (type(response) is not dict or not _revision(response.get("lease_epoch"))
                        or not self._same_fields(response, {**request, "lease_epoch": response["lease_epoch"]})):
                    raise MediaTransportError("invalid-lease-response")
                binding = LeaseBinding(self._guild_id, self._instance_id,
                                       response["lease_epoch"], self._catalog_digest)
                self._binding = binding
                return binding
            except MediaTransportError:
                raise
            except Exception:
                raise MediaTransportError("invalid-lease-response") from None

    def _validated_envelope(self, binding, value, min_revision=1, previous_digest=None):
        metadata = self._binding_metadata(binding)
        if (not _revision(min_revision) or
                (previous_digest is not None and not _hex(_DIGEST, previous_digest))):
            raise MediaTransportError("invalid-revision-floor")
        try:
            if (type(value) is not dict
                    or set(value) != set(metadata) | {"revision", "digest", "lease_seconds", "desired"}
                    or any(type(value[field]) is not type(expected) or value[field] != expected
                           for field, expected in metadata.items())
                    or not _revision(value["revision"], min_revision)
                    or not _hex(_DIGEST, value["digest"])
                    or type(value["lease_seconds"]) is not int or value["lease_seconds"] != LEASE_SECONDS):
                raise MediaTransportError("invalid-envelope")
            normalized = self._contract.validate_envelope(
                value, guild_id=binding.guild_id, instance_id=binding.instance_id,
                lease_epoch=binding.lease_epoch, min_revision=min_revision,
                previous_digest=previous_digest,
            )
            if (type(normalized) is not dict
                    or set(normalized) != set(metadata) | {"revision", "digest", "lease_seconds", "desired"}
                    or any(type(normalized[field]) is not type(expected) or normalized[field] != expected
                           for field, expected in metadata.items())
                    or not _revision(normalized["revision"], min_revision)
                    or not _hex(_DIGEST, normalized["digest"])
                    or type(normalized["lease_seconds"]) is not int
                    or normalized["lease_seconds"] != LEASE_SECONDS
                    or normalized["digest"] != self._contract.desired_digest(normalized["desired"])
                    or (previous_digest is not None and normalized["revision"] == min_revision
                        and normalized["digest"] != previous_digest)):
                raise MediaTransportError("invalid-envelope")
            return normalized
        except MediaTransportError:
            raise
        except Exception:
            raise MediaTransportError("invalid-envelope") from None

    async def poll(self, binding, *, min_revision=1, previous_digest=None):
        request = self._binding_metadata(binding)
        try:
            normal = self._contract.validate_poll(
                request, guild_id=binding.guild_id, instance_id=binding.instance_id,
                lease_epoch=binding.lease_epoch,
            )
            if not self._same_fields(normal, request):
                raise MediaTransportError("invalid-poll")
            response = await self._post("poll", request, MAX_POLL_BYTES, MAX_ENVELOPE_BYTES)
            normalized = self._validated_envelope(binding, response, min_revision, previous_digest)
            return _canonical(normalized, MAX_ENVELOPE_BYTES)
        except MediaTransportError:
            raise
        except Exception:
            raise MediaTransportError("invalid-poll") from None

    async def confirm_authority(self, binding, revision, digest):
        """Fresh scoped server confirmation; no cached envelope self-proof."""
        metadata = self._binding_metadata(binding)
        if not _revision(revision) or not _hex(_DIGEST, digest):
            raise MediaTransportError("invalid-authority-request")
        request = {**metadata, "revision": revision, "digest": digest}
        response = await self._post("authority", request, MAX_POLL_BYTES, MAX_POLL_BYTES)
        self._binding_metadata(binding)
        if not self._same_fields(response, {**request, "current": True}):
            raise MediaTransportError("invalid-authority-response")
        return CurrentMediaLease(binding.guild_id, binding.instance_id, binding.lease_epoch,
                                 revision, digest, True)

    async def acknowledge(self, binding, report, *, expected, last_sequence):
        snapshot = self._validated_envelope(binding, expected)
        if not _revision(last_sequence, minimum=0):
            raise MediaTransportError("invalid-ack-sequence")
        try:
            proof = await self.confirm_authority(binding, snapshot["revision"], snapshot["digest"])
            normalized = self._contract.validate_ack(
                report, expected=snapshot, last_sequence=last_sequence,
                lease_current=proof.verified_current,
            )
            # The shared validator checks catalog support lists and statuses.
            if (type(normalized) is not dict or not _revision(normalized.get("sequence"))
                    or normalized["sequence"] <= last_sequence
                    or normalized.get("revision") != snapshot["revision"]
                    or normalized.get("digest") != snapshot["digest"]):
                raise MediaTransportError("invalid-ack")
            response = await self._post("ack", normalized, MAX_ACK_BYTES, MAX_POLL_BYTES)
            self._binding_metadata(binding)
            if not self._same_fields(response, {"schema": WIRE_SCHEMA, "revision": snapshot["revision"],
                                                 "sequence": normalized["sequence"], "accepted": True}):
                raise MediaTransportError("invalid-ack-response")
            return response
        except MediaTransportError:
            raise
        except Exception:
            raise MediaTransportError("invalid-ack") from None
