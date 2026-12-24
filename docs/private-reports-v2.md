# Private reports V2

**Staging core only. Not integrated or released.**

The purpose is to let members submit a private report or ask staff for help without posting the report in a public channel. It takes inspiration from modular moderation and modmail features, but is an independent implementation. The existing V1 report command, tickets, moderation cases and Media services are untouched.

The module remains disabled until a versioned registry, staff permission policy, private Discord interaction flow and dashboard contract are implemented and approved.

## Consent and member access

A member starts an explicitly private interaction inside the configured home server. There is no automatic ingestion of DMs, message history, attachments, message references or content from unrelated conversations.

1. Explain the report's intended staff audience, retention proposal and optional generic notification preference.
2. The member enters plain text and requests a consent confirmation. The pending request stores only an opaque token hash and keyed digest of the exact body and notification preference, not the body itself.
3. Within five minutes of the original interaction, the same verified member in the same server-origin private flow must confirm the exact text and preference. A changed, expired, already-used, mismatched or old-policy confirmation is rejected. Confirmed content and token consumption are committed together.
4. Provide the submitter with private status and retained staff replies. The report ID alone does not grant access. The submitter can withdraw their report and delete retained content, or disable notifications without withdrawing.

A trusted adapter must derive the member's identity, home guild, private interaction context, origin flow ID and its original timestamp from Discord. The capability objects are not authentication; an untrusted user must never construct them or supply those fields as command options. Never log the consent token, digest or submitted text.

Bodies and staff replies are plain text up to 1000 characters and 1000 UTF-16 code units. Discord mention syntax and Discord message/attachment links are rejected. There is no attachment or message-reference parameter, automatic link fetch, preview generation, transcript collection or public output. Future private rendering must disable mentions and link previews.

The initial limits are five consent requests in 15 minutes, three confirmed reports in 24 hours, 60 staff reads/audit reads in 15 minutes, 20 staff replies in an hour, and 50 replies per report. These are accepted-action limits in the local store; an interaction adapter must also limit malformed and rejected requests before release.

## Staff access

Staff must have both the current configured reviewer role and the hard Discord **Manage Messages** permission. The home guild's default `@everyone` role cannot be used as the reviewer role. Verify these directly for the current private home-server context on each operation, including role changes and revocations. There is no owner bypass. The core checks the injected role and permission proof, including its short 30-second freshness limit; this is additional validation, not independent authentication.

- Read the report privately, reply with bounded text, or close it.
- Every staff read, audit read, reply and close is logged with actor, operation and time, never the body.
- The same staff mutation interaction cannot be reused to add another reply or close another report.
- A closed or withdrawn report cannot accept new replies. The submitter can still withdraw retained content after closure.
- Report access and audit history never go to an announcement channel, public feed, unrelated member, federation partner or Media owner route.

No automated warning, point award, kick, ban or other Discord action follows a report. Staff review and any moderation operation remain separate, with their existing independent permission checks.

## Optional generic notifications

Notifications are off unless the submitter explicitly opts in during confirmation. A staff reply or close may create a generic update record containing only the report reference, recipient, event identifier and delivery metadata; never the submitted body, staff reply, report subject or mention text.

The outbox is a synthetic state machine only. A separately verified internal worker can claim a pending record once and record delivered, failed or uncertain status. Abandoned claimed records and uncertain deliveries are never automatically requeued. Recheck claim validity and opt-in immediately before any eventual transport. Withdrawal, expiry or disabling notifications cancels pending/claimed work; in-flight delivery cannot be undone, so transport requires a reviewed policy.

Do not enable an actual DM worker or send anything before the separate recipient/privacy, rate limit and delivery contract is approved. A worker proof does not grant staff access.

## Retention proposal

- Active report content: maximum 30 days from confirmed submission.
- Closed report content: at most seven days after closure, never extending the original 30-day deadline.
- Withdrawal: remove report and reply content immediately and cancel notifications.
- Content-free report metadata, staff actor IDs, event history and notification state: up to 90 days from confirmed submission.
- Pending consent records and rate limit events expire separately; the longest accepted-action rate window is 24 hours.
- Expired content is excluded from responses and deleted by a trusted retention sweep; metadata is removed at its own deadline.

The prototype deletes SQLite content rows. It does not prove physical erasure from SQLite freelists, journals, snapshots or backups, nor does it erase existing external copies. No shared SQLite erasure settings are changed by this isolated module. Before storing real data, approve a retention/deletion policy for all of those copies and verify a paired restore cannot silently extend retention. Keep the dedicated retention worker running even if reporting is disabled. Normal submission, status, staff and notification operations remain unavailable. The verified current home-guild submitter can still withdraw their own report or opt out of notifications with a fresh private interaction, even without an enabled policy. These operations return only a content-free acknowledgment, not the report status or text, and cannot create a report, enable notifications, or send anything. Before release, the real adapter must offer this narrow privacy path and a separate verified process for former members who cannot resolve a current home-guild interaction.

## Local checks and integration gate

The schema installer is explicit, additive and independently versioned. It does not modify V1 storage, set the SQLite database's shared version, or run on bot startup. Changes, audit records and consent/notification state transitions use serialized SQLite transactions. The clock is injectable for expiry tests and refuses to move backward. The trusted clock watermark and deadline-based cleanup run before a requested action's SQLite savepoint, so a denied action cannot resurrect an expired consent or retained content. Only the denied action's mutations roll back. A clock rollback fails closed until trusted UTC catches up; investigate system time and storage integrity rather than resetting the watermark. Database I/O or commit failures are release blockers, not a reason to bypass the clock check.

Synthetic tests can run without a Discord connection:

```sh
python -m unittest -v test_private_reports_v2
```

Before integration, require a current validated policy/registry snapshot for each operation, real role and permission proof, private responses and consent UI, reviewed content retention and backup handling, safe notification transport, and the complete regression suite. Then separately approve production deployment and GitHub publication. None of those live features are implemented or authorized by this staging component.
