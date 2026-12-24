"""Track actual discord.py V2 ingress tasks until shared state is safe to close.

The pinned SDK schedules application command invocations separately from Client
on_* events. V2 uses this narrow tree subclass so both paths are tracked. V1
continues to use the unmodified SDK CommandTree.
"""

import asyncio
import logging

import discord
from discord import app_commands

LOG = logging.getLogger(__name__)


async def cleanup_pending_response(interaction):
    """Best-effort cleanup of only our transient private checking response."""
    extras = getattr(interaction, "extras", None)
    if not isinstance(extras, dict) or not extras.pop("evanescent_v2_pending", False):
        return
    try:
        async with asyncio.timeout(3):
            await interaction.delete_original_response()
    except (discord.HTTPException, TimeoutError, OSError):
        LOG.warning("V2 temporary response cleanup unavailable.")


class V2CommandTree(app_commands.CommandTree):
    """Track the pinned SDK invocation task; retain all native dispatch checks."""

    async def _call(self, interaction):
        # SDK _from_interaction schedules this coroutine, which might only
        # start after shutdown has begun. Never admit a late queued command.
        if self.client._v2_closed:
            return
        self.client.track_v2_ingress(asyncio.current_task())
        try:
            await super()._call(interaction)
        finally:
            await cleanup_pending_response(interaction)

    async def _dispatch_error(self, interaction, error):
        # SDK invokes this separate path when _call raises AppCommandError.
        if self.client._v2_closed:
            return
        self.client.track_v2_ingress(asyncio.current_task())
        try:
            await super()._dispatch_error(interaction, error)
        finally:
            await cleanup_pending_response(interaction)
