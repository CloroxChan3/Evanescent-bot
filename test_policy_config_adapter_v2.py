"""Synthetic contract projection; no endpoint, runtime, or real identities."""
import copy
from dataclasses import replace
import hashlib
import json
import unittest

from policy_config_adapter_v2 import (
    AdapterError, CurrentMediaLease, MediaPolicyCatalog, evaluate_media_capability,
    to_policy_document,
)
from policy_v2 import (
    ActorContext, CapabilityCatalog, MAX_RULES, ResolvedTargets, TargetReference,
)

GUILD = "100000000000000001"
OTHER_GUILD = "100000000000000002"
ACTOR = "100000000000000003"
ROLE = "100000000000000004"
EXTRA_ROLE = "100000000000000005"
CHANNEL = "100000000000000006"
THREAD = "100000000000000007"
ANOTHER_THREAD = "100000000000000008"
INSTANCE = "a" * 32
EPOCH = 4
REVISION = 12
PING = "utilities.ping"
BAN = "moderation.ban"
CAPABILITIES = CapabilityCatalog(frozenset({PING, BAN, "utilities.uptime"}))
CATALOG = MediaPolicyCatalog(CAPABILITIES, frozenset({"utilities", "moderation", "reports"}))


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def deny(**targets):
    return {kind: list(targets.get(kind, ()))
            for kind in ("roles", "channels", "threads", "members")}


def desired(*, denies=None, utilities=True):
    return {"schema": 2, "modules": {
        "utilities": {"enabled": utilities, "settings": {}},
        "moderation": {"enabled": True, "settings": {}},
        "reports": {"enabled": False, "settings": {}},
    }, "command_denies": denies or {}}


def envelope(data=None, catalog=CATALOG):
    data = copy.deepcopy(data if data is not None else desired())
    return {"schema": 2, "guild_id": GUILD, "instance_id": INSTANCE,
            "lease_epoch": EPOCH, "revision": REVISION, "digest": digest(data),
            "catalog_digest": catalog.digest(), "lease_seconds": 90, "desired": data}


def proof(data=None):
    data = envelope() if data is None else data
    return CurrentMediaLease(GUILD, INSTANCE, EPOCH, REVISION, data["digest"], True)


def actor(**kwargs):
    return replace(ActorContext(GUILD, ACTOR, frozenset({GUILD, ROLE}), CHANNEL,
                                "channel", None, REVISION, True), **kwargs)


def references(*targets, **kwargs):
    return replace(ResolvedTargets(GUILD, REVISION, frozenset(targets), True), **kwargs)


def check(data=None, capability=PING, **kwargs):
    data = envelope() if data is None else data
    fields = {"hard_allowed": True, "validated_envelope": data,
              "catalog": CATALOG, "lease": proof(data),
              "context": actor(), "resolved": references()}
    fields.update(kwargs)
    return evaluate_media_capability(capability, **fields)


class AdapterTests(unittest.TestCase):
    def test_projection_preserves_every_typed_target_and_version(self):
        data = envelope(desired(denies={PING: deny(
            roles=[ROLE], members=[ACTOR], channels=[CHANNEL], threads=[THREAD],
        )}))
        before = copy.deepcopy(data)
        document = to_policy_document(data, catalog=CATALOG, lease=proof(data))
        self.assertEqual(data, before)
        self.assertEqual(document["version"], 2)
        self.assertEqual(document["catalog_version"], CAPABILITIES.version)
        self.assertEqual(document["guild_id"], GUILD)
        self.assertEqual(document["revision"], REVISION)
        self.assertEqual(document["aliases"], [])
        self.assertEqual(
            {(r["capability"], r["target"]["kind"], r["target"]["id"])
             for r in document["rules"]},
            {(PING, "role", ROLE), (PING, "member", ACTOR),
             (PING, "channel", CHANNEL), (PING, "thread", THREAD)},
        )

    def test_exact_catalog_digest_and_qualified_capability(self):
        expected = digest({"schema": 2, "modules": sorted(CATALOG.modules),
                           "commands": sorted(CAPABILITIES.ids)})
        self.assertEqual(CATALOG.digest(), expected)
        self.assertTrue(check().allowed)
        self.assertFalse(check(capability="ping").allowed)
        self.assertFalse(check(capability="owner.host").allowed)

    def test_untrusted_catalog_subset_cannot_ignore_deny(self):
        smaller = MediaPolicyCatalog(CapabilityCatalog(frozenset({PING})), CATALOG.modules)
        payload = envelope(desired(denies={BAN: deny(roles=[ROLE])}))
        self.assertFalse(check(payload, catalog=smaller).allowed)
        with self.assertRaises(AdapterError):
            MediaPolicyCatalog(CapabilityCatalog(frozenset({"ping"})), CATALOG.modules)
        with self.assertRaises(AdapterError):
            MediaPolicyCatalog(CapabilityCatalog(CAPABILITIES.ids, version=2), CATALOG.modules)

    def test_hard_denial_disables_projection_even_if_policy_allows(self):
        for result in (False, None, 1, "true"):
            with self.subTest(result=result):
                self.assertEqual(check(hard_allowed=result).reason, "upstream-denied")
        self.assertFalse(check(hard_allowed=False, context=actor(member_id=EXTRA_ROLE)).allowed)

    def test_desired_disabled_module_cannot_be_authorized(self):
        payload = envelope(desired(utilities=False))
        self.assertEqual(check(payload).reason, "module-disabled")
        self.assertTrue(check(payload, capability=BAN).allowed)

    def test_member_role_overlap_and_unresolved_refs(self):
        payload = envelope(desired(denies={PING: deny(members=[ACTOR], roles=[EXTRA_ROLE])}))
        self.assertEqual(check(payload).reason, "references-unavailable")
        valid = references(TargetReference("member", ACTOR),
                           TargetReference("role", EXTRA_ROLE))
        self.assertEqual(check(payload, resolved=valid).reason, "policy-denied")
        self.assertTrue(check(payload, resolved=valid,
                              context=actor(member_id=EXTRA_ROLE)).allowed)
        # An unrelated capability remains independently evaluated.
        self.assertTrue(check(payload, capability=BAN).allowed)

    def test_matching_held_nondefault_role_alone_denies(self):
        payload = envelope(desired(denies={PING: deny(roles=[ROLE])}))
        valid = references(TargetReference("role", ROLE))
        self.assertEqual(check(payload, resolved=valid).reason, "policy-denied")
        other = actor(role_ids=frozenset({GUILD, EXTRA_ROLE}))
        self.assertTrue(check(payload, context=other, resolved=valid).allowed)
        self.assertTrue(check(payload, capability=BAN, resolved=valid).allowed)

    def test_channel_and_thread_semantics_preserved(self):
        payload = envelope(desired(denies={PING: deny(channels=[CHANNEL])}))
        valid = references(TargetReference("channel", CHANNEL))
        thread = actor(channel_id=THREAD, channel_kind="thread", parent_channel_id=CHANNEL)
        self.assertFalse(check(payload, context=thread, resolved=valid).allowed)
        payload = envelope(desired(denies={PING: deny(threads=[THREAD])}))
        valid = references(TargetReference("thread", THREAD))
        self.assertTrue(check(payload, resolved=valid).allowed)
        self.assertFalse(check(payload, context=thread, resolved=valid).allowed)
        self.assertTrue(check(payload, resolved=valid,
                              context=replace(thread, channel_id=ANOTHER_THREAD)).allowed)
        self.assertFalse(check(payload, context=replace(thread, parent_channel_id=None),
                               resolved=valid).allowed)

    def test_context_and_resolution_must_be_verified_current(self):
        for identity in (None, actor(verified=False), actor(guild_id=OTHER_GUILD),
                         actor(role_ids=None), actor(role_ids=frozenset()),
                         actor(role_ids=frozenset({ROLE})), actor(revision=REVISION-1),
                         actor(channel_kind="dm")):
            with self.subTest(identity=identity):
                self.assertFalse(check(context=identity).allowed)
        for resolution in (None, references(verified=False), references(guild_id=OTHER_GUILD),
                           references(revision=REVISION-1)):
            with self.subTest(resolution=resolution):
                self.assertFalse(check(resolved=resolution).allowed)

    def test_missing_or_stale_current_lease_denies(self):
        lease = proof()
        for stale in (None, replace(lease, verified_current=False),
                      replace(lease, verified_current=1),
                      replace(lease, guild_id=OTHER_GUILD),
                      replace(lease, instance_id="b" * 32),
                      replace(lease, lease_epoch=EPOCH+1),
                      replace(lease, revision=REVISION+1),
                      replace(lease, revision=True), replace(lease, digest="0"*64)):
            with self.subTest(stale=stale):
                self.assertEqual(check(lease=stale).reason, "policy-unavailable")

    def test_envelope_mismatch_and_wrong_wire_types(self):
        original = envelope()
        for changes in ({"schema": True}, {"schema": 1}, {"guild_id": OTHER_GUILD},
                        {"instance_id": "b"*32}, {"lease_epoch": True},
                        {"revision": True}, {"revision": 2**53}, {"lease_seconds": 89},
                        {"catalog_digest": "0"*64}, {"unknown": []}):
            with self.subTest(changes=changes):
                self.assertFalse(check({**original, **changes}, lease=proof(original)).allowed)

    def test_changed_document_with_same_revision_and_digest_is_denied(self):
        original = envelope()
        payload = copy.deepcopy(original)
        payload["desired"]["command_denies"][PING] = deny(roles=[ROLE])
        self.assertFalse(check(payload, lease=proof(original)).allowed)
        payload["digest"] = digest(payload["desired"])
        self.assertFalse(check(payload, lease=proof(original)).allowed)

    def test_shape_mismatch_cannot_drop_rules_or_activate_aliases(self):
        for rules in (
            {PING: {"roles": [ROLE], "channels": [], "members": []}},  # Old prototype.
            {PING: {**deny(roles=[ROLE]), "allow": [ACTOR]}},
            {PING: deny(members=[ACTOR, ACTOR])},
            {PING: deny(members=[int(ACTOR)])},
            {PING: deny(threads=[str(2**64)])},
            {PING: deny(members=[EXTRA_ROLE, ACTOR])},  # Not normalized.
            {PING: deny()},
            {"utilities.exec": deny(roles=[ROLE])},
        ):
            with self.subTest(rules=rules):
                payload = envelope(desired(denies=rules))
                self.assertEqual(check(payload).reason, "policy-unavailable")
        data = desired()
        data["aliases"] = [{"name": "test", "target": "utilities.ping"}]
        self.assertFalse(check(envelope(data)).allowed)

    def test_aggregate_rule_cap_rejects_instead_of_truncating(self):
        commands = frozenset(f"utilities.command{n}" for n in range(4))
        catalog = MediaPolicyCatalog(CapabilityCatalog(commands), CATALOG.modules)
        targets = [str(100000000000000100 + n) for n in range(50)]
        rows = {command: deny(roles=targets, members=targets, channels=targets)
                for command in sorted(commands)}
        payload = envelope(desired(denies=rows), catalog=catalog)
        with self.assertRaises(AdapterError):
            to_policy_document(payload, catalog=catalog, lease=proof(payload))
        # Exactly 512 valid rules: 3 x 150 + 62 in fourth row.
        rows[sorted(commands)[-1]] = deny(roles=targets, members=targets[:12])
        payload = envelope(desired(denies=rows), catalog=catalog)
        self.assertEqual(len(to_policy_document(payload, catalog=catalog,
                                                lease=proof(payload))["rules"]), MAX_RULES)


if __name__ == "__main__":
    unittest.main()
