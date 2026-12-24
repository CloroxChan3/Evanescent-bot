"""Synthetic V1 warning cases and isolated SQLite review-only fixtures."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch
import sqlite3
import tempfile

from moderation import ModerationCases
from warning_points_v2 import (
    InvalidWarning, RevisionConflict, SchemaError, StaffAccess, Unavailable,
    WarningPoints, WarningPolicy, WarningRef, install_schema,
)

BASE = 1_800_000_000
GUILD = "101"
OTHER_GUILD = "102"
ACTOR = "201"
OTHER_ACTOR = "202"
MEMBER = "301"
OTHER_MEMBER = "302"
POLICY = WarningPolicy(
    GUILD, enabled=True, revision=1, activated_after=BASE, max_weight=5,
    threshold=5, expiry_seconds=120,
)
STAFF = StaffAccess(GUILD, ACTOR, may_review=True, may_manage=True)


def new_source(cases, *, guild=GUILD, subject=MEMBER, action="warn", created=BASE + 1):
    stamp = datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="seconds")
    with patch("moderation.utc_now", return_value=stamp):
        number = cases.begin(guild=guild, subject=subject, actor=ACTOR,
                             action=action, reason="Synthetic warning")
    return WarningRef(guild, number, subject)


class WarningPointsTests(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.cases = ModerationCases(self.db)
        self.now = BASE + 2
        self.points = WarningPoints(self.db, clock=lambda: self.now)
        install_schema(self.db)

    def counts(self):
        return tuple(self.db.execute(f"SELECT COUNT(*) FROM warning_points_v2_{table}").fetchone()[0]
                     for table in ("point", "audit", "review"))

    def add(self, ref, weight=2, policy=POLICY):
        return self.points.add(STAFF, policy, ref, weight=weight)

    def review(self):
        return self.points.review(STAFF, POLICY, MEMBER)

    def test_add_idempotent_and_v1_reason_history_untouched(self):
        ref = new_source(self.cases)
        source_before = tuple(self.cases.get(ref.guild, ref.case_number))
        self.assertEqual(self.add(ref), self.add(ref))
        self.assertEqual(self.counts(), (1, 1, 0))
        self.assertEqual(self.review().total, 2)
        point = self.points.get(STAFF, POLICY, ref)
        self.assertEqual(point.revision, 1)
        self.assertEqual(point.state, "active")
        with self.assertRaises(RevisionConflict):
            self.add(ref, weight=3)
        self.assertEqual(tuple(self.cases.get(ref.guild, ref.case_number)), source_before)
        self.assertEqual(len(self.cases.edits(ref.guild, ref.case_number)), 0)

    def test_threshold_crossing_once_and_correction_can_cross_again(self):
        first, second, third = [new_source(self.cases) for _ in range(3)]
        self.add(first, 3)
        self.add(second, 2)
        self.add(third, 1)
        self.add(second, 2)
        summary = self.review()
        self.assertEqual(summary.total, 6)
        self.assertTrue(summary.threshold_met)
        self.assertEqual(len(summary.candidates), 1)
        self.assertEqual(summary.candidates[0].ref, second)
        self.assertEqual(summary.candidates[0].points_before, 3)
        self.assertEqual(summary.candidates[0].points_after, 5)
        p = self.points.correct(STAFF, POLICY, first, weight=1, expected_revision=1,
                                reason_code="mistake")
        self.assertEqual(p.revision, 2)
        self.assertFalse(self.review().threshold_met)
        p = self.points.correct(STAFF, POLICY, first, weight=3, expected_revision=2,
                                reason_code="staff_review")
        self.assertEqual(p.revision, 3)
        summary = self.review()
        self.assertEqual(summary.total, 6)
        self.assertEqual(len(summary.candidates), 2)
        self.assertEqual(summary.candidates[0].point_revision, 3)

    def test_wrong_guild_wrong_subject_wrong_policy(self):
        ref = new_source(self.cases, guild=OTHER_GUILD)
        with self.assertRaises(InvalidWarning):
            self.add(ref)
        same_number = WarningRef(GUILD, ref.case_number, MEMBER)
        with self.assertRaises(InvalidWarning):
            self.add(same_number)
        local = new_source(self.cases)
        with self.assertRaises(InvalidWarning):
            self.add(replace(local, subject=OTHER_MEMBER))
        with self.assertRaises(Unavailable):
            self.add(local, policy=replace(POLICY, guild=OTHER_GUILD))
        for method in (self.points.get, self.points.audit):
            with self.assertRaises(InvalidWarning):
                method(STAFF, POLICY, ref)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_same_case_number_separate_guilds_and_subjects(self):
        local = new_source(self.cases)
        other = new_source(self.cases, guild=OTHER_GUILD)
        self.assertEqual(local.case_number, other.case_number)
        self.add(local)
        access = replace(STAFF, guild=OTHER_GUILD)
        policy = replace(POLICY, guild=OTHER_GUILD)
        self.points.add(access, policy, other, weight=4)
        self.add(new_source(self.cases, subject=OTHER_MEMBER), 3)
        self.assertEqual(self.review().total, 2)
        self.assertEqual(self.points.review(access, policy, MEMBER).total, 4)
        self.assertEqual(self.points.review(STAFF, POLICY, OTHER_MEMBER).total, 3)
        self.assertEqual(self.counts(), (3, 3, 0))

    def test_non_applied_or_non_warning_rejected(self):
        kicked = new_source(self.cases, action="kick")
        self.cases.finish(kicked.guild, kicked.case_number, "applied")
        pending = new_source(self.cases)
        with self.db:
            # Synthetic fixture only; V1 normally creates warnings as applied.
            self.db.execute("UPDATE moderation_case SET status='pending' WHERE guild=? AND number=?",
                            (pending.guild, pending.case_number))
        for ref in (kicked, pending, WarningRef(GUILD, 99, MEMBER), None):
            with self.subTest(ref=ref):
                with self.assertRaises(InvalidWarning):
                    self.add(ref)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_no_backfill_cutoff_or_future_case(self):
        for created in (BASE - 1, BASE, BASE + 3):
            with self.subTest(created=created):
                with self.assertRaises(InvalidWarning):
                    self.add(new_source(self.cases, created=created))
        self.assertEqual(self.counts(), (0, 0, 0))
        self.add(new_source(self.cases, created=BASE + 1))
        self.assertEqual(self.counts(), (1, 1, 0))

    def test_malformed_source_date_rejected(self):
        ref = new_source(self.cases)
        with self.db:
            self.db.execute("UPDATE moderation_case SET created='not-a-date' WHERE guild=? AND number=?",
                            (ref.guild, ref.case_number))
        with self.assertRaises(InvalidWarning):
            self.add(ref)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_disabled_missing_invalid_policy_and_denied_access(self):
        ref = new_source(self.cases)
        self.add(ref)
        for policy in (
            None, WarningPolicy(GUILD), replace(POLICY, enabled=False),
            replace(POLICY, enabled=1), replace(POLICY, schema_version=True),
            replace(POLICY, schema_version=99), replace(POLICY, revision=0),
            replace(POLICY, activated_after=0), replace(POLICY, activated_after=self.now + 1),
            replace(POLICY, max_weight=True), replace(POLICY, max_weight=101),
            replace(POLICY, threshold=1001), replace(POLICY, expiry_seconds=59),
            replace(POLICY, expiry_seconds=365 * 86400 + 1),
        ):
            with self.subTest(policy=policy):
                with self.assertRaises(Unavailable):
                    self.add(ref, policy=policy)
                with self.assertRaises(Unavailable):
                    self.points.review(STAFF, policy, MEMBER)
        for access in (None, StaffAccess(GUILD, ACTOR),
                       replace(STAFF, actor="not-an-id"),
                       replace(STAFF, may_review=1), replace(STAFF, may_review=False)):
            with self.assertRaises(Unavailable):
                self.points.get(access, POLICY, ref)
            with self.assertRaises(Unavailable):
                self.points.audit(access, POLICY, ref)
            with self.assertRaises(Unavailable):
                self.points.review(access, POLICY, MEMBER)
        self.assertEqual(self.counts(), (1, 1, 0))

    def test_staff_read_only_cannot_write(self):
        ref = new_source(self.cases)
        self.add(ref)
        access = replace(STAFF, may_manage=False)
        self.assertEqual(self.points.get(access, POLICY, ref).weight, 2)
        with self.assertRaises(Unavailable):
            self.points.add(access, POLICY, new_source(self.cases), weight=1)
        with self.assertRaises(Unavailable):
            self.points.correct(access, POLICY, ref, weight=3, expected_revision=1, reason_code="mistake")
        with self.assertRaises(Unavailable):
            self.points.void(access, POLICY, ref, expected_revision=1, reason_code="mistake")
        self.assertEqual(self.counts(), (1, 1, 0))

    def test_weight_and_identifiers_strictly_bounded(self):
        ref = new_source(self.cases)
        for weight in (True, 0, 6, 2.5, "2", None, -1, 2**64):
            with self.subTest(weight=weight):
                with self.assertRaises(ValueError):
                    self.add(ref, weight)
        for bad in (replace(ref, case_number=True), replace(ref, case_number=0),
                    replace(ref, subject="0"), replace(ref, subject="00301"),
                    replace(ref, subject="18446744073709551616"), replace(ref, subject="３"),
                    replace(ref, subject=301), replace(ref, subject="3' OR 1=1")):
            with self.assertRaises(InvalidWarning):
                self.add(bad)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_expiry_anchored_to_source_and_not_reset_by_correction(self):
        ref = new_source(self.cases)
        original = self.add(ref, 5)
        self.assertEqual(original.expires_at, BASE + 121)
        self.now = BASE + 100
        p = self.points.correct(STAFF, POLICY, ref, weight=3, expected_revision=1,
                                reason_code="mistake")
        self.assertEqual(p.expires_at, original.expires_at)
        self.now = BASE + 120
        self.assertEqual(self.review().total, 3)
        self.now = BASE + 121
        self.assertEqual(self.review().total, 0)
        self.assertEqual(self.points.get(STAFF, POLICY, ref).state, "expired")
        self.assertFalse(self.review().threshold_met)
        self.assertEqual(len(self.review().candidates), 1)
        with self.assertRaises(InvalidWarning):
            self.points.correct(STAFF, POLICY, ref, weight=5, expected_revision=2,
                                reason_code="mistake")
        stale = new_source(self.cases, created=BASE + 1)
        with self.assertRaises(InvalidWarning):
            self.add(stale)
        # New explicit warning after expiration can cross the threshold again.
        latest = new_source(self.cases, created=self.now)
        self.add(latest, 5)
        self.assertEqual(self.review().total, 5)
        self.assertEqual(len(self.review().candidates), 2)

    def test_void_and_optimistic_revision_audit(self):
        ref = new_source(self.cases)
        first = self.add(ref, 3)
        editor = replace(STAFF, actor=OTHER_ACTOR)
        self.points.correct(editor, POLICY, ref, weight=4, expected_revision=first.revision,
                            reason_code="mistake")
        with self.assertRaises(RevisionConflict):
            self.points.void(STAFF, POLICY, ref, expected_revision=1, reason_code="staff_review")
        p = self.points.void(STAFF, POLICY, ref, expected_revision=2, reason_code="staff_review")
        self.assertEqual((p.state, p.revision), ("void", 3))
        self.assertEqual(p, self.points.void(STAFF, POLICY, ref, expected_revision=3,
                                            reason_code="staff_review"))
        self.assertEqual(self.add(ref, 4), p)
        self.assertEqual(self.review().total, 0)
        with self.assertRaises(InvalidWarning):
            self.points.correct(STAFF, POLICY, ref, weight=2, expected_revision=3,
                                reason_code="mistake")
        events = self.points.audit(STAFF, POLICY, ref)
        self.assertEqual([(e.revision, e.operation, e.actor) for e in events],
                         [(3, "void", ACTOR), (2, "correct", OTHER_ACTOR), (1, "add", ACTOR)])
        self.assertEqual((events[1].old_weight, events[1].new_weight), (3, 4))
        self.assertEqual((events[0].old_voided, events[0].new_voided), (False, True))
        self.assertEqual(events[2].old_voided, None)
        self.assertEqual(self.counts(), (1, 3, 0))
        self.assertEqual(len(self.cases.edits(GUILD, ref.case_number)), 0)

    def test_noop_correction_and_invalid_reason_pagination(self):
        ref = new_source(self.cases)
        first = self.add(ref, 5)
        self.assertEqual(self.points.correct(STAFF, POLICY, ref, weight=5,
                                            expected_revision=1, reason_code="mistake"), first)
        with self.assertRaises(ValueError):
            self.points.void(STAFF, POLICY, ref, expected_revision=1, reason_code="arbitrary text")
        with self.assertRaises(RevisionConflict):
            self.points.void(STAFF, POLICY, ref, expected_revision=True, reason_code="mistake")
        self.points.void(STAFF, POLICY, ref, expected_revision=1, reason_code="mistake")
        latest, = self.points.audit(STAFF, POLICY, ref, limit=1)
        older, = self.points.audit(STAFF, POLICY, ref, before_revision=latest.revision, limit=1)
        self.assertEqual((latest.revision, older.revision), (2, 1))
        for limit in (0, 101, True):
            with self.assertRaises(ValueError):
                self.points.audit(STAFF, POLICY, ref, limit=limit)
            with self.assertRaises(ValueError):
                self.points.review(STAFF, POLICY, MEMBER, limit=limit)

    def test_source_reason_edit_does_not_rescore_and_missing_source_excluded(self):
        ref = new_source(self.cases)
        self.add(ref, 5)
        self.cases.revise(guild=ref.guild, number=ref.case_number, editor=ACTOR,
                          reason="Edited synthetic warning")
        self.assertEqual(self.review().total, 5)
        self.assertEqual(self.add(ref, 5).revision, 1)
        with self.db:
            # Simulates a malformed external source migration; no real deletion.
            self.db.execute("DELETE FROM moderation_case WHERE guild=? AND number=?",
                            (ref.guild, ref.case_number))
        self.assertEqual(self.review().total, 0)
        self.assertEqual(len(self.review().candidates), 1)
        with self.assertRaises(InvalidWarning):
            self.points.get(STAFF, POLICY, ref)
        self.assertEqual(len(self.points.audit(STAFF, POLICY, ref)), 1)

    def test_mutated_noncanonical_source_date_cannot_count_or_be_corrected(self):
        ref = new_source(self.cases)
        self.add(ref, 5)
        source = self.cases.get(ref.guild, ref.case_number)["created"]
        for changed in (source.replace("+00:00", ".500000+00:00"),
                        source.replace("+00:00", ".000000+00:00"),
                        source.replace("+00:00", "Z"),
                        source.replace("T", " ")):
            with self.subTest(changed=changed):
                with self.db:
                    self.db.execute("UPDATE moderation_case SET created=? WHERE guild=? AND number=?",
                                    (changed, ref.guild, ref.case_number))
                self.assertEqual(self.review().total, 0)
                self.assertFalse(self.review().threshold_met)
                with self.assertRaises(InvalidWarning):
                    self.points.get(STAFF, POLICY, ref)
                with self.assertRaises(InvalidWarning):
                    self.points.correct(STAFF, POLICY, ref, weight=3, expected_revision=1,
                                        reason_code="mistake")
                self.assertEqual(len(self.points.audit(STAFF, POLICY, ref)), 1)
        with self.db:
            self.db.execute("UPDATE moderation_case SET created=? WHERE guild=? AND number=?",
                            (source, ref.guild, ref.case_number))
        self.assertEqual(self.review().total, 5)
        self.assertEqual(self.points.get(STAFF, POLICY, ref).state, "active")

    def test_clock_before_source_never_returns_active_points(self):
        ref = new_source(self.cases)
        self.add(ref, 5)
        self.now = BASE
        with self.assertRaises(Unavailable):
            self.points.get(STAFF, POLICY, ref)
        with self.assertRaises(Unavailable):
            self.points.correct(STAFF, POLICY, ref, weight=1, expected_revision=1,
                                reason_code="mistake")
        self.assertEqual(self.review().total, 0)
        self.assertEqual(self.review().candidates, ())
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_atomic_rollback_if_audit_insert_fails(self):
        ref = new_source(self.cases)
        with self.db:
            self.db.execute(
                """CREATE TRIGGER synthetic_audit_failure BEFORE INSERT ON warning_points_v2_audit
                   BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.add(ref, 5)
        self.assertEqual(self.counts(), (0, 0, 0))
        self.assertFalse(self.db.in_transaction)

    def test_schema_additive_idempotent_and_unknown_version_denied(self):
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT version FROM warning_points_v2_schema").fetchone(), (1,))
        ref = new_source(self.cases)
        self.add(ref)
        install_schema(self.db)
        self.assertEqual(self.counts(), (1, 1, 0))
        with self.db:
            self.db.execute("UPDATE warning_points_v2_schema SET version=2")
        with self.assertRaises(SchemaError):
            install_schema(self.db)
        with self.assertRaises(SchemaError):
            self.add(ref)
        self.assertEqual(self.counts(), (1, 1, 0))

    def test_constructor_does_not_install_or_migrate(self):
        with sqlite3.connect(":memory:") as db:
            store = WarningPoints(db, clock=lambda: self.now)
            with self.assertRaises(SchemaError):
                store.review(STAFF, POLICY, MEMBER)
            with self.assertRaises(SchemaError):
                install_schema(db)
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                             [])
        with sqlite3.connect(":memory:") as db:
            ModerationCases(db)
            db.execute("CREATE TABLE warning_points_v2_audit (id INTEGER)")
            db.commit()
            with self.assertRaises(SchemaError):
                install_schema(db)
            tables = db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'warning_points_v2%'")
            self.assertEqual(tables.fetchall(), [("warning_points_v2_audit",)])


class WarningPointsConcurrencyTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "synthetic.sqlite3"
        self.db = sqlite3.connect(self.path, timeout=10)
        self.addCleanup(self.db.close)
        self.cases = ModerationCases(self.db)
        install_schema(self.db)

    def parallel(self, count, operation):
        ready = Barrier(count)

        def run(index):
            # Separate connections ensure the test exercises SQLite writer serialization.
            db = sqlite3.connect(self.path, timeout=10)
            try:
                store = WarningPoints(db, clock=lambda: BASE + 2)
                ready.wait(timeout=10)
                return operation(store, index)
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=count) as pool:
            return list(pool.map(run, range(count)))

    def test_duplicate_add_with_concurrent_retries(self):
        ref = new_source(self.cases)
        results = self.parallel(8, lambda store, _: store.add(STAFF, POLICY, ref, weight=5))
        self.assertTrue(all(p == results[0] for p in results))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM warning_points_v2_point").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM warning_points_v2_audit").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM warning_points_v2_review").fetchone()[0], 1)

    def test_distinct_concurrent_add_crosses_threshold_once(self):
        refs = [new_source(self.cases) for _ in range(8)]
        self.parallel(8, lambda store, i: store.add(STAFF, POLICY, refs[i], weight=1))
        self.assertEqual(self.db.execute("SELECT SUM(weight) FROM warning_points_v2_point").fetchone()[0], 8)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM warning_points_v2_review").fetchone()[0], 1)

    def test_concurrent_corrections_at_same_revision_allow_one_editor(self):
        ref = new_source(self.cases)
        store = WarningPoints(self.db, clock=lambda: BASE + 2)
        store.add(STAFF, POLICY, ref, weight=1)

        def change(store, i):
            try:
                return store.correct(STAFF, POLICY, ref, weight=i + 2, expected_revision=1,
                                     reason_code="mistake")
            except RevisionConflict:
                return None

        results = self.parallel(2, change)
        self.assertEqual(sum(item is not None for item in results), 1)
        self.assertEqual(store.get(STAFF, POLICY, ref).revision, 2)
        self.assertEqual(len(store.audit(STAFF, POLICY, ref)), 2)
