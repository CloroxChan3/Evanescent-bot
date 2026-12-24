"""Synthetic decisions only. No Discord client, service, or filesystem state."""
from dataclasses import replace
import unittest

from policy_v2 import (
    ALIAS_CAPABILITY, CATALOG_VERSION, MAX_ALIASES, MAX_CAPABILITIES, MAX_REVISION, MAX_RULES,
    ActorContext, CapabilityCatalog, PolicyError, ResolvedTargets,
    TargetReference, evaluate, evaluate_alias, parse_policy,
)

HOME = "100000000000000001"
OTHER = "100000000000000002"
MEMBER = "100000000000000003"
ROLE = "100000000000000004"
EXTRA_ROLE = "100000000000000005"
CHANNEL = "100000000000000006"
THREAD = "100000000000000007"
SECOND_THREAD = "100000000000000008"
OWNER = "100000000000000009"
GUILD_OWNER_ROLE = frozenset({HOME, ROLE})
CATALOG = CapabilityCatalog(frozenset({
    "ping", "uptime", ALIAS_CAPABILITY, "moderation.ban", "media.owner",
    "reports.review", "config.manage",
}))


def rule(capability="ping", kind="role", id=ROLE):
    return {"capability": capability, "target": {"kind": kind, "id": id}}


def document(*rules, aliases=(), revision=7, guild_id=HOME):
    return {"version": 2, "revision": revision, "guild_id": guild_id,
            "catalog_version": CATALOG_VERSION, "rules": list(rules), "aliases": list(aliases)}


def actor(**kwargs):
    context = ActorContext(HOME, MEMBER, GUILD_OWNER_ROLE, CHANNEL, "channel",
                           None, 7, True)
    return replace(context, **kwargs)


def references(*targets, **kwargs):
    proof = ResolvedTargets(HOME, 7, frozenset(targets), True)
    return replace(proof, **kwargs)


def alias(name="latency", target="ping"):
    return {"name": name, "target": target}


def check(doc=None, capability="ping", **kwargs):
    inputs = {"hard_allowed": True, "document": document() if doc is None else doc,
              "catalog": CATALOG, "home_guild_id": HOME, "current_revision": 7,
              "context": actor(), "resolved": references()}
    inputs.update(kwargs)
    return evaluate(capability, **inputs)


def alias_check(doc=None, name="latency", **kwargs):
    inputs = {"alias_hard_allowed": True, "target_hard_allowed": True,
              "target_capability": "ping",
              "document": document(aliases=(alias(),)) if doc is None else doc,
              "catalog": CATALOG, "home_guild_id": HOME, "current_revision": 7,
              "context": actor(), "resolved": references()}
    inputs.update(kwargs)
    return evaluate_alias(name, **inputs)


class PolicyDocumentTests(unittest.TestCase):
    def test_valid_snapshot_is_typed_and_immutable(self):
        snapshot = parse_policy(document(rule(), aliases=(alias(),)), CATALOG)
        self.assertEqual(snapshot.revision, 7)
        self.assertEqual(snapshot.catalog_version, CATALOG_VERSION)
        self.assertEqual(snapshot.rules[0].target, TargetReference("role", ROLE))
        self.assertEqual(snapshot.aliases[0].target, "ping")
        with self.assertRaises(AttributeError):
            snapshot.revision = 8

    def test_catalog_must_be_bounded_and_canonical(self):
        bad = (set(CATALOG.ids), frozenset(), frozenset({"Ping"}),
               frozenset({"x y"}), frozenset({"x..y"}), frozenset({"x" * 65}),
               frozenset(f"command{n}" for n in range(MAX_CAPABILITIES + 1)))
        for ids in bad:
            with self.subTest(ids=ids), self.assertRaises(PolicyError):
                CapabilityCatalog(ids)

    def test_document_requires_exact_fields_and_version(self):
        variants = [document(), document(), document(), document(), document(),
                    document(), document(), document()]
        variants[0]["allow"] = []
        del variants[1]["aliases"]
        variants[2]["version"] = True
        variants[3]["version"] = 1
        variants[4]["revision"] = False
        variants[5]["revision"] = 0
        variants[6]["revision"] = MAX_REVISION + 1
        variants[7]["guild_id"] = int(HOME)
        for payload in variants:
            with self.subTest(payload=payload):
                self.assertFalse(check(payload).allowed)

    def test_catalog_version_must_match_and_be_known(self):
        for version in (True, 0, CATALOG_VERSION + 1, None):
            with self.subTest(version=version):
                payload = document()
                payload["catalog_version"] = version
                self.assertEqual(check(payload).reason, "policy-unavailable")
        newer = CapabilityCatalog(CATALOG.ids, version=CATALOG_VERSION + 1)
        self.assertFalse(check(catalog=newer).allowed)
        payload = document()
        payload["catalog_version"] = newer.version
        self.assertTrue(check(payload, catalog=newer).allowed)

    def test_rule_is_deny_only_exact_fields(self):
        bad_rules = [
            {"capability": "ping", "target": {"kind": "role", "id": ROLE},
             "allow": True},
            {"capability": "ping", "target": {"kind": "role", "id": ROLE,
                                                "guild": OTHER}},
            rule(capability="unregistered"), rule(kind="all"), rule(kind=[]),
            rule(id=[]), rule(id=int(ROLE)), rule(id="0" + ROLE),
            rule(id=str(2**64)), rule(id="１２３４５６７８９０１２３４５６７"),
        ]
        for invalid in bad_rules:
            with self.subTest(invalid=invalid):
                self.assertEqual(check(document(invalid)).reason, "policy-unavailable")

    def test_duplicate_rules_and_oversized_collections_rejected(self):
        for invalid in (document(rule(), rule()),
                        document(*(rule(id=str(100000000000000100 + n))
                                   for n in range(MAX_RULES + 1))),
                        document(aliases=tuple(alias(name=f"aliasx{n}")
                                               for n in range(MAX_ALIASES + 1)))):
            with self.subTest(invalid_type=type(invalid)):
                self.assertFalse(check(invalid).allowed)

    def test_maximum_revision_and_rules_are_valid(self):
        rows = tuple(rule(id=str(100000000000000100 + n)) for n in range(MAX_RULES))
        snapshot = parse_policy(document(*rows, revision=MAX_REVISION), CATALOG)
        self.assertEqual(len(snapshot.rules), MAX_RULES)


class EvaluationTests(unittest.TestCase):
    def test_allows_only_explicit_hard_permission(self):
        self.assertTrue(check().allowed)
        for denied in (False, None, 1, "true"):
            with self.subTest(denied=denied):
                self.assertEqual(check(hard_allowed=denied).reason, "upstream-denied")

    def test_unknown_capabilities_denied(self):
        for name in ("not-registered", [], None, "PING"):
            with self.subTest(name=name):
                self.assertFalse(check(capability=name).allowed)

    def test_missing_document_or_catalog_is_not_empty_policy(self):
        self.assertFalse(check(document=None).allowed)
        self.assertFalse(check(catalog=None).allowed)

    def test_role_and_member_overlap_any_deny_wins(self):
        rows = document(rule(kind="role", id=EXTRA_ROLE), rule(kind="member", id=MEMBER))
        proof = references(TargetReference("role", EXTRA_ROLE),
                           TargetReference("member", MEMBER))
        self.assertEqual(check(rows, resolved=proof).reason, "policy-denied")
        other = actor(member_id=OWNER)
        self.assertTrue(check(rows, context=other, resolved=proof).allowed)

    def test_role_deny_includes_everyone(self):
        rows = document(rule(kind="role", id=HOME))
        self.assertFalse(check(rows, resolved=references(TargetReference("role", HOME))).allowed)

    def test_scope_is_exact_and_unresolved_unrelated_rule_does_not_grant_or_deny(self):
        rows = document(rule(capability="moderation.ban", kind="role", id=EXTRA_ROLE))
        self.assertTrue(check(rows).allowed)
        self.assertEqual(check(rows, capability="moderation.ban").reason,
                         "references-unavailable")

    def test_deleted_or_unverified_ref_quarantines_relevant_command(self):
        rows = document(rule(kind="role", id=EXTRA_ROLE))
        self.assertEqual(check(rows).reason, "references-unavailable")
        self.assertTrue(check(rows, resolved=references(
            TargetReference("role", EXTRA_ROLE))).allowed)
        self.assertEqual(check(rows, resolved=references(
            TargetReference("member", EXTRA_ROLE))).reason, "references-unavailable")

    def test_channel_deny_inherits_into_threads(self):
        rows = document(rule(kind="channel", id=CHANNEL))
        proof = references(TargetReference("channel", CHANNEL))
        thread = actor(channel_id=THREAD, channel_kind="thread", parent_channel_id=CHANNEL)
        self.assertEqual(check(rows, resolved=proof).reason, "policy-denied")
        self.assertEqual(check(rows, resolved=proof, context=thread).reason, "policy-denied")

    def test_thread_deny_is_exact_not_parent_or_other_threads(self):
        rows = document(rule(kind="thread", id=THREAD))
        proof = references(TargetReference("thread", THREAD))
        thread = actor(channel_id=THREAD, channel_kind="thread", parent_channel_id=CHANNEL)
        self.assertFalse(check(rows, resolved=proof, context=thread).allowed)
        self.assertTrue(check(rows, resolved=proof).allowed)
        self.assertTrue(check(rows, resolved=proof,
                              context=replace(thread, channel_id=SECOND_THREAD)).allowed)

    def test_missing_thread_parent_and_malformed_channel_denied(self):
        contexts = (actor(channel_kind="thread", channel_id=THREAD),
                    actor(channel_kind="thread", channel_id=THREAD,
                          parent_channel_id=THREAD),
                    actor(parent_channel_id=CHANNEL), actor(channel_kind="dm"),
                    actor(channel_kind=[]))
        for context in contexts:
            with self.subTest(context=context):
                self.assertEqual(check(context=context).reason, "identity-unavailable")

    def test_missing_dm_or_stale_identity_denied(self):
        contexts = (None, actor(guild_id=OTHER), actor(guild_id=None),
                    actor(member_id=None), actor(role_ids=None),
                    actor(role_ids=frozenset()), actor(role_ids=frozenset({ROLE})),
                    actor(role_ids={HOME, ROLE}), actor(verified=False),
                    actor(verified=1), actor(revision=6), actor(channel_id=None))
        for context in contexts:
            with self.subTest(context=context):
                self.assertEqual(check(context=context).reason, "identity-unavailable")

    def test_missing_stale_or_cross_guild_policy_denied(self):
        cases = ((document(revision=6), 7, HOME), (document(), None, HOME),
                 (document(), True, HOME), (document(guild_id=OTHER), 7, HOME),
                 (document(), 7, OTHER), (document(), 7, None),
                 ({}, 7, HOME))
        for payload, rev, home in cases:
            with self.subTest(payload=payload, rev=rev, home=home):
                self.assertEqual(check(payload, current_revision=rev,
                                       home_guild_id=home).reason, "policy-unavailable")

    def test_reference_proof_must_be_verified_current_and_same_guild(self):
        invalid = (None, references(revision=6), references(guild_id=OTHER),
                   references(verified=False), references(verified=1),
                   references(TargetReference("bogus", ROLE)),
                   references(references=set()))
        for proof in invalid:
            with self.subTest(proof=proof):
                self.assertEqual(check(resolved=proof).reason, "references-unavailable")

    def test_configured_owner_cannot_bypass_hard_or_policy_denial(self):
        rows = document(rule(capability="media.owner", kind="member", id=OWNER))
        proof = references(TargetReference("member", OWNER))
        owner = actor(member_id=OWNER)
        self.assertEqual(check(rows, capability="media.owner", context=owner,
                               resolved=proof).reason, "policy-denied")
        self.assertEqual(check(rows, capability="media.owner", context=owner,
                               resolved=proof, hard_allowed=False).reason, "upstream-denied")


class AliasTests(unittest.TestCase):
    def test_only_curated_read_only_alias_targets(self):
        blocked = ("moderation.ban", "media.owner", "reports.review", "config.manage",
                   ALIAS_CAPABILITY, "latency", "custom", "timestamp", "eval")
        for target in blocked:
            with self.subTest(target=target):
                self.assertFalse(alias_check(document(aliases=(alias(target=target),))).allowed)

    def test_alias_names_collisions_duplicates_and_args_rejected(self):
        blocked = ("ping", "uptime", "alias-run", "alias-new", "alias",
                   "LATENCY", "latency script", "latency;ban", "", "a" * 33)
        for name in blocked:
            with self.subTest(name=name):
                self.assertFalse(alias_check(document(aliases=(alias(name=name),))).allowed)
        self.assertFalse(alias_check(document(aliases=(alias(), alias()))).allowed)
        invalid = document(aliases=({**alias(), "args": {"id": MEMBER}},))
        self.assertFalse(alias_check(invalid).allowed)

    def test_alias_no_nested_execution_and_target_guard_binding(self):
        result = alias_check()
        self.assertTrue(result.allowed)
        self.assertEqual(result.target, "ping")
        self.assertIsNone(alias_check(name="missing").target)
        self.assertFalse(alias_check(target_capability="uptime").allowed)
        self.assertFalse(alias_check(target_capability=None).allowed)
        self.assertFalse(alias_check(alias_hard_allowed=False).allowed)
        self.assertFalse(alias_check(target_hard_allowed=False).allowed)
        self.assertFalse(alias_check(target_hard_allowed=1).allowed)

    def test_alias_and_target_use_actual_invoker_and_same_policy(self):
        actor_context = actor(member_id=OWNER)
        proof = references(TargetReference("member", OWNER))
        for capability in (ALIAS_CAPABILITY, "ping"):
            payload = document(rule(capability, "member", OWNER), aliases=(alias(),))
            with self.subTest(capability=capability):
                result = alias_check(payload, context=actor_context, resolved=proof)
                self.assertEqual(result.reason, "policy-denied")
                self.assertIsNone(result.target)
                self.assertTrue(alias_check(payload, resolved=proof).allowed)

    def test_missing_target_reference_or_stale_policy_blocks_alias(self):
        payload = document(rule("ping", "role", EXTRA_ROLE), aliases=(alias(),))
        self.assertEqual(alias_check(payload).reason, "references-unavailable")
        proof = references(TargetReference("role", EXTRA_ROLE))
        self.assertTrue(alias_check(payload, resolved=proof).allowed)
        self.assertEqual(alias_check(payload, resolved=proof, current_revision=8).reason,
                         "policy-unavailable")


if __name__ == "__main__":
    unittest.main()
