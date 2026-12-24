# Bot V2 configuration runtime (isolated prototype)

No command, event handler, network route or production selection is registered
by this component. The only accepted runtime mode is explicitly `v2`; it
cannot poll V1 or fall back to V1 on error.

## Trusted boundaries

Construct `ConfigRuntimeV2` with the configured home guild, authorized worker
instance and lease epoch, and the exact compiled `MediaPolicyCatalog`. Use
the separately reviewed Media V2 validators for the injected
`validate_envelope` and `validate_ack` functions. Do not replace these with
the permissive synthetic test fixtures.

- `transport(poll)` must use only the separately authorized V2 config route,
  with authenticated transport, timeouts and a bounded raw body. The runtime
  independently requires bytes within the Media maximum before parsing;
  duplicate JSON fields, invalid UTF-8 and non-JSON numbers deny.
- `authority()` returns independently confirmed `CurrentMediaLease`
  evidence for the configured guild, expected instance/epoch, and currently
  authoritative revision and digest. It must verify the lease is still
  current. Never build this proof from a cached envelope being evaluated.
- `clock()` supplies monotonic **seconds**, not wall clock or nanoseconds.
  Nonfinite, nonnumeric or backward observations poison that runtime instance.
- `status_resolver(prepared)` performs a pure readiness assessment for the
  candidate. It may not mutate bot state, register commands, or perform
  effects. Return exactly one validated state/reason pair per known module.
  Use `blocked`/`runtime_unavailable` or another allowed reason if the real
  runtime cannot prove the prerequisites; do not infer readiness from a
  desired enabled switch. Active means application of compatible config,
  **not gateway connectivity, delivery success, or actual Discord health**.

The actual transport and authority lookup are not implemented here; the
callbacks are injected and tested synthetically. Their provenance and
freshness must be independently verified during real integration.

## Application and freshness

Each refresh starts a new fenced generation and clears optional executable
state. It validates the exact Media response, compiled catalog and policy
projection, retains the highest authoritative revision/digest, assesses
readiness on immutable normalized bytes, confirms current authority again
and atomically publishes the candidate and statuses. A late superseded
response cannot replace or invalidate newer state. A failed refresh stays
closed; a current proof alone cannot reactivate it without a successful
refresh. The prior revision/digest floor survives application failures.

Lease freshness is at most 90 elapsed monotonic seconds from **request
start**, not receipt. Media's exact 90-second lease hint is validated;
malformed, larger, or smaller hints do not create fresh state. Invalid
responses cannot extend freshness. Per-use current authority and monotonic
expiry checks are still required. The applied configuration is immutable
canonical bytes; inspection returns detached copies.

For a resumed lease, restore its trusted minimum revision, previous digest
and last acknowledgement sequence; never reset a live lease to a lower
floor. Do not run mixed versions concurrently. An independently authorized
new instance/epoch requires a separately fenced runtime, with the old
runtime disabled. This class does not issue leases or own persistent
writer-fencing state.

## Invocation and policy

Call `permit(capability, hard_allowed=..., interaction_id=..., evidence=...)`
only for a managed canonical capability, never for an unfenced arbitrary
callback. Compute the original native/module/service permission guard for the
actual interaction actor and target. Pass exactly `True` only if it passed.

The trusted Discord adapter supplies an immutable `InvocationEvidence` with
the actual verified interaction ID and canonical capability, complete
`ActorContext`, and same-guild `ResolvedTargets` evidence. Use the oldest
monotonic-seconds verification timestamp among actor, roles, channel/thread
parent and relevant references. Pass the **independently observed actual
interaction ID** to permit, not a value recycled from an unrelated proof.

The evaluator requires matching IDs/capability and evidence age strictly
under five seconds, with no future observation. It verifies the current
snapshot/lease and applied active module, then invokes the reconciled deny
adapter. A prospective allowance is checked again after policy evaluation,
then the current authority is independently reconfirmed outside the state lock.
Before returning allow, verify the same applied generation and both monotonic
cutoffs after that lookup and lock reacquisition. An expired or superseded
decision never authorizes a command; a newer snapshot is not invalidated by
an older lookup. Native denial, absent/stale policy, unresolved references, missing
parent/location, wrong guild, role or member deny, or expired evidence all
deny. A deleted reference deliberately quarantines its affected capability;
surface that condition privately to the owner for configuration cleanup, not
to a member as matching-rule detail. Category targets are not modeled.
No aliases are inferred or enabled; their qualified capability and Media
contract mismatch remains a separate release gate.

The evidence object is a **trusted integration contract, not cryptographic
attestation**. Actual Discord identity resolution, completeness, native
permissions, reference existence and real interaction provenance are not
verified by this pure prototype. Recheck the real current guard and proof
immediately before any irreversible effect. Duplicate execution prevention
and cancellation of already queued work are runtime integration obligations.

The runtime caches immutable validated config, not allow decisions. Each
permit rechecks bounded authorization projection/digest through the adapter;
do not repeat the full Media validator or fetch unrelated state here. Measure
hot-path cost before activation; a future compiled immutable projection may
reduce repeated parsing only if it retains exact revision/catalog binding
and never caches an authorization result.

## Status and workers

`take_acknowledgement()` yields a fresh applied snapshot's exact bounded
Media acknowledgement at most once per application. Sequence is monotonic
within the lease; unissued acknowledgement bytes remain internal. Failed
application, a missing authority proof, supersession or expiry gives no ack.
Delivery is not performed; uncertainty/restart/sequence reconciliation must
be handled by the separately reviewed transport, without blind retries.

`optional_module_ready()` and `current_snapshot()` are additional fresh
readiness/config checks, not user authorization. Optional background handlers
must retain their own native guards, target checks, consent and user-initiated
work reauthorization. A module being active does not authorize a scheduled
actor or allow untrusted settings. Existing fixed Media, owner, federation,
publisher, moderation-sync and appeal worker paths retain their original
independent hard scopes and are not routed into this optional capability gate.

Tests and the synthetic interoperability check validate the pure state
machine only. Before deployment, a reviewed runtime adapter must enforce
these gates for every actual optional command, component and worker entry
point, preserve fixed scopes, and prevent mixed-version execution. Keep V2
off until that integrated behavior is verified.
