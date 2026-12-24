# V2 deny-only policy component

This is an isolated decision library, not a command integration or an enabled
feature. It has no database, Discord client, network call, or owner exception.
Existing V1 commands and configuration are unchanged.

## Trusted inputs and document

The adapter owns a fixed, immutable `CapabilityCatalog` derived from the actual
registered capability mapping (no user-supplied names or wildcard). Canonical
IDs are lowercase ASCII, up to 64 characters. Bind each document to the
trusted catalog version; increment that version when the mapping or capability
semantics change. The component does not decide
which existing commands have which Discord permission or Media service scope:
keep those checks in the command's existing hard guard. Before integration,
reconcile the catalog against every command and component entry point and
reject missing/duplicate mappings.

The independently confirmed authoritative revision and configured home guild
must match the document. Never extract the "current" revision from a cached
policy being evaluated. Keep the V1 exact-key settings contract unchanged;
use a separate V2 envelope. The transport adapter should reject duplicate JSON
keys and cap the response body before decoding (128 KiB is ample for these
bounds).

Example (synthetic IDs):

```json
{
  "version": 2,
  "revision": 7,
  "guild_id": "100000000000000001",
  "catalog_version": 1,
  "rules": [
    {
      "capability": "ping",
      "target": {"kind": "role", "id": "100000000000000004"}
    }
  ],
  "aliases": [{"name": "latency", "target": "ping"}]
}
```

Exact fields only; rules contain no allow/grant/delete/override operation.
IDs must be canonical decimal snowflakes, positive and below 2^64. Policies
contain at most 512 unique rules and 64 aliases. Revisions are positive
signed-64-bit integers. A missing or mismatched catalog version denies. Unknown capabilities, invalid documents and duplicate
rules are rejected; no empty-policy fallback on read or validation failure.

## Evaluation

`evaluate()` only narrows `hard_allowed=True` from the native/service guard
computed for the same interaction and capability. All other values deny.
It also checks the independent current revision, home guild, and complete
`ActorContext` and `ResolvedTargets` evidence. Missing or stale evidence denies.

Construct those evidence objects only in trusted integration code after
verifying the actual current Discord actor, complete live member role IDs
(including the default role, whose ID equals the guild ID), channel type, and,
for a thread, the live parent channel. Mark `verified=True` only after
successful authoritative validation. Recheck on material permission or
revision changes and immediately before irreversible effects. Never treat a
cache miss as a role-free member or a missing parent as an ordinary channel.
DMs and other guilds are outside this managed policy.

Resolve each relevant typed rule reference in the configured guild. A missing
or deleted target must be excluded from `ResolvedTargets.references`, so its
capability denies until the configuration is explicitly corrected. Wrong-kind
objects and cross-guild references do not count as resolved. Deleted references
must not be silently removed. A proven empty set is valid only when there are
no relevant references to resolve. The proof carries the verified guild and
revision; this is an internal adapter contract, not a signed permission token.

Any matching role/member/channel/thread deny wins. A channel rule applies to
that channel and every thread whose verified parent is that channel. A thread
rule applies only to the exact thread. No user, including the configured owner,
bypasses these checks. Owner-MFA configuration recovery stays outside the
bot's managed command policy, and cannot grant an ordinary command or alter
an existing hard guard. Existing global user-installed commands, if retained,
must remain outside this guild-managed evaluator; V2 aliases cannot reach them.

Expose generic denied/unavailable responses to members; diagnostic reason
codes are intended for sanitized operator status, not leaking matching IDs
or rule contents to a caller. A failed refresh does not apply the last-known
allow decision. Dashboard publication remains pending until the current
revision and its reference resolution are acknowledged.

## Aliases

The fixed alias route is `alias-run`. Only the existing read-only utility
capabilities `ping` and `uptime` can be targets. The policy document contains
only the alias name and canonical target; no arguments, templates, nested
aliases, callbacks, administrative actions, or arbitrary code. Names cannot
collide with a capability or use reserved alias names.

The future adapter parses the current document to resolve the spec, computes
both the route and target hard guards for the same actual invoker, then calls
`evaluate_alias()` with the exact capability for which the target guard was
computed. A mismatched target is denied. Both alias and target receive the
same actor, revision and reference evidence; only a permitted decision
returns a target name. Execute only an explicitly catalogued target through
its normal guard and response path. No direct callback execution, argument
injection, mention expansion, or alternate identity. Existing custom text
responses remain a distinct feature.

## Integration gate

Keep V2 switched off until the real registry, Media-config revision contract,
Discord evidence resolution, and guard coverage are verified independently.
The pure tests cover decisions, not real Discord authorization, state writes,
network freshness, registry completeness, or safe deployment. Never claim
this patch activates command permissions.
