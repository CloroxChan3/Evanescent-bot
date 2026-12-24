"""Injected transport, lease authority, validators and clock: all synthetic."""
import copy
from dataclasses import replace
import hashlib
import json
import threading
import unittest
from unittest.mock import patch

from config_runtime_v2 import (
    ConfigRuntimeV2, InvocationEvidence, RuntimeConfigError, MAX_ENVELOPE_BYTES,
)
from policy_config_adapter_v2 import (
    CurrentMediaLease, MediaPolicyCatalog, MAX_REVISION, evaluate_media_capability,
)
from policy_v2 import ActorContext, CapabilityCatalog, Decision, ResolvedTargets, TargetReference

GUILD = "100000000000000001"
OTHER = "100000000000000002"
ACTOR = "100000000000000003"
ROLE = "100000000000000004"
CHANNEL = "100000000000000005"
THREAD = "100000000000000006"
INTERACTION = "100000000000000007"
OTHER_INTERACTION = "100000000000000008"
INSTANCE = "a" * 32
EPOCH = 3
PING = "utilities.ping"
BAN = "moderation.ban"
CAPABILITIES = CapabilityCatalog(frozenset({PING, BAN, "utilities.uptime"}))
CATALOG = MediaPolicyCatalog(CAPABILITIES, frozenset({"utilities", "moderation", "reports"}))


def raw(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def envelope(revision=5, utilities=True, denies=None):
    desired = {"schema": 2, "modules": {
        "utilities": {"enabled": utilities, "settings": {}},
        "moderation": {"enabled": False, "settings": {}},
        "reports": {"enabled": False, "settings": {}},
    }, "command_denies": denies or {}}
    return {"schema": 2, "guild_id": GUILD, "instance_id": INSTANCE, "lease_epoch": EPOCH,
            "revision": revision, "digest": hashlib.sha256(raw(desired)).hexdigest(),
            "catalog_digest": CATALOG.digest(), "lease_seconds": 90, "desired": desired}


def authority_for(value):
    return CurrentMediaLease(GUILD, INSTANCE, EPOCH, value["revision"], value["digest"], True)


def actor(revision=5, **kwargs):
    return replace(ActorContext(GUILD, ACTOR, frozenset({GUILD, ROLE}), CHANNEL,
                                "channel", None, revision, True), **kwargs)


def references(revision=5, *targets, **kwargs):
    return replace(ResolvedTargets(GUILD, revision, frozenset(targets), True), **kwargs)


def statuses(prepared, utility_state="active", utility_reason="none"):
    modules = prepared.envelope()["desired"]["modules"]
    return {module: ({"state": utility_state, "reason": utility_reason}
                     if enabled["enabled"] else {"state": "disabled", "reason": "disabled"})
            for module, enabled in modules.items()}


def validator_stub(document, *, guild_id, instance_id, lease_epoch, min_revision, previous_digest):
    # The runtime must not rely on a lax fixture for authorization; the
    # adapter rechecks these fields and actual Media contract is tested separately.
    if document["revision"] < min_revision:
        raise ValueError("Rollback.")
    if document["revision"] == min_revision and previous_digest is not None:
        if previous_digest != document["digest"]:
            raise ValueError("Equivocation.")
    return copy.deepcopy(document)


def ack_stub(ack, *, expected, last_sequence, lease_current):
    if lease_current is not True or ack["sequence"] <= last_sequence:
        raise ValueError("Invalid acknowledgement.")
    for field in ("schema", "guild_id", "instance_id", "lease_epoch", "revision",
                  "digest", "catalog_digest"):
        if ack[field] != expected[field]:
            raise ValueError("Mismatched acknowledgement.")
    return copy.deepcopy(ack)


class Harness:
    def __init__(self, value=None, last_sequence=0):
        self.value = envelope() if value is None else value
        self.proof = authority_for(self.value)
        self.now = 100.0
        self.requests = []
        self.transport_hook = None
        self.authority_hook = None
        self.status_hook = None
        self.validator_hook = None
        self.ack_hook = None
        self.runtime = ConfigRuntimeV2(
            mode="v2", catalog=CATALOG, guild_id=GUILD, instance_id=INSTANCE,
            lease_epoch=EPOCH, last_ack_sequence=last_sequence, transport=self.transport,
            validate_envelope=self.validate, validate_ack=self.validate_ack,
            authority=self.authority, status_resolver=self.status, clock=lambda: self.now,
            min_revision=self.value["revision"] if last_sequence else 1,
            previous_digest=self.value["digest"] if last_sequence else None,
        )

    def transport(self, poll):
        self.requests.append(copy.deepcopy(poll))
        if self.transport_hook:
            return self.transport_hook(poll)
        return raw(self.value)

    def validate(self, value, **options):
        if self.validator_hook:
            return self.validator_hook(value, **options)
        return validator_stub(value, **options)

    def validate_ack(self, value, **options):
        if self.ack_hook:
            return self.ack_hook(value, **options)
        return ack_stub(value, **options)

    def authority(self):
        return self.authority_hook() if self.authority_hook else self.proof

    def status(self, prepared):
        return self.status_hook(prepared) if self.status_hook else statuses(prepared)

    def change(self, value):
        self.value = value
        self.proof = authority_for(value)

    def permit(self, capability=PING, revision=5, **kwargs):
        context = kwargs.pop("context", actor(revision))
        resolved = kwargs.pop("resolved", references(revision))
        fields = {"hard_allowed": True, "interaction_id": INTERACTION,
                  "evidence": InvocationEvidence(INTERACTION, capability, self.now,
                                                 context, resolved)}
        fields.update(kwargs)
        return self.runtime.permit(capability, **fields)


class RuntimeTests(unittest.TestCase):
    def test_only_explicit_v2_mode_and_valid_binding(self):
        h = Harness()
        for override in ({"mode": "v1"}, {"mode": None}, {"guild_id": None},
                         {"instance_id": "a"}, {"lease_epoch": True},
                         {"last_ack_sequence": -1}, {"last_ack_sequence": 1}, {"clock": None},
                         {"min_revision": False}, {"previous_digest": "bad"}):
            options = {
                "mode": "v2", "catalog": CATALOG, "guild_id": GUILD, "instance_id": INSTANCE,
                "lease_epoch": EPOCH, "last_ack_sequence": 0, "transport": h.transport,
                "validate_envelope": h.validate, "validate_ack": h.validate_ack,
                "authority": h.authority, "status_resolver": h.status, "clock": lambda: 100.0,
            }
            with self.subTest(override=override), self.assertRaises(RuntimeConfigError):
                ConfigRuntimeV2(**{**options, **override})

    def test_no_lease_no_optional_execution_or_ack(self):
        h = Harness()
        self.assertFalse(h.permit().allowed)
        self.assertFalse(h.runtime.optional_module_ready("utilities"))
        self.assertIsNone(h.runtime.take_acknowledgement())
        self.assertIsNone(h.runtime.current_snapshot())
        self.assertEqual(h.requests, [])

    def test_valid_application_immutable_snapshot_and_one_ack_sequence(self):
        h = Harness(last_sequence=3)
        result = h.runtime.refresh()
        self.assertTrue(result.applied)
        self.assertEqual(result.revision, 5)
        self.assertEqual(h.requests, [{"schema": 2, "guild_id": GUILD,
                                       "instance_id": INSTANCE, "lease_epoch": EPOCH,
                                       "catalog_digest": CATALOG.digest()}])
        snapshot = h.runtime.current_snapshot()
        self.assertFalse(hasattr(snapshot, "ack_bytes"))
        detached = snapshot.prepared.envelope()
        detached["desired"]["modules"]["utilities"]["enabled"] = False
        self.assertTrue(h.permit().allowed)
        self.assertTrue(h.runtime.optional_module_ready("utilities"))
        ack = h.runtime.take_acknowledgement()
        self.assertEqual(ack["sequence"], 4)
        self.assertEqual(set(ack), {"schema", "guild_id", "instance_id", "lease_epoch",
                                    "revision", "digest", "catalog_digest", "sequence",
                                    "modules"})
        self.assertEqual(ack["modules"]["utilities"], {"state": "active", "reason": "none"})
        self.assertIsNone(h.runtime.take_acknowledgement())
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.runtime.take_acknowledgement()["sequence"], 5)

    def test_requires_hard_guard_and_managed_capability(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        for native in (False, None, 1):
            self.assertEqual(h.permit(hard_allowed=native).reason, "upstream-denied")
        for capability in ("owner.host", "media.owner", "federation.alert", "ping", None):
            self.assertFalse(h.permit(capability).allowed)

    def test_inactive_module_does_not_execute_even_if_desired_enabled(self):
        h = Harness()
        h.status_hook = lambda candidate: statuses(candidate, "blocked", "missing_permission")
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.permit().reason, "module-inactive")
        self.assertFalse(h.runtime.optional_module_ready("utilities"))
        self.assertEqual(h.runtime.take_acknowledgement()["modules"]["utilities"]["state"], "blocked")
        self.assertFalse(h.permit(BAN).allowed)

    def test_invalid_status_cannot_ack_or_apply(self):
        h = Harness()
        for bad in (
            lambda p: {"utilities": {"state": "active", "reason": "none"}},
            lambda p: {**statuses(p), "reports": {"state": "active", "reason": "none"}},
            lambda p: {**statuses(p), "utilities": {"state": "active", "reason": "gateway_healthy"}},
            lambda p: {**statuses(p), "utilities": {"state": "active", "reason": "none",
                                                    "extra": "health"}},
            lambda p: {**statuses(p), "utilities": {"state": "disabled", "reason": "disabled"}},
        ):
            h.status_hook = bad
            with self.subTest(bad=bad):
                self.assertFalse(h.runtime.refresh().applied)
                self.assertIsNone(h.runtime.take_acknowledgement())
                self.assertFalse(h.permit().allowed)

    def test_invalid_ack_validator_response_cannot_publish(self):
        h = Harness()
        h.ack_hook = lambda ack, **kwargs: {**ack, "sequence": 123}
        self.assertFalse(h.runtime.refresh().applied)
        self.assertFalse(h.permit().allowed)
        self.assertIsNone(h.runtime.take_acknowledgement())
        h.ack_hook = None
        self.assertTrue(h.runtime.refresh().applied)

    def test_deadline_no_more_than_90_seconds_from_request_start(self):
        h = Harness()

        def slow(_poll):
            h.now += 20
            return raw(h.value)

        h.transport_hook = slow
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.runtime.current_snapshot().prepared.deadline, 190.0)
        h.now = 189.999
        self.assertTrue(h.permit().allowed)
        h.now = 190.0
        self.assertFalse(h.permit().allowed)
        self.assertIsNone(h.runtime.take_acknowledgement())
        self.assertFalse(h.runtime.optional_module_ready("utilities"))

    def test_response_received_at_deadline_never_applies(self):
        h = Harness()

        def too_slow(_poll):
            h.now += 90
            return raw(h.value)

        h.transport_hook = too_slow
        self.assertFalse(h.runtime.refresh().applied)
        self.assertIsNone(h.runtime.current_snapshot())

    def test_invalid_wire_response_never_refreshes_old_lease(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        h.now = 130
        for invalid in (b'{"schema":2,"schema":1}', b'{"x":NaN}', b'\xff',
                        b'x' * (MAX_ENVELOPE_BYTES+1), {}, b"{}"):
            h.transport_hook = lambda _poll, invalid=invalid: invalid
            with self.subTest(invalid_type=type(invalid)):
                self.assertFalse(h.runtime.refresh().applied)
                self.assertFalse(h.permit().allowed)
                self.assertIsNone(h.runtime.take_acknowledgement())
        h.transport_hook = None
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.runtime.current_snapshot().prepared.deadline, 220.0)

    def test_malformed_unknown_and_larger_lease_hint_rejected(self):
        h = Harness()
        for update in ({"lease_seconds": 120}, {"lease_seconds": True},
                       {"lease_epoch": EPOCH+1}, {"guild_id": OTHER},
                       {"catalog_digest": "0"*64}, {"unknown": 1},
                       {"schema": 1}, {"revision": True},
                       {"instance_id": "b"*32}):
            h.transport_hook = lambda _poll, update=update: raw({**h.value, **update})
            with self.subTest(update=update):
                self.assertFalse(h.runtime.refresh().applied)
                self.assertIsNone(h.runtime.take_acknowledgement())

    def test_revision_floor_and_equivocation_even_after_failed_application(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        h.change(envelope(6))
        h.status_hook = lambda _candidate: {}
        self.assertFalse(h.runtime.refresh().applied)
        h.status_hook = None
        h.change(envelope(5))
        self.assertFalse(h.runtime.refresh().applied)
        h.change(envelope(6, utilities=False))
        self.assertFalse(h.runtime.refresh().applied)
        h.change(envelope(7))
        self.assertTrue(h.runtime.refresh().applied)
        self.assertTrue(h.permit(revision=7).allowed)

    def test_resumed_lease_preserves_trusted_revision_floor(self):
        h = Harness(envelope(6), last_sequence=3)
        h.change(envelope(5))
        self.assertFalse(h.runtime.refresh().applied)
        h.change(envelope(6, utilities=False))
        self.assertFalse(h.runtime.refresh().applied)
        h.change(envelope(6))
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.runtime.take_acknowledgement()["sequence"], 4)

    def test_malformed_or_stale_authority_immediately_revokes_optional_state(self):
        h = Harness()
        for bad in (None, replace(h.proof, verified_current=False),
                    replace(h.proof, revision=6), replace(h.proof, digest="0"*64),
                    replace(h.proof, lease_epoch=EPOCH+1)):
            h.proof = authority_for(h.value)
            self.assertTrue(h.runtime.refresh().applied)
            h.proof = bad
            with self.subTest(bad=bad):
                self.assertFalse(h.permit().allowed)
                self.assertIsNone(h.runtime.take_acknowledgement())
                h.proof = authority_for(h.value)
                # Authority returning alone cannot reactivate stale state.
                self.assertFalse(h.permit().allowed)

    def test_policy_evaluation_requires_current_actor_roles_and_thread_parent(self):
        deny = {"roles": [ROLE], "members": [], "channels": [], "threads": [THREAD]}
        h = Harness(envelope(5, denies={PING: deny}))
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.permit().reason, "references-unavailable")
        proof = references(5, TargetReference("role", ROLE), TargetReference("thread", THREAD))
        self.assertEqual(h.permit(resolved=proof).reason, "policy-denied")
        context = actor(role_ids=frozenset({GUILD}), channel_id=THREAD,
                        channel_kind="thread", parent_channel_id=CHANNEL)
        self.assertEqual(h.permit(context=context, resolved=proof).reason, "policy-denied")
        self.assertFalse(h.permit(context=replace(context, parent_channel_id=None),
                                  resolved=proof).allowed)
        self.assertTrue(h.permit(context=actor(role_ids=frozenset({GUILD})),
                                 resolved=proof).allowed)

    def test_invocation_evidence_is_bound_and_monotonically_fresh(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        evidence = InvocationEvidence(INTERACTION, PING, h.now, actor(), references())
        self.assertTrue(h.permit(evidence=evidence).allowed)
        for mismatch in (None, replace(evidence, interaction_id=OTHER_INTERACTION),
                         replace(evidence, capability=BAN),
                         replace(evidence, observed_at=h.now+0.001),
                         replace(evidence, observed_at=float("nan")),
                         replace(evidence, observed_at=True)):
            with self.subTest(mismatch=mismatch):
                self.assertFalse(h.permit(evidence=mismatch).allowed)
        self.assertFalse(h.permit(evidence=evidence, interaction_id=OTHER_INTERACTION).allowed)
        h.now += 4.999
        self.assertTrue(h.permit(evidence=evidence).allowed)
        h.now += 0.001
        self.assertFalse(h.permit(evidence=evidence).allowed)
        # A fresh observation can be used, but only for its own invocation.
        self.assertTrue(h.permit().allowed)

    def test_evaluation_pause_at_exact_evidence_cutoff_denies(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)

        observed = []

        def advancing(*args, **kwargs):
            decision = evaluate_media_capability(*args, **kwargs)
            observed.append(decision)
            h.now += 5
            return decision

        with patch("config_runtime_v2.evaluate_media_capability", side_effect=advancing):
            result = h.permit()
        self.assertEqual(len(observed), 1)
        self.assertIs(observed[0].allowed, True)
        self.assertEqual(result.reason, "invocation-unavailable")
        self.assertTrue(h.runtime.optional_module_ready("utilities"))
        self.assertTrue(h.permit().allowed)

    def test_evaluation_pause_at_exact_lease_cutoff_denies(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        h.now = 189.0

        observed = []

        def advancing(*args, **kwargs):
            decision = evaluate_media_capability(*args, **kwargs)
            observed.append(decision)
            h.now = 190.0
            return decision

        with patch("config_runtime_v2.evaluate_media_capability", side_effect=advancing):
            result = h.permit()
        self.assertEqual(len(observed), 1)
        self.assertIs(observed[0].allowed, True)
        self.assertEqual(result.reason, "runtime-unavailable")
        self.assertIsNone(h.runtime.current_snapshot())
        self.assertIsNone(h.runtime.take_acknowledgement())

    def test_authority_revision_change_during_evaluation_denies(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)

        observed = []

        def changed(*args, **kwargs):
            decision = evaluate_media_capability(*args, **kwargs)
            observed.append(decision)
            h.change(envelope(6))
            return decision

        with patch("config_runtime_v2.evaluate_media_capability", side_effect=changed):
            result = h.permit()
        self.assertEqual(len(observed), 1)
        self.assertIs(observed[0].allowed, True)
        self.assertEqual(result.reason, "runtime-unavailable")
        self.assertIsNone(h.runtime.take_acknowledgement())
        self.assertTrue(h.runtime.refresh().applied)
        self.assertTrue(h.permit(revision=6).allowed)

    def test_final_authority_lookup_can_expire_evidence(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        calls = []

        def advancing_authority():
            calls.append(h.now)
            if len(calls) == 2:
                h.now += 5
            return h.proof

        h.authority_hook = advancing_authority
        self.assertEqual(h.permit().reason, "invocation-unavailable")
        self.assertEqual(len(calls), 2)

    def test_final_authority_lookup_can_expire_lease(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        h.now = 189.0
        calls = []

        def advancing_authority():
            calls.append(h.now)
            if len(calls) == 2:
                h.now = 190.0
            return h.proof

        h.authority_hook = advancing_authority
        self.assertEqual(h.permit().reason, "runtime-unavailable")
        self.assertEqual(len(calls), 2)
        self.assertIsNone(h.runtime.current_snapshot())

    def test_allow_recheck_preserves_new_generation_during_authority_lookup(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        started = threading.Event()
        release = threading.Event()
        old_proof = h.proof
        calls = []
        results = []

        def pause_final_authority():
            calls.append(1)
            if len(calls) == 2:
                started.set()
                if not release.wait(2):
                    raise TimeoutError
            return old_proof

        h.authority_hook = pause_final_authority
        worker = threading.Thread(target=lambda: results.append(h.permit()))
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            h.change(envelope(6))
            h.authority_hook = None
            self.assertTrue(h.runtime.refresh().applied)
        finally:
            release.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(results[0].allowed)
        self.assertTrue(h.permit(revision=6).allowed)

    def test_evaluation_pause_below_both_cutoffs_can_allow(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        h.now = 185.0

        observed = []

        def advancing(*args, **kwargs):
            decision = evaluate_media_capability(*args, **kwargs)
            observed.append(decision)
            h.now += 4.999
            return decision

        with patch("config_runtime_v2.evaluate_media_capability", side_effect=advancing):
            result = h.permit()
        self.assertEqual(len(observed), 1)
        self.assertIs(observed[0].allowed, True)
        self.assertIs(result.allowed, True)

    def test_malformed_evaluator_return_fails_closed(self):
        for malformed in (None, {"allowed": True}, Decision(1, "invalid"),
                          Decision("yes", "invalid")):
            h = Harness()
            self.assertTrue(h.runtime.refresh().applied)
            with self.subTest(malformed=malformed):
                with patch("config_runtime_v2.evaluate_media_capability",
                           return_value=malformed) as mocked:
                    result = h.permit()
                mocked.assert_called_once()
                self.assertIs(result.allowed, False)
                self.assertEqual(result.reason, "runtime-unavailable")
                self.assertIsNone(h.runtime.current_snapshot())
                self.assertIsNone(h.runtime.take_acknowledgement())

    def test_clock_backward_and_nonfinite_fail_closed(self):
        for broken in (99.0, float("nan"), float("inf"), True):
            h = Harness()
            self.assertTrue(h.runtime.refresh().applied)
            h.now = broken
            self.assertFalse(h.permit().allowed)
            h.now = 150.0
            self.assertFalse(h.runtime.refresh().applied)

    def test_ack_sequence_cannot_overflow(self):
        h = Harness(last_sequence=MAX_REVISION-1)
        self.assertTrue(h.runtime.refresh().applied)
        self.assertEqual(h.runtime.take_acknowledgement()["sequence"], MAX_REVISION)
        self.assertFalse(h.runtime.refresh().applied)
        self.assertFalse(h.permit().allowed)

    def test_older_concurrent_refresh_cannot_erase_newer_application(self):
        h = Harness()
        started = threading.Event()
        release = threading.Event()
        old_value = h.value
        results = []

        def slow(_poll):
            started.set()
            if not release.wait(2):
                raise TimeoutError
            return raw(old_value)

        h.transport_hook = slow
        worker = threading.Thread(target=lambda: results.append(h.runtime.refresh()))
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            self.assertFalse(h.permit().allowed)
            h.change(envelope(6))
            h.transport_hook = None
            self.assertTrue(h.runtime.refresh().applied)
            self.assertTrue(h.permit(revision=6).allowed)
        finally:
            release.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0].reason, "superseded")
        self.assertTrue(h.permit(revision=6).allowed)

    def test_permit_inflight_cannot_return_from_replaced_snapshot(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)
        started = threading.Event()
        release = threading.Event()
        old_proof = h.proof
        results = []

        def slow_authority():
            started.set()
            if not release.wait(2):
                raise TimeoutError
            return old_proof

        h.authority_hook = slow_authority
        worker = threading.Thread(target=lambda: results.append(h.permit()))
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            h.change(envelope(6))
            h.authority_hook = None
            self.assertTrue(h.runtime.refresh().applied)
        finally:
            release.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(results[0].allowed)
        self.assertTrue(h.permit(revision=6).allowed)

    def test_transport_failure_does_not_fall_back_to_v1(self):
        h = Harness()
        self.assertTrue(h.runtime.refresh().applied)

        def fail(_poll):
            raise OSError("synthetic failure")

        h.transport_hook = fail
        self.assertFalse(h.runtime.refresh().applied)
        self.assertFalse(h.permit().allowed)
        self.assertEqual(len(h.requests), 2)
        self.assertTrue(all(request["schema"] == 2 for request in h.requests))


if __name__ == "__main__":
    unittest.main()
