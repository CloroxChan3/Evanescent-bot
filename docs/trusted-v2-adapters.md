# V2 trusted adapters

These opt-in adapters use wire schema 3 and the exact shared Media contract.
They do not register commands, enable modules, or replace existing hard guards.
The V1 transport and existing native/Media/owner scope boundaries remain separate.

* The config client requires a dedicated async session with no inherited auth,
  cookies or proxy configuration (including pinned aiohttp default proxy and proxy auth). Only the CONFIG scope bearer is sent to
  fixed HTTPS Media or a configured numeric HTTP loopback origin. Every call
  is POST with redirects disabled, exact status 200, bounded request/response
  bytes, identity-only content encoding with automatic decompression disabled,
  strict duplicate-key JSON parsing and bounded timeout. No fallback.
* A lease binds guild, instance, epoch and catalog digest. Poll validates the
  full envelope, revision floor and digest. Authority is a fresh server
  assertion for exactly the current revision and digest, not the previous poll
  replayed as proof. Ack binds the applied guild/instance/epoch, current revision and digest in the
  Media-validated request and support/status
  metadata, independently checks authority, then verifies the exact receipt.
  A lost receipt is not success. Do not blindly retry an uncertain write.
* The integration owns the async session and original event loop. Run blocking
  runtime callbacks off-loop and bridge async callbacks onto that loop with a
  bounded deadline. Authority is limited by Media to 120 requests/minute;
  multiple checks per invocation consume that budget and 429 denies. Never
  log credentials, raw bodies, member details or policy identifiers.
* Register an explicit capability-to-native-command mapping, including grouped
  slash subcommand paths, context menu type, and known static button IDs.
  Derive evidence only from the actual Discord interaction. Fresh REST fetches
  verify actor, bot, complete member role IDs, channel/thread parent, native
  actor and bot permission intersection, and moderation target hierarchy.
  The REST member's complete private `_roles` list is needed because the
  pinned discord.py public role accessor silently drops missing roles.
  Version upgrades must revalidate this behavior.
* For each relevant deny record, verify all role/member/channel/thread
  references including nonmatching references. A missing, deleted, foreign,
  wrong-kind or inaccessible reference denies that capability until the owner
  cleans up configuration; never silently ignore it. Categories are not a
  modeled deny target. Role/user/channel changes during REST resolution can
  fail closed. This is a bounded observation, not transactional Discord
  authorization; the existing command must still check hard guards immediately
  before doing anything consequential. Mutating moderation remains unsupported in the V2 consumer; the resolver
  also binds any target to the signed native member option. Native owner status never bypasses bot
  hierarchy, policy denies or Media scope.
* Evidence is bound to the invocation, capability and applied revision;
  the oldest observation is the monotonic request start. Resolution is capped
  at 4.5 seconds and cannot return evidence at or after its 5-second lifetime
  or snapshot expiry. The runtime independently rechecks these bounds and
  current authority before allowing execution. No cached allow decisions.
* This adapter does not authorize aliases or workers; independent reviewed
  dispatch guards are required. No live service, Discord command, credential,
  or real user is exercised by the mock tests.
