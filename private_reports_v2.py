"""Private reporting prototype. No commands, transport, or live schema installation."""

from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
import uuid

SCHEMA_VERSION = 1
CONSENT_TTL = 300
PROOF_TTL = 30
ACTIVE_TTL = 30 * 86400
CLOSED_TTL = 7 * 86400
METADATA_TTL = 90 * 86400
MAX_BODY = 1000
MAX_REPLIES = 50
MAX_TIME = 253402300799 - METADATA_TTL
MAX_ROW_ID = 2**53 - 1
RATE_LIMITS = {
    "request": (5, 900),
    "submit": (3, 86400),
    "staff_read": (60, 900),
    "staff_reply": (20, 3600),
}
_MENTION = re.compile(r"@(?:everyone|here)\b|<[@#][^>]{0,64}>", re.I)
_REFERENCE = re.compile(r"discord(?:app)?\.(?:com|net)/(?:channels|attachments)/", re.I)
_TABLES = frozenset({
    "private_reports_v2_schema", "private_reports_v2_consent", "private_reports_v2_report",
    "private_reports_v2_content", "private_reports_v2_audit", "private_reports_v2_rate",
    "private_reports_v2_outbox",
})
_SCHEMA = (
    """CREATE TABLE private_reports_v2_schema (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL,
        observed_at INTEGER NOT NULL
    )""",
    """CREATE TABLE private_reports_v2_consent (
        token_hash TEXT PRIMARY KEY, guild TEXT NOT NULL, actor TEXT NOT NULL,
        flow TEXT NOT NULL, flow_created_at INTEGER NOT NULL,
        policy_revision INTEGER NOT NULL, payload_mac TEXT NOT NULL,
        expires_at INTEGER NOT NULL, UNIQUE(guild, actor, flow)
    )""",
    """CREATE INDEX private_reports_v2_consent_expiry
       ON private_reports_v2_consent(guild, expires_at)""",
    """CREATE TABLE private_reports_v2_report (
        guild TEXT NOT NULL, id TEXT NOT NULL, submitter TEXT NOT NULL, flow TEXT NOT NULL,
        policy_revision INTEGER NOT NULL, opened_at INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('active','closed','withdrawn','expired')),
        content_until INTEGER NOT NULL, metadata_until INTEGER NOT NULL,
        content_removed INTEGER NOT NULL CHECK(content_removed IN (0,1)),
        notify INTEGER NOT NULL CHECK(notify IN (0,1)),
        PRIMARY KEY(guild, id), UNIQUE(guild, submitter, flow)
    )""",
    """CREATE INDEX private_reports_v2_deadlines
       ON private_reports_v2_report(guild, metadata_until, content_until)""",
    """CREATE INDEX private_reports_v2_content_expiry
       ON private_reports_v2_report(guild, content_removed, content_until)""",
    """CREATE TABLE private_reports_v2_content (
        guild TEXT NOT NULL, report TEXT NOT NULL, sequence INTEGER NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('submitter','staff')),
        created_at INTEGER NOT NULL, body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 1000),
        PRIMARY KEY(guild, report, sequence)
    )""",
    """CREATE TABLE private_reports_v2_audit (
        id INTEGER PRIMARY KEY, guild TEXT NOT NULL, report TEXT NOT NULL,
        actor TEXT, operation TEXT NOT NULL, created_at INTEGER NOT NULL, flow TEXT
    )""",
    """CREATE INDEX private_reports_v2_audit_report
       ON private_reports_v2_audit(guild, report, id)""",
    """CREATE UNIQUE INDEX private_reports_v2_staff_action
       ON private_reports_v2_audit(guild, actor, flow)
       WHERE operation IN ('staff_reply','staff_close')""",
    """CREATE TABLE private_reports_v2_rate (
        id INTEGER PRIMARY KEY, guild TEXT NOT NULL, actor TEXT NOT NULL,
        kind TEXT NOT NULL, created_at INTEGER NOT NULL
    )""",
    """CREATE INDEX private_reports_v2_rate_scope
       ON private_reports_v2_rate(guild, actor, kind, created_at)""",
    """CREATE INDEX private_reports_v2_rate_expiry
       ON private_reports_v2_rate(guild, created_at)""",
    """CREATE TABLE private_reports_v2_outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT, guild TEXT NOT NULL, report TEXT NOT NULL,
        recipient TEXT NOT NULL, event INTEGER NOT NULL, created_at INTEGER NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending','claimed','delivered','uncertain','failed','canceled')),
        claim_hash TEXT, UNIQUE(guild, event)
    )""",
    """CREATE INDEX private_reports_v2_outbox_pending
       ON private_reports_v2_outbox(guild, status, id)""",
)


class Unavailable(PermissionError):
    """Missing current verified capability or enabled home-guild policy."""


class NotFound(LookupError):
    """Generic report lookup failure, including another member's report."""


class ConsentError(ValueError):
    """Invalid, mismatched, used or expired private consent request."""


class InvalidState(ValueError):
    """The requested state transition is not available."""


class RateLimited(ValueError):
    """A bounded operation limit was reached."""


class SchemaError(RuntimeError):
    """Missing, partial or incompatible isolated schema."""


@dataclass(frozen=True)
class ReportPolicy:
    guild: str
    enabled: bool = False
    reviewer_role: str = ""
    revision: int = 0
    schema_version: int = SCHEMA_VERSION


@dataclass(frozen=True)
class MemberAccess:
    """Trusted adapter proof for a private, server-origin interaction flow."""
    guild: str
    actor: str
    flow: str
    flow_created_at: int
    verified: bool = False
    private_home_context: bool = False


@dataclass(frozen=True)
class StaffAccess:
    """Trusted adapter proof of the current configured role AND Manage Messages."""
    guild: str
    actor: str
    reviewer_role: str
    flow: str
    checked_at: int
    verified: bool = False
    role_current: bool = False
    manage_messages: bool = False
    private_home_context: bool = False


@dataclass(frozen=True)
class WorkerAccess:
    """Separate synthetic maintenance/notification capability; no staff access."""
    guild: str
    checked_at: int
    verified: bool = False
    may_notify: bool = False
    may_retain: bool = False


@dataclass(frozen=True)
class Consent:
    token: str = field(repr=False)
    expires_at: int


@dataclass(frozen=True)
class ReportRef:
    guild: str
    report_id: str


@dataclass(frozen=True)
class ReportMessage:
    kind: str
    created_at: int
    body: str = field(repr=False)


@dataclass(frozen=True)
class ReportSnapshot:
    ref: ReportRef
    submitter: str
    state: str
    opened_at: int
    content_until: int
    metadata_until: int
    notifications_enabled: bool
    messages: tuple[ReportMessage, ...]


@dataclass(frozen=True)
class PrivacyReceipt:
    """Only acknowledges a verified submitter's privacy request; no report data."""
    ref: ReportRef
    operation: str


@dataclass(frozen=True)
class ReportAudit:
    id: int
    actor: str | None
    operation: str
    created_at: int


@dataclass(frozen=True)
class NotificationClaim:
    """Private generic update metadata only, never a Discord message."""
    id: int
    ref: ReportRef
    recipient: str
    token: str = field(repr=False)


def _int(value, low, high):
    return type(value) is int and low <= value <= high


def _id(value):
    return (type(value) is str and 1 <= len(value) <= 20 and value.isascii()
            and value.isdecimal() and value[0] != "0" and int(value) < 2**64)


def _opaque(value, length, pattern):
    return type(value) is str and len(value) == length and re.fullmatch(pattern, value) is not None


def _validate_body(body):
    if type(body) is not str or not body.strip() or len(body) > MAX_BODY:
        raise ValueError("Enter plain text of up to 1000 characters.")
    try:
        units = len(body.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        raise ValueError("Enter valid plain text.") from None
    if (units > MAX_BODY or any(ord(c) < 32 and c not in "\n\t" for c in body)
            or _MENTION.search(body) or _REFERENCE.search(body)):
        raise ValueError("Use plain text without mentions or Discord message/attachment links.")
    return body


def _hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _mac(token, body, notify):
    # A leaked consent row must not disclose low-entropy report text through an unkeyed digest.
    return hmac.new(token.encode("ascii"), (("1:" if notify else "0:") + body).encode(),
                    hashlib.sha256).hexdigest()


@contextmanager
def _transaction(db):
    if db.in_transaction:
        raise RuntimeError("Private reports require a separate transaction.")
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _check_schema(db):
    if not _TABLES <= _tables(db):
        raise SchemaError("Private report schema is not installed.")
    rows = db.execute("SELECT singleton, version FROM private_reports_v2_schema").fetchall()
    if len(rows) != 1 or tuple(rows[0]) != (1, SCHEMA_VERSION):
        raise SchemaError("Unsupported private report schema.")


def install_schema(db):
    """Explicit additive installer for synthetic state. No V1 schema or user_version writes."""
    with _transaction(db):
        if _TABLES & _tables(db):
            _check_schema(db)
            return
        for sql in _SCHEMA:
            db.execute(sql)
        db.execute("INSERT INTO private_reports_v2_schema VALUES (1, ?, 0)", (SCHEMA_VERSION,))


class PrivateReports:
    def __init__(self, db, *, home_guild, clock=lambda: time.time_ns() // 1_000_000_000):
        if not _id(home_guild):
            raise ValueError("A configured home guild is required.")
        self.db = db
        self.home_guild = home_guild
        self.clock = clock

    def _policy(self, policy):
        if (not isinstance(policy, ReportPolicy) or policy.enabled is not True
                or policy.guild != self.home_guild or not _id(policy.reviewer_role)
                or policy.reviewer_role == self.home_guild
                or type(policy.schema_version) is not int or policy.schema_version != SCHEMA_VERSION
                or not _int(policy.revision, 1, MAX_ROW_ID)):
            raise Unavailable("Private reports are unavailable.")

    def _member(self, access, now):
        if (not isinstance(access, MemberAccess) or access.guild != self.home_guild
                or access.verified is not True or access.private_home_context is not True
                or not _id(access.actor) or not _id(access.flow)
                or not _int(access.flow_created_at, max(1, now-CONSENT_TTL+1), now)):
            raise Unavailable("Private report interaction is unavailable.")

    def _staff(self, access, policy, now):
        if (not isinstance(access, StaffAccess) or access.guild != self.home_guild
                or access.verified is not True or access.private_home_context is not True
                or access.role_current is not True or access.manage_messages is not True
                or access.reviewer_role != policy.reviewer_role
                or access.reviewer_role == self.home_guild
                or not _id(access.actor) or not _id(access.flow)
                or not _int(access.checked_at, max(1, now-PROOF_TTL+1), now)):
            raise Unavailable("Private report reviewer access is unavailable.")

    def _worker(self, access, now, *, retain=False):
        if (not isinstance(access, WorkerAccess) or access.guild != self.home_guild
                or access.verified is not True
                or (access.may_retain if retain else access.may_notify) is not True
                or not _int(access.checked_at, max(1, now-PROOF_TTL+1), now)):
            raise Unavailable("Private report worker access is unavailable.")

    def _now(self):
        now = self.clock()
        observed = self.db.execute(
            "SELECT observed_at FROM private_reports_v2_schema WHERE singleton=1").fetchone()[0]
        if not _int(now, max(1, observed), MAX_TIME):
            raise Unavailable("Private report clock is unavailable.")
        self.db.execute("UPDATE private_reports_v2_schema SET observed_at=? WHERE singleton=1", (now,))
        return now

    @contextmanager
    def _operation(self, policy, access, kind):
        error = None
        with _transaction(self.db):
            _check_schema(self.db)
            now = self._now()
            # Time-derived cleanup is independent of a requested action. Committing
            # it on denial prevents a backward clock from reviving an observed expiry.
            self._sweep(now)
            self.db.execute("SAVEPOINT private_report_action")
            try:
                if kind == "privacy":
                    # Own-content removal remains available without a feature/reviewer
                    # configuration. It still needs the current verified member proof.
                    if policy is not None and (
                            not isinstance(policy, ReportPolicy) or policy.guild != self.home_guild):
                        raise Unavailable("Private report interaction is unavailable.")
                    self._member(access, now)
                else:
                    self._policy(policy)
                    if kind == "staff":
                        self._staff(access, policy, now)
                    elif kind == "worker":
                        self._worker(access, now)
                    else:
                        self._member(access, now)
                yield now
            except BaseException as exc:
                self.db.execute("ROLLBACK TO private_report_action")
                error = exc
            finally:
                self.db.execute("RELEASE private_report_action")
        if error is not None:
            raise error

    def _cursor(self):
        cursor = self.db.cursor()
        cursor.row_factory = sqlite3.Row
        return cursor

    def _row(self, ref, *, actor=None):
        if (not isinstance(ref, ReportRef) or ref.guild != self.home_guild
                or not _opaque(ref.report_id, 32, r"[0-9a-f]+")):
            raise NotFound("Report was not found.")
        row = self._cursor().execute(
            """SELECT * FROM private_reports_v2_report WHERE guild=? AND id=?""",
            (ref.guild, ref.report_id)).fetchone()
        if row is None or (actor is not None and row["submitter"] != actor):
            raise NotFound("Report was not found.")
        return row

    def _snapshot(self, row):
        ref = ReportRef(row["guild"], row["id"])
        messages = () if row["content_removed"] else tuple(
            ReportMessage(*item) for item in self.db.execute(
                """SELECT kind, created_at, body FROM private_reports_v2_content
                   WHERE guild=? AND report=? ORDER BY sequence""", (ref.guild, ref.report_id)))
        return ReportSnapshot(ref, row["submitter"], row["state"], row["opened_at"],
                              row["content_until"], row["metadata_until"], bool(row["notify"]), messages)

    def _rate(self, actor, kind, now):
        maximum, window = RATE_LIMITS[kind]
        used = self.db.execute(
            """SELECT COUNT(*) FROM private_reports_v2_rate
               WHERE guild=? AND actor=? AND kind=? AND created_at>?""",
            (self.home_guild, actor, kind, now-window)).fetchone()[0]
        if used >= maximum:
            raise RateLimited("Private report limit reached; try again later.")
        self.db.execute("INSERT INTO private_reports_v2_rate(guild,actor,kind,created_at) VALUES (?,?,?,?)",
                        (self.home_guild, actor, kind, now))

    def _audit(self, report_id, actor, operation, now, *, flow=None):
        # No report text, reasons, notification body, consent token or attachment data in audit.
        return self.db.execute(
            """INSERT INTO private_reports_v2_audit(guild,report,actor,operation,created_at,flow)
               VALUES (?,?,?,?,?,?)""", (self.home_guild, report_id, actor, operation, now, flow)).lastrowid

    def _new_staff_action(self, access):
        if self.db.execute(
                """SELECT 1 FROM private_reports_v2_audit WHERE guild=? AND actor=? AND flow=?
                   AND operation IN ('staff_reply','staff_close')""",
                (self.home_guild, access.actor, access.flow)).fetchone():
            raise InvalidState("This staff interaction was already used.")

    def _message(self, report_id, kind, body, now):
        sequence = self.db.execute(
            """SELECT COALESCE(MAX(sequence), 0)+1 FROM private_reports_v2_content
               WHERE guild=? AND report=?""", (self.home_guild, report_id)).fetchone()[0]
        if sequence > MAX_REPLIES + 1:
            raise InvalidState("Private report reply limit reached.")
        self.db.execute("INSERT INTO private_reports_v2_content VALUES (?,?,?,?,?,?)",
                        (self.home_guild, report_id, sequence, kind, now, body))

    def _notify(self, row, event, now):
        if row["notify"]:
            self.db.execute(
                """INSERT INTO private_reports_v2_outbox
                   (guild,report,recipient,event,created_at,status) VALUES (?,?,?,?,?,'pending')""",
                (self.home_guild, row["id"], row["submitter"], event, now))

    def _cancel_notifications(self, report_id):
        self.db.execute(
            """UPDATE private_reports_v2_outbox SET status='canceled', claim_hash=NULL
               WHERE guild=? AND report=? AND status IN ('pending','claimed')""",
            (self.home_guild, report_id))

    def _drop_content(self, report_id):
        self.db.execute("DELETE FROM private_reports_v2_content WHERE guild=? AND report=?",
                        (self.home_guild, report_id))
        self._cancel_notifications(report_id)
        self.db.execute(
            """UPDATE private_reports_v2_report SET content_removed=1, notify=0
               WHERE guild=? AND id=?""", (self.home_guild, report_id))

    def _sweep(self, now):
        # Metadata is content-free and bounded. Expires even if the feature is later disabled.
        guild = self.home_guild
        for (report_id,) in self.db.execute(
                "SELECT id FROM private_reports_v2_report WHERE guild=? AND metadata_until<=?",
                (guild, now)).fetchall():
            self._drop_content(report_id)
            self.db.execute("DELETE FROM private_reports_v2_audit WHERE guild=? AND report=?", (guild, report_id))
            self.db.execute("DELETE FROM private_reports_v2_outbox WHERE guild=? AND report=?", (guild, report_id))
            self.db.execute("DELETE FROM private_reports_v2_report WHERE guild=? AND id=?", (guild, report_id))
        for (report_id, state) in self.db.execute(
                """SELECT id,state FROM private_reports_v2_report WHERE guild=?
                   AND content_until<=? AND content_removed=0""", (guild, now)).fetchall():
            self._drop_content(report_id)
            if state == "active":
                self.db.execute("UPDATE private_reports_v2_report SET state='expired' WHERE guild=? AND id=?",
                                (guild, report_id))
            self._audit(report_id, None, "content_expired", now)
        self.db.execute("DELETE FROM private_reports_v2_consent WHERE guild=? AND expires_at<=?", (guild, now))
        self.db.execute("DELETE FROM private_reports_v2_rate WHERE guild=? AND created_at<=?",
                        (guild, now-max(window for _, window in RATE_LIMITS.values())))

    def sweep(self, worker):
        """Fixed retention cleanup, even while reporting is disabled; no content returned."""
        with _transaction(self.db):
            _check_schema(self.db)
            now = self._now()
            self._worker(worker, now, retain=True)
            self._sweep(now)

    def request_consent(self, access, policy, body, *, notify=False):
        with self._operation(policy, access, "member") as now:
            _validate_body(body)
            if type(notify) is not bool:
                raise ValueError("Notification opt-in must be explicit.")
            if (self.db.execute(
                    "SELECT 1 FROM private_reports_v2_consent WHERE guild=? AND actor=? AND flow=?",
                    (access.guild, access.actor, access.flow)).fetchone()
                    or self.db.execute(
                    "SELECT 1 FROM private_reports_v2_report WHERE guild=? AND submitter=? AND flow=?",
                    (access.guild, access.actor, access.flow)).fetchone()):
                raise ConsentError("A consent request for this interaction already exists or was used.")
            self._rate(access.actor, "request", now)
            token = secrets.token_urlsafe(32)
            expiry = min(now+CONSENT_TTL, access.flow_created_at+CONSENT_TTL)
            self.db.execute(
                """INSERT INTO private_reports_v2_consent VALUES (?,?,?,?,?,?,?,?)""",
                (_hash(token), access.guild, access.actor, access.flow, access.flow_created_at,
                 policy.revision, _mac(token, body, notify), expiry))
            return Consent(token, expiry)

    def confirm(self, access, policy, token, body, *, notify=False):
        with self._operation(policy, access, "member") as now:
            _validate_body(body)
            if type(notify) is not bool or not _opaque(token, 43, r"[A-Za-z0-9_-]+"):
                raise ConsentError("Private report consent is invalid or expired.")
            row = self.db.execute(
                """SELECT guild,actor,flow,flow_created_at,policy_revision,payload_mac,expires_at
                   FROM private_reports_v2_consent WHERE token_hash=?""", (_hash(token),)).fetchone()
            if (row is None or tuple(row[:5]) != (access.guild, access.actor, access.flow,
                    access.flow_created_at, policy.revision) or now >= row[6]
                    or not hmac.compare_digest(row[5], _mac(token, body, notify))):
                raise ConsentError("Private report consent is invalid or expired.")
            self._rate(access.actor, "submit", now)
            report_id = uuid.uuid4().hex
            self.db.execute(
                """INSERT INTO private_reports_v2_report VALUES (?,?,?,?,?,?,'active',?,?,0,?)""",
                (access.guild, report_id, access.actor, access.flow, policy.revision, now,
                 now+ACTIVE_TTL, now+METADATA_TTL, int(notify)))
            self._message(report_id, "submitter", body, now)
            self._audit(report_id, access.actor, "submitted", now)
            if self.db.execute("DELETE FROM private_reports_v2_consent WHERE token_hash=?",
                               (_hash(token),)).rowcount != 1:
                raise ConsentError("Private report consent was already used.")
            return ReportRef(access.guild, report_id)

    def status(self, access, policy, ref):
        """Submitter-only private status, including replies if still retained."""
        with self._operation(policy, access, "member"):
            return self._snapshot(self._row(ref, actor=access.actor))

    def withdraw(self, access, policy, ref):
        """Verified submitter may erase own retained content even when reporting is off."""
        with self._operation(policy, access, "privacy") as now:
            row = self._row(ref, actor=access.actor)
            if row["state"] not in ("withdrawn", "expired"):
                self._drop_content(ref.report_id)
                self.db.execute(
                    """UPDATE private_reports_v2_report SET state='withdrawn', content_until=?
                       WHERE guild=? AND id=?""", (min(now, row["content_until"]), ref.guild, ref.report_id))
                self._audit(ref.report_id, access.actor, "withdrawn", now)
            return PrivacyReceipt(ref, "withdrawal")

    def disable_notifications(self, access, policy, ref):
        with self._operation(policy, access, "privacy") as now:
            row = self._row(ref, actor=access.actor)
            if row["notify"]:
                self._cancel_notifications(ref.report_id)
                self.db.execute("UPDATE private_reports_v2_report SET notify=0 WHERE guild=? AND id=?",
                                (ref.guild, ref.report_id))
                self._audit(ref.report_id, access.actor, "notifications_disabled", now)
            return PrivacyReceipt(ref, "notifications_disabled")

    def staff_read(self, access, policy, ref):
        with self._operation(policy, access, "staff") as now:
            row = self._row(ref)
            self._rate(access.actor, "staff_read", now)
            self._audit(ref.report_id, access.actor, "staff_read", now)
            return self._snapshot(row)

    def staff_reply(self, access, policy, ref, body):
        with self._operation(policy, access, "staff") as now:
            _validate_body(body)
            row = self._row(ref)
            if row["state"] != "active":
                raise InvalidState("Report is no longer open.")
            self._new_staff_action(access)
            self._rate(access.actor, "staff_reply", now)
            self._message(ref.report_id, "staff", body, now)
            event = self._audit(ref.report_id, access.actor, "staff_reply", now, flow=access.flow)
            self._notify(row, event, now)

    def staff_close(self, access, policy, ref):
        with self._operation(policy, access, "staff") as now:
            row = self._row(ref)
            if row["state"] == "closed":
                return
            if row["state"] != "active":
                raise InvalidState("Report is no longer open.")
            self._new_staff_action(access)
            self.db.execute(
                """UPDATE private_reports_v2_report SET state='closed', content_until=?
                   WHERE guild=? AND id=?""", (min(row["content_until"], now+CLOSED_TTL),
                                               ref.guild, ref.report_id))
            event = self._audit(ref.report_id, access.actor, "staff_close", now, flow=access.flow)
            self._notify(row, event, now)

    def staff_audit(self, access, policy, ref, *, before_id=MAX_ROW_ID, limit=50):
        with self._operation(policy, access, "staff") as now:
            if not _int(before_id, 1, MAX_ROW_ID) or not _int(limit, 1, 100):
                raise ValueError("Invalid audit pagination.")
            self._row(ref)
            self._rate(access.actor, "staff_read", now)
            self._audit(ref.report_id, access.actor, "staff_audit_read", now)
            return tuple(ReportAudit(*row) for row in self.db.execute(
                """SELECT id,actor,operation,created_at FROM private_reports_v2_audit
                   WHERE guild=? AND report=? AND id<? ORDER BY id DESC LIMIT ?""",
                (ref.guild, ref.report_id, before_id, limit)))

    def claim_notification(self, worker, policy):
        """Claim generic metadata once. Abandoned claims are never automatically retried."""
        with self._operation(policy, worker, "worker"):
            row = self.db.execute(
                """SELECT o.id,o.report,o.recipient FROM private_reports_v2_outbox o
                   JOIN private_reports_v2_report r ON r.guild=o.guild AND r.id=o.report
                   WHERE o.guild=? AND o.status='pending' AND r.notify=1
                     AND r.state IN ('active','closed') AND r.content_removed=0
                   ORDER BY o.id LIMIT 1""", (self.home_guild,)).fetchone()
            if row is None:
                return None
            token = secrets.token_urlsafe(32)
            self.db.execute(
                """UPDATE private_reports_v2_outbox SET status='claimed', claim_hash=?
                   WHERE id=? AND guild=? AND status='pending'""", (_hash(token), row[0], self.home_guild))
            return NotificationClaim(row[0], ReportRef(self.home_guild, row[1]), row[2], token)

    def _claim_valid(self, claim):
        if (not isinstance(claim, NotificationClaim) or not isinstance(claim.ref, ReportRef)
                or claim.ref.guild != self.home_guild or not _int(claim.id, 1, MAX_ROW_ID)
                or not _opaque(claim.token, 43, r"[A-Za-z0-9_-]+")):
            return False
        row = self.db.execute(
            """SELECT o.claim_hash,o.report,o.recipient FROM private_reports_v2_outbox o
               JOIN private_reports_v2_report r ON r.guild=o.guild AND r.id=o.report
               WHERE o.guild=? AND o.id=? AND o.status='claimed' AND r.notify=1
                 AND r.state IN ('active','closed') AND r.content_removed=0""",
            (self.home_guild, claim.id)).fetchone()
        return (row is not None and row[1] == claim.ref.report_id and row[2] == claim.recipient
                and hmac.compare_digest(row[0], _hash(claim.token)))

    def check_notification(self, worker, policy, claim):
        """Future transport must recheck immediately before any send; this sends nothing."""
        with self._operation(policy, worker, "worker"):
            return self._claim_valid(claim)

    def finish_notification(self, worker, policy, claim, *, outcome):
        with self._operation(policy, worker, "worker"):
            if type(outcome) is not str or outcome not in ("delivered", "uncertain", "failed"):
                raise ValueError("Invalid notification outcome.")
            if not self._claim_valid(claim):
                return False
            self.db.execute(
                """UPDATE private_reports_v2_outbox SET status=?, claim_hash=NULL
                   WHERE guild=? AND id=? AND status='claimed'""", (outcome, self.home_guild, claim.id))
            return True
