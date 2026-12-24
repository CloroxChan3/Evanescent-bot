# Warning points and private reports: V2 adapter status

The warning point cog is an isolated optional staging adapter. It is not installed
in the running bot. Media's `warning_points`, `reports` and `modmail` rows stay
reserved and disabled. A reserved row is not a working switch.

## Warning commands

The explicit home-guild installer builds four private slash commands:

- `/warnings points member` — current total, review threshold and up to ten historical crossings.
- `/warnings case member case_number` — point state and current revision.
- `/warnings correct member case_number weight revision reason` — update an active score with the current revision.
- `/warnings void member case_number revision reason` — permanently void an eligible source score.

Commands use the selected guild member, not a free-form identity or message
reference. Viewing scores for departed members through this adapter is not
supported. All replies and denials are ephemeral. There is no automatic
punishment, public review queue, dispatch, or manual command to score an old
warning. The core still owns expiry, deduplication, revision audit and source
validation; no case reason is copied or changed.

## Configuration and authority

The installer is explicit and does not sync or create schema. The trusted
runtime configuration callback must return a fresh `WarningConfig` (or `None`)
for the exact home guild, with no enabled fallback. This is a typed projection
of an independently validated Media lease, not a new Media wire schema.

| Field | Required value |
| --- | --- |
| policy guild | exact home guild ID string |
| policy enabled | literal true |
| schema version | 1 |
| policy revision | positive integer, at most 2^53−1 |
| activation cutoff | trusted UTC seconds; never backdate |
| max weight | 1–100 |
| default weight | 1–max weight |
| review threshold | 1–1000 |
| expiry seconds | 60–31,536,000 |
| reviewer role ID | existing guild role, never @everyone |

The Discord interaction must have the native Moderate Members permission. A fresh
Discord member and guild fetch must also confirm that permission and the configured
reviewer role, with no owner bypass. The synchronous deny-policy callback receives
the authenticated interaction, operation (`warnings points`, `warnings case`,
`warnings correct`, `warnings void`, or internal `warnings record`) and the
lease revision. It must resolve and enforce the actual policy, not trust callers
or allow an unknown operation. Missing, stale, revoked or changed config denies
execution; recheck after the awaited Discord authority lookup.

## Post-warning hook

`record_applied(interaction, case_number, subject_id, expected_policy_revision=...)`
is internal only. An eventual runtime hook must capture the revision before
creating the ordinary V1 warning, invoke this only after its successful case
transaction, and never scan older cases or re-run the original moderation action
on a point failure. The adapter checks matching policy revision, original case
actor, and source creation between the trusted interaction start and current time
(within 120 seconds of start). The core checks the source again and makes scoring
idempotent. A skipped/denied add returns no point, not a failed V1 warning;
staging must prove reconciliation is private and truthful before enabling.

This source does not change V1's moderation command or install the hook. The
activation cutoff excludes the cutoff second, and an old source externally
modified and then restored may reappear in totals. Retirement of invalidated
sources, approved private retention/deletion, migration and rollback, unified
runtime capability/deny-policy mapping and dashboard agreement are required
before collecting real scores or offering an owner activation control.

## Reports and modmail

The private-report SQLite core already models explicit consent, role/native
permission checks, withdrawal, expiry, retention and opt-in notification
metadata in temporary fixtures. This adapter does not install commands for them.
No live transport exists, no default notifications are sent, and no body is
collected from unsolicited DMs. Former-member identity-bound privacy operations,
physical erasure policy, validated consent-bound interaction transport, and
notification delivery need independent verification before release. Neither
`reports` nor `modmail` may be represented as configurable or available until
these gates pass.

Synthetic verification: `python -m unittest -v test_warning_cog_v2`.
