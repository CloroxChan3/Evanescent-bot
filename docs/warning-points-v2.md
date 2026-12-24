# Warning points V2

**Staging core only. Not integrated or deployed.**

Warning points are an optional staff review aid. They do not ban, kick, timeout, DM or punish a member. The existing moderation case remains the source of truth, and its reason and revision history stay unchanged.

There is no command registration, background worker, dashboard route, live Discord connection or schema installation at startup. The module remains off until the registry, permission policy and dashboard agree on a versioned configuration.

## Source and scoring

- Start with an explicit reference to a V1 applied warning: server ID, case number and member ID. Non-warning actions, failed/pending cases, missing cases and mismatched servers or members are rejected.
- The configuration must record the actual activation cutoff for this server. Only warnings created strictly after that cutoff can receive a first score. V1 timestamps have one-second precision, so warnings from the cutoff second are excluded too. No old case is scanned or scored during schema setup or enablement.
- Point weight, review threshold and expiry are explicit config values. Weights are positive integers up to 100; the threshold ranges from 1 to 1000; expiry ranges from 60 seconds to 365 days. A config must also provide a recognized schema version and positive policy revision.
- A warning can only have one score per server and case number. Identical retries return the existing state without making another record or audit entry. A different weight requires an explicit correction; a voided score cannot be restored with another add.
- Corrections need the current point revision and a supported staff review reason code. The expiry remains tied to the original warning date, not to the correction. Expired or voided scores cannot be corrected into active ones. A void is permanent and can also record that an expired score was invalid.
- Scores count only while unvoided, after the source creation time and before expiry. If the source disappears or no longer matches, it is excluded from the current total. Staff audit history remains available. The source ID is never reassigned.

The core records an informational review candidate when a scoring change moves the member from below the configured threshold to at or above it. Repeated additions while already above the threshold do not produce another candidate. A later crossing after voiding, correction or expiry can create a new candidate. Each crossing is unique to a server, source case and point revision. Reviews are historical snapshots; always read the current score before making any separate moderation decision. Changing a threshold alone does not generate new candidates or automatically rescore earlier cases.

## Access and integration contract

All entry points require a valid, enabled policy and trusted server-scoped staff access. A read-only reviewer can view a member's total, historical threshold crossings, point state and audit events for that server; managing point state requires both review and manage permissions. Access defaults to denied and all operations, including reads, fail closed when configuration is missing, disabled or invalid.

The capability objects are a boundary for trusted internal callers, not a substitute for authentication. Before integrating any command or dashboard route:

- Resolve the actor, server and permissions from the authenticated interaction or session; never accept them from command parameters or a client-supplied capability.
- Obtain a fresh, validated policy from the versioned registry on every operation, including reads. Do not reuse a cached enabled policy after it is disabled, changed or becomes stale. Persist activation cutoffs and config revisions through the registry; do not backdate an enablement. The core does not persist or authenticate policy snapshots.
- Use separate read and manage permissions, check current Discord authority and existing moderation policy, and keep every response and dashboard view staff-only. Never publish point scores, actor IDs, candidates or audit metadata to a public channel, another server or a federation partner.
- Do not connect this module to an automatic action queue. Review candidates are not punishments or a delivery queue; reviewing or acknowledging a candidate, if later implemented, must use a separate reviewed contract.
- Keep policy changes explicit. Existing scores use their original recorded expiry and are not automatically reweighted. Decide and document retention and the visibility of previously scored records after a disable/re-enable cycle before release.

The core keeps only the source reference, weight, expiry, current revision, staff audit metadata and crossing snapshots. It does not copy warning reasons or message contents. Staff review reason codes are limited to `mistake`, `staff_review`, `policy_review` and `source_error`. Retention and deletion of these new private records need an approved policy and migration before any real data is stored.

## SQLite and validation

The new tables have an independent version marker. The constructor is read-only; the explicit schema installer is for temporary synthetic test databases only. It does not modify the V1 case schema, backfill rows, set the shared database version or install tables in production.

Each change, its revision audit and any threshold crossing are committed in one SQLite write transaction. Concurrent writes use separate connections and transaction serialization. Corrections and voids check the expected revision before changing state. Staff reads use a consistent snapshot and bounded pagination. Use a trusted UTC seconds clock; injected clocks make expiry tests deterministic.

Run the isolated tests from a source-only staging checkout:

```sh
python -m unittest -v test_warning_points_v2
```

Before release, verify the registry, private read/write authorization and dashboard contract; verify the migration and retention policy on isolated state; run all existing regressions and the new boundary tests; review backup/restore and rollback; and obtain separate deployment and GitHub approval. No production application or live moderation has been tested here.


Combined staging additionally creates the warning store alongside the actual
synthetic V1 moderation case store, verifies constructing the component does not
install schema, explicitly installs isolated schema, rejects pre-activation
warnings, scores an eligible warning idempotently, and produces a review
recommendation without invoking a Discord moderation action. Current Media
settings and command capabilities do not activate warning points; a future
authorized runtime adapter and configuration contract are separate gates.

### Pending source lifecycle integration

The staged core checks canonical whole-second UTC case timestamps and source eligibility. A source edited externally and later reverted could become eligible again; a future production integration must explicitly retire changed or voided sources and prove that they cannot reactivate. Ordinary V1 workflows do not activate this store.
