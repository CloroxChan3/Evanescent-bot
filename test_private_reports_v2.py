"""Synthetic consent, privacy, retention and SQLite concurrency checks."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from unittest import TestCase
import sqlite3
import tempfile

from private_reports_v2 import (
    ACTIVE_TTL, CLOSED_TTL, CONSENT_TTL, METADATA_TTL, ConsentError, InvalidState,
    MemberAccess, NotFound, PrivateReports, RateLimited, ReportPolicy, ReportRef,
    SchemaError, StaffAccess, Unavailable, WorkerAccess, install_schema,
)

BASE = 1_800_000_000
GUILD = "101"
OTHER_GUILD = "102"
MEMBER = "201"
OTHER_MEMBER = "202"
REVIEWER = "301"
ROLE = "401"
POLICY = ReportPolicy(GUILD, enabled=True, reviewer_role=ROLE, revision=1)
BODY = "Synthetic private report text"


def member(now=BASE, *, flow="501", actor=MEMBER):
    return MemberAccess(GUILD, actor, flow, now, verified=True, private_home_context=True)


def staff(now=BASE, *, flow="601"):
    return StaffAccess(GUILD, REVIEWER, ROLE, flow, now, verified=True, role_current=True,
                       manage_messages=True, private_home_context=True)


def worker(now=BASE, **permissions):
    return WorkerAccess(GUILD, now, verified=True, **permissions)


class PrivateReportTests(TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        install_schema(self.db)
        self.now = BASE
        self.store = PrivateReports(self.db, home_guild=GUILD, clock=lambda: self.now)
        self.access = member()
        self.staff = staff()

    def count(self, table):
        return self.db.execute(f"SELECT COUNT(*) FROM private_reports_v2_{table}").fetchone()[0]

    def request(self, access=None, body=BODY, *, notify=False, policy=POLICY):
        return self.store.request_consent(access or self.access, policy, body, notify=notify)

    def submit(self, access=None, body=BODY, *, notify=False):
        access = access or self.access
        consent = self.request(access, body, notify=notify)
        return self.store.confirm(access, POLICY, consent.token, body, notify=notify)

    def test_preconsent_keeps_no_body_or_raw_token_and_single_use(self):
        consent = self.request()
        self.assertEqual(consent.expires_at, BASE + CONSENT_TTL)
        self.assertEqual(self.count("consent"), 1)
        self.assertEqual(self.count("content"), 0)
        self.assertEqual(self.count("report"), 0)
        stored = repr(self.db.execute("SELECT * FROM private_reports_v2_consent").fetchall())
        self.assertNotIn(BODY, stored)
        self.assertNotIn(consent.token, stored)
        self.assertNotIn(consent.token, repr(consent))
        ref = self.store.confirm(self.access, POLICY, consent.token, BODY)
        self.assertEqual(self.count("consent"), 0)
        self.assertEqual(self.store.status(self.access, POLICY, ref).messages[0].body, BODY)
        self.assertNotIn(BODY, repr(self.store.status(self.access, POLICY, ref)))
        with self.assertRaises(ConsentError):
            self.store.confirm(self.access, POLICY, consent.token, BODY)
        with self.assertRaises(ConsentError):
            self.request()
        self.assertEqual(self.count("report"), 1)
        self.assertEqual(self.count("content"), 1)
        self.assertEqual(self.count("outbox"), 0)

    def test_consent_bound_to_exact_actor_guild_flow_content_policy_and_opt_in(self):
        consent = self.request(notify=True)
        for changed in (
                replace(self.access, actor=OTHER_MEMBER),
                replace(self.access, flow="502"),
                replace(self.access, flow_created_at=BASE - 1)):
            with self.assertRaises(ConsentError):
                self.store.confirm(changed, POLICY, consent.token, BODY, notify=True)
        with self.assertRaises(Unavailable):
            self.store.confirm(replace(self.access, guild=OTHER_GUILD), POLICY,
                               consent.token, BODY, notify=True)
        with self.assertRaises(ConsentError):
            self.store.confirm(self.access, POLICY, consent.token, BODY + " changed", notify=True)
        with self.assertRaises(ConsentError):
            self.store.confirm(self.access, POLICY, consent.token, BODY, notify=False)
        with self.assertRaises(ConsentError):
            self.store.confirm(self.access, replace(POLICY, revision=2), consent.token, BODY, notify=True)
        self.assertEqual(self.count("content"), 0)
        ref = self.store.confirm(self.access, POLICY, consent.token, BODY, notify=True)
        self.assertTrue(self.store.status(self.access, POLICY, ref).notifications_enabled)

    def test_expired_consent_and_stale_context_not_reused(self):
        consent = self.request()
        self.now = consent.expires_at
        with self.assertRaises(Unavailable):
            self.store.confirm(self.access, POLICY, consent.token, BODY)
        with self.assertRaises(Unavailable):
            self.request()
        self.assertEqual(self.count("consent"), 0)
        self.assertEqual(self.db.execute(
            "SELECT observed_at FROM private_reports_v2_schema").fetchone(), (consent.expires_at,))
        self.now = BASE + 1
        with self.assertRaises(Unavailable):
            self.store.confirm(self.access, POLICY, consent.token, BODY)
        self.assertEqual(self.count("consent"), 0)
        self.now = consent.expires_at
        self.store.sweep(worker(self.now, may_retain=True))
        fresh = member(self.now, flow="502")
        with self.assertRaises(ConsentError):
            self.store.confirm(fresh, POLICY, consent.token, BODY)
        self.assertEqual(self.count("report"), 0)
        self.assertEqual(self.count("content"), 0)

    def test_unverified_dm_cross_guild_and_unconfigured_fail_closed(self):
        for access in (None, replace(self.access, verified=False),
                       replace(self.access, private_home_context=False),
                       replace(self.access, guild=OTHER_GUILD),
                       replace(self.access, actor="bad"), replace(self.access, flow="bad"),
                       replace(self.access, verified=1)):
            with self.subTest(access=access):
                with self.assertRaises(Unavailable):
                    self.store.request_consent(access, POLICY, BODY)
        for policy in (None, ReportPolicy(GUILD), replace(POLICY, enabled=False),
                       replace(POLICY, enabled=1), replace(POLICY, guild=OTHER_GUILD),
                       replace(POLICY, reviewer_role=""), replace(POLICY, revision=0),
                       replace(POLICY, schema_version=True)):
            with self.subTest(policy=policy):
                with self.assertRaises(Unavailable):
                    self.request(policy=policy)
        self.assertEqual(self.count("consent"), 0)
        self.assertEqual(self.count("report"), 0)

    def test_expiry_cleanup_survives_other_denied_confirmation(self):
        consent = self.request()
        self.now = consent.expires_at
        fresh = member(self.now, flow="502")
        with self.assertRaises(ConsentError):
            self.store.confirm(fresh, POLICY, consent.token, BODY)
        self.assertEqual(self.count("report"), 0)
        self.assertEqual(self.count("consent"), 0)
        self.now -= 1
        with self.assertRaises(Unavailable):
            self.store.confirm(self.access, POLICY, consent.token, BODY)
        self.assertEqual(self.count("report"), 0)

    def test_everyone_role_rejected_even_with_native_permission(self):
        ref = self.submit()
        unsafe_policy = replace(POLICY, reviewer_role=GUILD)
        otherwise_valid = replace(self.staff, reviewer_role=GUILD)
        with self.assertRaises(Unavailable):
            self.request(member(flow="509"), policy=unsafe_policy)
        with self.assertRaises(Unavailable):
            self.store.staff_read(otherwise_valid, unsafe_policy, ref)
        with self.assertRaises(Unavailable):
            self.store.staff_reply(otherwise_valid, unsafe_policy, ref, "Denied")
        with self.assertRaises(Unavailable):
            self.store.staff_close(otherwise_valid, unsafe_policy, ref)
        with self.assertRaises(Unavailable):
            self.store.staff_audit(otherwise_valid, unsafe_policy, ref)
        self.assertEqual(self.count("audit"), 1)
        self.assertEqual(self.count("content"), 1)

    def test_body_limit_mentions_references_and_no_attachment_argument(self):
        for body in ("", "  ", "x"*1001, "😀"*501, "\ud800", "@everyone",
                     "@here", "<@123>", "<@&123>", "<#123>", "a\0b",
                     "https://discord.com/channels/1/2/3",
                     "https://cdn.discordapp.com/attachments/1/2/a.png"):
            with self.subTest(body=repr(body)[:50]):
                with self.assertRaises(ValueError):
                    self.request(body=body)
        with self.assertRaises(TypeError):
            self.store.request_consent(self.access, POLICY, BODY, attachments=[])
        with self.assertRaises(TypeError):
            self.store.request_consent(self.access, POLICY, BODY, message_reference="123")
        with self.assertRaises(ValueError):
            self.request(notify=1)
        self.assertEqual(self.count("consent"), 0)
        ref = self.submit(body="x"*1000)
        self.assertEqual(len(self.store.status(self.access, POLICY, ref).messages[0].body), 1000)

    def test_submitter_ownership_and_wrong_guild_all_reads_generic(self):
        ref = self.submit()
        other = member(actor=OTHER_MEMBER)
        for access, invalid_ref in (
                (other, ref), (self.access, ReportRef(OTHER_GUILD, ref.report_id)),
                (self.access, ReportRef(GUILD, "f"*32)), (self.access, None)):
            with self.subTest(access=access, ref=invalid_ref):
                with self.assertRaisesRegex(NotFound, "^Report was not found[.]$"):
                    self.store.status(access, POLICY, invalid_ref)
                with self.assertRaises(NotFound):
                    self.store.withdraw(access, POLICY, invalid_ref)
        self.assertEqual(self.store.status(self.access, POLICY, ref).state, "active")
        self.assertEqual(self.count("content"), 1)

    def test_reviewer_requires_current_configured_role_and_hard_permission(self):
        ref = self.submit()
        for denied in (None, self.access, replace(self.staff, verified=False),
                       replace(self.staff, role_current=False), replace(self.staff, manage_messages=False),
                       replace(self.staff, reviewer_role="999"), replace(self.staff, guild=OTHER_GUILD),
                       replace(self.staff, checked_at=BASE - 30),
                       replace(self.staff, private_home_context=False),
                       replace(self.staff, role_current=1)):
            with self.subTest(access=denied):
                with self.assertRaises(Unavailable):
                    self.store.staff_read(denied, POLICY, ref)
                with self.assertRaises(Unavailable):
                    self.store.staff_reply(denied, POLICY, ref, BODY)
                with self.assertRaises(Unavailable):
                    self.store.staff_close(denied, POLICY, ref)
                with self.assertRaises(Unavailable):
                    self.store.staff_audit(denied, POLICY, ref)
        self.assertEqual(self.count("audit"), 1)
        self.store.staff_read(self.staff, POLICY, ref)
        # Role revocation is supplied by the next trusted proof; no owner bypass exists.
        with self.assertRaises(Unavailable):
            self.store.staff_read(replace(self.staff, role_current=False), POLICY, ref)
        with self.assertRaises(Unavailable):
            self.store.staff_read(self.staff, replace(POLICY, reviewer_role="402"), ref)
        self.assertEqual(self.count("audit"), 2)

    def test_staff_read_reply_close_and_audit_no_notification_by_default(self):
        ref = self.submit()
        self.assertEqual(self.store.staff_read(self.staff, POLICY, ref).messages[0].body, BODY)
        self.store.staff_reply(self.staff, POLICY, ref, "Synthetic staff reply")
        with self.assertRaises(InvalidState):
            self.store.staff_reply(self.staff, POLICY, ref, "Duplicate")
        with self.assertRaises(InvalidState):
            self.store.staff_close(self.staff, POLICY, ref)
        reply = self.store.status(self.access, POLICY, ref)
        self.assertEqual([m.kind for m in reply.messages], ["submitter", "staff"])
        self.assertEqual(reply.messages[1].body, "Synthetic staff reply")
        close = replace(self.staff, flow="602")
        self.store.staff_close(close, POLICY, ref)
        self.store.staff_close(close, POLICY, ref)
        self.assertEqual(self.store.status(self.access, POLICY, ref).state, "closed")
        with self.assertRaises(InvalidState):
            self.store.staff_reply(replace(self.staff, flow="603"), POLICY, ref, "No reply")
        audit = self.store.staff_audit(staff(flow="604"), POLICY, ref)
        self.assertEqual([row.operation for row in audit],
                         ["staff_audit_read", "staff_close", "staff_reply", "staff_read", "submitted"])
        self.assertNotIn(BODY, repr(audit))
        self.assertNotIn("Synthetic staff reply", repr(audit))
        self.assertEqual(self.count("outbox"), 0)

    def test_rate_limits_requests_and_submissions_separate(self):
        for i in range(3):
            self.submit(member(flow=str(501 + i)))
        access = member(flow="504")
        consent = self.request(access)
        with self.assertRaises(RateLimited):
            self.store.confirm(access, POLICY, consent.token, BODY)
        self.request(member(flow="505"))
        with self.assertRaises(RateLimited):
            self.request(member(flow="506"))
        self.assertEqual(self.count("report"), 3)
        self.assertEqual(self.count("content"), 3)
        self.now = BASE + 86400
        self.submit(member(self.now, flow="507"))
        self.assertEqual(self.count("report"), 4)

    def test_request_rate_exact_window_and_staff_rate(self):
        for i in range(5):
            self.request(member(flow=str(510 + i)))
        self.now = BASE+899
        with self.assertRaises(RateLimited):
            self.request(member(self.now, flow="520"))
        self.now = BASE+900
        ref = self.submit(member(self.now, flow="521"))
        for i in range(20):
            self.store.staff_reply(staff(self.now, flow=str(650 + i)), POLICY, ref, "Reply")
        with self.assertRaises(RateLimited):
            self.store.staff_reply(staff(self.now, flow="680"), POLICY, ref, "Limited")
        self.now += 3600
        self.store.staff_reply(staff(self.now, flow="681"), POLICY, ref, "Another reply")
        self.assertEqual(len(self.store.status(member(self.now), POLICY, ref).messages), 22)

    def test_withdraw_deletes_content_cancels_notifications_and_preserves_metadata(self):
        ref = self.submit(notify=True)
        self.store.staff_reply(self.staff, POLICY, ref, "Private staff reply")
        notice = self.store.claim_notification(worker(may_notify=True), POLICY)
        self.assertTrue(self.store.check_notification(worker(may_notify=True), POLICY, notice))
        receipt = self.store.withdraw(self.access, POLICY, ref)
        self.assertEqual(vars(receipt), {"ref": ref, "operation": "withdrawal"})
        withdrawn = self.store.status(self.access, POLICY, ref)
        self.assertEqual(withdrawn.state, "withdrawn")
        self.assertEqual(withdrawn.messages, ())
        self.assertFalse(withdrawn.notifications_enabled)
        self.assertEqual(self.count("content"), 0)
        self.assertEqual(self.store.withdraw(self.access, POLICY, ref), receipt)
        self.assertFalse(self.store.check_notification(worker(may_notify=True), POLICY, notice))
        self.assertFalse(self.store.finish_notification(worker(may_notify=True), POLICY, notice,
                                                       outcome="delivered"))
        self.assertIsNone(self.store.claim_notification(worker(may_notify=True), POLICY))
        with self.assertRaises(InvalidState):
            self.store.staff_reply(staff(flow="602"), POLICY, ref, "Too late")
        self.assertEqual(self.store.staff_read(staff(flow="603"), POLICY, ref).messages, ())
        self.assertEqual(self.count("report"), 1)
        self.assertEqual(self.db.execute("SELECT status FROM private_reports_v2_outbox").fetchone(),
                         ("canceled",))

    def test_notification_generic_opt_in_claim_once_uncertain_never_resent(self):
        ref = self.submit(notify=True)
        self.store.staff_reply(self.staff, POLICY, ref, "Do not put this in notice")
        self.assertEqual(self.count("outbox"), 1)
        raw = repr(self.db.execute("SELECT * FROM private_reports_v2_outbox").fetchall())
        self.assertNotIn(BODY, raw)
        self.assertNotIn("Do not put this in notice", raw)
        w = worker(may_notify=True)
        claim = self.store.claim_notification(w, POLICY)
        self.assertEqual(claim.ref, ref)
        self.assertEqual(claim.recipient, MEMBER)
        self.assertNotIn(claim.token, repr(claim))
        self.assertIsNone(self.store.claim_notification(w, POLICY))
        self.assertTrue(self.store.check_notification(w, POLICY, claim))
        self.assertFalse(self.store.check_notification(w, POLICY, replace(claim, token="x"*43)))
        self.assertFalse(self.store.check_notification(w, POLICY, replace(claim, recipient=OTHER_MEMBER)))
        self.assertTrue(self.store.finish_notification(w, POLICY, claim, outcome="uncertain"))
        self.assertFalse(self.store.check_notification(w, POLICY, claim))
        self.assertFalse(self.store.finish_notification(w, POLICY, claim, outcome="delivered"))
        self.assertIsNone(self.store.claim_notification(w, POLICY))
        self.assertEqual(self.db.execute("SELECT status,claim_hash FROM private_reports_v2_outbox").fetchone(),
                         ("uncertain", None))

    def test_opt_out_abandoned_and_worker_role_is_not_staff(self):
        ref = self.submit(notify=True)
        self.store.staff_reply(self.staff, POLICY, ref, "Reply")
        w = worker(may_notify=True)
        claim = self.store.claim_notification(w, POLICY)
        # A claimed row never becomes pending on restart or on a subsequent claim.
        restarted = PrivateReports(self.db, home_guild=GUILD, clock=lambda: self.now)
        self.assertIsNone(restarted.claim_notification(w, POLICY))
        self.store.disable_notifications(self.access, POLICY, ref)
        self.assertFalse(self.store.check_notification(w, POLICY, claim))
        self.store.staff_reply(staff(flow="602"), POLICY, ref, "Muted")
        self.assertEqual(self.count("outbox"), 1)
        with self.assertRaises(Unavailable):
            self.store.staff_read(w, POLICY, ref)
        for denied in (self.staff, self.access, worker(may_retain=True),
                       replace(w, checked_at=BASE-30), replace(w, guild=OTHER_GUILD)):
            with self.assertRaises(Unavailable):
                self.store.claim_notification(denied, POLICY)

    def test_active_content_expiry_and_metadata_deadline(self):
        ref = self.submit(notify=True)
        self.store.staff_reply(self.staff, POLICY, ref, "Reply")
        self.now = BASE + ACTIVE_TTL - 1
        self.assertEqual(len(self.store.status(member(self.now), POLICY, ref).messages), 2)
        self.now = BASE + ACTIVE_TTL
        expired = self.store.status(member(self.now), POLICY, ref)
        self.assertEqual(expired.state, "expired")
        self.assertEqual(expired.messages, ())
        self.assertEqual(self.count("content"), 0)
        self.assertEqual(self.count("report"), 1)
        self.assertIsNone(self.store.claim_notification(worker(self.now, may_notify=True), POLICY))
        self.assertEqual(self.db.execute(
            "SELECT actor,operation FROM private_reports_v2_audit ORDER BY id DESC LIMIT 1").fetchone(),
            (None, "content_expired"))
        self.now = BASE + METADATA_TTL
        self.store.sweep(worker(self.now, may_retain=True))
        self.assertEqual(self.count("report"), 0)
        self.assertEqual(self.count("audit"), 0)
        self.assertEqual(self.count("outbox"), 0)
        self.assertEqual(self.count("rate"), 0)
        with self.assertRaises(NotFound):
            self.store.status(member(self.now), POLICY, ref)

    def test_closed_content_expiry_max_seven_days_and_no_extension(self):
        ref = self.submit()
        self.now = BASE + 86400
        self.store.staff_close(staff(self.now), POLICY, ref)
        closed = self.store.status(member(self.now), POLICY, ref)
        self.assertEqual(closed.content_until, self.now+CLOSED_TTL)
        self.assertEqual(closed.metadata_until, BASE+METADATA_TTL)
        self.now = closed.content_until
        self.store.sweep(worker(self.now, may_retain=True))
        self.assertEqual(self.store.status(member(self.now), POLICY, ref).messages, ())
        self.assertEqual(self.store.status(member(self.now), POLICY, ref).state, "closed")
        latest = self.submit(member(self.now, flow="502"))
        original_deadline = self.now + ACTIVE_TTL
        self.now = original_deadline - 1
        self.store.staff_close(staff(self.now, flow="603"), POLICY, latest)
        self.assertEqual(self.store.status(member(self.now), POLICY, latest).content_until,
                         original_deadline)

    def test_retention_worker_only_and_disabled_access_still_denied(self):
        ref = self.submit()
        self.now = BASE + ACTIVE_TTL
        disabled = replace(POLICY, enabled=False)
        with self.assertRaises(Unavailable):
            self.store.status(member(self.now), disabled, ref)
        with self.assertRaises(Unavailable):
            self.store.staff_read(staff(self.now), disabled, ref)
        with self.assertRaises(Unavailable):
            self.store.sweep(worker(self.now, may_notify=True))
        # Even a denied read at an observed expiry commits time-derived cleanup.
        self.assertEqual(self.count("content"), 0)
        self.store.sweep(worker(self.now, may_retain=True))
        self.assertEqual(self.count("content"), 0)

    def test_disabled_privacy_path_is_identity_bound_and_cannot_read_or_create(self):
        ref = self.submit(notify=True)
        self.store.staff_reply(self.staff, POLICY, ref, "Private reply")
        w = worker(may_notify=True)
        claim = self.store.claim_notification(w, POLICY)
        disabled = ReportPolicy(GUILD)
        for access in (
                member(actor=OTHER_MEMBER), replace(self.access, verified=False),
                replace(self.access, private_home_context=False),
                replace(self.access, flow_created_at=BASE-CONSENT_TTL),
                replace(self.access, guild=OTHER_GUILD), self.staff, w, None):
            with self.subTest(access=access):
                with self.assertRaises((NotFound, Unavailable)):
                    self.store.withdraw(access, disabled, ref)
                with self.assertRaises((NotFound, Unavailable)):
                    self.store.disable_notifications(access, disabled, ref)
        with self.assertRaises(Unavailable):
            self.store.withdraw(self.access, replace(disabled, guild=OTHER_GUILD), ref)
        with self.assertRaises(NotFound):
            self.store.withdraw(self.access, disabled, ReportRef(GUILD, "f"*32))
        self.assertEqual(self.count("content"), 2)
        optout = self.store.disable_notifications(self.access, disabled, ref)
        self.assertEqual(vars(optout), {"ref": ref, "operation": "notifications_disabled"})
        self.assertFalse(self.store.check_notification(w, POLICY, claim))
        for policy in (disabled, None):
            with self.assertRaises(Unavailable):
                self.store.status(self.access, policy, ref)
            with self.assertRaises(Unavailable):
                self.store.staff_read(self.staff, policy, ref)
            with self.assertRaises(Unavailable):
                self.request(member(flow="509"), policy=policy)
            with self.assertRaises(Unavailable):
                self.store.claim_notification(w, policy)
        withdrawn = self.store.withdraw(self.access, None, ref)
        self.assertEqual(vars(withdrawn), {"ref": ref, "operation": "withdrawal"})
        self.assertEqual(self.count("report"), 1)
        self.assertEqual(self.count("content"), 0)
        self.assertEqual(self.count("outbox"), 1)
        self.assertEqual(self.db.execute("SELECT status FROM private_reports_v2_outbox").fetchone(),
                         ("canceled",))
        self.assertEqual(self.store.withdraw(self.access, disabled, ref), withdrawn)

    def test_clock_backward_fails_closed(self):
        ref = self.submit()
        self.now += 10
        self.store.status(member(self.now), POLICY, ref)
        self.now -= 1
        with self.assertRaises(Unavailable):
            self.store.status(member(self.now), POLICY, ref)

    def test_rollback_on_content_or_audit_failure_preserves_consent(self):
        consent = self.request()
        with self.db:
            self.db.execute(
                """CREATE TRIGGER synthetic_failure BEFORE INSERT ON private_reports_v2_audit
                   BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.confirm(self.access, POLICY, consent.token, BODY)
        self.assertEqual(self.count("report"), 0)
        self.assertEqual(self.count("content"), 0)
        self.assertEqual(self.count("consent"), 1)
        with self.db:
            self.db.execute("DROP TRIGGER synthetic_failure")
        ref = self.store.confirm(self.access, POLICY, consent.token, BODY)
        self.assertEqual(self.store.status(self.access, POLICY, ref).messages[0].body, BODY)

    def test_schema_version_additive_and_home_guild_hard_boundary(self):
        self.db.execute("PRAGMA user_version=17")
        install_schema(self.db)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone(), (17,))
        alternate = replace(POLICY, guild=OTHER_GUILD)
        with self.assertRaises(Unavailable):
            self.store.request_consent(replace(self.access, guild=OTHER_GUILD), alternate, BODY)
        with self.db:
            self.db.execute("UPDATE private_reports_v2_schema SET version=2")
        with self.assertRaises(SchemaError):
            install_schema(self.db)
        with self.assertRaises(SchemaError):
            self.request()

    def test_constructor_does_not_install_and_partial_schema_rejected(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        store = PrivateReports(db, home_guild=GUILD, clock=lambda: BASE)
        with self.assertRaises(SchemaError):
            store.request_consent(self.access, POLICY, BODY)
        self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [])
        db.execute("CREATE TABLE private_reports_v2_audit(id INTEGER)")
        db.commit()
        with self.assertRaises(SchemaError):
            install_schema(db)
        self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                         [("private_reports_v2_audit",)])


class PrivateReportConcurrencyTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "synthetic.sqlite3"
        self.db = sqlite3.connect(self.path, timeout=10)
        self.addCleanup(self.db.close)
        install_schema(self.db)
        self.store = PrivateReports(self.db, home_guild=GUILD, clock=lambda: BASE)

    def parallel(self, count, operation):
        ready = Barrier(count)

        def run(index):
            db = sqlite3.connect(self.path, timeout=10)
            try:
                store = PrivateReports(db, home_guild=GUILD, clock=lambda: BASE)
                ready.wait(timeout=10)
                return operation(store, index)
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=count) as pool:
            return list(pool.map(run, range(count)))

    def test_parallel_confirm_one_source_report(self):
        consent = self.store.request_consent(member(), POLICY, BODY)

        def confirm(store, _):
            try:
                return store.confirm(member(), POLICY, consent.token, BODY)
            except ConsentError:
                return None

        results = self.parallel(8, confirm)
        self.assertEqual(sum(ref is not None for ref in results), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM private_reports_v2_report").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM private_reports_v2_content").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM private_reports_v2_audit").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM private_reports_v2_consent").fetchone()[0], 0)

    def test_parallel_staff_reply_and_notification_claim_once(self):
        consent = self.store.request_consent(member(), POLICY, BODY, notify=True)
        ref = self.store.confirm(member(), POLICY, consent.token, BODY, notify=True)

        def reply(store, _):
            try:
                store.staff_reply(staff(), POLICY, ref, "One reply")
                return True
            except InvalidState:
                return False

        self.assertEqual(sum(self.parallel(8, reply)), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM private_reports_v2_outbox").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM private_reports_v2_content").fetchone()[0], 2)
        claims = self.parallel(8, lambda store, _: store.claim_notification(worker(may_notify=True), POLICY))
        self.assertEqual(sum(claim is not None for claim in claims), 1)
