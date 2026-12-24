"""Explicit built-in feature allowlist and registration ownership."""

import os
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Callable

from configuration import MODULES

from . import (
    bookmarks,
    custom,
    moderation,
    roles,
    scheduled,
    server_logs,
    tickets,
    translation,
    utilities,
)
from .core import ModuleStatus, RegisteredCommand, Registrar, configuration_state

if TYPE_CHECKING:
    from modules import Modules

Register = Callable[["Modules", Registrar], None]


@dataclass(frozen=True)
class Feature:
    module_id: str
    register: Register | None = None
    facade_hooks: tuple[str, ...] = ()
    allows_user_install: bool = False


# Registration order retains the original home command sequence. Hook-only
# features own no commands in phase 1; the facade still runs their existing
# event handlers/tasks. Independent Media/federation bridge paths stay separate.
FEATURES = MappingProxyType(
    {
        "moderation": Feature("moderation", moderation.register, ("apply_case",)),
        "utilities": Feature("utilities", utilities.register, allows_user_install=True),
        "scheduled": Feature("scheduled", scheduled.register, ("dispatch",)),
        "custom": Feature("custom", custom.register),
        "bookmarks": Feature("bookmarks", bookmarks.register, allows_user_install=True),
        "roles": Feature(
            "roles", roles.register, ("role_view", "toggle_role", "member_join")
        ),
        "tickets": Feature("tickets", tickets.register, ("open_ticket",)),
        "translation": Feature("translation", translation.register, ("translate",)),
        "logging": Feature("logging", server_logs.register, ("log",)),
        "automod": Feature("automod", facade_hooks=("member_join", "message")),
        "welcome": Feature("welcome", facade_hooks=("member_join", "member_remove")),
        "voice": Feature("voice", facade_hooks=("voice", "dispatch")),
        "feeds": Feature("feeds", facade_hooks=("feeds",)),
    }
)

if set(FEATURES) != set(MODULES):
    raise RuntimeError(
        "Built-in feature registry must match the configuration module IDs."
    )


def install_features(runtime: "Modules") -> tuple[RegisteredCommand, ...]:
    records: list[RegisteredCommand] = []
    user_install = (getattr(runtime.bot, "config_mode", "v1") == "v1"
                    and os.getenv("EVANESCENT_USER_INSTALL") == "1")
    for feature in FEATURES.values():
        if feature.register is not None:
            registrar = Registrar(
                runtime,
                feature.module_id,
                records,
                user_install=user_install and feature.allows_user_install,
            )
            feature.register(runtime, registrar)
    return tuple(records)


def module_enabled(module_id, config, last_refresh, *, invalid: bool = False) -> bool:
    if not isinstance(module_id, str) or module_id not in FEATURES:
        return False
    state, switches = configuration_state(config, last_refresh, invalid=invalid)
    return state == "fresh" and switches is not None and switches[module_id] is True


def module_catalog(
    config, last_refresh, *, invalid: bool = False
) -> tuple[ModuleStatus, ...]:
    state, switches = configuration_state(config, last_refresh, invalid=invalid)
    rows = []
    for module_id, label in MODULES.items():
        configured = switches[module_id] if switches is not None else None
        status = (
            ("available" if configured else "disabled") if state == "fresh" else state
        )
        rows.append(ModuleStatus(module_id, label, configured, status))
    return tuple(rows)
