# V2 policy config adapter (prototype)

Pure bridge between the separately reviewed Media V2 *normalized* desired
configuration and the pure bot deny evaluator. This does not add any V1
fields, API routes, live configuration, command registration, or dispatch.

## Reconciled contract

| Media V2 | Bot evaluator |
| --- | --- |
| Envelope `schema: 2` | `version: 2` |
| Trusted catalog digest of sorted module and qualified command IDs | Local trusted `catalog_version: 1`, exact runtime catalog |
| Current `revision` and `guild_id` | Same exact revision and guild |
| `command_denies[module.command].roles` | Flat role denies |
| `members` | Flat member denies |
| `channels` | Flat channel denies, including verified descendants in threads |
| `threads` | Flat exact thread denies |
| No alias contract | Explicit empty alias list; no alias activation |

The reconciled Media prototype has all four typed deny lists, at most 50 IDs
per list and 512 flattened rules globally. Missing dimensions, extra fields,
duplicates, noncanonical ordering, excess rules and unknown capabilities deny.
Do not truncate a rule list to make it fit. The stricter Media revision range
(1 to 2^53-1) applies.

Keep exact qualified IDs such as `utilities.ping`. Never translate display
labels, bare slash names, or unknown IDs. The standalone alias prototype's
current bare-name allowlist **must be reconciled separately** with qualified
IDs and an explicit reviewed Media alias schema before any alias can run.
No alias data is inferred from custom text settings.

The Media digest currently binds schema plus sorted module and command names,
not implementation semantics. The adapter accepts only the pinned local
catalog version. If names, contract fields, or capability semantics change,
update the catalog/protocol identity in both components before rollout.
A digest provides integrity binding here, not authentication or authorization.

## Integration obligations

1. Construct `MediaPolicyCatalog` from the trusted compiled registry and
   approved module set. Compare it to the reviewed Media canonical catalog.
   Do not construct trusted catalog IDs from an incoming response.
2. Authenticate the separate V2 configuration endpoint with its authorized
   scope. Cap raw response size, reject duplicate JSON keys and call the
   full Media V2 contract validator before this adapter. The adapter
   validates authorization-affecting projection fields, not every unrelated
   module setting. Do not use it as a replacement for the full validator.
3. Create `CurrentMediaLease` using the configured home guild, expected live
   instance/epoch, and independently confirmed authoritative current revision
   and digest. `verified_current=True` is trusted adapter evidence of a
   successful current lookup and unexpired lease, not something read from a
   document. This pure library does not perform freshness or monotonic-clock
   checks: the integration must enforce them, deny on failed refresh, and
   never repackage an old cached envelope as fresh.
4. Run the existing hard command guard for the actual caller and canonical
   capability, including the bot's **effective** module state and native
   permissions/role hierarchy/Media authorization. Compute `hard_allowed`
   for that exact invocation. The adapter requires explicit true in addition
   to desired module enablement; a desired switch cannot activate a module.
5. Resolve complete current actor role identity (including @everyone), home
   guild/channel/thread-parent, and all relevant typed target references
   against authoritative Discord state. Pass those proof objects to
   `evaluate_media_capability()` for the same revision. Missing or unresolved
   evidence denies; never synthesize an empty proof for failed lookup.
6. Only a resulting allow after all existing checks and the deny-only
   evaluation is eligible for normal command execution. Recheck current
   authorization before an irreversible effect. Treat diagnostic reason
   codes as sanitized operator diagnostics, not details for the caller.

`to_policy_document()` is an offline inspection helper, not an authorization
decision. Do not cache its mutable output as an independent allow policy.

## Verified scope

Synthetic adapter tests check projection of every typed target, exact digest
and catalog, false upstream guards, module-off state, alias-field rejection,
freshness proof, role/actor/thread/parent mismatches, stale or changed
revision/digest, strict wire types, and aggregate rule bounds. An independent
synthetic fixture using the actual reviewed Media prototype established exact
catalog digest interoperability for all 39 qualified commands and 16 modules.
No API, runtime identity resolver, live permission enforcement, or feature
activation is verified by these tests.


The combined staging test harness compares the exact 39 home capability IDs
from the actual registered bot tree to the hash-verified Media prototype
catalog, and narrows the actual ping callback using the existing native check
plus an independently simulated current revision/lease, role reference and
actor. Sole held non-default role denial, stale revision/lease and disabled
feature tests pass. This is test-only composition, not live Discord identity
resolution or command middleware. The current Media contract still rejects
AniList/reports/modmail activation and has no alias route.
