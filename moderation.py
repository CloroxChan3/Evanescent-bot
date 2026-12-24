"""Guild-scoped moderation records and append-only reason history."""
from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3

ACTIONS = {"warn", "kick", "ban"}
OUTCOMES = {"applied", "failed", "unverified"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_reason(reason):
    reason = reason.strip()
    if (not 1 <= len(reason) <= 400 or len(reason.encode("utf-16-le")) > 800
            or any(ord(char) < 32 and char not in "\n\t" for char in reason)):
        raise ValueError("Enter a plain-text reason of up to 400 characters.")
    return reason


class ModerationCases:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS moderation_case (
                guild TEXT NOT NULL, number INTEGER NOT NULL, subject TEXT NOT NULL,
                actor TEXT NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL,
                created TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY (guild, number)
            );
            CREATE INDEX IF NOT EXISTS moderation_case_subject
                ON moderation_case (guild, subject, number);
            CREATE TABLE IF NOT EXISTS moderation_reason_edit (
                id INTEGER PRIMARY KEY, guild TEXT NOT NULL, number INTEGER NOT NULL,
                editor TEXT NOT NULL, previous TEXT NOT NULL, replacement TEXT NOT NULL,
                created TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS moderation_reason_case
                ON moderation_reason_edit (guild, number, id);
            CREATE TABLE IF NOT EXISTS moderation_snapshot (
                guild TEXT NOT NULL, number INTEGER NOT NULL, revision INTEGER NOT NULL,
                exported_revision INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild, number)
            );
            INSERT OR IGNORE INTO moderation_snapshot(guild, number, revision)
                SELECT guild, number, 1 FROM moderation_case;
            CREATE TABLE IF NOT EXISTS moderation_ban_export (
                guild TEXT NOT NULL, number INTEGER NOT NULL, applied_at TEXT NOT NULL,
                exported INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild, number)
            );
        """)

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        with self.db:
            yield

    def begin(self, *, guild, subject, actor, action, reason):
        if action not in ACTIONS:
            raise ValueError("Unknown moderation action.")
        reason = clean_reason(reason)
        with self.transaction():
            number, = self.db.execute(
                "SELECT COALESCE(MAX(number), 0) + 1 FROM moderation_case WHERE guild=?",
                (str(guild),),
            ).fetchone()
            self.db.execute(
                "INSERT INTO moderation_case VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (str(guild), number, str(subject), str(actor), action, reason, utc_now(),
                 "applied" if action == "warn" else "pending"),
            )
            self.touch(guild, number)
        return number

    def touch(self, guild, number):
        self.db.execute(
            """INSERT INTO moderation_snapshot(guild, number, revision) VALUES (?, ?, 1)
               ON CONFLICT(guild, number) DO UPDATE SET revision=revision+1""",
            (str(guild), number),
        )

    def pending_snapshots(self, guild):
        query = self.db.cursor()
        query.row_factory = sqlite3.Row
        return query.execute(
            """SELECT c.*, s.revision FROM moderation_snapshot s
               JOIN moderation_case c ON c.guild=s.guild AND c.number=s.number
               WHERE s.guild=? AND s.revision>s.exported_revision ORDER BY c.number LIMIT 10""",
            (str(guild),),
        ).fetchall()

    def mark_snapshot(self, guild, number, revision):
        with self.db:
            self.db.execute(
                """UPDATE moderation_snapshot SET exported_revision=MAX(exported_revision, ?)
                   WHERE guild=? AND number=?""", (revision, str(guild), number),
            )

    def original_reason(self, guild, number):
        row = self.db.execute(
            """SELECT previous FROM moderation_reason_edit
               WHERE guild=? AND number=? ORDER BY id LIMIT 1""", (str(guild), number),
        ).fetchone()
        return row[0] if row else self.get(guild, number)["reason"]

    def finish(self, guild, number, status):
        if status not in OUTCOMES:
            raise ValueError("Unknown moderation outcome.")
        with self.db:
            updated = self.db.execute(
                "UPDATE moderation_case SET status=? WHERE guild=? AND number=? AND status='pending'",
                (status, str(guild), number),
            )
            if updated.rowcount == 1:
                self.touch(guild, number)
            if updated.rowcount == 1 and status == "applied":
                self.db.execute(
                    """INSERT INTO moderation_ban_export (guild, number, applied_at)
                       SELECT guild, number, ? FROM moderation_case
                       WHERE guild=? AND number=? AND action='ban'""",
                    (utc_now(), str(guild), number),
                )

    def ban_exports(self, guild):
        query = self.db.cursor()
        query.row_factory = sqlite3.Row
        return query.execute(
            """SELECT c.number, c.subject, c.actor, e.applied_at
               FROM moderation_ban_export e
               JOIN moderation_case c ON c.guild=e.guild AND c.number=e.number
               WHERE e.guild=? AND e.exported=0 ORDER BY c.number LIMIT 10""",
            (str(guild),),
        ).fetchall()

    def mark_ban_exported(self, guild, number):
        with self.db:
            self.db.execute(
                "UPDATE moderation_ban_export SET exported=1 WHERE guild=? AND number=?",
                (str(guild), number),
            )

    def get(self, guild, number):
        query = self.db.cursor()
        query.row_factory = sqlite3.Row
        return query.execute(
            "SELECT * FROM moderation_case WHERE guild=? AND number=?", (str(guild), number)
        ).fetchone()

    def list(self, guild, subject=None, *, before=2**53):
        query = self.db.cursor()
        query.row_factory = sqlite3.Row
        where = ["guild=?", "number<?"]
        params = [str(guild), before]
        if subject is not None:
            where.append("subject=?")
            params.append(str(subject))
        return query.execute(
            "SELECT * FROM moderation_case WHERE " + " AND ".join(where)
            + " ORDER BY number DESC LIMIT 10", params,
        ).fetchall()

    def revise(self, *, guild, number, editor, reason, supervisor=False):
        reason = clean_reason(reason)
        with self.transaction():
            case = self.get(guild, number)
            if case is None:
                raise LookupError("Case not found in this server.")
            if case["actor"] != str(editor) and not supervisor:
                raise PermissionError("Only the issuing moderator or a server manager can edit this case.")
            if case["reason"] == reason:
                return False
            self.db.execute(
                """INSERT INTO moderation_reason_edit
                   (guild, number, editor, previous, replacement, created)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (str(guild), number, str(editor), case["reason"], reason, utc_now()),
            )
            self.db.execute(
                "UPDATE moderation_case SET reason=? WHERE guild=? AND number=?",
                (reason, str(guild), number),
            )
            self.touch(guild, number)
        return True

    def edits(self, guild, number):
        query = self.db.cursor()
        query.row_factory = sqlite3.Row
        return query.execute(
            """SELECT editor, previous, replacement, created FROM moderation_reason_edit
               WHERE guild=? AND number=? ORDER BY id DESC LIMIT 10""", (str(guild), number),
        ).fetchall()
