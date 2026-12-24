"""Isolated, staff-only warning point review. No Discord actions are performed."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import time

SCHEMA_VERSION = 1
_NO_REF = object()
MAX_WEIGHT = 100
MAX_THRESHOLD = 1000
MIN_EXPIRY = 60
MAX_EXPIRY = 365 * 86400
MAX_CASE = 2**53 - 1
MAX_TIME = 253402300799  # Last representable UTC second in datetime.
CHANGE_REASONS = frozenset({"mistake", "staff_review", "policy_review", "source_error"})

_TABLES = frozenset({
    "warning_points_v2_schema", "warning_points_v2_point",
    "warning_points_v2_audit", "warning_points_v2_review",
})
_CASE_COLUMNS = frozenset({"guild", "number", "subject", "action", "status", "created"})

_SCHEMA = (
    """CREATE TABLE warning_points_v2_schema (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        version INTEGER NOT NULL
    )""",
    """CREATE TABLE warning_points_v2_point (
        guild TEXT NOT NULL, case_number INTEGER NOT NULL, subject TEXT NOT NULL,
        weight INTEGER NOT NULL CHECK(weight BETWEEN 1 AND 100),
        source_created INTEGER NOT NULL, expires_at INTEGER NOT NULL,
        voided INTEGER NOT NULL CHECK(voided IN (0, 1)),
        revision INTEGER NOT NULL CHECK(revision>=1),
        PRIMARY KEY(guild, case_number),
        CHECK(expires_at>source_created)
    )""",
    """CREATE INDEX warning_points_v2_subject
       ON warning_points_v2_point(guild, subject, voided, expires_at)""",
    """CREATE TABLE warning_points_v2_audit (
        guild TEXT NOT NULL, case_number INTEGER NOT NULL, revision INTEGER NOT NULL,
        actor TEXT NOT NULL, operation TEXT NOT NULL CHECK(operation IN ('add','correct','void')),
        reason_code TEXT NOT NULL, changed_at INTEGER NOT NULL, policy_revision INTEGER NOT NULL,
        old_weight INTEGER, new_weight INTEGER NOT NULL,
        old_voided INTEGER, new_voided INTEGER NOT NULL,
        PRIMARY KEY(guild, case_number, revision)
    )""",
    """CREATE TABLE warning_points_v2_review (
        id INTEGER PRIMARY KEY, guild TEXT NOT NULL, subject TEXT NOT NULL,
        case_number INTEGER NOT NULL, revision INTEGER NOT NULL,
        created_at INTEGER NOT NULL, policy_revision INTEGER NOT NULL,
        threshold INTEGER NOT NULL, points_before INTEGER NOT NULL,
        points_after INTEGER NOT NULL,
        UNIQUE(guild, case_number, revision)
    )""",
    """CREATE INDEX warning_points_v2_review_subject
       ON warning_points_v2_review(guild, subject, id)""",
)


class Unavailable(PermissionError):
    """The module, policy or trusted staff scope is unavailable."""


class InvalidWarning(ValueError):
    """The reference does not identify an eligible applied warning."""


class RevisionConflict(ValueError):
    """The record was changed; read the current revision before editing."""


class SchemaError(RuntimeError):
    """The isolated schema is missing, partial or incompatible."""


@dataclass(frozen=True)
class StaffAccess:
    """Only a trusted integration may construct this from checked staff permissions."""
    guild: str
    actor: str
    may_review: bool = False
    may_manage: bool = False


@dataclass(frozen=True)
class WarningPolicy:
    """Guild config snapshot. No implicit enabled policy or default point values."""
    guild: str
    enabled: bool = False
    schema_version: int = SCHEMA_VERSION
    revision: int = 0
    activated_after: int = 0
    max_weight: int = 0
    threshold: int = 0
    expiry_seconds: int = 0


@dataclass(frozen=True)
class WarningRef:
    guild: str
    case_number: int
    subject: str


@dataclass(frozen=True)
class Point:
    ref: WarningRef
    weight: int
    expires_at: int
    revision: int
    state: str


@dataclass(frozen=True)
class AuditEvent:
    revision: int
    actor: str
    operation: str
    reason_code: str
    changed_at: int
    policy_revision: int
    old_weight: int | None
    new_weight: int
    old_voided: bool | None
    new_voided: bool


@dataclass(frozen=True)
class ReviewCandidate:
    id: int
    ref: WarningRef
    point_revision: int
    created_at: int
    policy_revision: int
    threshold_at_crossing: int
    points_before: int
    points_after: int


@dataclass(frozen=True)
class ReviewSummary:
    total: int
    threshold: int
    candidates: tuple[ReviewCandidate, ...]

    @property
    def threshold_met(self):
        return self.total >= self.threshold


def _bounded_int(value, minimum, maximum):
    # bool is an int subclass, but not a valid numeric config value.
    return type(value) is int and minimum <= value <= maximum


def _id(value):
    return (type(value) is str and 1 <= len(value) <= 20 and value.isascii()
            and value.isdecimal() and value[0] != "0" and int(value) < 2**64)


@contextmanager
def _transaction(db, *, write):
    if db.in_transaction:
        raise RuntimeError("Warning points require a separate transaction.")
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _table_names(db):
    return {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def _assert_schema(db):
    if not _TABLES <= _table_names(db):
        raise SchemaError("Warning point schema is not installed.")
    rows = db.execute("SELECT singleton, version FROM warning_points_v2_schema").fetchall()
    if len(rows) != 1 or tuple(rows[0]) != (1, SCHEMA_VERSION):
        raise SchemaError("Unsupported warning point schema version.")


def install_schema(db):
    """Explicit additive installation for isolated synthetic test state only.

    This does not use the shared SQLite user_version or write to V1 case tables.
    """
    with _transaction(db, write=True):
        columns = {row[1] for row in db.execute("PRAGMA table_info(moderation_case)")}
        if not _CASE_COLUMNS <= columns:
            raise SchemaError("Required moderation case schema is missing.")
        existing = _TABLES & _table_names(db)
        if existing:
            _assert_schema(db)
            return
        for statement in _SCHEMA:
            db.execute(statement)
        db.execute("INSERT INTO warning_points_v2_schema VALUES (1, ?)", (SCHEMA_VERSION,))


class WarningPoints:
    """Review-only point state. The constructor has no schema or case side effects."""

    def __init__(self, db, *, clock=lambda: time.time_ns() // 1_000_000_000):
        self.db = db
        self.clock = clock

    def _guard(self, access, policy, *, ref=_NO_REF, write=False):
        if (not isinstance(access, StaffAccess) or access.may_review is not True
                or not _id(access.guild) or not _id(access.actor)
                or (write and access.may_manage is not True)):
            raise Unavailable("Warning point staff access is unavailable.")
        if (not isinstance(policy, WarningPolicy) or policy.enabled is not True
                or policy.guild != access.guild
                or type(policy.schema_version) is not int
                or policy.schema_version != SCHEMA_VERSION
                or not _bounded_int(policy.revision, 1, MAX_CASE)
                or not _bounded_int(policy.activated_after, 1, MAX_TIME)
                or not _bounded_int(policy.max_weight, 1, MAX_WEIGHT)
                or not _bounded_int(policy.threshold, 1, MAX_THRESHOLD)
                or not _bounded_int(policy.expiry_seconds, MIN_EXPIRY, MAX_EXPIRY)):
            raise Unavailable("Warning point configuration is unavailable.")
        if ref is not _NO_REF and (
                not isinstance(ref, WarningRef) or ref.guild != access.guild
                or not _id(ref.subject) or not _bounded_int(ref.case_number, 1, MAX_CASE)):
            raise InvalidWarning("Warning reference is invalid for this server.")

    def _now(self, policy):
        now = self.clock()
        if not _bounded_int(now, policy.activated_after, MAX_TIME):
            raise Unavailable("Warning point clock or activation time is unavailable.")
        return now

    def _source_created(self, ref):
        # Deliberately select only the fields needed to validate the source.
        row = self.db.execute(
            """SELECT subject, action, status, created FROM moderation_case
               WHERE guild=? AND number=?""", (ref.guild, ref.case_number)
        ).fetchone()
        if row is None or tuple(row[:3]) != (ref.subject, "warn", "applied"):
            raise InvalidWarning("Reference is not an applied warning for this member.")
        try:
            date = datetime.fromisoformat(row[3])
            # V1 writes canonical whole-second UTC ISO dates. Match the SQL score
            # predicate exactly rather than accepting aliases or rounded fractions.
            if (date.tzinfo is None or date.microsecond != 0
                    or date.astimezone(timezone.utc).isoformat(timespec="seconds") != row[3]):
                raise ValueError
            created = int(date.timestamp())
        except (TypeError, ValueError, OverflowError, OSError):
            raise InvalidWarning("Warning has an invalid source date.") from None
        if not _bounded_int(created, 1, MAX_TIME):
            raise InvalidWarning("Warning has an invalid source date.")
        return created

    def _row(self, ref):
        row = self.db.execute(
            """SELECT subject, weight, source_created, expires_at, voided, revision
               FROM warning_points_v2_point WHERE guild=? AND case_number=?""",
            (ref.guild, ref.case_number),
        ).fetchone()
        if row is not None and row[0] != ref.subject:
            raise InvalidWarning("Warning reference does not match the scored member.")
        return row

    @staticmethod
    def _point(ref, row, now):
        _, weight, source_created, expires_at, voided, revision = row
        if now < source_created:
            raise Unavailable("Warning point clock precedes the source warning.")
        state = "void" if voided else "expired" if now >= expires_at else "active"
        return Point(ref, weight, expires_at, revision, state)

    def _total(self, guild, subject, now):
        return self.db.execute(
            """SELECT COALESCE(SUM(p.weight), 0) FROM warning_points_v2_point p
               JOIN moderation_case c ON c.guild=p.guild AND c.number=p.case_number
               WHERE p.guild=? AND p.subject=? AND p.voided=0
                 AND p.source_created<=? AND p.expires_at>?
                 AND c.subject=p.subject AND c.action='warn' AND c.status='applied'
                 AND c.created=strftime('%Y-%m-%dT%H:%M:%S', p.source_created, 'unixepoch') || '+00:00'""",
            (guild, subject, now, now),
        ).fetchone()[0]

    def _audit(self, access, policy, ref, *, operation, reason_code, old, new, now):
        self.db.execute(
            """INSERT INTO warning_points_v2_audit
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ref.guild, ref.case_number, new[5], access.actor, operation, reason_code,
             now, policy.revision, old[1] if old else None, new[1],
             old[4] if old else None, new[4]),
        )

    def _recommend(self, policy, ref, new, before, now):
        after = self._total(ref.guild, ref.subject, now)
        # Only record crossings, never issue a sanction or dispatch an announcement.
        if before < policy.threshold <= after:
            self.db.execute(
                """INSERT INTO warning_points_v2_review
                   (guild, subject, case_number, revision, created_at, policy_revision,
                    threshold, points_before, points_after) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (ref.guild, ref.subject, ref.case_number, new[5], now,
                 policy.revision, policy.threshold, before, after),
            )

    def add(self, access, policy, ref, *, weight):
        """Score an explicit new warning; duplicate adds cannot create another award."""
        self._guard(access, policy, ref=ref, write=True)
        if not _bounded_int(weight, 1, policy.max_weight):
            raise ValueError("Point weight is outside the configured limit.")
        with _transaction(self.db, write=True):
            _assert_schema(self.db)
            now = self._now(policy)
            created = self._source_created(ref)
            existing = self._row(ref)
            if existing is not None:
                if existing[2] != created:
                    raise InvalidWarning("Source date does not match the scored warning.")
                if existing[1] != weight:
                    raise RevisionConflict("Warning was already scored; use a correction.")
                return self._point(ref, existing, now)
            # V1 source dates only have second precision: exclude the cutoff second too.
            if not policy.activated_after < created <= now:
                raise InvalidWarning("Only warnings created after activation can be scored.")
            expires_at = created + policy.expiry_seconds
            if not now < expires_at <= MAX_TIME:
                raise InvalidWarning("Warning has no valid remaining scoring period.")
            before = self._total(ref.guild, ref.subject, now)
            self.db.execute(
                """INSERT INTO warning_points_v2_point
                   VALUES (?, ?, ?, ?, ?, ?, 0, 1)""",
                (ref.guild, ref.case_number, ref.subject, weight, created, expires_at),
            )
            new = self._row(ref)
            self._audit(access, policy, ref, operation="add", reason_code="applied_warning",
                        old=None, new=new, now=now)
            self._recommend(policy, ref, new, before, now)
            return self._point(ref, new, now)

    def correct(self, access, policy, ref, *, weight, expected_revision, reason_code):
        self._guard(access, policy, ref=ref, write=True)
        if not _bounded_int(weight, 1, policy.max_weight):
            raise ValueError("Point weight is outside the configured limit.")
        return self._change(access, policy, ref, expected_revision, reason_code, weight=weight)

    def void(self, access, policy, ref, *, expected_revision, reason_code):
        self._guard(access, policy, ref=ref, write=True)
        return self._change(access, policy, ref, expected_revision, reason_code, weight=None)

    def _change(self, access, policy, ref, expected_revision, reason_code, *, weight):
        if not _bounded_int(expected_revision, 1, MAX_CASE):
            raise RevisionConflict("A valid current revision is required.")
        if type(reason_code) is not str or reason_code not in CHANGE_REASONS:
            raise ValueError("A supported staff review reason code is required.")
        with _transaction(self.db, write=True):
            _assert_schema(self.db)
            now = self._now(policy)
            created = self._source_created(ref)
            old = self._row(ref)
            if old is None or old[2] != created:
                raise InvalidWarning("Scored warning was not found.")
            if now < created:
                raise Unavailable("Warning point clock precedes the source warning.")
            if old[5] != expected_revision:
                raise RevisionConflict("Warning point revision has changed.")
            operation = "void" if weight is None else "correct"
            if operation == "correct" and (old[4] or now >= old[3]):
                raise InvalidWarning("Voided or expired points cannot be reactivated.")
            if (operation == "void" and old[4]) or weight == old[1]:
                return self._point(ref, old, now)
            before = self._total(ref.guild, ref.subject, now)
            updated = self.db.execute(
                """UPDATE warning_points_v2_point SET weight=?, voided=?, revision=revision+1
                   WHERE guild=? AND case_number=? AND revision=?""",
                (old[1] if weight is None else weight, int(weight is None),
                 ref.guild, ref.case_number, expected_revision),
            )
            if updated.rowcount != 1:
                raise RevisionConflict("Warning point revision has changed.")
            new = self._row(ref)
            self._audit(access, policy, ref, operation=operation, reason_code=reason_code,
                        old=old, new=new, now=now)
            self._recommend(policy, ref, new, before, now)
            return self._point(ref, new, now)

    def get(self, access, policy, ref):
        self._guard(access, policy, ref=ref)
        with _transaction(self.db, write=False):
            _assert_schema(self.db)
            now = self._now(policy)
            row = self._row(ref)
            if row is None:
                return None
            if self._source_created(ref) != row[2]:
                raise InvalidWarning("Source date does not match the scored warning.")
            return self._point(ref, row, now)

    def audit(self, access, policy, ref, *, before_revision=MAX_CASE, limit=50):
        self._guard(access, policy, ref=ref)
        if not _bounded_int(before_revision, 1, MAX_CASE) or not _bounded_int(limit, 1, 100):
            raise ValueError("Invalid audit pagination.")
        with _transaction(self.db, write=False):
            _assert_schema(self.db)
            self._now(policy)
            if self._row(ref) is None:
                return ()
            rows = self.db.execute(
                """SELECT revision, actor, operation, reason_code, changed_at, policy_revision,
                          old_weight, new_weight, old_voided, new_voided
                   FROM warning_points_v2_audit
                   WHERE guild=? AND case_number=? AND revision<?
                   ORDER BY revision DESC LIMIT ?""",
                (ref.guild, ref.case_number, before_revision, limit),
            ).fetchall()
            return tuple(AuditEvent(*r[:8], None if r[8] is None else bool(r[8]), bool(r[9]))
                         for r in rows)

    def review(self, access, policy, subject, *, before_id=MAX_CASE, limit=50):
        """Current score with historical threshold crossings, not a sanction queue."""
        self._guard(access, policy)
        if (not _id(subject) or not _bounded_int(before_id, 1, MAX_CASE)
                or not _bounded_int(limit, 1, 100)):
            raise ValueError("Invalid review request.")
        with _transaction(self.db, write=False):
            _assert_schema(self.db)
            now = self._now(policy)
            rows = self.db.execute(
                """SELECT id, case_number, revision, created_at, policy_revision,
                          threshold, points_before, points_after
                   FROM warning_points_v2_review
                   WHERE guild=? AND subject=? AND id<? AND created_at<=?
                   ORDER BY id DESC LIMIT ?""",
                (access.guild, subject, before_id, now, limit),
            ).fetchall()
            candidates = tuple(
                ReviewCandidate(r[0], WarningRef(access.guild, r[1], subject), *r[2:])
                for r in rows
            )
            return ReviewSummary(self._total(access.guild, subject, now),
                                 policy.threshold, candidates)
