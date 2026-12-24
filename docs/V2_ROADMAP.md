# Evanescent Bot V2

V1 started as the Discord bridge for Evanescent Media. It now has moderation, appeals, scheduled jobs, private utilities, and 13 server modules. My goal with V2 is to make it easier to add and maintain features without having to change the entire bot every time.

The structure takes inspiration from [Red Discord Bot](https://github.com/Cog-Creators/Red-DiscordBot), especially its modular cogs and configurable permissions. Evanescent is its own implementation. Red is GPL-3.0 licensed, and its source is not included here.

## V1 baseline

The December 24 release at `ca46540` passed 58 isolated bot tests. Production gateway connectivity was verified; real owner commands were not exercised.

The existing 13 modules are moderation, automod, logging, welcome, roles, voice, utilities, tickets, scheduled, bookmarks, custom, feeds, and translation. They default to off. The Media bridge, owner confirmation, publishing, moderation synchronization, and appeals use independent service scopes. The original home guild, owner checks, case history, and opt-in federation stay intact.

## Phase 1: Cog foundation

**Staging, not released.** The corrected cog foundation passed 67 isolated tests, including all 58 V1 tests. The prior r4 staging snapshot passed 241 tests with the reviewed Media staging candidate supplied to the integration harness. Synthetic command inventories match the V1 registration contract across bridge-only, home server, optional global utilities, and configured federation scenarios.

- Move feature command registration into a static, allowlisted cog package with stable module IDs and a read-only catalog.
- Keep the existing command names, options, visibility, permission checks, configuration shape, database, and background workers compatible with V1.
- Treat configuration that is missing, malformed, disabled, or stale as unavailable. Public discovery must not reveal private settings or owner operations.
- Register the existing command tree once. Do not resync Discord every time a module changes.
- Keep the protected Media, publishing, appeal, and moderation synchronization workers independent of optional modules.

This first step separates command ownership into static feature registrars on the existing discord.py application-command tree without claiming genuine dynamic Cog loading/unloading or that every worker is independently managed. A later lifecycle change needs its own drain, cancellation, restart, and duplicate-side-effect tests. No third-party package installation from Discord or unrestricted dynamic code loading.

## Phase 2: Permissions and staff tools

**Isolated components and cross-contract test harness, not activated.** The deny-only policy core and Media projection passed 40 tests, including held-role-only denial. Warning points passed 22 synthetic tests. The eight combined harness tests exercise actual tree metadata and callbacks in disposable state; they are not a production enforcement adapter.

### Command access

The pure core and projection validate restrictions by canonical stable home command ID, role, member, channel, and thread; the exact 39 current home module capabilities match both the actual registrar and the independent Media prototype. Live authoritative Discord identity/reference resolution and universal command enforcement are still pending. A matching deny wins. No setting grants access beyond Discord permissions, role hierarchy, the configured guild, or Evanescent Media's service scope. The bot checks the current actor at execution time, including commands invoked as aliases.

The owner can recover configuration from the existing MFA-protected owner dashboard, not bypass moderation checks or private report access. Missing membership, unresolved references, invalid policy, and stale revisions must fail closed.

The pure alias decision prototype starts with a small allowlist of ordinary read-only utilities. The current Media projection has no alias contract or command route; it rejects alias activation. Do not allow aliases to run other aliases, administrative or Media commands, arbitrary expressions, macros, or hidden privileged arguments. Keep text responses separate, bounded, and mention-safe.

### Moderation and reports

- Keep the current case number, original reason, and revision history.
- The separate warning-points store has a bounded policy, expiry, correction history, and case-linked review recommendations. Schema installation and activation are explicit in synthetic state only; no V1 startup, command or Media configuration path activates scoring. Do not score existing warnings automatically. Recommendations are informational; a separate authorized moderator action is required for any sanction.
- The standalone private-report core passed 25 tests, with consent, staff authorization, bounded content, rate limits, retention and generic notification state. Default everyone-role access is denied, expiry cleanup persists on denied requests, and self-withdrawal/opt-out stays content-free when the feature is disabled. No command, DM worker or dashboard route is installed; private reporting and full modmail remain disabled. Explain who can access the report and the retention period before submission. Use private reviewer permissions, explicit consent, bounded text and rate limits, and minimal audit metadata. Do not forward unrelated DMs or post report contents to a public channel.
- Improve staff-only discovery of cases and recommendations with clear permission checks and private replies.

## Phase 3: Anime and manga

**Standalone client, delivery engine and two test-only command groups implemented.** All 50 AniList component tests passed; the combined harness verifies default-off/stale denial, private success and management with mock authority. Use the official [AniList API](https://docs.anilist.co/guide/introduction) for a dedicated anime and manga cog.

Static prototype command groups (test-only; live names are still provisional):

| Command | Purpose |
| --- | --- |
| `/anime search` | Look up anime and available episode information |
| `/manga search` | Look up manga and chapter information |
| `/anime discover` | Discover trending anime |
| `/manga discover` | Discover trending manga |
| `/anime season` | Discover current or upcoming seasonal titles |
| `/anime next` | Check the next scheduled airing |
| `/anime follow` | Follow a selected show in an approved channel |
| `/anime unfollow` | Remove a followed show |
| `/anime list` | View channel subscriptions |
| `/anime premieres` | Opt in or out of a future premiere digest |

The real static group installer is exercised only in a test instance; normal V1 setup never registers these groups or starts the delivery worker. The current reviewed Media V2 validator reserves AniList off and has no AniList capability/settings contract. The harness proves that current gate denies provider calls; a separately labeled simulated future gate exercises successful adapter flows with dummy transport and authorization. Announcements are separate from lookups. A server can opt into episode alerts for followed shows or a bounded seasonal premiere digest. Do not announce old episodes on first setup or restart, duplicate notices, mention everyone, or claim that a scheduled airing proves streaming availability. Recheck the enabled module, approved destination, permissions, and active revision before each announcement.

Keep queries conservative, use a shared rate limit and short-lived in-memory cache, honor actual Retry-After headers, and stop requests if access is denied. Store only subscription choices and bounded delivery/deduplication state, not a local AniList catalog. Exclude adult results by default. No personal AniList authentication is needed for public lookups.

References: [AniList rate limits](https://docs.anilist.co/guide/rate-limiting), [airing schedule](https://docs.anilist.co/reference/object/airingschedule), [terms of use](https://docs.anilist.co/guide/terms-of-use).

## Phase 4: Dashboard and configuration protocol

**Separate versioned validator, pure projection and 29-test inactive bot configuration runtime tested.** The separate Media staging candidate retains the reviewed versioned validator and includes an operator-gated protocol prototype. Its catalog reserves reports, modmail and AniList off, preserves the exact current 39 qualified home command IDs and rejects unknown capabilities or settings. The separate Media preview/protocol staging work is not part of this bot snapshot. The bot runtime is exercised through an injected transport and independent authority in synthetic tests only, with exact capability and actor evidence, revision and lease checks, a second independent current authority check immediately before an allow, and once-only acknowledgement. No live route, dashboard or acquired production lease is included in the bot. Keep the existing Evanescent Media owner dashboard and build on the actual shadcn cards, Midone switches, tabs, fields, and pagination. Use spacing rather than standalone divider lines.

The current configuration endpoint expects an exact V1 JSON shape. Do not silently append new fields or let older bots ignore new access rules. Introduce a separate, versioned contract for V2 with:

- Stable cog and command IDs, typed settings, bounded values, and default-off new modules.
- Current desired revision and canonical digest, optimistic-concurrency saves, and clear conflict feedback.
- Bot-reported received/applied revision, supported capabilities, stale lease and bounded module status. A received poll is not proof that settings were applied or the gateway is healthy.
- Separate authenticated owner/MFA/CSRF settings writes and a limited configuration-service scope for polling and acknowledging status. The website cannot impersonate a Discord member or invent live role permissions.
- A single configuration writer and a single bot state writer. An older bot must not be allowed to ignore active V2 restrictions. Preserve the exact V1 shape until a coordinated migration is ready.

The module overview should show configured, available, pending, disabled, and blocked states, with individual module settings and permission rules. Keep moderation cases and appeals in their existing private sections. The dashboard must remain keyboard accessible and readable on mobile.

## Phase 5: Explicit schema-three consumer

**Opt-in staging implementation; not deployed.** The canonical interface is now shared with the Media dashboard. See the [consumer guide](v2-consumer.md) for exact capability and worker support, unsupported paths, transport and native evidence requirements, and the no-fallback V2 startup contract. Schema two remains a prior isolated regression only. Warning scoring, reports, modmail and aliases remain reserved; the warning adapter is present independently but unregistered. Real private-server testing, actual operational deployment, full compatibility of legacy mutating commands and workers, and production review are pending.

## Release gates

The prior r4 bot guard review received unanimous Triad staging GO; r5 actual consumer integration is a separate review. This is not production authorization: V2 startup, real Discord/Media authority, and live feature wiring are still absent. The separate Media staging review and deployment gates remain independent.

- The r7 bot staging snapshot passes 311/311 tests (zero skips) with the hash-verified archived schema-two and exact vendored schema-three Media fixtures; ordinary V1 command payloads are unchanged. Test the complete integrated V2 candidate with synthetic users, roles, channels, API replies, and databases.
- Keep new optional features off. Verify permissions, deleted roles, stale configuration, notification uncertainty, expiry, restart, and concurrent writes. Before enabling private reports, provide a separately verified former-member privacy process; before scoring warnings, permanently retire externally drifted/voided case sources; before enabling AniList, supervise failures from custom logging handlers and the delivery worker.
- Run a private test-server rehearsal only after approval. Do not use real member records in staging.
- Review functionality, security, code quality, documentation, and responsive design independently.
- Verify paired backups, state migration and rollback. If new writes are not readable by V1, disable the affected features and repair forward rather than throw away data or restore a stale database.
- Only mark V2 released after an explicit production GO. GitHub publication is separately approved.

Code should be readable first. Keep each cog focused, reuse the shared reply and permission checks, and comment why a security constraint or unusual state transition exists. Update the README, command catalog, function index, and changelog as changes actually land.
