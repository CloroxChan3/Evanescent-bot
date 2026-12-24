"""Pure projection of an already validated Media V2 envelope to deny policy.

No transport, Discord identity resolution, command registration, or activation.
The Media V2 validator and runtime registry remain separate release gates.
"""
from dataclasses import dataclass
import hashlib
import json
import re

from policy_v2 import (
    CATALOG_VERSION, MAX_RULES, POLICY_VERSION, CapabilityCatalog, Decision,
    PolicyError, evaluate, parse_policy,
)

MAX_REVISION = 2**53 - 1
MAX_DESIRED_BYTES = 64 * 1024
LEASE_SECONDS = 90
MAX_DENIES_PER_KIND = 50
_TARGET_KINDS = {
    "roles": "role", "members": "member", "channels": "channel", "threads": "thread",
}
_MODULE_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}", re.ASCII)
_SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}", re.ASCII)
_INSTANCE = re.compile(r"[0-9a-f]{32}", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)


class AdapterError(ValueError):
    """Invalid contract or projection; never fall back to an empty policy."""


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _id(value):
    return _match(_SNOWFLAKE, value) and int(value) < 2**64


def _revision(value):
    return type(value) is int and 1 <= value <= MAX_REVISION


def _exact(value, fields):
    return type(value) is dict and set(value) == set(fields)


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise AdapterError("Invalid normalized Media configuration.") from exc


@dataclass(frozen=True)
class MediaPolicyCatalog:
    """Trusted compiled mapping, never constructed from a received envelope."""

    capabilities: CapabilityCatalog
    modules: frozenset[str]
    schema: int = POLICY_VERSION
    wire_digest: str | None = None
    supported_modules: frozenset[str] = frozenset()
    supported_commands: frozenset[str] = frozenset()
    supported_workers: frozenset[str] = frozenset()

    def __post_init__(self):
        if (type(self.capabilities) is not CapabilityCatalog
                or self.capabilities.version != CATALOG_VERSION
                or type(self.modules) is not frozenset
                or not 1 <= len(self.modules) <= 64
                or not all(_match(_MODULE_NAME, module) for module in self.modules)
                or type(self.schema) is not int or self.schema not in {POLICY_VERSION, 3}
                or (self.schema == POLICY_VERSION and (self.wire_digest is not None or any("_" in m for m in self.modules)))
                or (self.schema == 3 and not _match(_DIGEST, self.wire_digest))
                or type(self.supported_modules) is not frozenset
                or type(self.supported_commands) is not frozenset
                or type(self.supported_workers) is not frozenset
                or not self.supported_workers <= {"anilist.airing-dispatch"}
                or any(w.split(".", 1)[0] not in self.supported_modules for w in self.supported_workers)
                or not self.supported_modules <= self.modules
                or not self.supported_commands <= self.capabilities.ids
                or any(c.split(".", 1)[0] not in self.supported_modules for c in self.supported_commands)):
            raise AdapterError("Invalid trusted Media catalog.")
        for capability in self.capabilities.ids:
            parts = capability.split(".")
            if len(parts) != 2 or parts[0] not in self.modules:
                raise AdapterError("Capability is not a canonical module.command.")

    def digest(self):
        # Schema 3 includes field ownership and reserved IDs; the digest is
        # built by the exact shared first-party wire validator in the caller.
        if self.schema == 3:
            return self.wire_digest
        return hashlib.sha256(_canonical({
            "schema": POLICY_VERSION,
            "modules": sorted(self.modules),
            "commands": sorted(self.capabilities.ids),
        })).hexdigest()


@dataclass(frozen=True)
class CurrentMediaLease:
    """Independently confirmed live lease, revision and digest.

    Never construct this from the cached policy being evaluated. A successful
    authoritative lookup and unexpired expected instance/epoch are required.
    """

    guild_id: str
    instance_id: str
    lease_epoch: int
    revision: int
    digest: str
    verified_current: bool


def _lease_valid(lease):
    return (type(lease) is CurrentMediaLease and lease.verified_current is True
            and _id(lease.guild_id) and _match(_INSTANCE, lease.instance_id)
            and _revision(lease.lease_epoch) and _revision(lease.revision)
            and _match(_DIGEST, lease.digest))


def _project(validated_envelope, catalog, lease):
    if type(catalog) is not MediaPolicyCatalog or not _lease_valid(lease):
        raise AdapterError("Trusted catalog or current lease unavailable.")
    envelope = validated_envelope
    if not _exact(envelope, {
        "schema", "guild_id", "instance_id", "lease_epoch", "revision", "digest",
        "catalog_digest", "lease_seconds", "desired",
    }):
        raise AdapterError("Invalid Media V2 envelope.")
    if (type(envelope["schema"]) is not int or envelope["schema"] != catalog.schema
            or type(envelope["lease_seconds"]) is not int
            or envelope["lease_seconds"] != LEASE_SECONDS
            or not _id(envelope["guild_id"]) or envelope["guild_id"] != lease.guild_id
            or not _match(_INSTANCE, envelope["instance_id"])
            or envelope["instance_id"] != lease.instance_id
            or not _revision(envelope["lease_epoch"])
            or envelope["lease_epoch"] != lease.lease_epoch
            or not _revision(envelope["revision"]) or envelope["revision"] != lease.revision
            or not _match(_DIGEST, envelope["digest"]) or envelope["digest"] != lease.digest
            or not _match(_DIGEST, envelope["catalog_digest"])
            or envelope["catalog_digest"] != catalog.digest()):
        raise AdapterError("Media V2 lease or catalog does not match.")

    desired = envelope["desired"]
    if (not _exact(desired, {"schema", "modules", "command_denies"})
            or type(desired["schema"]) is not int or desired["schema"] != catalog.schema):
        raise AdapterError("Invalid normalized desired configuration.")
    canonical = _canonical(desired)
    if (len(canonical) > MAX_DESIRED_BYTES
            or hashlib.sha256(canonical).hexdigest() != lease.digest):
        raise AdapterError("Desired configuration did not match validated digest.")

    modules = desired["modules"]
    if type(modules) is not dict or set(modules) != catalog.modules:
        raise AdapterError("Desired module catalog does not match.")
    enabled = set()
    for module, row in modules.items():
        if (not _exact(row, {"enabled", "settings"})
                or type(row["enabled"]) is not bool or type(row["settings"]) is not dict):
            raise AdapterError("Invalid desired module shape.")
        if row["enabled"]:
            enabled.add(module)

    denies = desired["command_denies"]
    if (type(denies) is not dict or len(denies) > len(catalog.capabilities.ids)
            or not set(denies) <= catalog.capabilities.ids):
        raise AdapterError("Unknown command deny capability.")
    rules = []
    for capability in sorted(denies):
        row = denies[capability]
        if not _exact(row, _TARGET_KINDS):
            raise AdapterError("Invalid deny dimensions.")
        if not any(row.values()):
            raise AdapterError("Noncanonical empty deny record.")
        for plural, kind in _TARGET_KINDS.items():
            ids = row[plural]
            if (type(ids) is not list or len(ids) > MAX_DENIES_PER_KIND
                    or not all(_id(value) for value in ids)
                    or ids != sorted(set(ids))):
                raise AdapterError("Invalid or noncanonical deny targets.")
            if len(rules) + len(ids) > MAX_RULES:
                raise AdapterError("Too many deny targets; never truncate rules.")
            rules.extend({"capability": capability, "target": {"kind": kind, "id": id}}
                         for id in ids)

    document = {
        "version": POLICY_VERSION,
        "catalog_version": catalog.capabilities.version,
        "guild_id": lease.guild_id,
        "revision": lease.revision,
        "rules": rules,
        # Media has no alias contract yet; never infer aliases from custom text.
        "aliases": [],
    }
    try:
        parse_policy(document, catalog.capabilities)
    except PolicyError as exc:
        raise AdapterError("Projected policy did not validate.") from exc
    return document, frozenset(enabled)


def to_policy_document(validated_envelope, *, catalog, lease):
    """Projection for offline inspection/testing, not an authorization grant."""
    document, _ = _project(validated_envelope, catalog, lease)
    return document


def evaluate_media_capability(capability, *, hard_allowed, validated_envelope, catalog,
                              lease, context, resolved):
    """Narrow an existing guard using validated desired policy and live evidence.

    The caller must first use the full Media V2 contract validator, then
    independently confirm a current lease and revision. Only the pure auth
    projection is defended here; settings and API responses are not activated.
    """
    if hard_allowed is not True:
        return Decision(False, "upstream-denied")
    try:
        document, enabled = _project(validated_envelope, catalog, lease)
    except AdapterError:
        return Decision(False, "policy-unavailable")
    if type(capability) is not str or capability not in catalog.capabilities.ids:
        return Decision(False, "capability-unavailable")
    if capability.split(".", 1)[0] not in enabled:
        return Decision(False, "module-disabled")
    return evaluate(capability, hard_allowed=hard_allowed, document=document,
                    catalog=catalog.capabilities, home_guild_id=lease.guild_id,
                    current_revision=lease.revision, context=context, resolved=resolved)
