"""Shared, narrow registration and read-only catalog primitives."""

import math
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

import discord

from configuration import validate

if TYPE_CHECKING:
    from modules import Modules


@dataclass(frozen=True)
class RegisteredCommand:
    """Ownership recorded from the actual command returned by the Discord tree."""

    module_id: str
    scope: str
    name: str
    command_type: int
    public_success: bool


class Registrar:
    """Register built-ins on the existing tree without changing picker policy."""

    def __init__(
        self,
        runtime: "Modules",
        module_id: str,
        records: list[RegisteredCommand],
        *,
        user_install: bool = False,
    ):
        self.runtime = runtime
        self.module_id = module_id
        self.records = records
        self.user_install = user_install

    def _record(self, decorator, scope: str, public_success: bool):
        def apply(callback):
            command = decorator(callback)
            kind = getattr(command, "type", discord.AppCommandType.chat_input)
            self.records.append(
                RegisteredCommand(
                    self.module_id,
                    scope,
                    command.name,
                    kind.value,
                    public_success,
                )
            )
            return command

        return apply

    def command(self, name: str, description: str, *, public_success: bool = False):
        decorator = self.runtime.bot.tree.command(
            name=name,
            description=description,
            guild=self.runtime.bot.guild,
        )
        return self._record(decorator, "home", public_success)

    def context_menu(self, *, name: str):
        decorator = self.runtime.bot.tree.context_menu(
            name=name,
            guild=self.runtime.bot.guild,
        )
        return self._record(decorator, "home", False)

    def user_command(self, *, name: str, description: str):
        if not self.user_install:
            raise RuntimeError(
                "Global user-install commands are not enabled for this feature."
            )
        decorator = self.runtime.bot.tree.command(name=name, description=description)
        return self._record(decorator, "global", False)

    def user_context_menu(self, *, name: str):
        if not self.user_install:
            raise RuntimeError(
                "Global user-install commands are not enabled for this feature."
            )
        return self._record(
            self.runtime.bot.tree.context_menu(name=name), "global", False
        )


@dataclass(frozen=True)
class ModuleStatus:
    module_id: str
    label: str
    configured: bool | None
    status: str

    @property
    def available(self) -> bool:
        return self.status == "available"

    @property
    def configured_label(self) -> str:
        if self.configured is None:
            return "not loaded"
        state = "on" if self.configured else "off"
        if self.status in {"stale", "unavailable"}:
            return f"last known {state}"
        return f"configured {state}"


CONFIG_TTL_SECONDS = 90


def configuration_state(
    config, last_refresh, *, invalid: bool = False
) -> tuple[str, dict[str, bool] | None]:
    """Validate as a whole before allowing any feature to run.

    'Fresh' means a valid recent config, not a check of Discord permissions,
    channels, roles, provider availability, or external integration health.
    """
    try:
        switches = validate(config)["modules"]
    except (ValueError, TypeError, RecursionError):
        return "unavailable", None

    if type(last_refresh) not in {int, float} or last_refresh <= 0:
        return "unavailable", None
    try:
        age = time.monotonic() - last_refresh
    except OverflowError:
        return "unavailable", None
    if not math.isfinite(age) or age < 0:
        return "unavailable", None
    if invalid:
        return "unavailable", switches
    if age >= CONFIG_TTL_SECONDS:
        return "stale", switches
    return "fresh", switches
