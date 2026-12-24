"""Pure V2 configuration runtime: injected boundaries, no actual I/O or bot code."""
from dataclasses import dataclass
import json
import math
import re
import threading

from policy_config_adapter_v2 import (
    CurrentMediaLease, LEASE_SECONDS, MAX_DESIRED_BYTES, MAX_REVISION,
    MediaPolicyCatalog, evaluate_media_capability, to_policy_document,
)
from policy_v2 import ActorContext, Decision, ResolvedTargets

MAX_ENVELOPE_BYTES = MAX_DESIRED_BYTES + 2048
MAX_ACK_BYTES = 8 * 1024
MAX_INVOCATION_EVIDENCE_SECONDS = 5
STATUS_REASONS = {
    "disabled": frozenset({"disabled"}),
    "pending": frozenset({"awaiting_apply"}),
    "active": frozenset({"none"}),
    "blocked": frozenset({
        "missing_settings", "missing_intent", "missing_permission", "invalid_target",
        "unavailable_dependency", "provider_unavailable", "runtime_unavailable",
    }),
    "unsupported": frozenset({"unsupported_module"}),
    "stale": frozenset({"expired_lease", "revision_changed"}),
}
_SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}", re.ASCII)
_INSTANCE = re.compile(r"[0-9a-f]{32}", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)


class RuntimeConfigError(ValueError):
    """Invalid runtime inputs or unavailable V2 state."""


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _snowflake(value):
    return _match(_SNOWFLAKE, value) and int(value) < 2**64


def _integer(value, minimum=1):
    return type(value) is int and minimum <= value <= MAX_REVISION


def _canonical(value, limit):
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise RuntimeConfigError("Invalid metadata.") from exc
    if not 0 < len(raw) <= limit:
        raise RuntimeConfigError("Metadata too large.")
    return raw


def _decode(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_ENVELOPE_BYTES:
        raise RuntimeConfigError("Invalid V2 response size.")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise RuntimeConfigError("Duplicate V2 field.")
            result[key] = value
        return result

    def constant(_value):
        raise RuntimeConfigError("Invalid JSON number.")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, UnicodeError, RecursionError, OverflowError) as exc:
        raise RuntimeConfigError("Invalid V2 response.") from exc


@dataclass(frozen=True)
class InvocationEvidence:
    """Complete evidence bound to the actual trusted interaction.

    observed_at is the oldest monotonic-seconds observation of actor, roles,
    location and rule references, not the time this wrapper was constructed.
    The trusted adapter must supply the independently observed interaction ID,
    capability and hard decision; this library cannot attest Discord itself.
    """

    interaction_id: str
    capability: str
    observed_at: float
    context: ActorContext
    resolved: ResolvedTargets


def _invocation_valid(evidence, interaction_id, capability, now):
    if (type(evidence) is not InvocationEvidence or not _snowflake(interaction_id)
            or not _snowflake(evidence.interaction_id)
            or evidence.interaction_id != interaction_id
            or type(evidence.capability) is not str or evidence.capability != capability
            or type(evidence.context) is not ActorContext
            or type(evidence.resolved) is not ResolvedTargets
            or type(evidence.observed_at) not in {int, float}):
        return False
    try:
        return (math.isfinite(evidence.observed_at)
                and evidence.observed_at >= 0
                and 0 <= now - evidence.observed_at < MAX_INVOCATION_EVIDENCE_SECONDS)
    except (OverflowError, ValueError):
        return False


@dataclass(frozen=True)
class PreparedSnapshot:
    """Immutable normalized config candidate; readiness inspection only."""

    envelope_bytes: bytes
    revision: int
    digest: str
    deadline: float

    def envelope(self):
        """A fresh copy. Mutating it cannot mutate the candidate."""
        return json.loads(self.envelope_bytes)


@dataclass(frozen=True)
class AppliedSnapshot:
    prepared: PreparedSnapshot
    statuses: tuple[tuple[str, str, str], ...]

    def module_active(self, module):
        return any(name == module and state == "active" for name, state, _ in self.statuses)


@dataclass(frozen=True)
class RefreshResult:
    applied: bool
    reason: str
    revision: int | None = None


def _normalize_statuses(statuses, catalog, desired):
    if type(statuses) is not dict or set(statuses) != catalog.modules:
        raise RuntimeConfigError("Incomplete module statuses.")
    result = {}
    for module in sorted(catalog.modules):
        row = statuses[module]
        if type(row) is not dict or set(row) != {"state", "reason"}:
            raise RuntimeConfigError("Invalid module status fields.")
        state, reason = row["state"], row["reason"]
        if (type(state) is not str or type(reason) is not str
                or reason not in STATUS_REASONS.get(state, ())):
            raise RuntimeConfigError("Unknown module status.")
        enabled = desired["modules"][module]["enabled"]
        if (not enabled and state != "disabled") or (enabled and state == "disabled"):
            raise RuntimeConfigError("Status contradicts desired state.")
        result[module] = {"state": state, "reason": reason}
    return result


class ConfigRuntimeV2:
    """One explicitly selected optional V2 gate. V1 cannot be fetched here.

    Callbacks are trusted integration boundaries. transport(poll) returns raw
    bytes; validators implement the reconciled Media V2 contract; authority()
    returns independently checked current lease/revision/digest evidence;
    status_resolver(prepared) makes a pure readiness/status assessment. No
    callback is run with a mutable stored snapshot. Callbacks must not mutate
    bot state or perform command effects.
    """

    def __init__(self, *, mode, catalog, guild_id, instance_id, lease_epoch,
                 last_ack_sequence, transport, validate_envelope, validate_ack,
                 authority, status_resolver, clock, min_revision=1, previous_digest=None):
        if (type(mode) is not str or mode != "v2" or type(catalog) is not MediaPolicyCatalog
                or not _snowflake(guild_id) or not _match(_INSTANCE, instance_id)
                or not _integer(lease_epoch) or not _integer(last_ack_sequence, minimum=0)
                or not _integer(min_revision)
                or (previous_digest is not None and not _match(_DIGEST, previous_digest))
                or (last_ack_sequence > 0 and previous_digest is None)
                or not all(callable(callback) for callback in (
                    transport, validate_envelope, validate_ack, authority, status_resolver, clock,
                ))):
            raise RuntimeConfigError("Invalid explicit V2 runtime configuration.")
        self._catalog = catalog
        self._guild_id = guild_id
        self._instance_id = instance_id
        self._epoch = lease_epoch
        self._transport = transport
        self._validate_envelope = validate_envelope
        self._validate_ack = validate_ack
        self._authority = authority
        self._status_resolver = status_resolver
        self._clock = clock
        self._lock = threading.RLock()
        self._generation = 0
        self._revision_floor = min_revision
        self._floor_digest = previous_digest
        self._last_sequence = last_ack_sequence
        self._last_clock = None
        self._clock_fault = False
        self._applied = None
        self._pending_ack_bytes = None

    def _invalidate(self):
        # Caller holds the lock. Do not roll back the revision/digest floor.
        self._applied = None
        self._pending_ack_bytes = None

    def _now(self):
        # Caller holds the lock. A broken/backward monotonic clock poisons
        # this instance; a new explicitly fenced runtime is required.
        if self._clock_fault:
            raise RuntimeConfigError("Monotonic clock unavailable.")
        try:
            now = self._clock()
            valid = (type(now) in {int, float} and math.isfinite(now) and now >= 0
                     and (self._last_clock is None or now >= self._last_clock))
        except Exception:
            valid = False
        if not valid:
            self._clock_fault = True
            self._invalidate()
            raise RuntimeConfigError("Monotonic clock unavailable.")
        self._last_clock = now
        return now

    def _poll(self):
        return {
            "schema": self._catalog.schema, "guild_id": self._guild_id,
            "instance_id": self._instance_id, "lease_epoch": self._epoch,
            "catalog_digest": self._catalog.digest(),
        }

    def _lookup_authority(self, revision, digest):
        """Schema 3 requires an exact independently checked revision and digest."""
        if self._catalog.schema == 3:
            return self._authority(revision, digest)
        return self._authority()

    def _matches_authority(self, proof, revision, digest):
        return (type(proof) is CurrentMediaLease and proof.verified_current is True
                and _snowflake(proof.guild_id) and proof.guild_id == self._guild_id
                and _match(_INSTANCE, proof.instance_id) and proof.instance_id == self._instance_id
                and _integer(proof.lease_epoch) and proof.lease_epoch == self._epoch
                and _integer(proof.revision) and proof.revision == revision
                and _match(_DIGEST, proof.digest) and proof.digest == digest)

    def _failed(self, generation, reason):
        with self._lock:
            if generation != self._generation:
                return RefreshResult(False, "superseded")
            self._invalidate()
            return RefreshResult(False, reason)

    def refresh(self):
        """Fetch, validate and atomically apply a snapshot or leave V2 denied.

        New attempts invalidate optional execution until the candidate is
        validated. Latest-started generation wins; late older responses cannot
        erase newer successful state or extend its lease. Lease time starts
        before transport, not on response arrival.
        """
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._invalidate()
            try:
                deadline = self._now() + LEASE_SECONDS
            except RuntimeConfigError:
                return RefreshResult(False, "clock-unavailable")
            floor, previous = self._revision_floor, self._floor_digest

        try:
            raw = self._transport(self._poll())
            document = _decode(raw)
            normalized = self._validate_envelope(
                document, guild_id=self._guild_id, instance_id=self._instance_id,
                lease_epoch=self._epoch, min_revision=floor, previous_digest=previous,
            )
            # Own canonical immutable bytes, independent of validator mutation.
            envelope_bytes = _canonical(normalized, MAX_ENVELOPE_BYTES)
            envelope = json.loads(envelope_bytes)
            revision, digest = envelope["revision"], envelope["digest"]
            proof = self._lookup_authority(revision, digest)
            if not self._matches_authority(proof, revision, digest):
                raise RuntimeConfigError("Current V2 authority unavailable.")
            to_policy_document(envelope, catalog=self._catalog, lease=proof)
        except Exception:
            return self._failed(generation, "configuration-unavailable")

        with self._lock:
            if generation != self._generation:
                return RefreshResult(False, "superseded")
            try:
                if self._now() >= deadline:
                    return self._failed(generation, "expired-lease")
                if (revision < self._revision_floor or
                        (revision == self._revision_floor and self._floor_digest is not None
                         and self._floor_digest != digest)):
                    return self._failed(generation, "revision-unavailable")
                # Remember known authoritative rev even if application fails.
                self._revision_floor, self._floor_digest = revision, digest
            except RuntimeConfigError:
                return self._failed(generation, "clock-unavailable")

        candidate = PreparedSnapshot(envelope_bytes, revision, digest, deadline)
        try:
            status = _normalize_statuses(self._status_resolver(candidate),
                                         self._catalog, envelope["desired"])
            # The pure readiness inspection can take time; confirm authority
            # again before committing the candidate.
            proof = self._lookup_authority(revision, digest)
            if not self._matches_authority(proof, revision, digest):
                raise RuntimeConfigError("Current V2 authority unavailable.")
        except Exception:
            return self._failed(generation, "application-unavailable")

        with self._lock:
            if generation != self._generation:
                return RefreshResult(False, "superseded")
            try:
                if self._now() >= deadline:
                    return self._failed(generation, "expired-lease")
                if self._last_sequence == MAX_REVISION:
                    return self._failed(generation, "ack-sequence-unavailable")
                ack = {key: envelope[key] for key in (
                    "schema", "guild_id", "instance_id", "lease_epoch", "revision",
                    "digest", "catalog_digest",
                )}
                ack["sequence"] = self._last_sequence + 1
                ack["modules"] = status
                if self._catalog.schema == 3:
                    ack["supported_modules"] = sorted(self._catalog.supported_modules)
                    ack["supported_commands"] = sorted(self._catalog.supported_commands)
                    ack["supported_workers"] = sorted(self._catalog.supported_workers)
                ack_bytes = _canonical(ack, MAX_ACK_BYTES)
                checked_ack = self._validate_ack(
                    json.loads(ack_bytes), expected=json.loads(envelope_bytes),
                    last_sequence=self._last_sequence, lease_current=True,
                )
                if _canonical(checked_ack, MAX_ACK_BYTES) != ack_bytes:
                    raise RuntimeConfigError("Acknowledgement did not match application.")
                if self._now() >= deadline:
                    return self._failed(generation, "expired-lease")
                statuses = tuple((name, row["state"], row["reason"])
                                 for name, row in status.items())
                self._applied = AppliedSnapshot(candidate, statuses)
                self._pending_ack_bytes = ack_bytes
                return RefreshResult(True, "applied", revision)
            except Exception:
                return self._failed(generation, "application-unavailable")

    def _current(self):
        """Fresh immutable snapshot and current authority, or (None, None)."""
        with self._lock:
            snapshot, generation = self._applied, self._generation
            if snapshot is None:
                return None, None
            try:
                if self._now() >= snapshot.prepared.deadline:
                    self._invalidate()
                    return None, None
            except RuntimeConfigError:
                return None, None
        try:
            proof = self._lookup_authority(snapshot.prepared.revision, snapshot.prepared.digest)
            valid = self._matches_authority(
                proof, snapshot.prepared.revision, snapshot.prepared.digest,
            )
        except Exception:
            valid = False
            proof = None
        with self._lock:
            # Do not invalidate a newer snapshot based on an older lookup.
            if generation != self._generation or snapshot is not self._applied:
                return None, None
            try:
                if not valid or self._now() >= snapshot.prepared.deadline:
                    self._invalidate()
                    return None, None
            except RuntimeConfigError:
                return None, None
            return snapshot, proof

    def invalidate(self):
        """Close the optional runtime on an uncertain acknowledgement or shutdown."""
        with self._lock:
            self._generation += 1
            self._invalidate()

    def local_snapshot(self):
        """Metadata-only freshness check; never a remote authority proof."""
        with self._lock:
            try:
                if self._applied and self._now() < self._applied.prepared.deadline:
                    return self._applied
            except RuntimeConfigError:
                pass
            self._invalidate()
            return None

    def current_snapshot(self):
        """Fresh immutable readiness/config metadata, never command permission."""
        snapshot, _ = self._current()
        return snapshot

    def optional_module_ready(self, module):
        """Extra readiness gate for optional workers, not their hard authorization."""
        snapshot, _ = self._current()
        with self._lock:
            if snapshot is None or snapshot is not self._applied or type(module) is not str:
                return False
            try:
                if self._now() >= snapshot.prepared.deadline:
                    self._invalidate()
                    return False
                return snapshot.module_active(module)
            except RuntimeConfigError:
                return False

    def _allow_window_error(self, snapshot, generation, evidence, interaction_id, capability):
        # Caller holds the lock. Never invalidate a newer generation based on
        # evidence or authority belonging to an older evaluation.
        if (snapshot is None or generation != self._generation
                or snapshot is not self._applied):
            return Decision(False, "runtime-unavailable")
        try:
            now = self._now()
            if now >= snapshot.prepared.deadline:
                self._invalidate()
                return Decision(False, "runtime-unavailable")
        except RuntimeConfigError:
            return Decision(False, "runtime-unavailable")
        if not _invocation_valid(evidence, interaction_id, capability, now):
            return Decision(False, "invocation-unavailable")
        return None

    def permit(self, capability, *, hard_allowed, interaction_id, evidence):
        """Only narrow an existing hard guard for a managed canonical capability."""
        if hard_allowed is not True:
            return Decision(False, "upstream-denied")
        if type(capability) is not str or capability not in self._catalog.capabilities.ids:
            return Decision(False, "capability-unavailable")
        if self._catalog.schema == 3 and capability not in self._catalog.supported_commands:
            return Decision(False, "capability-unavailable")
        snapshot, proof = self._current()
        with self._lock:
            generation = self._generation
            error = self._allow_window_error(
                snapshot, generation, evidence, interaction_id, capability,
            )
            if error is not None:
                return error
            if not snapshot.module_active(capability.split(".", 1)[0]):
                return Decision(False, "module-inactive")
            try:
                decision = evaluate_media_capability(
                    capability, hard_allowed=True, validated_envelope=snapshot.prepared.envelope(),
                    catalog=self._catalog, lease=proof, context=evidence.context,
                    resolved=evidence.resolved,
                )
                if type(decision) is not Decision or type(decision.allowed) is not bool:
                    raise RuntimeConfigError("Invalid policy decision.")
            except Exception:
                if generation == self._generation and snapshot is self._applied:
                    self._invalidate()
                return Decision(False, "runtime-unavailable")
            if decision.allowed is not True:
                return decision
            # Evaluation itself may take enough time to expire the lease or
            # actor evidence. Reject before making another authority lookup.
            error = self._allow_window_error(
                snapshot, generation, evidence, interaction_id, capability,
            )
            if error is not None:
                return error

        # Reconfirm authoritative state for a prospective allow, without
        # holding the runtime lock across the injected authority boundary.
        try:
            current = self._lookup_authority(snapshot.prepared.revision, snapshot.prepared.digest)
            still_authoritative = self._matches_authority(
                current, snapshot.prepared.revision, snapshot.prepared.digest,
            )
        except Exception:
            still_authoritative = False
        with self._lock:
            if generation != self._generation or snapshot is not self._applied:
                return Decision(False, "runtime-unavailable")
            if not still_authoritative:
                self._invalidate()
                return Decision(False, "runtime-unavailable")
            # The authority lookup and lock reacquisition may also have taken
            # time. Sample both cutoffs immediately before returning allow.
            error = self._allow_window_error(
                snapshot, generation, evidence, interaction_id, capability,
            )
            return error if error is not None else decision

    def take_acknowledgement(self):
        """Return the next applied revision acknowledgement at most once.

        This method neither sends it nor claims gateway/Discord health. The
        caller handles delivery/uncertainty; do not reuse a lease across an
        uncoordinated restart with a reset acknowledgement sequence.
        """
        snapshot, _ = self._current()
        with self._lock:
            if snapshot is None or snapshot is not self._applied or self._pending_ack_bytes is None:
                return None
            try:
                if self._now() >= snapshot.prepared.deadline:
                    self._invalidate()
                    return None
            except RuntimeConfigError:
                return None
            ack = json.loads(self._pending_ack_bytes)
            if ack["sequence"] != self._last_sequence + 1:
                self._invalidate()
                return None
            self._last_sequence = ack["sequence"]
            self._pending_ack_bytes = None
            return ack
