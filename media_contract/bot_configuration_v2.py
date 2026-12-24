"""Proposed V2 configuration wire contract; pure validation, not a live endpoint."""

import hashlib
import json
import re

from . import bot_configuration as v1

SCHEMA = 3
LEASE_SECONDS = 90
MAX_REVISION = 2**53 - 1
MAX_DESIRED_BYTES = 64 * 1024
MAX_ENVELOPE_BYTES = MAX_DESIRED_BYTES + 2048
MAX_ACK_BYTES = 8 * 1024
MAX_POLL_BYTES = 2048
MAX_DENIES_PER_KIND = 50
MAX_DENY_RULES = 512
DENY_KINDS = ("roles", "channels", "threads", "members")
NEW_MODULES = ("anilist", "warning_points", "reports", "modmail", "aliases")
RESERVED_MODULES = ("warning_points", "reports", "modmail", "aliases")
MODULE_IDS = (*v1.MODULES, *NEW_MODULES)
SUPPORTED_MODULE_IDS = frozenset(MODULE_IDS) - frozenset(RESERVED_MODULES)
WORKER_IDS = frozenset({"anilist.airing-dispatch"})
SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}", re.ASCII)
INSTANCE = re.compile(r"[0-9a-f]{32}", re.ASCII)
DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)

# The 39 home module commands at bot ca46540; stable IDs are not Discord
# display names. Core Media, federation and optional global installs are fixed.
HOME_COMMANDS = {
    "moderation": (
        "ban",
        "kick",
        "timeout",
        "warn",
        "history",
        "cases",
        "case",
        "case-edit",
        "purge",
        "slowmode",
        "lock",
        "unlock",
    ),
    "utilities": (
        "userinfo",
        "avatar",
        "banner",
        "serverinfo",
        "ping",
        "uptime",
        "timestamp",
        "help",
        "poll",
        "afk",
        "afk-status",
    ),
    "scheduled": ("remind", "schedule", "cancel-schedule"),
    "custom": ("custom-set", "custom", "custom-delete"),
    "bookmarks": ("bookmark-message", "bookmarks", "bookmark-delete"),
    "roles": ("role", "role-panel"),
    "tickets": ("ticket", "ticket-transcript", "ticket-close"),
    "translation": ("translate",),
    "logging": ("report-message",),
    "anilist": ("anime-search", "manga-search", "anime-discover", "manga-discover",
                "anime-season", "anime-next", "anime-follow", "anime-unfollow",
                "anime-list", "anime-premieres"),
}
COMMAND_IDS = frozenset(
    f"{module}.{command}" for module, commands in HOME_COMMANDS.items() for command in commands
)

# Each V1 field has exactly one owner. New module fields are intentionally
# reserved until the matching runtime/content contract has been reviewed.
FIELD_OWNERS = {
    "automod": ("words", "block_links", "spam_limit", "raid_limit"),
    "logging": ("log_channel",),
    "welcome": ("welcome_channel", "farewell_channel", "welcome_text", "farewell_text"),
    "roles": ("auto_role", "self_role", "raid_role"),
    "voice": ("voice_lobby",),
    "tickets": ("ticket_category",),
    "feeds": ("feed_channel", "github_repo", "rss_feed"),
    "anilist": ("airing_dispatch",),
}

REASONS = {
    "disabled": frozenset({"disabled"}),
    "pending": frozenset({"awaiting_apply"}),
    "active": frozenset({"none"}),
    "blocked": frozenset(
        {
            "missing_settings",
            "missing_intent",
            "missing_permission",
            "invalid_target",
            "unavailable_dependency",
            "provider_unavailable",
            "runtime_unavailable",
        }
    ),
    "unsupported": frozenset({"unsupported_module"}),
    "stale": frozenset({"expired_lease", "revision_changed"}),
}


class ContractError(ValueError):
    """Invalid or stale protocol data; safe messages must not echo payloads."""


def _record(value, fields, label):
    if type(value) is not dict or set(value) != set(fields):
        raise ContractError(f"Invalid {label} fields.")


def _int(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContractError(f"Invalid {label}.")
    return value


def _id(value, label, *, empty=False):
    if empty and type(value) is str and value == "":
        return value
    if type(value) is not str or not SNOWFLAKE.fullmatch(value) or int(value) >= 2**64:
        raise ContractError(f"Invalid {label} ID.")
    return value


def _hex(value, pattern, label):
    if type(value) is not str or not pattern.fullmatch(value):
        raise ContractError(f"Invalid {label}.")
    return value


def _schema(value):
    return _int(value, SCHEMA, SCHEMA, "schema")


def _text(value, maximum, label):
    if type(value) is not str or len(value) > maximum:
        raise ContractError(f"Invalid {label}.")
    if any((ord(ch) < 32 and ch not in "\n\r\t") or 0xD800 <= ord(ch) <= 0xDFFF for ch in value):
        raise ContractError(f"Invalid {label}.")
    return value


def _canonical_json(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def _bound(value, limit, label):
    try:
        if len(_canonical_json(value)) > limit:
            raise ContractError(f"{label} is too large.")
    except (TypeError, UnicodeError, RecursionError, OverflowError) as exc:
        raise ContractError(f"Invalid {label}.") from exc


def decode_json(raw, max_bytes):
    """Decode a bounded UTF-8 body; reject duplicate keys and non-JSON numbers."""
    if type(raw) is not bytes or not 0 < len(raw) <= max_bytes:
        raise ContractError("Invalid body size.")

    def pairs(items):
        row = {}
        for key, value in items:
            if key in row:
                raise ContractError("Duplicate JSON field.")
            row[key] = value
        return row

    def constant(_value):
        raise ContractError("Invalid JSON number.")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    except ContractError:
        raise
    except (UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        raise ContractError("Invalid JSON body.") from exc


def defaults():
    legacy = v1.defaults()
    return {
        "schema": SCHEMA,
        "modules": {
            module: {
                "enabled": False,
                "settings": {field: legacy[field] if field in legacy else False for field in FIELD_OWNERS.get(module, ())},
            }
            for module in MODULE_IDS
        },
        "command_denies": {},
    }


def _setting(field, value):
    if field in v1.CHANNELS:
        return _id(value, field, empty=True)
    if field in v1.TEXT:
        value = _text(value, v1.TEXT[field], field)
        if field == "rss_feed" and value and value not in v1.RSS_FEEDS:
            raise ContractError("Choose a supported public RSS feed.")
        if field == "github_repo" and value:
            if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value):
                raise ContractError("Invalid GitHub repository.")
            if value.rsplit("/", 1)[1] in {".", ".."}:
                raise ContractError("Invalid GitHub repository.")
        return value
    if field in {"block_links", "airing_dispatch"}:
        if type(value) is not bool:
            raise ContractError("Invalid link filter.")
        return value
    if field in {"spam_limit", "raid_limit"}:
        return _int(value, 3, 30, field)
    raise ContractError("Unknown setting.")


def _deny_ids(value):
    if type(value) is not list or len(value) > MAX_DENIES_PER_KIND:
        raise ContractError("Invalid deny list.")
    ids = [_id(item, "deny target") for item in value]
    if len(set(ids)) != len(ids):
        raise ContractError("Duplicate deny target.")
    return sorted(ids)


def validate_desired(value):
    """Return a fresh, normalized snapshot; unknown or unsafe input fails closed."""
    _record(value, ("schema", "modules", "command_denies"), "desired configuration")
    _schema(value["schema"])
    _record(value["modules"], MODULE_IDS, "module catalog")
    modules = {}
    for module in MODULE_IDS:
        row = value["modules"][module]
        _record(row, ("enabled", "settings"), "module")
        if type(row["enabled"]) is not bool:
            raise ContractError("Invalid module switch.")
        if module in RESERVED_MODULES and row["enabled"]:
            raise ContractError("Reserved module is not available.")
        fields = FIELD_OWNERS.get(module, ())
        _record(row["settings"], fields, "module settings")
        modules[module] = {
            "enabled": row["enabled"],
            "settings": {field: _setting(field, row["settings"][field]) for field in fields},
        }
    if modules["anilist"]["settings"]["airing_dispatch"] and not modules["anilist"]["enabled"]:
        raise ContractError("Enable AniList before enabling its announcement worker.")
    if modules["automod"]["enabled"] and (
        not modules["logging"]["enabled"] or not modules["logging"]["settings"]["log_channel"]
    ):
        raise ContractError("Enable logging and configure its channel for automod.")
    raw_denies = value["command_denies"]
    if (
        type(raw_denies) is not dict
        or len(raw_denies) > len(COMMAND_IDS)
        or not set(raw_denies) <= COMMAND_IDS
    ):
        raise ContractError("Unknown command deny rule.")
    denies = {}
    total_rules = 0
    for command, rule in raw_denies.items():
        _record(rule, DENY_KINDS, "command deny rule")
        normalized = {kind: _deny_ids(rule[kind]) for kind in DENY_KINDS}
        total_rules += sum(len(ids) for ids in normalized.values())
        if total_rules > MAX_DENY_RULES:
            raise ContractError("Too many command deny targets.")
        if any(normalized.values()):
            denies[command] = normalized
    result = {"schema": SCHEMA, "modules": modules, "command_denies": denies}
    _bound(result, MAX_DESIRED_BYTES, "Configuration")
    return result


def canonical_desired(value):
    return _canonical_json(validate_desired(value))


def desired_digest(value):
    return hashlib.sha256(canonical_desired(value)).hexdigest()


def catalog_digest():
    return hashlib.sha256(
        _canonical_json(
            {
                "schema": SCHEMA,
                "modules": sorted(MODULE_IDS),
                "commands": sorted(COMMAND_IDS),
                "field_owners": {module: sorted(FIELD_OWNERS.get(module, ())) for module in MODULE_IDS},
                "reserved_modules": sorted(RESERVED_MODULES),
                "workers": sorted(WORKER_IDS),
            }
        )
    ).hexdigest()


def from_v1(value):
    """Preserve valid current intent. Unsafe legacy values require owner review."""
    try:
        v1.validate(value)
    except (ValueError, TypeError, KeyError) as exc:
        raise ContractError("Invalid legacy configuration.") from exc
    result = defaults()
    for module in v1.MODULES:
        result["modules"][module]["enabled"] = value["modules"][module]
    for module in v1.MODULES:
        result["modules"][module]["settings"] = {field: value[field] for field in FIELD_OWNERS.get(module, ())}
    return validate_desired(result)


def legacy_preview(value):
    """Offline parity test only. Refuse lossy conversion; never a V2 runtime fallback."""
    value = validate_desired(value)
    if value["command_denies"] or any(value["modules"][key]["enabled"] for key in NEW_MODULES):
        raise ContractError("Cannot project V2 policy to V1.")
    result = v1.defaults()
    for module in v1.MODULES:
        result["modules"][module] = value["modules"][module]["enabled"]
        result.update(value["modules"][module]["settings"])
    return v1.validate(result)


def validate_lease_request(value, *, guild_id):
    """Validate a trusted service's request for an operator-gated lease."""
    _record(value, ("schema", "guild_id", "instance_id", "catalog_digest"), "lease")
    _schema(value["schema"])
    _id(guild_id, "configured guild")
    _id(value["guild_id"], "guild")
    _hex(value["instance_id"], INSTANCE, "instance")
    _hex(value["catalog_digest"], DIGEST, "catalog digest")
    _bound(value, MAX_POLL_BYTES, "Lease request")
    if value["guild_id"] != guild_id or value["catalog_digest"] != catalog_digest():
        raise ContractError("Lease request does not match the configured guild and catalog.")
    return dict(value)


def validate_poll(value, *, guild_id, instance_id, lease_epoch):
    """Check poll shape and its server-side authorized instance context."""
    _record(
        value,
        ("schema", "guild_id", "instance_id", "lease_epoch", "catalog_digest"),
        "poll",
    )
    _schema(value["schema"])
    _id(guild_id, "configured guild")
    _hex(instance_id, INSTANCE, "expected instance")
    _int(lease_epoch, 1, MAX_REVISION, "expected lease epoch")
    _id(value["guild_id"], "guild")
    _hex(value["instance_id"], INSTANCE, "instance")
    _int(value["lease_epoch"], 1, MAX_REVISION, "lease epoch")
    _hex(value["catalog_digest"], DIGEST, "catalog digest")
    _bound(value, MAX_POLL_BYTES, "Poll")
    if (
        value["guild_id"] != guild_id
        or value["instance_id"] != instance_id
        or value["lease_epoch"] != lease_epoch
        or value["catalog_digest"] != catalog_digest()
    ):
        raise ContractError("Poll does not match the active configuration lease.")
    return dict(value)


def envelope(desired, *, guild_id, instance_id, lease_epoch, revision):
    """Build a canonical response from committed server state; no persistence."""
    snapshot = validate_desired(desired)
    return {
        "schema": SCHEMA,
        "guild_id": _id(guild_id, "guild"),
        "instance_id": _hex(instance_id, INSTANCE, "instance"),
        "lease_epoch": _int(lease_epoch, 1, MAX_REVISION, "lease epoch"),
        "revision": _int(revision, 1, MAX_REVISION, "revision"),
        "digest": desired_digest(snapshot),
        "catalog_digest": catalog_digest(),
        "lease_seconds": LEASE_SECONDS,
        "desired": snapshot,
    }


def validate_envelope(
    value, *, guild_id, instance_id, lease_epoch, min_revision=1, previous_digest=None
):
    """Consumer validates context and content before atomically accepting a snapshot."""
    _record(
        value,
        (
            "schema",
            "guild_id",
            "instance_id",
            "lease_epoch",
            "revision",
            "digest",
            "catalog_digest",
            "lease_seconds",
            "desired",
        ),
        "envelope",
    )
    _schema(value["schema"])
    _int(min_revision, 1, MAX_REVISION, "minimum revision")
    _int(value["lease_seconds"], LEASE_SECONDS, LEASE_SECONDS, "lease duration")
    revision = _int(value["revision"], min_revision, MAX_REVISION, "revision")
    expected = envelope(
        value["desired"],
        guild_id=guild_id,
        instance_id=instance_id,
        lease_epoch=lease_epoch,
        revision=revision,
    )
    # bool/int aliasing must not allow wrong wire types through equality.
    _id(value["guild_id"], "guild")
    _hex(value["instance_id"], INSTANCE, "instance")
    _int(value["lease_epoch"], 1, MAX_REVISION, "lease epoch")
    _hex(value["digest"], DIGEST, "digest")
    _hex(value["catalog_digest"], DIGEST, "catalog digest")
    if any(value[key] != expected[key] for key in expected if key != "desired"):
        raise ContractError("Envelope does not match the active configuration lease.")
    if previous_digest is not None:
        _hex(previous_digest, DIGEST, "previous digest")
        if revision == min_revision and previous_digest != expected["digest"]:
            raise ContractError("Configuration revision has conflicting contents.")
    _bound(expected, MAX_ENVELOPE_BYTES, "Envelope")
    return expected


def _supported(value, allowed, label):
    if type(value) is not list or len(value) > len(allowed):
        raise ContractError(f"Invalid supported {label} catalog.")
    if any(type(item) is not str or item not in allowed for item in value):
        raise ContractError(f"Unknown or reserved supported {label}.")
    if value != sorted(set(value)):
        raise ContractError(f"Supported {label} catalog must be sorted and unique.")
    return list(value)


def supported_modules(value):
    """Exact canonical nonreserved capability declaration, distinct from readiness."""
    return _supported(value, SUPPORTED_MODULE_IDS, "module")


def supported_capabilities(modules, commands, workers):
    modules = supported_modules(modules)
    commands = _supported(commands, COMMAND_IDS, "command")
    workers = _supported(workers, WORKER_IDS, "worker")
    if any(item.split(".", 1)[0] not in modules for item in (*commands, *workers)):
        raise ContractError("Supported capability lacks its associated module.")
    return modules, commands, workers


def validate_authority(value, *, expected):
    """Verify a metadata-only current-envelope authority request."""
    keys = ("schema", "guild_id", "instance_id", "lease_epoch", "catalog_digest", "revision", "digest")
    _record(value, keys, "authority request")
    expected = validate_envelope(expected, guild_id=expected["guild_id"], instance_id=expected["instance_id"], lease_epoch=expected["lease_epoch"])
    _schema(value["schema"])
    _id(value["guild_id"], "guild")
    _hex(value["instance_id"], INSTANCE, "instance")
    _int(value["lease_epoch"], 1, MAX_REVISION, "lease epoch")
    _int(value["revision"], 1, MAX_REVISION, "revision")
    _hex(value["catalog_digest"], DIGEST, "catalog digest")
    _hex(value["digest"], DIGEST, "digest")
    if any(value[key] != expected[key] for key in keys):
        raise ContractError("Authority request does not match the current configuration.")
    _bound(value, MAX_POLL_BYTES, "Authority request")
    return dict(value)


def validate_ack(value, *, expected, last_sequence, lease_current):
    """Pure acknowledgement gate; caller must atomically fence and persist status only."""
    _record(
        value,
        (
            "schema",
            "guild_id",
            "instance_id",
            "lease_epoch",
            "revision",
            "digest",
            "catalog_digest",
            "sequence",
            "supported_modules",
            "supported_commands",
            "supported_workers",
            "modules",
        ),
        "acknowledgement",
    )
    if lease_current is not True:
        raise ContractError("Configuration lease expired.")
    _int(last_sequence, 0, MAX_REVISION, "last sequence")
    # Validate committed envelope too, never trust a caller's stale/malformed snapshot.
    _record(
        expected,
        (
            "schema",
            "guild_id",
            "instance_id",
            "lease_epoch",
            "revision",
            "digest",
            "catalog_digest",
            "lease_seconds",
            "desired",
        ),
        "expected envelope",
    )
    expected = validate_envelope(
        expected,
        guild_id=expected["guild_id"],
        instance_id=expected["instance_id"],
        lease_epoch=expected["lease_epoch"],
    )
    _schema(value["schema"])
    _id(value["guild_id"], "guild")
    _hex(value["instance_id"], INSTANCE, "instance")
    _int(value["lease_epoch"], 1, MAX_REVISION, "lease epoch")
    _int(value["revision"], 1, MAX_REVISION, "revision")
    _hex(value["digest"], DIGEST, "digest")
    _hex(value["catalog_digest"], DIGEST, "catalog digest")
    _int(value["sequence"], 1, MAX_REVISION, "sequence")
    if value["sequence"] <= last_sequence:
        raise ContractError("Stale acknowledgement sequence.")
    for field in (
        "guild_id",
        "instance_id",
        "lease_epoch",
        "revision",
        "digest",
        "catalog_digest",
    ):
        if value[field] != expected[field]:
            raise ContractError("Acknowledgement does not match the committed configuration.")
    supported, commands, workers = supported_capabilities(
        value["supported_modules"], value["supported_commands"], value["supported_workers"]
    )
    _record(value["modules"], MODULE_IDS, "module acknowledgement")
    modules = {}
    for module in MODULE_IDS:
        row = value["modules"][module]
        _record(row, ("state", "reason"), "module status")
        state, reason = row["state"], row["reason"]
        if (
            type(state) is not str
            or type(reason) is not str
            or reason not in REASONS.get(state, ())
        ):
            raise ContractError("Invalid module status.")
        enabled = expected["desired"]["modules"][module]["enabled"]
        if (not enabled and state != "disabled") or (enabled and state == "disabled"):
            raise ContractError("Status contradicts desired module state.")
        if module not in supported and state == "active":
            raise ContractError("Unsupported module cannot report active.")
        modules[module] = {"state": state, "reason": reason}
    ack = {key: value[key] for key in value if key != "modules"}
    ack["modules"] = modules
    ack["supported_modules"] = supported
    ack["supported_commands"] = commands
    ack["supported_workers"] = workers
    _bound(ack, MAX_ACK_BYTES, "Acknowledgement")
    return ack
