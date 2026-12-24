"""Run the Evanescent Discord bridge in a single configured server."""

import asyncio
from contextlib import AsyncExitStack
import logging
import os
import re
from urllib.parse import urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks

from federation import AlertError, Federation, targets_from_env
from modules import Modules
from replies import send_reply

LOG = logging.getLogger("evanescent.discord")
NO_MENTIONS = discord.AllowedMentions.none()
SECRET = re.compile(r"[A-Za-z0-9_-]{43}")
SNOWFLAKE = re.compile(r"[1-9][0-9]{16,19}")
OWNER_ACTIONS = frozenset({"host", "owner-request", "owner-confirm", "channel"})
MEMBER_ACTIONS = frozenset({"link", "storage"})


class BridgeError(Exception):
    pass


class Bridge:
    def __init__(self, session, origin, guild, member_key, publisher_key, owner_key=""):
        self.session = session
        self.origin = origin
        self.guild = str(guild)
        self.keys = {"member": member_key, "publisher": publisher_key, "owner": owner_key}

    async def call(self, scope, action, **data):
        key = self.keys.get(scope, "")
        if not key or not SECRET.fullmatch(key) or any(
            other != scope and key == other_key for other, other_key in self.keys.items()
        ):
            raise BridgeError("This Media service scope is not configured with a distinct key.")
        if scope == "member" and action not in MEMBER_ACTIONS:
            raise BridgeError("Owner actions require the separate owner service.")
        if scope == "owner" and action not in OWNER_ACTIONS:
            raise BridgeError("This is not an owner service action.")
        try:
            async with self.session.post(
                f"{self.origin}/api/discord/v1/{scope}/{action}/",
                json={"guild_id": self.guild, **data},
                headers={"Authorization": f"Bearer {key}"},
                allow_redirects=False,
            ) as response:
                if response.status == 429:
                    wait = response.headers.get("Retry-After", "")
                    if re.fullmatch(r"[0-9]{1,4}", wait) and 1 <= int(wait) <= 3600:
                        raise BridgeError(f"Media is rate-limited. Try again in {int(wait)} seconds.")
                    raise BridgeError("Media is rate-limited. Try again later.")
                if response.status not in {200, 400, 403, 404, 409}:
                    raise BridgeError("Media couldn't complete the request.")
                if response.content_type != "application/json":
                    raise BridgeError("The Discord bridge isn't available.")
                value = await response.json()
                if not isinstance(value, dict):
                    raise BridgeError("Media returned an invalid response.")
                if response.status != 200:
                    message = value.get("error")
                    raise BridgeError(
                        message
                        if isinstance(message, str)
                        else "Media couldn't complete the request."
                    )
                return value
        except (ValueError, RecursionError):
            raise BridgeError("Media returned an invalid response.") from None
        except (aiohttp.ClientError, TimeoutError):
            raise BridgeError("The Discord bridge couldn't reach Media.") from None

    async def member(self, action, interaction, **data):
        if interaction.guild_id != int(self.guild):
            raise BridgeError("Use this command in the configured server.")
        if action not in MEMBER_ACTIONS:
            raise BridgeError("Owner actions require the separate owner service.")
        return await self.call("member", action, user_id=str(interaction.user.id), **data)

    async def owner(self, action, interaction, **data):
        if interaction.guild_id != int(self.guild):
            raise BridgeError("Use this command in the configured server.")
        if action not in OWNER_ACTIONS:
            raise BridgeError("This is not an owner service action.")
        if not self.keys["owner"]:
            raise BridgeError("Media owner commands are not configured.")
        return await self.call("owner", action, user_id=str(interaction.user.id), **data)


def gigabytes(size):
    return f"{size / 1_000_000_000:.3f} GB"


def allowed_channel(channel, guild, member):
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild or member is None:
        return False
    rights = channel.permissions_for(member)
    return rights.view_channel and rights.send_messages and rights.embed_links


class EvanescentBot(discord.Client):
    def __init__(self, bridge, guild_id, state_path=None, *, alert_targets=frozenset(),
                 owner_discord_id=None, config_mode="v1", v2_factory=None):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.voice_states = True
        intents.members = os.getenv("EVANESCENT_MEMBER_INTENT") == "1"
        intents.message_content = os.getenv("EVANESCENT_MESSAGE_INTENT") == "1"
        super().__init__(intents=intents, allowed_mentions=NO_MENTIONS)
        if config_mode not in {"v1", "v2"} or (config_mode == "v2" and (not state_path or not callable(v2_factory))):
            raise ValueError("Explicit V2 mode requires a configured state and consumer.")
        self.config_mode = config_mode
        self.v2_consumer = None
        self._v2_closed = False
        self._v2_ingress = set()
        self.bridge = bridge
        self.guild_id = guild_id
        raw_owner = os.getenv("EVANESCENT_DISCORD_OWNER_ID", "") if owner_discord_id is None else str(owner_discord_id)
        if raw_owner and (not SNOWFLAKE.fullmatch(raw_owner) or int(raw_owner) >= 2**64):
            raise ValueError("Set EVANESCENT_DISCORD_OWNER_ID to a valid Discord user ID.")
        self.owner_discord_id = int(raw_owner) if raw_owner else None
        self.guild = discord.Object(id=guild_id)
        if self.config_mode == "v2":
            from v2_ingress import V2CommandTree
            self.tree = V2CommandTree(self)
        else:
            self.tree = app_commands.CommandTree(self)

        @self.tree.error
        async def command_error(interaction, error):
            LOG.warning("Discord command failed: %s", type(error).__name__)
            reply = (self.modules.send if self.config_mode == "v2" and self.modules is not None
                     else send_reply)
            await reply(
                interaction, "The command could not be completed. Check bot permissions.",
                title="Could not complete command", warning=True,
            )

        self.register_commands()
        self.modules = Modules(self, state_path) if state_path else None
        if self.config_mode == "v2":
            self.v2_consumer = v2_factory(self)

        if alert_targets and not self.modules:
            raise ValueError("Moderation state is required for federation.")
        self.federation = (Federation(self, self.modules.cases, alert_targets)
                           if alert_targets else None)

    def track_v2_ingress(self, task):
        if task is not None and task not in self._v2_ingress:
            self._v2_ingress.add(task)
            task.add_done_callback(self._v2_ingress.discard)

    def dispatch(self, event, /, *args, **kwargs):
        if getattr(self, "config_mode", "v1") == "v2" and self._v2_closed:
            return
        return super().dispatch(event, *args, **kwargs)

    def _schedule_event(self, coro, event_name, *args, **kwargs):
        task = super()._schedule_event(coro, event_name, *args, **kwargs)
        if self.config_mode == "v2":
            self.track_v2_ingress(task)
        return task

    async def setup_hook(self):
        if self.config_mode == "v2":
            try:
                await self.v2_consumer.initialize()
                await self._setup_runtime()
            except BaseException:
                await self.v2_consumer.close()
                raise
        else:
            await self._setup_runtime()

    async def on_ready(self):
        if self.v2_consumer is not None:
            await self.v2_consumer.gateway_ready()

    async def _setup_runtime(self):
        await self.tree.sync(guild=self.guild)
        if self.modules:
            await self.tree.sync()  # Clear old global commands if user installs are disabled.
        if self.federation:
            for target in sorted(self.federation.targets):
                await self.tree.sync(guild=discord.Object(id=target))
        self.announce.start()
        if self.modules:
            if self.config_mode == "v1":
                self.add_view(self.modules.role_view())
                self.modules.refresh.start()
                self.modules.dispatch.start()
                self.modules.feeds.start()
            else:
                await self.v2_consumer.start()
            if self.modules.appeals:
                self.modules.check_appeals.start()
            if self.modules.moderation_sync:
                self.modules.sync_moderation.start()

    def is_home_owner(self, interaction):
        actor = getattr(interaction, "user", None)
        return (self.owner_discord_id is not None
                and interaction.guild_id == self.guild_id
                and getattr(actor, "id", None) == self.owner_discord_id)

    async def refuse_owner(self, interaction):
        await send_reply(interaction, "Only the configured owner can use this command.", warning=True)

    def register_commands(self):
        async def reply(interaction, action, formatter, **data):
            if action in OWNER_ACTIONS and not self.is_home_owner(interaction):
                await self.refuse_owner(interaction)
                return
            await interaction.response.defer(ephemeral=True)
            try:
                invoke = self.bridge.owner if action in OWNER_ACTIONS else self.bridge.member
                result = formatter(await invoke(action, interaction, **data))
            except BridgeError as exc:
                await send_reply(interaction, str(exc), warning=True)
            except (KeyError, ValueError, TypeError):
                await send_reply(interaction, "Media returned an invalid response.", warning=True)
            else:
                await send_reply(interaction, result)

        @self.tree.command(
            guild=self.guild, name="link", description="Link your Evanescent Media account"
        )
        @app_commands.default_permissions()
        async def link(interaction: discord.Interaction, code: str):
            await reply(interaction, "link", lambda _: "Discord linked.", code=code.strip())

        @self.tree.command(
            guild=self.guild, name="storage", description="Privately check your storage"
        )
        @app_commands.default_permissions()
        async def storage(interaction: discord.Interaction):
            await reply(
                interaction,
                "storage",
                lambda row: (
                    f"**Used** · {gigabytes(row['used_bytes'])} of {gigabytes(row['limit_bytes'])}\n"
                    f"**Available** · {gigabytes(row['free_bytes'])}"
                ),
            )

        @self.tree.command(
            guild=self.guild, name="host-storage", description="Owner-only storage overview"
        )
        @app_commands.default_permissions()
        async def host(interaction: discord.Interaction):
            def overview(result):
                lines = [
                    f"Total: {gigabytes(result['used_bytes'])} / {gigabytes(result['limit_bytes'])}. "
                    f"Pending invites: {result['pending_invites']}."
                ]
                for row in result["members"]:
                    label = discord.utils.escape_markdown(row["handle"])
                    lines.append(
                        f"{label} (ID {row['id']}): {gigabytes(row['used_bytes'])} / "
                        f"{gigabytes(row['limit_bytes'])}"
                        + (
                            " · deletion scheduled"
                            if row.get("delete_after")
                            else " · suspended"
                            if not row.get("active", True)
                            else ""
                        )
                    )
                return "\n".join(lines)

            await reply(interaction, "host", overview)

        def pending(result):
            return f"{result['description']} Check your Media email, then enter the code with /host-confirm."

        @self.tree.command(
            guild=self.guild, name="host-invite", description="Request a Media invite"
        )
        @app_commands.default_permissions()
        async def invite(interaction: discord.Interaction, email: str):
            await reply(
                interaction, "owner-request", pending, operation="invite", email=email.strip()
            )

        @self.tree.command(
            guild=self.guild, name="host-account", description="Request a Media member action"
        )
        @app_commands.choices(
            operation=[
                app_commands.Choice(name="Suspend usage", value="suspend"),
                app_commands.Choice(name="Restore access", value="restore"),
                app_commands.Choice(name="Delete with 30-day recovery", value="delete"),
            ]
        )
        @app_commands.default_permissions()
        async def account(
            interaction: discord.Interaction, member_id: int, operation: app_commands.Choice[str]
        ):
            await reply(
                interaction,
                "owner-request",
                pending,
                operation=operation.value,
                member_id=member_id,
            )

        @self.tree.command(
            guild=self.guild,
            name="host-confirm",
            description="Approve your pending action with the email code",
        )
        @app_commands.default_permissions()
        async def confirm(interaction: discord.Interaction, code: str):
            def completed(result):
                action = result["operation"]
                if action == "invite":
                    return f"Invite ready. It expires in 48 hours: `{result['invite_url']}`"
                if action == "delete":
                    date = result["delete_after"].split("T", 1)[0]
                    return f"Account and share links are off. Files are eligible for removal on {date} UTC."
                if action == "suspend":
                    return "Account suspended. Existing upload keys were revoked."
                return (
                    "Account restored. Revoked keys stay off. Links disabled by deletion stay off."
                )

            await reply(interaction, "owner-confirm", completed, code=code.strip())

        @self.tree.command(
            guild=self.guild, name="blog-channel", description="Set the blog announcement channel"
        )
        @app_commands.default_permissions()
        async def channel(interaction: discord.Interaction, destination: discord.TextChannel):
            if not self.is_home_owner(interaction):
                await self.refuse_owner(interaction)
                return
            actor = interaction.user
            if (
                not isinstance(actor, discord.Member)
                or not actor.guild_permissions.manage_guild
                or not allowed_channel(destination, self.guild_id, destination.guild.me)
            ):
                await send_reply(
                    interaction,
                    "You need Manage Server, and the bot needs View Channel, Send Messages, "
                    "and Embed Links in that channel.",
                    warning=True,
                )
                return
            await reply(
                interaction,
                "channel",
                lambda _: f"New blog posts will go to <#{destination.id}>.",
                channel_id=str(destination.id),
            )

    @tasks.loop(seconds=20)
    async def announce(self):
        try:
            row = await self.claim_notice()
        except BridgeError:
            LOG.warning("Couldn't check the announcement queue.")
            return
        if row is None:
            return
        outcome, message_id = await self.send_notice(row)
        try:
            await self.bridge.call(
                "publisher",
                "finish",
                id=row["id"],
                receipt=row["receipt"],
                outcome=outcome,
                message_id=message_id,
            )
        except BridgeError:
            LOG.warning("Media didn't accept the delivery status. Check the website queue.")

    async def claim_notice(self):
        result = await self.bridge.call("publisher", "claim")
        if "announcement" not in result:
            raise BridgeError("Missing announcement.")
        row = result["announcement"]
        if row is None:
            return None
        if (
            not isinstance(row, dict)
            or type(row.get("id")) is not int
            or not isinstance(row.get("receipt"), str)
            or not SECRET.fullmatch(row["receipt"])
            or not isinstance(row.get("channel_id"), str)
            or not SNOWFLAKE.fullmatch(row["channel_id"])
        ):
            raise BridgeError("Invalid announcement receipt.")
        return row

    async def send_notice(self, row):
        try:
            channel = await self.fetch_channel(int(row["channel_id"]))
        except (discord.HTTPException, aiohttp.ClientError, TimeoutError):
            return "failed", None
        member = channel.guild.me if isinstance(channel, discord.TextChannel) else None
        if not allowed_channel(channel, self.guild_id, member):
            return "failed", None
        try:
            post = await self.bridge.call(
                "publisher", "authorize", id=row["id"], receipt=row["receipt"]
            )
        except BridgeError:
            return "failed", None
        if not all(isinstance(post.get(field), str) for field in ("title", "summary", "url")):
            return "failed", None
        if not post["url"].startswith("https://blog.evanescent.cool/posts/"):
            return "failed", None
        embed = discord.Embed(
            title=post["title"],
            description=post["summary"] or None,
            url=post["url"],
            color=discord.Color.blue(),
        )
        try:
            async with asyncio.timeout(25):
                message = await channel.send(embed=embed, allowed_mentions=NO_MENTIONS)
        except (discord.Forbidden, discord.NotFound):
            return "failed", None
        except (discord.HTTPException, aiohttp.ClientError, TimeoutError):
            # Discord may already have accepted the message. Don't send it again.
            return "uncertain", None
        return "sent", str(message.id)

    @announce.before_loop
    async def wait_until_online(self):
        await self.wait_until_ready()

    async def on_member_join(self, member):
        if self.modules:
            await self.modules.member_join(member)

    async def on_member_remove(self, member):
        if self.modules:
            await self.modules.member_remove(member)

    async def on_message(self, message):
        if self.modules:
            await self.modules.message(message)

    async def on_voice_state_update(self, member, before, after):
        if self.modules:
            await self.modules.voice(member, before, after)

    async def on_raw_message_delete(self, payload):
        if self.modules and payload.guild_id == self.guild_id:
            # IDs only; never retain deleted content.
            await self.modules.log(f"Message deleted: {payload.message_id} in {payload.channel_id}")

    async def on_raw_message_edit(self, payload):
        if self.modules and payload.guild_id == self.guild_id:
            await self.modules.log(f"Message updated: {payload.message_id} in {payload.channel_id}")

    async def on_guild_role_create(self, role):
        if self.modules and role.guild.id == self.guild_id:
            await self.modules.log(f"Role created: {role.id}")

    async def on_guild_role_delete(self, role):
        if self.modules and role.guild.id == self.guild_id:
            await self.modules.log(f"Role deleted: {role.id}")

    async def on_guild_role_update(self, before, after):
        if self.modules and after.guild.id == self.guild_id:
            await self.modules.log(f"Role updated: {after.id}")

    async def on_guild_channel_create(self, channel):
        if self.modules and channel.guild.id == self.guild_id:
            await self.modules.log(f"Channel created: {channel.id}")

    async def on_guild_channel_delete(self, channel):
        if self.modules and channel.guild.id == self.guild_id:
            await self.modules.log(f"Channel deleted: {channel.id}")

    async def on_guild_channel_update(self, before, after):
        if self.modules and after.guild.id == self.guild_id:
            await self.modules.log(f"Channel updated: {after.id}")

    async def close(self):
        if self.config_mode == "v2":
            if self._v2_closed:
                return
            if asyncio.current_task() in self._v2_ingress:
                raise RuntimeError("V2 shutdown must be coordinated outside an ingress handler.")
            self._v2_closed = True
            # Close admission first. Drain registered command/event users and
            # protected loops, then close the gateway before shared SQLite.
            try:
                if self.v2_consumer is not None:
                    await self.v2_consumer.close()
            finally:
                loops = [self.announce]
                if self.modules:
                    loops.extend((self.modules.refresh, self.modules.dispatch, self.modules.feeds,
                                  self.modules.check_appeals, self.modules.sync_moderation))
                tasks = {task for task in (loop.get_task() for loop in loops) if task is not None}
                ingress = set(self._v2_ingress)
                for loop in loops:
                    loop.cancel()
                for task in ingress:
                    task.cancel()
                try:
                    await asyncio.gather(*(task for task in tasks | ingress if task is not asyncio.current_task()),
                                         return_exceptions=True)
                finally:
                    try:
                        await super().close()
                    finally:
                        if self.modules:
                            self.modules.store.close()
            return
        self.announce.cancel()
        if self.modules:
            for loop in (self.modules.refresh, self.modules.dispatch, self.modules.feeds,
                         self.modules.check_appeals, self.modules.sync_moderation):
                loop.cancel()
            self.modules.store.close()
        await super().close()


def validate_service_keys(keys):
    configured = [key for key in keys if key]
    if any(not SECRET.fullmatch(key) for key in configured) or len(set(configured)) != len(configured):
        raise SystemExit("Use a distinct valid API key for each configured Media scope.")


async def main():
    guild = os.environ["EVANESCENT_DISCORD_GUILD_ID"]
    member_key = os.environ["EVANESCENT_DISCORD_MEMBER_KEY"]
    publisher_key = os.environ["EVANESCENT_DISCORD_PUBLISHER_KEY"]
    owner_key = os.getenv("EVANESCENT_DISCORD_OWNER_KEY", "")
    origin = os.environ.get("EVANESCENT_MEDIA_ORIGIN", "https://img.evanescent.cool").rstrip("/")
    parsed = urlsplit(origin)
    if (
        not SNOWFLAKE.fullmatch(guild)
        or not SECRET.fullmatch(member_key)
        or not SECRET.fullmatch(publisher_key)
        or member_key == publisher_key
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or not (
            origin == "https://img.evanescent.cool"
            or (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"})
        )
    ):
        raise SystemExit("Check the guild, separate API keys, and Media origin.")
    config_mode = os.getenv("EVANESCENT_CONFIG_MODE", "v1")
    if config_mode not in {"v1", "v2"}:
        raise SystemExit("Choose exact v1 or explicit v2 configuration mode.")
    keys = [member_key, publisher_key, owner_key]
    keys.extend(os.getenv(f"EVANESCENT_DISCORD_{scope}_KEY", "") for scope in
                ("CONFIG", "APPEAL", "MODERATION"))
    validate_service_keys(keys)
    if config_mode == "v2" and not keys[3]:
        raise SystemExit("V2 requires a separate configuration scope key.")
    try:
        alert_targets = targets_from_env(os.getenv("EVANESCENT_ALERT_TARGET_GUILDS", ""), int(guild))
    except AlertError as exc:
        raise SystemExit(str(exc)) from None
    async with AsyncExitStack() as resources:
        session = await resources.enter_async_context(
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        )
        bridge = Bridge(session, origin, int(guild), member_key, publisher_key, owner_key)
        state_path = os.getenv("EVANESCENT_BOT_STATE", "state/bot.sqlite3")
        v2_factory = None
        if config_mode == "v2":
            from secrets import token_hex
            from media_transport_v2 import MediaConfigTransportV2
            from media_contract import bot_configuration_v2 as wire
            from v2_consumer import V2Consumer

            # Configuration requests have their own cookie-free client, never
            # inherit unrelated cookies or ambient proxy/authentication state.
            config_session = await resources.enter_async_context(aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10), trust_env=False,
                cookie_jar=aiohttp.DummyCookieJar(),
            ))
            transport = MediaConfigTransportV2(
                mode="v2", session=config_session, origin=origin, guild_id=guild,
                instance_id=token_hex(16), config_key=keys[3], contract=wire,
            )
            def v2_factory(bot):
                return V2Consumer(bot, transport, None, state_path)
        async with EvanescentBot(
            bridge, int(guild), state_path, alert_targets=alert_targets,
            config_mode=config_mode, v2_factory=v2_factory,
        ) as bot:
            await bot.start(os.environ["DISCORD_BOT_TOKEN"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
