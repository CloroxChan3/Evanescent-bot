"""Pure, deny-only V2 policy decisions; no Discord or Media operations."""
from dataclasses import dataclass
import re

POLICY_VERSION = 2
CATALOG_VERSION = 1
MAX_CAPABILITIES = 256
MAX_RULES = 512
MAX_ALIASES = 64
MAX_ROLES = 250
MAX_REVISION = 2**63 - 1
TARGET_KINDS = frozenset({"role", "member", "channel", "thread"})
ALIAS_CAPABILITY = "alias-run"
ALIAS_TARGETS = frozenset({"ping", "uptime"})
_CAPABILITY_NAME = re.compile(r"[a-z][a-z0-9]*(?:[-.][a-z0-9]+)*", re.ASCII)
_ALIAS_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", re.ASCII)
_SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}", re.ASCII)


class PolicyError(ValueError):
    """Invalid documents must not be treated as empty policy."""


def _snowflake(value):
    return (type(value) is str and _SNOWFLAKE.fullmatch(value) is not None
            and int(value) < 2**64)


def _revision(value):
    return type(value) is int and 1 <= value <= MAX_REVISION


def _capability_name(value):
    return (type(value) is str and len(value) <= 64
            and _CAPABILITY_NAME.fullmatch(value) is not None)


def _exact_fields(value, fields):
    return type(value) is dict and set(value) == fields


@dataclass(frozen=True)
class CapabilityCatalog:
    """Trusted runtime registry IDs, never supplied by a policy or an actor."""

    ids: frozenset[str]
    version: int = CATALOG_VERSION

    def __post_init__(self):
        if (not _revision(self.version) or type(self.ids) is not frozenset
                or not 1 <= len(self.ids) <= MAX_CAPABILITIES
                or not all(_capability_name(name) for name in self.ids)):
            raise PolicyError("Invalid capability catalog.")


@dataclass(frozen=True)
class TargetReference:
    kind: str
    id: str


def _target_valid(target):
    return (type(target) is TargetReference and type(target.kind) is str
            and target.kind in TARGET_KINDS and _snowflake(target.id))


@dataclass(frozen=True)
class DenyRule:
    capability: str
    target: TargetReference


@dataclass(frozen=True)
class AliasSpec:
    name: str
    target: str


@dataclass(frozen=True)
class PolicySnapshot:
    revision: int
    guild_id: str
    catalog_version: int
    rules: tuple[DenyRule, ...]
    aliases: tuple[AliasSpec, ...]


def parse_policy(document, catalog):
    """Parse the exact V2 document; legacy V1 must use a separate payload."""
    if type(catalog) is not CapabilityCatalog:
        raise PolicyError("Missing capability catalog.")
    if not _exact_fields(document, {"version", "revision", "guild_id", "catalog_version", "rules", "aliases"}):
        raise PolicyError("Invalid policy fields.")
    if (type(document["version"]) is not int or document["version"] != POLICY_VERSION
            or not _revision(document["revision"]) or not _snowflake(document["guild_id"])
            or not _revision(document["catalog_version"])
            or document["catalog_version"] != catalog.version):
        raise PolicyError("Invalid policy version or identity.")
    rules, aliases = document["rules"], document["aliases"]
    if (type(rules) is not list or len(rules) > MAX_RULES
            or type(aliases) is not list or len(aliases) > MAX_ALIASES):
        raise PolicyError("Policy collections are invalid or too large.")

    parsed_rules = []
    seen_rules = set()
    for row in rules:
        if not _exact_fields(row, {"capability", "target"}):
            raise PolicyError("Invalid deny rule fields.")
        capability, target = row["capability"], row["target"]
        if (not _capability_name(capability) or capability not in catalog.ids
                or not _exact_fields(target, {"kind", "id"})):
            raise PolicyError("Unknown capability or target.")
        reference = TargetReference(target["kind"], target["id"])
        rule = DenyRule(capability, reference)
        if not _target_valid(reference) or rule in seen_rules:
            raise PolicyError("Invalid or duplicate deny rule.")
        seen_rules.add(rule)
        parsed_rules.append(rule)

    parsed_aliases = []
    seen_names = set()
    for row in aliases:
        if not _exact_fields(row, {"name", "target"}):
            raise PolicyError("Invalid alias fields.")
        name, target = row["name"], row["target"]
        if (type(name) is not str or not 1 <= len(name) <= 32
                or _ALIAS_NAME.fullmatch(name) is None or name in catalog.ids
                or name.startswith("alias-") or name == "alias" or name in ALIAS_TARGETS
                or name in seen_names):
            raise PolicyError("Invalid or duplicate alias name.")
        if (not _capability_name(target) or target not in ALIAS_TARGETS
                or target not in catalog.ids or ALIAS_CAPABILITY not in catalog.ids):
            raise PolicyError("Alias is not an allowlisted read-only capability.")
        seen_names.add(name)
        parsed_aliases.append(AliasSpec(name, target))

    return PolicySnapshot(document["revision"], document["guild_id"], catalog.version,
                          tuple(parsed_rules), tuple(parsed_aliases))


@dataclass(frozen=True)
class ActorContext:
    """Authoritative complete identity and location, supplied by the adapter.

    The role set includes the guild's default role (its ID equals guild_id).
    A thread includes its verified parent channel. Missing evidence is not a
    wildcard. The adapter must never manufacture this object from user input.
    """

    guild_id: str
    member_id: str
    role_ids: frozenset[str]
    channel_id: str
    channel_kind: str
    parent_channel_id: str | None
    revision: int
    verified: bool


@dataclass(frozen=True)
class ResolvedTargets:
    """Guild-validated references at the current authoritative revision.

    Only live, same-guild IDs of the declared kind belong here. Deleted or
    unresolved references are omitted, never considered automatically valid.
    """

    guild_id: str
    revision: int
    references: frozenset[TargetReference]
    verified: bool


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class AliasDecision:
    allowed: bool
    reason: str
    target: str | None = None


def _context_valid(context, home_guild_id, revision):
    if (type(context) is not ActorContext or context.verified is not True
            or not _snowflake(context.guild_id) or context.guild_id != home_guild_id
            or not _revision(context.revision) or context.revision != revision
            or not _snowflake(context.member_id) or not _snowflake(context.channel_id)
            or type(context.role_ids) is not frozenset
            or not 1 <= len(context.role_ids) <= MAX_ROLES
            or not all(_snowflake(role) for role in context.role_ids)
            or home_guild_id not in context.role_ids or type(context.channel_kind) is not str):
        return False
    if context.channel_kind == "channel":
        return context.parent_channel_id is None
    return (context.channel_kind == "thread" and _snowflake(context.parent_channel_id)
            and context.parent_channel_id != context.channel_id)


def _references_valid(resolved, home_guild_id, revision):
    return (type(resolved) is ResolvedTargets and resolved.verified is True
            and _snowflake(resolved.guild_id) and resolved.guild_id == home_guild_id
            and _revision(resolved.revision) and resolved.revision == revision
            and type(resolved.references) is frozenset
            and len(resolved.references) <= MAX_RULES
            and all(_target_valid(target) for target in resolved.references))


def _matches(target, context):
    if target.kind == "member":
        return target.id == context.member_id
    if target.kind == "role":
        return target.id in context.role_ids
    if target.kind == "channel":
        return target.id == (context.parent_channel_id if context.channel_kind == "thread"
                             else context.channel_id)
    return context.channel_kind == "thread" and target.id == context.channel_id


def _resolve_document(document, catalog, home_guild_id, current_revision):
    if not _snowflake(home_guild_id) or not _revision(current_revision):
        raise PolicyError("Missing current policy identity.")
    snapshot = parse_policy(document, catalog)
    if snapshot.guild_id != home_guild_id or snapshot.revision != current_revision:
        raise PolicyError("Policy is stale or belongs to another guild.")
    return snapshot


def _evaluate_snapshot(capability, snapshot, catalog, home_guild_id, current_revision,
                       context, resolved):
    if not _capability_name(capability) or capability not in catalog.ids:
        return Decision(False, "capability-unavailable")
    if not _context_valid(context, home_guild_id, current_revision):
        return Decision(False, "identity-unavailable")
    if not _references_valid(resolved, home_guild_id, current_revision):
        return Decision(False, "references-unavailable")
    relevant = tuple(rule for rule in snapshot.rules if rule.capability == capability)
    if any(rule.target not in resolved.references for rule in relevant):
        return Decision(False, "references-unavailable")
    if any(_matches(rule.target, context) for rule in relevant):
        return Decision(False, "policy-denied")
    return Decision(True, "no-deny-match")


def evaluate(capability, *, hard_allowed, document, catalog, home_guild_id,
             current_revision, context, resolved):
    """Never grant a command that the existing native/service guard denied.

    current_revision is the independently confirmed revision, not a value
    copied from the cached document. No owner override or allow rules exist.
    """
    if hard_allowed is not True:
        return Decision(False, "upstream-denied")
    try:
        snapshot = _resolve_document(document, catalog, home_guild_id, current_revision)
    except PolicyError:
        return Decision(False, "policy-unavailable")
    return _evaluate_snapshot(capability, snapshot, catalog, home_guild_id,
                              current_revision, context, resolved)


def evaluate_alias(name, *, alias_hard_allowed, target_hard_allowed, target_capability,
                   document, catalog,
                   home_guild_id, current_revision, context, resolved):
    """Validate dispatch intent only; do not execute or call any command."""
    if alias_hard_allowed is not True or target_hard_allowed is not True:
        return AliasDecision(False, "upstream-denied")
    try:
        snapshot = _resolve_document(document, catalog, home_guild_id, current_revision)
    except PolicyError:
        return AliasDecision(False, "policy-unavailable")
    if type(name) is not str or not 1 <= len(name) <= 32:
        return AliasDecision(False, "alias-unavailable")
    spec = next((alias for alias in snapshot.aliases if alias.name == name), None)
    if (spec is None or not _capability_name(target_capability)
            or spec.target != target_capability):
        return AliasDecision(False, "alias-unavailable")
    for capability in (ALIAS_CAPABILITY, spec.target):
        decision = _evaluate_snapshot(capability, snapshot, catalog, home_guild_id,
                                      current_revision, context, resolved)
        if not decision.allowed:
            return AliasDecision(False, decision.reason)
    return AliasDecision(True, "no-deny-match", spec.target)
