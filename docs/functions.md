# Bot functions and tests

Each entry links to its definition. The signature shows its inputs; helper calls are listed when they clarify where the work happens.

## [configuration.py](../configuration.py)

Defines module defaults and validates settings received from Media.

- [`defaults`](../configuration.py#L31) No declared inputs. Calls `dict.fromkeys`.
- [`validate`](../configuration.py#L37) Inputs: `data`. Calls `defaults`, `ValueError`, `any`, `type`.

## [main.py](../main.py)

Starts the bot, registers commands, connects to Media, and delivers queued blog announcements.

- [`Bridge.__init__`](../main.py#L27) Inputs: `self, session, origin, guild, member_key, publisher_key`.
- [`Bridge.call`](../main.py#L33) Async Inputs: `self, scope, action, **data`. Calls `self.session.post`, `BridgeError`, `response.json`, `value.get`.
- [`Bridge.member`](../main.py#L61) Async Inputs: `self, action, interaction, **data`. Calls `BridgeError`, `self.call`.
- [`gigabytes`](../main.py#L67). Formats stored byte totals for display in command replies. Inputs: `size`.
- [`allowed_channel`](../main.py#L71). Checks that the announcement destination belongs to the guild and can receive embeds. Inputs: `channel, guild, member`. Calls `channel.permissions_for`.
- [`EvanescentBot.__init__`](../main.py#L79) Inputs: `self, bridge, guild_id, state_path=None`. Calls `discord.Intents.none`, `os.getenv`, `discord.Object`, `app_commands.CommandTree`.
- [`EvanescentBot.__init__.command_error`](../main.py#L93) Async Inputs: `interaction, error`. Calls `LOG.warning`, `type`, `interaction.response.is_done`, `interaction.followup.send`.
- [`EvanescentBot.setup_hook`](../main.py#L103) Async Inputs: `self`. Calls `self.tree.sync`, `self.announce.start`, `self.add_view`, `self.modules.role_view`.
- [`EvanescentBot.register_commands`](../main.py#L114) Inputs: `self`.
- [`EvanescentBot.register_commands.reply`](../main.py#L115) Async Inputs: `interaction, action, formatter, **data`. Calls `interaction.response.defer`, `formatter`, `self.bridge.member`, `interaction.followup.send`.
- [`EvanescentBot.register_commands.link`](../main.py#L128) Async Inputs: `interaction: discord.Interaction, code: str`. Calls `reply`, `code.strip`, `self.tree.command`.
- [`EvanescentBot.register_commands.link.lambda at line 129`](../main.py#L129) Inputs: `_`.
- [`EvanescentBot.register_commands.storage`](../main.py#L134) Async Inputs: `interaction: discord.Interaction`. Calls `reply`, `self.tree.command`.
- [`EvanescentBot.register_commands.storage.lambda at line 138`](../main.py#L138) Inputs: `row`. Calls `gigabytes`.
- [`EvanescentBot.register_commands.host`](../main.py#L147) Async Inputs: `interaction: discord.Interaction`. Calls `reply`, `self.tree.command`.
- [`EvanescentBot.register_commands.host.overview`](../main.py#L148) Inputs: `result`. Calls `gigabytes`, `discord.utils.escape_markdown`, `lines.append`, `row.get`.
- [`EvanescentBot.register_commands.pending`](../main.py#L170) Inputs: `result`.
- [`EvanescentBot.register_commands.invite`](../main.py#L176) Async Inputs: `interaction: discord.Interaction, email: str`. Calls `reply`, `email.strip`, `self.tree.command`.
- [`EvanescentBot.register_commands.account`](../main.py#L191) Async Inputs: `interaction: discord.Interaction, member_id: int, operation: app_commands.Choice[str]`. Calls `reply`, `self.tree.command`, `app_commands.choices`, `app_commands.Choice`.
- [`EvanescentBot.register_commands.confirm`](../main.py#L207) Async Inputs: `interaction: discord.Interaction, code: str`. Calls `reply`, `code.strip`, `self.tree.command`.
- [`EvanescentBot.register_commands.confirm.completed`](../main.py#L208) Inputs: `result`.
- [`EvanescentBot.register_commands.channel`](../main.py#L227) Async Inputs: `interaction: discord.Interaction, destination: discord.TextChannel`. Calls `allowed_channel`, `interaction.response.send_message`, `reply`, `self.tree.command`.
- [`EvanescentBot.register_commands.channel.lambda at line 243`](../main.py#L243) Inputs: `_`.
- [`EvanescentBot.announce`](../main.py#L248) Async Inputs: `self`. Calls `self.claim_notice`, `LOG.warning`, `self.send_notice`, `self.bridge.call`.
- [`EvanescentBot.claim_notice`](../main.py#L269) Async Inputs: `self`. Calls `self.bridge.call`, `BridgeError`, `type`, `row.get`.
- [`EvanescentBot.send_notice`](../main.py#L287) Async Inputs: `self, row`. Calls `self.fetch_channel`, `allowed_channel`, `self.bridge.call`, `all`.
- [`EvanescentBot.wait_until_online`](../main.py#L322) Async Inputs: `self`. Calls `self.wait_until_ready`.
- [`EvanescentBot.on_member_join`](../main.py#L325) Async Inputs: `self, member`. Calls `self.modules.member_join`.
- [`EvanescentBot.on_member_remove`](../main.py#L329) Async Inputs: `self, member`. Calls `self.modules.member_remove`.
- [`EvanescentBot.on_message`](../main.py#L333) Async Inputs: `self, message`. Calls `self.modules.message`.
- [`EvanescentBot.on_voice_state_update`](../main.py#L337) Async Inputs: `self, member, before, after`. Calls `self.modules.voice`.
- [`EvanescentBot.on_raw_message_delete`](../main.py#L341) Async Inputs: `self, payload`. Calls `self.modules.log`.
- [`EvanescentBot.on_raw_message_edit`](../main.py#L346) Async Inputs: `self, payload`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_role_create`](../main.py#L350) Async Inputs: `self, role`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_role_delete`](../main.py#L354) Async Inputs: `self, role`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_role_update`](../main.py#L358) Async Inputs: `self, before, after`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_channel_create`](../main.py#L362) Async Inputs: `self, channel`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_channel_delete`](../main.py#L366) Async Inputs: `self, channel`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_channel_update`](../main.py#L370) Async Inputs: `self, before, after`. Calls `self.modules.log`.
- [`EvanescentBot.close`](../main.py#L374) Async Inputs: `self`. Calls `self.announce.cancel`, `loop.cancel`, `self.modules.store.close`.
- [`main`](../main.py#L383) Async No declared inputs. Calls `os.environ.get`, `urlsplit`, `SNOWFLAKE.fullmatch`, `SECRET.fullmatch`.

## [modules.py](../modules.py)

Registers optional commands and handles their settings, permission checks, and background work.

- [`Modules.__init__`](../modules.py#L26) Inputs: `self, bot, state_path`. Calls `Store`, `defaults`, `time.monotonic`, `defaultdict`.
- [`Modules.guild`](../modules.py#L39) Inputs: `self`. Calls `self.bot.get_guild`.
- [`Modules.enabled`](../modules.py#L42) Inputs: `self, module`. Calls `time.monotonic`.
- [`Modules.channel`](../modules.py#L45) Inputs: `self, key`. Calls `guild.get_channel`.
- [`Modules.role`](../modules.py#L49) Inputs: `self, key`. Calls `guild.get_role`, `role.is_default`, `any`, `channel.overwrites_for`.
- [`Modules.send`](../modules.py#L58) Async Inputs: `self, interaction, message, private=True`. Calls `interaction.response.is_done`, `method`.
- [`Modules.check`](../modules.py#L62) Async Inputs: `self, interaction, module, perm=None, target=None`. Calls `self.enabled`, `self.send`.
- [`Modules.defer`](../modules.py#L80) Async Inputs: `self, interaction`. Calls `interaction.response.is_done`, `interaction.response.defer`.
- [`Modules.log`](../modules.py#L84) Async Inputs: `self, message`. Calls `self.enabled`, `self.channel`, `channel.send`, `LOG.warning`.
- [`Modules.install`](../modules.py#L95) Inputs: `self`. Calls `os.getenv`.
- [`Modules.install.command`](../modules.py#L97) Inputs: `name, description`. Calls `tree.command`.
- [`Modules.install.ban`](../modules.py#L102). Ban a member. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `self.check`, `self.defer`, `member.ban`, `self.log`.
- [`Modules.install.kick`](../modules.py#L111). Kick a member. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `self.check`, `self.defer`, `member.kick`, `self.log`.
- [`Modules.install.timeout`](../modules.py#L120). Timeout a member; zero minutes removes it. Async Inputs: `i: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 0, 40320], reason: str`. Calls `self.check`, `self.defer`, `member.timeout`, `timedelta`.
- [`Modules.install.warn`](../modules.py#L129). Record a moderation warning. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `self.check`, `self.store.put`, `time.time`, `self.log`.
- [`Modules.install.history`](../modules.py#L137). View recorded warnings. Async Inputs: `i: discord.Interaction, member: discord.Member`. Calls `self.check`, `self.store.items`, `self.send`, `datetime.fromtimestamp`.
- [`Modules.install.purge`](../modules.py#L144). Delete recent messages in this channel. Async Inputs: `i: discord.Interaction, count: app_commands.Range[int, 1, 100]`. Calls `self.check`, `i.response.defer`, `i.channel.purge`, `self.log`.
- [`Modules.install.purge.lambda at line 147`](../modules.py#L147) Inputs: `m`.
- [`Modules.install.slowmode`](../modules.py#L153). Set channel slowmode in seconds. Async Inputs: `i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]`. Calls `self.check`, `self.defer`, `i.channel.edit`, `self.send`.
- [`Modules.install.lock_channel`](../modules.py#L159) Async Inputs: `i, locked`. Calls `self.check`, `self.defer`, `i.channel.overwrites_for`, `self.store.get`.
- [`Modules.install.lock`](../modules.py#L181). Lock the default role's send permission. Async Inputs: `i: discord.Interaction`. Calls `lock_channel`, `command`, `app_commands.default_permissions`.
- [`Modules.install.unlock`](../modules.py#L186). Restore the previous default-role send permission. Async Inputs: `i: discord.Interaction`. Calls `lock_channel`, `command`, `app_commands.default_permissions`.
- [`Modules.install.userinfo`](../modules.py#L190). View basic member information. Async Inputs: `i: discord.Interaction, user: discord.User`. Calls `self.check`, `self.send`, `user.created_at.timestamp`, `command`.
- [`Modules.install.avatar`](../modules.py#L195). View a profile avatar. Async Inputs: `i: discord.Interaction, user: discord.User`. Calls `self.check`, `self.send`, `command`.
- [`Modules.install.banner`](../modules.py#L200). View a profile banner. Async Inputs: `i: discord.Interaction, user: discord.User`. Calls `self.check`, `self.defer`, `self.bot.fetch_user`, `self.send`.
- [`Modules.install.serverinfo`](../modules.py#L207). View server information and statistics. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `command`.
- [`Modules.install.ping`](../modules.py#L213). Check bot latency. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `command`.
- [`Modules.install.uptime`](../modules.py#L218). Check how long the bot has been running. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `timedelta`, `time.monotonic`.
- [`Modules.install.timestamp`](../modules.py#L223). Create a Discord timestamp from an ISO 8601 date. Async Inputs: `i: discord.Interaction, date: str`. Calls `self.check`, `datetime.fromisoformat`, `self.send`, `dt.timestamp`.
- [`Modules.install.my_ping`](../modules.py#L238) Async Inputs: `i: discord.Interaction`. Calls `self.enabled`, `self.send`, `tree.command`, `app_commands.allowed_installs`.
- [`Modules.install.my_avatar`](../modules.py#L247) Async Inputs: `i: discord.Interaction`. Calls `self.send`, `self.enabled`, `tree.command`, `app_commands.allowed_installs`.
- [`Modules.install.universal_bookmark`](../modules.py#L253) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `self.enabled`, `self.store.put`, `self.send`, `tree.context_menu`.
- [`Modules.install.my_bookmarks`](../modules.py#L263) Async Inputs: `i: discord.Interaction`. Calls `self.enabled`, `self.send`, `self.store.items`, `tree.command`.
- [`Modules.install.help_command`](../modules.py#L270). List enabled modules. Async Inputs: `i: discord.Interaction`. Calls `self.send`, `self.enabled`, `command`.
- [`Modules.install.poll`](../modules.py#L275). Create a two-option poll. Async Inputs: `i: discord.Interaction, question: str, first: str, second: str`. Calls `self.check`, `discord.Poll`, `timedelta`, `p.add_answer`.
- [`Modules.install.afk`](../modules.py#L283). Set or clear your AFK status. Async Inputs: `i: discord.Interaction, reason: str=''`. Calls `self.check`, `self.afk.pop`, `self.send`, `command`.
- [`Modules.install.afk_status`](../modules.py#L292). Check a member's AFK status. Async Inputs: `i: discord.Interaction, member: discord.Member`. Calls `self.check`, `self.send`, `self.afk.get`, `command`.
- [`Modules.install.remind`](../modules.py#L297). Schedule a personal DM reminder. Async Inputs: `i: discord.Interaction, minutes: app_commands.Range[int, 1, 43200], text: str`. Calls `self.check`, `sum`, `job.get`, `self.store.items`.
- [`Modules.install.schedule`](../modules.py#L307). Schedule a one-time channel announcement. Async Inputs: `i: discord.Interaction, channel: discord.TextChannel, minutes: app_commands.Range[int, 1, 43200], text: str, repeat_minutes: app_commands.Range[int, 60, 43200] | None=None`. Calls `self.check`, `channel.permissions_for`, `uuid.uuid4`, `self.store.put`.
- [`Modules.install.cancel`](../modules.py#L314). Cancel your scheduled job or a server announcement. Async Inputs: `i: discord.Interaction, job_id: str`. Calls `self.check`, `self.store.get`, `job.get`, `self.store.delete`.
- [`Modules.install.custom_set`](../modules.py#L324). Save an administrator-defined text response. Async Inputs: `i: discord.Interaction, name: str, text: str`. Calls `self.check`, `re.fullmatch`, `self.send`, `self.store.put`.
- [`Modules.install.custom`](../modules.py#L332). Run a saved text response. Async Inputs: `i: discord.Interaction, name: str`. Calls `self.check`, `self.send`, `self.store.get`, `command`.
- [`Modules.install.custom_delete`](../modules.py#L338). Remove a custom response. Async Inputs: `i: discord.Interaction, name: str`. Calls `self.check`, `self.store.delete`, `self.send`, `command`.
- [`Modules.install.bookmark`](../modules.py#L344) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `self.check`, `self.store.put`, `self.send`, `tree.context_menu`.
- [`Modules.install.bookmarks`](../modules.py#L350). View your private message bookmarks. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `self.store.items`, `command`.
- [`Modules.install.bookmark_delete`](../modules.py#L355). Remove a private bookmark. Async Inputs: `i: discord.Interaction, message_id: str`. Calls `self.check`, `self.store.delete`, `self.send`, `command`.
- [`Modules.install.role`](../modules.py#L361). Toggle the self-service role. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.toggle_role`, `command`.
- [`Modules.install.panel`](../modules.py#L367). Post a self-service role button. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `i.response.send_message`, `self.role_view`, `command`.
- [`Modules.install.ticket`](../modules.py#L372). Open a private support ticket. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.channel`, `self.send`, `self.defer`.
- [`Modules.install.transcript`](../modules.py#L383). Export the messages you can see in this ticket. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `next`, `self.store.items`, `self.send`.
- [`Modules.install.close_ticket`](../modules.py#L400). Close a ticket channel. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `next`, `self.store.items`, `self.send`.
- [`Modules.install.translate`](../modules.py#L411). Translate explicitly supplied text using configured provider. Async Inputs: `i: discord.Interaction, language: str, text: str, consent: bool`. Calls `self.check`, `self.send`, `self.translate`, `command`.
- [`Modules.install.report`](../modules.py#L418) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `self.check`, `self.defer`, `self.log`, `self.send`.
- [`Modules.open_ticket`](../modules.py#L424) Async Inputs: `self, i, category`. Calls `self.store.get`, `i.guild.get_channel`, `self.send`, `discord.PermissionOverwrite`.
- [`Modules.role_view`](../modules.py#L437) Inputs: `self`. Calls `RoleView`.
- [`Modules.role_view.RoleView.__init__`](../modules.py#L440) Inputs: `self`.
- [`Modules.role_view.RoleView.toggle`](../modules.py#L443) Async Inputs: `self, interaction, button`. Calls `modules.check`, `modules.toggle_role`, `discord.ui.button`.
- [`Modules.toggle_role`](../modules.py#L448) Async Inputs: `self, i`. Calls `self.role`, `self.send`, `self.defer`, `i.user.remove_roles`.
- [`Modules.translate`](../modules.py#L459) Async Inputs: `self, i, language, text`. Calls `os.getenv`, `origin.startswith`, `re.fullmatch`, `self.send`.
- [`Modules.refresh`](../modules.py#L473) Async Inputs: `self`. Calls `os.getenv`, `self.bot.is_ready`, `response.raise_for_status`, `validate`.
- [`Modules.dispatch`](../modules.py#L490) Async Inputs: `self`. Calls `self.enabled`, `self.store.items`, `self.guild.get_channel`, `self.store.delete`.
- [`Modules.feeds`](../modules.py#L531) Async Inputs: `self`. Calls `self.enabled`, `self.channel`, `sources.append`, `sources.extend`.
- [`Modules.member_join`](../modules.py#L576) Async Inputs: `self, member`. Calls `self.log`, `self.enabled`, `self.channel`, `channel.send`.
- [`Modules.member_remove`](../modules.py#L600) Async Inputs: `self, member`. Calls `self.log`, `self.channel`, `self.enabled`, `channel.send`.
- [`Modules.message`](../modules.py#L607) Async Inputs: `self, message`. Calls `self.enabled`, `time.monotonic`, `self.messages.clear`, `recent.append`.
- [`Modules.voice`](../modules.py#L629) Async Inputs: `self, member, before, after`. Calls `self.enabled`, `self.channel`, `member.guild.create_voice_channel`, `self.store.put`.

## [store.py](../store.py)

Manages the bot’s local SQLite state. Callers choose the namespace, owner, and key.

- [`Store.__init__`](../store.py#L9) Inputs: `self, path`. Calls `Path`, `self.path.parent.mkdir`, `sqlite3.connect`, `self.path.chmod`.
- [`Store.put`](../store.py#L17) Inputs: `self, kind, owner, name, value`. Calls `self.db.execute`, `json.dumps`.
- [`Store.get`](../store.py#L22) Inputs: `self, kind, owner, name, default=None`. Calls `self.db.execute`, `json.loads`.
- [`Store.items`](../store.py#L27) Inputs: `self, kind, owner`. Calls `json.loads`, `self.db.execute`.
- [`Store.delete`](../store.py#L32) Inputs: `self, kind, owner, name`. Calls `self.db.execute`.
- [`Store.close`](../store.py#L37) Inputs: `self`. Calls `self.db.close`.

## [test_bot.py](../test_bot.py)

- [`FakeTextChannel.__init__`](../test_bot.py#L13) Inputs: `self, send=True, guild=GUILD`. Calls `SimpleNamespace`, `object`, `AsyncMock`.
- [`FakeTextChannel.permissions_for`](../test_bot.py#L18) Inputs: `self, _member`.
- [`DiscordBotTests.test_channel_must_belong_to_server_and_have_all_permissions`](../test_bot.py#L23). Covers channel must belong to server and have all permissions. Inputs: `self`. Calls `patch`, `FakeTextChannel`, `self.assertTrue`, `allowed_channel`.
- [`DiscordBotTests.test_interaction_from_other_server_never_calls_api`](../test_bot.py#L31). Covers interaction from other server never calls api. Async Inputs: `self`. Calls `Bridge`, `AsyncMock`, `self.assertRaisesRegex`, `bridge.member`.
- [`DiscordBotTests.run_delivery`](../test_bot.py#L38) Async Inputs: `self, channel`. Calls `steps.append`, `SimpleNamespace`, `AsyncMock`, `EvanescentBot`.
- [`DiscordBotTests.test_missing_channel_permission_records_failure_without_sending`](../test_bot.py#L59). Covers missing channel permission records failure without sending. Async Inputs: `self`. Calls `FakeTextChannel`, `self.assertEqual`, `self.run_delivery`, `channel.send.assert_not_awaited`.
- [`DiscordBotTests.test_announcement_disables_mentions_and_records_message`](../test_bot.py#L64). Covers announcement disables mentions and records message. Async Inputs: `self`. Calls `FakeTextChannel`, `self.run_delivery`, `self.assertEqual`.
- [`DiscordBotTests.test_unknown_delivery_is_not_retried`](../test_bot.py#L73). Covers unknown delivery is not retried. Async Inputs: `self`. Calls `FakeTextChannel`, `TimeoutError`, `self.run_delivery`, `self.assertEqual`.
- [`DiscordBotTests.test_bad_claim_does_not_reach_discord`](../test_bot.py#L80). Covers bad claim does not reach discord. Async Inputs: `self`. Calls `SimpleNamespace`, `AsyncMock`, `EvanescentBot`, `EvanescentBot.announce.coro`.
- [`DiscordBotTests.test_canceled_notice_does_not_send`](../test_bot.py#L88). Covers canceled notice does not send. Async Inputs: `self`. Calls `SimpleNamespace`, `AsyncMock`, `BridgeError`, `EvanescentBot`.

## [test_modules.py](../test_modules.py)

- [`ConfigTests.test_default_off`](../test_modules.py#L15). Covers default off. Inputs: `self`. Calls `self.assertFalse`, `any`, `validate`, `defaults`.
- [`ConfigTests.test_rejects_unknown_fields_and_url`](../test_modules.py#L18). Covers rejects unknown fields and url. Inputs: `self`. Calls `defaults`, `self.assertRaises`, `validate`.
- [`ConfigTests.test_sqlite_persistence_and_isolation`](../test_modules.py#L28). Covers sqlite persistence and isolation. Inputs: `self`. Calls `tempfile.TemporaryDirectory`, `Store`, `store.put`, `self.assertIsNone`.
- [`ModuleTests.asyncSetUp`](../test_modules.py#L43) Async Inputs: `self`. Calls `tempfile.TemporaryDirectory`, `EvanescentBot`, `SimpleNamespace`.
- [`ModuleTests.asyncTearDown`](../test_modules.py#L48) Async Inputs: `self`. Calls `self.bot.close`, `self.temp.cleanup`.
- [`ModuleTests.test_new_commands_registered_and_config_expiration`](../test_modules.py#L52). Covers new commands registered and config expiration. Async Inputs: `self`. Calls `self.assertGreaterEqual`, `self.bot.tree.get_commands`, `time.monotonic`, `self.assertFalse`.
- [`ModuleTests.test_other_guild_and_disabled_are_rejected`](../test_modules.py#L60). Covers other guild and disabled are rejected. Async Inputs: `self`. Calls `AsyncMock`, `self.assertFalse`, `self.modules.check`, `SimpleNamespace`.
- [`ModuleTests.test_member_without_guild_permissions_rejected`](../test_modules.py#L68). Covers member without guild permissions rejected. Async Inputs: `self`. Calls `AsyncMock`, `time.monotonic`, `SimpleNamespace`, `object`.
- [`ModuleTests.test_unconfigured_logging_not_reported_as_success`](../test_modules.py#L75). Covers unconfigured logging not reported as success. Async Inputs: `self`. Calls `self.assertFalse`, `self.modules.log`.
