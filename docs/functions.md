# Bot functions and tests

Each entry links to its definition. The signature shows its inputs; helper calls are listed when they clarify where the work happens.

## [appeals.py](../appeals.py)

Pulls appeal notices from Media and DMs the configured owner. It does not decide appeals.

- [`safe_review_url`](../appeals.py#L21). Rejects unsafe destinations before an appeal link is sent. Inputs: `value`. Calls `urlsplit`, `REVIEW_PATH.fullmatch`.
- [`AppealWorker.__init__`](../appeals.py#L34) Inputs: `self, bot, store, owner_id, key`. Calls `bot.bridge.keys.values`, `SNOWFLAKE.fullmatch`, `SECRET.fullmatch`, `ValueError`.
- [`AppealWorker.call`](../appeals.py#L43) Async Inputs: `self, action, **data`. Calls `bridge.session.post`, `response.json`.
- [`AppealWorker.run`](../appeals.py#L61) Async Inputs: `self`. Calls `self.store.ban_exports`, `self.call`, `self.store.mark_ban_exported`, `type`.
- [`AppealWorker.notify_owner`](../appeals.py#L84) Async Inputs: `self, number, link`. Calls `self.bot.fetch_user`, `reply_embed`, `user.send`.

## [configuration.py](../configuration.py)

Defines module defaults and validates settings received from Media.

- [`defaults`](../configuration.py#L31) No declared inputs. Calls `dict.fromkeys`.
- [`validate`](../configuration.py#L37) Inputs: `data`. Calls `defaults`, `ValueError`, `any`, `type`.

## [federation.py](../federation.py)

Records server-owner consent and sends opt-in moderation alerts only to eligible channels.

- [`guild_id`](../federation.py#L20) Inputs: `value`. Calls `ID.fullmatch`, `AlertError`.
- [`targets_from_env`](../federation.py#L26) Inputs: `value, source`. Calls `frozenset`, `guild_id`, `item.strip`, `value.split`.
- [`shareable_reason`](../federation.py#L33) Inputs: `value`. Calls `unicodedata.normalize`, `UNSAFE_TEXT.search`, `any`, `unicodedata.category`.
- [`moderator_only`](../federation.py#L41) Inputs: `channel, bot_member`. Calls `channel.overwrites_for`, `channel.overwrites.items`, `channel.permissions_for`.
- [`AlertStore.__init__`](../federation.py#L61) Inputs: `self, db`. Calls `db.executescript`.
- [`AlertStore.set_consent`](../federation.py#L73) Inputs: `self, source, target, owner, channel=None`. Calls `self.db.execute`.
- [`AlertStore.revoke`](../federation.py#L80) Inputs: `self, source, target`. Calls `self.db.execute`.
- [`AlertStore.receive_channel`](../federation.py#L86) Inputs: `self, source, target, source_owner, target_owner`. Calls `self.db.execute`, `votes.get`, `AlertError`.
- [`AlertStore.reserve`](../federation.py#L96) Inputs: `self, source, target, case_number, actor, channel`. Calls `datetime.now`, `self.db.execute`, `timedelta`, `AlertError`.
- [`AlertStore.finish`](../federation.py#L112) Inputs: `self, source, target, case_number, status`. Calls `self.db.execute`.
- [`Federation.__init__`](../federation.py#L121) Inputs: `self, bot, cases, targets`. Calls `AlertStore`, `self.install`.
- [`Federation.fresh_guild`](../federation.py#L129) Async Inputs: `self, identifier`. Calls `self.bot.fetch_guild`, `AlertError`.
- [`Federation.intake`](../federation.py#L135) Async Inputs: `self, guild, channel_id`. Calls `guild.fetch_channel`, `guild.fetch_member`, `AlertError`, `moderator_only`.
- [`Federation.owner_guild`](../federation.py#L149) Async Inputs: `self, interaction`. Calls `AlertError`, `self.bot.is_home_owner`, `self.fresh_guild`.
- [`Federation.target`](../federation.py#L159) Inputs: `self, value`. Calls `guild_id`, `AlertError`.
- [`Federation.send_case`](../federation.py#L165) Async Inputs: `self, interaction, *, target, case_number, public_reason`. Calls `AlertError`, `shareable_reason`, `self.cases.get`, `self.fresh_guild`.
- [`Federation.install`](../federation.py#L203) Inputs: `self`. Calls `discord.Object`, `sorted`.
- [`Federation.install.command`](../federation.py#L208) Inputs: `name, description, *, guilds`.
- [`Federation.install.command.register`](../federation.py#L209) Inputs: `callback`. Calls `tree.command`.
- [`Federation.install.command.register.handle`](../federation.py#L211) Async Inputs: `interaction, **values`. Calls `interaction.response.defer`, `callback`, `send_reply`, `wraps`.
- [`Federation.install.opt_in`](../federation.py#L223). Owner: allow sharing selected ban cases to a server. Async Inputs: `interaction: discord.Interaction, target_server_id: str`. Calls `self.owner_guild`, `AlertError`, `self.store.set_consent`, `self.target`.
- [`Federation.install.opt_in_receive`](../federation.py#L231). Owner: opt in with a private moderation channel. Async Inputs: `interaction: discord.Interaction, channel: discord.TextChannel`. Calls `self.owner_guild`, `AlertError`, `self.intake`, `self.store.set_consent`.
- [`Federation.install.opt_out`](../federation.py#L241). Owner: revoke both servers’ consent to relay alerts. Async Inputs: `interaction: discord.Interaction, target_server_id: str=''`. Calls `self.owner_guild`, `self.target`, `AlertError`, `self.store.revoke`.
- [`Federation.install.share`](../federation.py#L256). Review and relay an applied ban with a new shareable reason. Async Inputs: `interaction: discord.Interaction, target_server_id: str, case_number: int, public_reason: str, confirm: bool`. Calls `AlertError`, `self.send_case`, `self.target`, `command`.

## [main.py](../main.py)

Starts the bot, registers commands, connects to Media, and delivers queued blog announcements.

- [`Bridge.__init__`](../main.py#L32). Inputs: `self, session, origin, guild, member_key, publisher_key, owner_key=''`.
- [`Bridge.call`](../main.py#L38). Async Inputs: `self, scope, action, **data`.
- [`Bridge.member`](../main.py#L80). Async Inputs: `self, action, interaction, **data`.
- [`Bridge.owner`](../main.py#L87). Async Inputs: `self, action, interaction, **data`.
- [`gigabytes`](../main.py#L97). Inputs: `size`.
- [`allowed_channel`](../main.py#L101). Inputs: `channel, guild, member`.
- [`EvanescentBot.__init__`](../main.py#L109). Inputs: `self, bridge, guild_id, state_path=None, *, alert_targets=frozenset(), owner_discord_id=None, config_mode='v1', v2_factory=None`.
- [`EvanescentBot.__init__.command_error`](../main.py#L138). Async Inputs: `interaction, error`.
- [`EvanescentBot.track_v2_ingress`](../main.py#L157). Inputs: `self, task`.
- [`EvanescentBot.dispatch`](../main.py#L162). Inputs: `self, event, /, *args, **kwargs`.
- [`EvanescentBot._schedule_event`](../main.py#L167). Inputs: `self, coro, event_name, *args, **kwargs`.
- [`EvanescentBot.setup_hook`](../main.py#L173). Async Inputs: `self`.
- [`EvanescentBot.on_ready`](../main.py#L184). Async Inputs: `self`.
- [`EvanescentBot._setup_runtime`](../main.py#L188). Async Inputs: `self`.
- [`EvanescentBot.is_home_owner`](../main.py#L209). Inputs: `self, interaction`.
- [`EvanescentBot.refuse_owner`](../main.py#L215). Async Inputs: `self, interaction`.
- [`EvanescentBot.register_commands`](../main.py#L218). Inputs: `self`.
- [`EvanescentBot.register_commands.reply`](../main.py#L219). Async Inputs: `interaction, action, formatter, **data`.
- [`EvanescentBot.register_commands.link`](../main.py#L238). Async Inputs: `interaction: discord.Interaction, code: str`.
- [`EvanescentBot.register_commands.storage`](../main.py#L245). Async Inputs: `interaction: discord.Interaction`.
- [`EvanescentBot.register_commands.host`](../main.py#L259). Async Inputs: `interaction: discord.Interaction`.
- [`EvanescentBot.register_commands.host.overview`](../main.py#L260). Inputs: `result`.
- [`EvanescentBot.register_commands.pending`](../main.py#L282). Inputs: `result`.
- [`EvanescentBot.register_commands.invite`](../main.py#L289). Async Inputs: `interaction: discord.Interaction, email: str`.
- [`EvanescentBot.register_commands.account`](../main.py#L305). Async Inputs: `interaction: discord.Interaction, member_id: int, operation: app_commands.Choice[str]`.
- [`EvanescentBot.register_commands.confirm`](../main.py#L322). Async Inputs: `interaction: discord.Interaction, code: str`.
- [`EvanescentBot.register_commands.confirm.completed`](../main.py#L323). Inputs: `result`.
- [`EvanescentBot.register_commands.channel`](../main.py#L342). Async Inputs: `interaction: discord.Interaction, destination: discord.TextChannel`.
- [`EvanescentBot.announce`](../main.py#L367). Async Inputs: `self`.
- [`EvanescentBot.claim_notice`](../main.py#L388). Async Inputs: `self`.
- [`EvanescentBot.send_notice`](../main.py#L406). Async Inputs: `self, row`.
- [`EvanescentBot.wait_until_online`](../main.py#L441). Async Inputs: `self`.
- [`EvanescentBot.on_member_join`](../main.py#L444). Async Inputs: `self, member`.
- [`EvanescentBot.on_member_remove`](../main.py#L448). Async Inputs: `self, member`.
- [`EvanescentBot.on_message`](../main.py#L452). Async Inputs: `self, message`.
- [`EvanescentBot.on_voice_state_update`](../main.py#L456). Async Inputs: `self, member, before, after`.
- [`EvanescentBot.on_raw_message_delete`](../main.py#L460). Async Inputs: `self, payload`.
- [`EvanescentBot.on_raw_message_edit`](../main.py#L465). Async Inputs: `self, payload`.
- [`EvanescentBot.on_guild_role_create`](../main.py#L469). Async Inputs: `self, role`.
- [`EvanescentBot.on_guild_role_delete`](../main.py#L473). Async Inputs: `self, role`.
- [`EvanescentBot.on_guild_role_update`](../main.py#L477). Async Inputs: `self, before, after`.
- [`EvanescentBot.on_guild_channel_create`](../main.py#L481). Async Inputs: `self, channel`.
- [`EvanescentBot.on_guild_channel_delete`](../main.py#L485). Async Inputs: `self, channel`.
- [`EvanescentBot.on_guild_channel_update`](../main.py#L489). Async Inputs: `self, before, after`.
- [`EvanescentBot.close`](../main.py#L493). Async Inputs: `self`.
- [`validate_service_keys`](../main.py#L535). Inputs: `keys`.
- [`main`](../main.py#L541). Async Inputs: ``.
- [`main.v2_factory`](../main.py#L600). Inputs: `bot`.

## [moderation.py](../moderation.py)

Stores cases and reason revisions. Opening a case and recording its outcome are separate steps.

- [`utc_now`](../moderation.py#L10) No declared inputs. Calls `datetime.now`.
- [`clean_reason`](../moderation.py#L14). Validates and normalizes the reason recorded for a moderation case. Inputs: `reason`. Calls `reason.strip`, `reason.encode`, `any`, `ord`.
- [`ModerationCases.__init__`](../moderation.py#L23) Inputs: `self, db`. Calls `db.executescript`.
- [`ModerationCases.transaction`](../moderation.py#L56) Inputs: `self`. Calls `self.db.execute`.
- [`ModerationCases.begin`](../moderation.py#L61) Inputs: `self, *, guild, subject, actor, action, reason`. Calls `ValueError`, `clean_reason`, `self.transaction`, `self.db.execute`.
- [`ModerationCases.touch`](../moderation.py#L78) Inputs: `self, guild, number`. Calls `self.db.execute`.
- [`ModerationCases.pending_snapshots`](../moderation.py#L85) Inputs: `self, guild`. Calls `self.db.cursor`, `query.execute`.
- [`ModerationCases.mark_snapshot`](../moderation.py#L95) Inputs: `self, guild, number, revision`. Calls `self.db.execute`.
- [`ModerationCases.original_reason`](../moderation.py#L102) Inputs: `self, guild, number`. Calls `self.db.execute`, `self.get`.
- [`ModerationCases.finish`](../moderation.py#L109) Inputs: `self, guild, number, status`. Calls `ValueError`, `self.db.execute`, `self.touch`, `utc_now`.
- [`ModerationCases.ban_exports`](../moderation.py#L127) Inputs: `self, guild`. Calls `self.db.cursor`, `query.execute`.
- [`ModerationCases.mark_ban_exported`](../moderation.py#L138) Inputs: `self, guild, number`. Calls `self.db.execute`.
- [`ModerationCases.get`](../moderation.py#L145) Inputs: `self, guild, number`. Calls `self.db.cursor`, `query.execute`.
- [`ModerationCases.list`](../moderation.py#L152) Inputs: `self, guild, subject=None, *, before=2 ** 53`. Calls `self.db.cursor`, `where.append`, `params.append`, `query.execute`.
- [`ModerationCases.revise`](../moderation.py#L165) Inputs: `self, *, guild, number, editor, reason, supervisor=False`. Calls `clean_reason`, `self.transaction`, `self.get`, `LookupError`.
- [`ModerationCases.edits`](../moderation.py#L188) Inputs: `self, guild, number`. Calls `self.db.cursor`, `query.execute`.

## [moderation_sync.py](../moderation_sync.py)

Processes moderation jobs from Media and checks the exact Discord ban before reversing it.

- [`ModerationWorker.__init__`](../moderation_sync.py#L12) Inputs: `self, bot, cases, key`. Calls `SECRET.fullmatch`, `bot.bridge.keys.values`, `ValueError`.
- [`ModerationWorker.call`](../moderation_sync.py#L19) Async Inputs: `self, route, **data`. Calls `bridge.session.post`, `json.dumps`, `response.json`.
- [`ModerationWorker.run`](../moderation_sync.py#L38) Async Inputs: `self`. Calls `self.cases.pending_snapshots`, `self.call`, `self.cases.mark_snapshot`, `type`.
- [`ModerationWorker.unban`](../moderation_sync.py#L60). Checks the current ban against the requested case before attempting an unban. Async Inputs: `self, number, subject`. Calls `self.cases.get`, `discord.Object`, `self.bot.fetch_guild`, `guild.fetch_ban`.

## [modules.py](../modules.py)

Runtime facade: permission checks, state, existing background tasks and feature registration.

- [`Modules.__init__`](../modules.py#L29). Inputs: `self, bot, state_path`.
- [`Modules.guild`](../modules.py#L60). Inputs: `self`.
- [`Modules.enabled`](../modules.py#L63). Inputs: `self, module`.
- [`Modules.channel`](../modules.py#L70). Inputs: `self, key`.
- [`Modules.role`](../modules.py#L77). Inputs: `self, key`.
- [`Modules.send`](../modules.py#L88). Async Inputs: `self, interaction, message, **options`.
- [`Modules.check`](../modules.py#L98). Async Inputs: `self, interaction, module, perm=None, target=None`.
- [`Modules.defer`](../modules.py#L127). Async Inputs: `self, interaction`.
- [`Modules.case_lines`](../modules.py#L132). Inputs: `rows`.
- [`Modules.apply_case`](../modules.py#L139). Async Inputs: `self, interaction, member, action, reason, perform=None`.
- [`Modules.log`](../modules.py#L168). Async Inputs: `self, message`.
- [`Modules.install`](../modules.py#L179). Register each built-in feature once; switching modules gates execution only. Inputs: `self`.
- [`Modules.registered_commands`](../modules.py#L192). Immutable metadata for the commands actually installed by feature registrars. Inputs: `self`.
- [`Modules.catalog`](../modules.py#L196). Read-only configuration/freshness view, not a Discord permission audit. Inputs: `self`.
- [`Modules.open_ticket`](../modules.py#L202). Async Inputs: `self, i, category`.
- [`Modules.role_view`](../modules.py#L215). Inputs: `self`.
- [`Modules.role_view.RoleView.__init__`](../modules.py#L218). Inputs: `self`.
- [`Modules.role_view.RoleView.toggle`](../modules.py#L221). Async Inputs: `self, interaction, button`.
- [`Modules.toggle_role`](../modules.py#L226). Async Inputs: `self, i`.
- [`Modules.translate`](../modules.py#L237). Async Inputs: `self, i, language, text`.
- [`Modules.sync_moderation`](../modules.py#L251). Async Inputs: `self`.
- [`Modules.check_appeals`](../modules.py#L260). Async Inputs: `self`.
- [`Modules.refresh`](../modules.py#L269). Async Inputs: `self`.
- [`Modules.dispatch`](../modules.py#L310). Async Inputs: `self`.
- [`Modules.feeds`](../modules.py#L351). Async Inputs: `self`.
- [`Modules.member_join`](../modules.py#L396). Async Inputs: `self, member`.
- [`Modules.member_remove`](../modules.py#L420). Async Inputs: `self, member`.
- [`Modules.message`](../modules.py#L427). Async Inputs: `self, message`.
- [`Modules.voice`](../modules.py#L449). Async Inputs: `self, member, before, after`.

## [cogs/bookmarks.py](../cogs/bookmarks.py)

Private home and opt-in user-install bookmarks.

- [`register`](../cogs/bookmarks.py#L14) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.universal_bookmark`](../cogs/bookmarks.py#L20) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `runtime.enabled`, `runtime.store.put`, `runtime.send`.
- [`register.my_bookmarks`](../cogs/bookmarks.py#L32). View your bookmarks anywhere. Async Inputs: `i: discord.Interaction`. Calls `runtime.enabled`, `runtime.send`, `'\n'.join`, `runtime.store.items`.
- [`register.bookmark`](../cogs/bookmarks.py#L46) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `runtime.check`, `runtime.store.put`, `runtime.send`.
- [`register.bookmarks`](../cogs/bookmarks.py#L52). View your private message bookmarks. Async Inputs: `i: discord.Interaction`. Calls `runtime.check`, `runtime.send`, `'\n'.join`, `runtime.store.items`.
- [`register.bookmark_delete`](../cogs/bookmarks.py#L64). Remove a private bookmark. Async Inputs: `i: discord.Interaction, message_id: str`. Calls `runtime.check`, `runtime.store.delete`, `runtime.send`.

## [cogs/core.py](../cogs/core.py)

Shared, narrow registration and read-only catalog primitives.

- [`Registrar.__init__`](../cogs/core.py#L30) Inputs: `self, runtime: 'Modules', module_id: str, records: list[RegisteredCommand], *, user_install: bool=False`.
- [`Registrar._record`](../cogs/core.py#L43) Inputs: `self, decorator, scope: str, public_success: bool`.
- [`Registrar._record.apply`](../cogs/core.py#L44) Inputs: `callback`. Calls `decorator`, `getattr`, `self.records.append`, `RegisteredCommand`.
- [`Registrar.command`](../cogs/core.py#L60) Inputs: `self, name: str, description: str, *, public_success: bool=False`. Calls `self.runtime.bot.tree.command`, `self._record`.
- [`Registrar.context_menu`](../cogs/core.py#L68) Inputs: `self, *, name: str`. Calls `self.runtime.bot.tree.context_menu`, `self._record`.
- [`Registrar.user_command`](../cogs/core.py#L75) Inputs: `self, *, name: str, description: str`. Calls `RuntimeError`, `self.runtime.bot.tree.command`, `self._record`.
- [`Registrar.user_context_menu`](../cogs/core.py#L83) Inputs: `self, *, name: str`. Calls `RuntimeError`, `self._record`, `self.runtime.bot.tree.context_menu`.
- [`ModuleStatus.available`](../cogs/core.py#L101) Inputs: `self`.
- [`ModuleStatus.configured_label`](../cogs/core.py#L105) Inputs: `self`.
- [`configuration_state`](../cogs/core.py#L117). Validate as a whole before allowing any feature to run. Inputs: `config, last_refresh, *, invalid: bool=False`. Calls `validate`, `type`, `time.monotonic`, `math.isfinite`.

## [cogs/custom.py](../cogs/custom.py)

Administrator-defined text commands.

- [`register`](../cogs/custom.py#L14) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.custom_set`](../cogs/custom.py#L16). Save an administrator-defined text response. Async Inputs: `i: discord.Interaction, name: str, text: str`. Calls `runtime.check`, `re.fullmatch`, `runtime.send`, `runtime.store.put`.
- [`register.custom`](../cogs/custom.py#L26). Run a saved text response. Async Inputs: `i: discord.Interaction, name: str`. Calls `runtime.check`, `runtime.store.get`, `runtime.send`.
- [`register.custom_delete`](../cogs/custom.py#L35). Remove a custom response. Async Inputs: `i: discord.Interaction, name: str`. Calls `runtime.check`, `runtime.store.delete`, `runtime.send`.

## [cogs/moderation.py](../cogs/moderation.py)

Moderation command registration and channel lock controls.

- [`register`](../cogs/moderation.py#L16) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.ban`](../cogs/moderation.py#L18). Ban a member. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `runtime.check`, `runtime.apply_case`.
- [`register.ban.lambda at line 25`](../cogs/moderation.py#L25) Inputs: `audit_reason`. Calls `member.ban`.
- [`register.kick`](../cogs/moderation.py#L31). Kick a member. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `runtime.check`, `runtime.apply_case`.
- [`register.kick.lambda at line 38`](../cogs/moderation.py#L38) Inputs: `audit_reason`. Calls `member.kick`.
- [`register.timeout`](../cogs/moderation.py#L42). Timeout a member; zero minutes removes it. Async Inputs: `i: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 0, 40320], reason: str`. Calls `runtime.check`, `runtime.defer`, `member.timeout`, `timedelta`.
- [`register.warn`](../cogs/moderation.py#L59). Record a moderation warning. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `runtime.check`, `runtime.apply_case`.
- [`register.history`](../cogs/moderation.py#L64). View recent moderation cases for a member. Async Inputs: `i: discord.Interaction, member: discord.Member`. Calls `runtime.check`, `runtime.cases.list`, `runtime.store.items`, `runtime.case_lines`.
- [`register.cases`](../cogs/moderation.py#L77). List moderation cases, including departed members. Async Inputs: `i: discord.Interaction, user_id: str='', before: app_commands.Range[int, 1] | None=None`. Calls `runtime.check`, `user_id.strip`, `re.fullmatch`, `runtime.send`.
- [`register.case`](../cogs/moderation.py#L96). View a moderation case and its latest reason edits. Async Inputs: `i: discord.Interaction, number: app_commands.Range[int, 1]`. Calls `runtime.check`, `runtime.cases.get`, `runtime.send`, `runtime.cases.edits`.
- [`register.case_edit`](../cogs/moderation.py#L121). Correct a reason without overwriting its edit history. Async Inputs: `i: discord.Interaction, number: app_commands.Range[int, 1], reason: str`. Calls `runtime.check`, `runtime.cases.revise`, `runtime.bot.is_home_owner`, `runtime.send`.
- [`register.purge`](../cogs/moderation.py#L149). Delete recent messages in this channel. Async Inputs: `i: discord.Interaction, count: app_commands.Range[int, 1, 100]`. Calls `runtime.check`, `isinstance`, `i.response.defer`, `i.channel.purge`.
- [`register.purge.lambda at line 154`](../cogs/moderation.py#L154) Inputs: `m`.
- [`register.slowmode`](../cogs/moderation.py#L161). Set channel slowmode in seconds. Async Inputs: `i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]`. Calls `runtime.check`, `isinstance`, `runtime.defer`, `i.channel.edit`.
- [`register.lock_channel`](../cogs/moderation.py#L171) Async Inputs: `i, locked`. Calls `runtime.check`, `isinstance`, `runtime.defer`, `i.channel.overwrites_for`.
- [`register.lock`](../cogs/moderation.py#L196). Lock the default role's send permission. Async Inputs: `i: discord.Interaction`. Calls `lock_channel`.
- [`register.unlock`](../cogs/moderation.py#L200). Restore the previous default-role send permission. Async Inputs: `i: discord.Interaction`. Calls `lock_channel`.

## [cogs/registry.py](../cogs/registry.py)

Explicit built-in feature allowlist and registration ownership.

- [`install_features`](../cogs/registry.py#L66). Inputs: `runtime: 'Modules'`.
- [`module_enabled`](../cogs/registry.py#L82). Inputs: `module_id, config, last_refresh, *, invalid: bool=False`.
- [`module_catalog`](../cogs/registry.py#L89). Inputs: `config, last_refresh, *, invalid: bool=False`.

## [cogs/roles.py](../cogs/roles.py)

Self-service role commands; role validation stays in the runtime.

- [`register`](../cogs/roles.py#L13) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.role`](../cogs/roles.py#L15). Toggle the self-service role. Async Inputs: `i: discord.Interaction`. Calls `runtime.check`, `runtime.toggle_role`.
- [`register.panel`](../cogs/roles.py#L22). Post a self-service role button. Async Inputs: `i: discord.Interaction`. Calls `runtime.check`, `runtime.send`, `runtime.role_view`.

## [cogs/scheduled.py](../cogs/scheduled.py)

Personal reminders and administrator-managed announcements.

- [`register`](../cogs/scheduled.py#L16) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.remind`](../cogs/scheduled.py#L18). Schedule a personal DM reminder. Async Inputs: `i: discord.Interaction, minutes: app_commands.Range[int, 1, 43200], text: str`. Calls `runtime.check`, `sum`, `job.get`, `str`.
- [`register.schedule`](../cogs/scheduled.py#L46). Schedule a one-time channel announcement. Async Inputs: `i: discord.Interaction, channel: discord.TextChannel, minutes: app_commands.Range[int, 1, 43200], text: str, repeat_minutes: app_commands.Range[int, 60, 43200] | None=None`. Calls `runtime.check`, `channel.permissions_for`, `uuid.uuid4`, `runtime.store.put`.
- [`register.cancel`](../cogs/scheduled.py#L75). Cancel your scheduled job or a server announcement. Async Inputs: `i: discord.Interaction, job_id: str`. Calls `runtime.check`, `runtime.store.get`, `job.get`, `str`.

## [cogs/server_logs.py](../cogs/server_logs.py)

Private reporting to the configured moderation log.

- [`register`](../cogs/server_logs.py#L13) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.report`](../cogs/server_logs.py#L15) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `runtime.check`, `runtime.defer`, `runtime.log`, `runtime.send`.

## [cogs/tickets.py](../cogs/tickets.py)

Private support ticket entry points.

- [`register`](../cogs/tickets.py#L14) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.ticket`](../cogs/tickets.py#L16). Open a private support ticket. Async Inputs: `i: discord.Interaction`. Calls `runtime.check`, `runtime.channel`, `isinstance`, `runtime.send`.
- [`register.transcript`](../cogs/tickets.py#L29). Export the messages you can see in this ticket. Async Inputs: `i: discord.Interaction`. Calls `runtime.check`, `next`, `runtime.store.items`, `str`.
- [`register.close_ticket`](../cogs/tickets.py#L64). Close a ticket channel. Async Inputs: `i: discord.Interaction`. Calls `runtime.check`, `next`, `runtime.store.items`, `str`.

## [cogs/translation.py](../cogs/translation.py)

Explicit-consent translation command.

- [`register`](../cogs/translation.py#L13) Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.translate`](../cogs/translation.py#L17). Translate explicitly supplied text using configured provider. Async Inputs: `i: discord.Interaction, language: str, text: str, consent: bool`. Calls `runtime.check`, `runtime.send`, `runtime.translate`.

## [cogs/utilities.py](../cogs/utilities.py)

Public home utilities and opt-in private user utilities.

- [`register`](../cogs/utilities.py#L17). Inputs: `runtime: 'Modules', registrar: 'Registrar'`.
- [`register.userinfo`](../cogs/utilities.py#L19). Async Inputs: `i: discord.Interaction, user: discord.User`.
- [`register.avatar`](../cogs/utilities.py#L29). Async Inputs: `i: discord.Interaction, user: discord.User`.
- [`register.banner`](../cogs/utilities.py#L40). Async Inputs: `i: discord.Interaction, user: discord.User`.
- [`register.serverinfo`](../cogs/utilities.py#L60). Async Inputs: `i: discord.Interaction`.
- [`register.ping`](../cogs/utilities.py#L70). Async Inputs: `i: discord.Interaction`.
- [`register.uptime`](../cogs/utilities.py#L77). Async Inputs: `i: discord.Interaction`.
- [`register.timestamp`](../cogs/utilities.py#L90). Async Inputs: `i: discord.Interaction, date: str`.
- [`register.my_ping`](../cogs/utilities.py#L110). Async Inputs: `i: discord.Interaction`.
- [`register.my_avatar`](../cogs/utilities.py#L121). Async Inputs: `i: discord.Interaction`.
- [`register.help_command`](../cogs/utilities.py#L133). Async Inputs: `i: discord.Interaction`.
- [`register.poll`](../cogs/utilities.py#L154). Async Inputs: `i: discord.Interaction, question: str, first: str, second: str`.
- [`register.afk`](../cogs/utilities.py#L168). Async Inputs: `i: discord.Interaction, reason: str=''`.
- [`register.afk_status`](../cogs/utilities.py#L177). Async Inputs: `i: discord.Interaction, member: discord.Member`.

## [command_contract.py](../command_contract.py)

Collect command payloads locally; never sync with Discord.

- [`snapshot`](../command_contract.py#L36) Async Inputs: ``. Calls `patch.dict`, `tempfile.TemporaryDirectory`, `EvanescentBot`, `SimpleNamespace`.
- [`snapshot.lambda at line 81`](../command_contract.py#L81) Inputs: `entry`.

## [replies.py](../replies.py)

Builds embeds and replies through the interaction or follow-up channel.

- [`reply_embed`](../replies.py#L25) Inputs: `interaction, message, *, title=None, warning=False, image=None, thumbnail=None`. Calls `TITLES.get`, `name.replace`, `discord.Embed`, `embed.set_footer`.
- [`send_reply`](../replies.py#L39) Async Inputs: `interaction, message, *, private=True, title=None, warning=False, image=None, thumbnail=None, **options`. Calls `interaction.response.is_done`, `method`, `reply_embed`.

## [store.py](../store.py)

Manages the bot’s local SQLite state. Callers choose the namespace, owner, and key.

- [`Store.__init__`](../store.py#L9) Inputs: `self, path`. Calls `Path`, `self.path.parent.mkdir`, `sqlite3.connect`, `self.path.chmod`.
- [`Store.put`](../store.py#L17) Inputs: `self, kind, owner, name, value`. Calls `self.db.execute`, `json.dumps`.
- [`Store.get`](../store.py#L22) Inputs: `self, kind, owner, name, default=None`. Calls `self.db.execute`, `json.loads`.
- [`Store.items`](../store.py#L27) Inputs: `self, kind, owner`. Calls `json.loads`, `self.db.execute`.
- [`Store.delete`](../store.py#L32) Inputs: `self, kind, owner, name`. Calls `self.db.execute`.
- [`Store.close`](../store.py#L37) Inputs: `self`. Calls `self.db.close`.

## [test_appeals.py](../test_appeals.py)

- [`AppealTests.asyncSetUp`](../test_appeals.py#L16) Async Inputs: `self`. Calls `sqlite3.connect`, `ModerationCases`, `SimpleNamespace`, `AsyncMock`.
- [`AppealTests.asyncTearDown`](../test_appeals.py#L24) Async Inputs: `self`. Calls `self.db.close`.
- [`AppealTests.apply`](../test_appeals.py#L27) Inputs: `self, action, guild=GUILD, success=True`. Calls `self.cases.begin`, `self.cases.finish`.
- [`AppealTests.test_only_confirmed_local_bans_are_exported_without_reason`](../test_appeals.py#L33). Covers only confirmed local bans are exported without reason. Async Inputs: `self`. Calls `self.apply`, `AsyncMock`, `self.worker.run`, `self.assertEqual`.
- [`AppealTests.test_case_can_retry_if_sync_does_not_confirm`](../test_appeals.py#L47). Covers case can retry if sync does not confirm. Async Inputs: `self`. Calls `self.apply`, `AsyncMock`, `self.assertRaises`, `self.worker.run`.
- [`AppealTests.test_appeal_notice_goes_only_to_configured_owner`](../test_appeals.py#L54). Covers appeal notice goes only to configured owner. Async Inputs: `self`. Calls `AsyncMock`, `self.worker.run`, `self.bot.fetch_user.assert_awaited_once_with`, `self.assertIn`.
- [`AppealTests.test_ambiguous_dm_send_is_acknowledged_as_uncertain_and_not_repeated`](../test_appeals.py#L64). Covers ambiguous dm send is acknowledged as uncertain and not repeated. Async Inputs: `self`. Calls `AsyncMock`, `self.worker.run`, `self.owner.send.assert_awaited_once`, `self.worker.call.assert_awaited_with`.
- [`AppealTests.test_only_expected_owner_review_urls_are_allowed`](../test_appeals.py#L74). Covers only expected owner review urls are allowed. Inputs: `self`. Calls `self.assertTrue`, `safe_review_url`, `self.assertFalse`, `LINK.replace`.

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

## [test_federation.py](../test_federation.py)

- [`FederationTests.asyncSetUp`](../test_federation.py#L19) Async Inputs: `self`. Calls `sqlite3.connect`, `self.addCleanup`, `ModerationCases`, `cases.begin`.
- [`FederationTests.asyncSetUp.lambda at line 32`](../test_federation.py#L32) Inputs: `n`. Calls `SimpleNamespace`, `AsyncMock`.
- [`FederationTests.send`](../test_federation.py#L39) Async Inputs: `self`. Calls `self.feature.send_case`.
- [`FederationTests.accept`](../test_federation.py#L43) Inputs: `self`. Calls `self.store.set_consent`.
- [`FederationTests.test_both_owners_required_and_revocation_clears_both`](../test_federation.py#L46). Covers both owners required and revocation clears both. Async Inputs: `self`. Calls `self.assertRaisesRegex`, `self.send`, `self.accept`, `self.store.revoke`.
- [`FederationTests.test_owner_change_prevents_sharing`](../test_federation.py#L56). Covers owner change prevents sharing. Async Inputs: `self`. Calls `self.store.set_consent`, `self.assertRaisesRegex`, `self.send`.
- [`FederationTests.test_no_sharing_from_another_guild_or_without_permission`](../test_federation.py#L61). Covers no sharing from another guild or without permission. Async Inputs: `self`. Calls `self.accept`, `self.assertRaisesRegex`, `self.send`, `self.channel.send.assert_not_awaited`.
- [`FederationTests.test_rechecks_moderator_rights`](../test_federation.py#L72). Covers rechecks moderator rights. Async Inputs: `self`. Calls `self.accept`, `discord.Permissions.none`, `self.assertRaisesRegex`, `self.send`.
- [`FederationTests.test_revocation_during_permission_check`](../test_federation.py#L79). Covers revocation during permission check. Async Inputs: `self`. Calls `self.accept`, `self.assertRaisesRegex`, `self.send`, `self.channel.send.assert_not_awaited`.
- [`FederationTests.test_revocation_during_permission_check.verify`](../test_federation.py#L81) Async Inputs: `*_`. Calls `self.store.revoke`.
- [`FederationTests.test_success_shares_only_explicit_reason_without_mentions_or_embeds`](../test_federation.py#L89). Covers success shares only explicit reason without mentions or embeds. Async Inputs: `self`. Calls `self.accept`, `self.send`, `self.assertIn`, `self.assertNotIn`.
- [`FederationTests.test_uncertain_delivery_is_not_retried_even_after_storage_reopen`](../test_federation.py#L103). Covers uncertain delivery is not retried even after storage reopen. Async Inputs: `self`. Calls `self.accept`, `self.assertRaisesRegex`, `self.send`, `AlertStore`.
- [`AlertConfigurationTests.test_unsafe_reason_patterns`](../test_federation.py#L116). Covers unsafe reason patterns. Inputs: `self`. Calls `self.subTest`, `self.assertRaises`, `shareable_reason`.
- [`AlertConfigurationTests.test_acl_rejects_public_or_unknown_allow`](../test_federation.py#L121). Covers acl rejects public or unknown allow. Inputs: `self`. Calls `Mock`, `discord.Permissions`, `SimpleNamespace`, `discord.PermissionOverwrite`.
- [`AlertConfigurationTests.test_partner_tree_has_only_receiver_commands`](../test_federation.py#L135). Covers partner tree has only receiver commands. Inputs: `self`. Calls `asyncio.run`, `inspect`.
- [`AlertConfigurationTests.test_partner_tree_has_only_receiver_commands.inspect`](../test_federation.py#L136) Async No declared inputs. Calls `tempfile.TemporaryDirectory`, `EvanescentBot`, `Mock`, `Path`.

## [test_moderation.py](../test_moderation.py)

- [`CaseStoreTests.setUp`](../test_moderation.py#L15) Inputs: `self`. Calls `tempfile.TemporaryDirectory`, `Path`, `sqlite3.connect`, `ModerationCases`.
- [`CaseStoreTests.tearDown`](../test_moderation.py#L21) Inputs: `self`. Calls `self.db.close`, `self.temp.cleanup`.
- [`CaseStoreTests.create`](../test_moderation.py#L25) Inputs: `self, action='ban', guild=GUILD, reason='Repeated harassment'`. Calls `self.log.begin`.
- [`CaseStoreTests.test_cases_are_guild_scoped_and_survive_restart`](../test_moderation.py#L28). Covers cases are guild scoped and survive restart. Inputs: `self`. Calls `self.create`, `self.log.finish`, `self.assertEqual`, `self.assertIsNone`.
- [`CaseStoreTests.test_edits_keep_the_original_and_do_not_cross_guilds`](../test_moderation.py#L42). Covers edits keep the original and do not cross guilds. Inputs: `self`. Calls `self.create`, `self.assertRaises`, `self.log.revise`, `self.assertTrue`.
- [`CaseStoreTests.test_reason_required_and_terminal_outcome_cannot_be_rewritten`](../test_moderation.py#L57). Covers reason required and terminal outcome cannot be rewritten. Inputs: `self`. Calls `self.assertRaises`, `self.create`, `self.log.finish`, `self.assertEqual`.
- [`CaseCommandTests.asyncSetUp`](../test_moderation.py#L69) Async Inputs: `self`. Calls `tempfile.TemporaryDirectory`, `EvanescentBot`, `SimpleNamespace`, `AsyncMock`.
- [`CaseCommandTests.asyncSetUp.lambda at line 76`](../test_moderation.py#L76) No declared inputs.
- [`CaseCommandTests.asyncTearDown`](../test_moderation.py#L79) Async Inputs: `self`. Calls `self.bot.close`, `self.temp.cleanup`.
- [`CaseCommandTests.test_ban_and_kick_keep_the_reasons_without_disclosing_them_in_logs`](../test_moderation.py#L83). Covers ban and kick keep the reasons without disclosing them in logs. Async Inputs: `self`. Calls `AsyncMock`, `self.bot.tree.get_command`, `command.callback`, `self.member.ban.assert_awaited_once_with`.
- [`CaseCommandTests.test_wrong_guild_cannot_create_case`](../test_moderation.py#L98). Covers wrong guild cannot create case. Async Inputs: `self`. Calls `self.bot.tree.get_command`, `command.callback`, `SimpleNamespace`, `self.member.ban.assert_not_called`.
- [`CaseCommandTests.test_timeout_is_not_claimed_as_a_successful_kick`](../test_moderation.py#L104). Covers timeout is not claimed as a successful kick. Async Inputs: `self`. Calls `AsyncMock`, `self.module.apply_case`, `self.assertEqual`, `self.module.cases.get`.

## [test_moderation_sync.py](../test_moderation_sync.py)

- [`ModerationSyncTests.asyncSetUp`](../test_moderation_sync.py#L16) Async Inputs: `self`. Calls `sqlite3.connect`, `ModerationCases`, `self.cases.begin`, `self.cases.finish`.
- [`ModerationSyncTests.asyncTearDown`](../test_moderation_sync.py#L29) Async Inputs: `self`. Calls `self.db.close`.
- [`ModerationSyncTests.test_original_match_survives_reason_edit_and_unbans_only_in_home_guild`](../test_moderation_sync.py#L32). Covers original match survives reason edit and unbans only in home guild. Async Inputs: `self`. Calls `self.cases.revise`, `self.assertEqual`, `self.worker.unban`, `self.bot.fetch_guild.assert_awaited_once_with`.
- [`ModerationSyncTests.test_newer_or_unrelated_ban_is_never_removed`](../test_moderation_sync.py#L38). Covers newer or unrelated ban is never removed. Async Inputs: `self`. Calls `self.assertEqual`, `self.worker.unban`, `self.guild.unban.assert_not_awaited`.
- [`ModerationSyncTests.test_request_for_a_different_user_does_not_reach_discord`](../test_moderation_sync.py#L43). Covers request for a different user does not reach discord. Async Inputs: `self`. Calls `self.assertEqual`, `self.worker.unban`, `self.bot.fetch_guild.assert_not_awaited`.
- [`ModerationSyncTests.test_uncertain_unban_is_not_retried_by_worker`](../test_moderation_sync.py#L47). Covers uncertain unban is not retried by worker. Async Inputs: `self`. Calls `self.assertEqual`, `self.worker.unban`, `self.guild.unban.assert_awaited_once`.
- [`ModerationSyncTests.test_edited_case_revision_is_not_lost_after_an_older_ack`](../test_moderation_sync.py#L52). Covers edited case revision is not lost after an older ack. Async Inputs: `self`. Calls `self.cases.pending_snapshots`, `self.cases.revise`, `self.cases.mark_snapshot`, `self.assertGreater`.
- [`ModerationSyncTests.test_dispatch_mirrors_case_and_acknowledges_confirmed_job_once`](../test_moderation_sync.py#L60). Covers dispatch mirrors case and acknowledges confirmed job once. Async Inputs: `self`. Calls `AsyncMock`, `self.worker.run`, `self.assertEqual`, `self.worker.call.assert_awaited_with`.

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

## [test_replies.py](../test_replies.py)

- [`interaction`](../test_replies.py#L16) Inputs: `name, *, done=False, embeds=True, guild=GUILD`. Calls `SimpleNamespace`, `AsyncMock`.
- [`interaction.lambda at line 22`](../test_replies.py#L22) No declared inputs.
- [`ReplyTests.asyncSetUp`](../test_replies.py#L28) Async Inputs: `self`. Calls `tempfile.TemporaryDirectory`, `SimpleNamespace`, `AsyncMock`, `EvanescentBot`.
- [`ReplyTests.asyncTearDown`](../test_replies.py#L34) Async Inputs: `self`. Calls `self.bot.close`, `self.temp.cleanup`.
- [`ReplyTests.call`](../test_replies.py#L38) Async Inputs: `self, name, ctx, **kwargs`. Calls `self.bot.tree.get_command`, `command.callback`.
- [`ReplyTests.test_public_ping_is_an_embed`](../test_replies.py#L42). Covers public ping is an embed. Async Inputs: `self`. Calls `time.monotonic`, `interaction`, `self.call`, `self.assertFalse`.
- [`ReplyTests.test_disabled_ping_is_a_private_warning`](../test_replies.py#L53). Covers disabled ping is a private warning. Async Inputs: `self`. Calls `interaction`, `self.call`, `self.assertTrue`, `self.assertEqual`.
- [`ReplyTests.test_member_storage_is_private_even_without_embed_permission`](../test_replies.py#L60). Covers member storage is private even without embed permission. Async Inputs: `self`. Calls `interaction`, `self.call`, `ctx.response.defer.assert_awaited_once_with`, `self.assertTrue`.
- [`ReplyTests.test_owner_invite_secret_stays_in_private_followup`](../test_replies.py#L69). Covers owner invite secret stays in private followup. Async Inputs: `self`. Calls `interaction`, `self.call`, `self.assertTrue`, `self.assertIn`.
- [`ReplyTests.test_owner_commands_refuse_other_ids_before_any_media_call`](../test_replies.py#L81). Covers owner commands refuse other ids before any media call. Async Inputs: `self`. Calls `SimpleNamespace`, `commands.items`, `interaction`, `self.call`.
- [`ReplyTests.test_owner_role_override_stays_inside_home_server_and_bot_hierarchy`](../test_replies.py#L95). Covers owner role override stays inside home server and bot hierarchy. Async Inputs: `self`. Calls `time.monotonic`, `AsyncMock`, `interaction`, `MagicMock`.
- [`ReplyTests.test_missing_owner_configuration_disables_owner_commands`](../test_replies.py#L122). Covers missing owner configuration disables owner commands. Async Inputs: `self`. Calls `interaction`, `self.call`, `self.bridge.member.assert_not_awaited`, `self.assertTrue`.
- [`ReplyTests.test_picker_defaults_hide_media_but_list_other_commands`](../test_replies.py#L129). Covers picker defaults hide media but list other commands. Async Inputs: `self`. Calls `self.bot.tree.get_commands`, `self.assertTrue`, `self.assertEqual`, `self.assertIsNone`.
- [`ReplyTests.test_public_poll_keeps_native_voting_and_adds_an_embed`](../test_replies.py#L140). Covers public poll keeps native voting and adds an embed. Async Inputs: `self`. Calls `time.monotonic`, `interaction`, `self.call`, `self.assertFalse`.
- [`ReplyTests.test_public_text_fallback_never_pings`](../test_replies.py#L150). Covers public text fallback never pings. Async Inputs: `self`. Calls `interaction`, `send_reply`, `self.assertLessEqual`, `self.assertFalse`.
- [`ReplyTests.test_private_bookmarks_do_not_become_public`](../test_replies.py#L158). Covers private bookmarks do not become public. Async Inputs: `self`. Calls `time.monotonic`, `interaction`, `SimpleNamespace`, `self.call`.
- [`ReplyTests.test_card_limits`](../test_replies.py#L166). Covers card limits. Inputs: `self`. Calls `interaction`, `reply_embed`, `self.assertLessEqual`, `self.assertEqual`.

## [test_cogs.py](../test_cogs.py)

Phase-one compatibility and configuration safety tests with no Discord network.

- [`CommandContractTests.test_command_payloads_match_exact_baseline_in_all_five_scenarios`](../test_cogs.py#L26) Async Inputs: `self`. Calls `self.assertEqual`, `snapshot`, `json.loads`, `FIXTURE.read_text`.
- [`CommandContractTests.test_registry_matches_tree_and_records_real_command_owners`](../test_cogs.py#L29) Async Inputs: `self`. Calls `patch.dict`, `tempfile.TemporaryDirectory`, `EvanescentBot`, `SimpleNamespace`.
- [`CommandContractTests.test_failed_partial_registration_cannot_be_retried_on_same_instance`](../test_cogs.py#L117) Inputs: `self`. Calls `Modules.__new__`, `patch`, `RuntimeError`, `self.assertRaisesRegex`.
- [`CommandContractTests.test_registration_is_idempotent_and_switches_never_sync`](../test_cogs.py#L132) Async Inputs: `self`. Calls `patch.dict`, `tempfile.TemporaryDirectory`, `EvanescentBot`, `SimpleNamespace`.
- [`CatalogTests.asyncSetUp`](../test_cogs.py#L172) Async Inputs: `self`. Calls `tempfile.TemporaryDirectory`, `patch.dict`, `self.env.start`, `EvanescentBot`.
- [`CatalogTests.asyncTearDown`](../test_cogs.py#L181) Async Inputs: `self`. Calls `self.bot.close`, `self.env.stop`, `self.temp.cleanup`.
- [`CatalogTests.rows`](../test_cogs.py#L186) Inputs: `self`. Calls `self.runtime.catalog`.
- [`CatalogTests.test_catalog_distinguishes_configuration_and_freshness_without_mutating`](../test_cogs.py#L189) Inputs: `self`. Calls `defaults`, `self.assertEqual`, `self.assertTrue`, `all`.
- [`CatalogTests.test_unknown_invalid_and_future_configuration_fails_closed`](../test_cogs.py#L221) Inputs: `self`. Calls `time.monotonic`, `self.assertFalse`, `self.runtime.enabled`, `self.assertTrue`.
- [`CatalogTests.test_public_help_preserves_legacy_prefix_and_only_safe_catalog_fields`](../test_cogs.py#L242) Async Inputs: `self`. Calls `AsyncMock`, `time.monotonic`, `self.bot.tree.get_command`, `command.callback`.
- [`CatalogTests.test_invalid_refresh_disables_last_known_switches_until_valid_refresh`](../test_cogs.py#L276) Async Inputs: `self`. Calls `MagicMock`, `object`, `Response`, `AsyncMock`.
- [`CatalogTests.test_invalid_refresh_disables_last_known_switches_until_valid_refresh.Response.__aenter__`](../test_cogs.py#L286) Async Inputs: `self`.
- [`CatalogTests.test_invalid_refresh_disables_last_known_switches_until_valid_refresh.Response.__aexit__`](../test_cogs.py#L289) Async Inputs: `self, *args`.
- [`CatalogTests.test_invalid_refresh_disables_last_known_switches_until_valid_refresh.Response.raise_for_status`](../test_cogs.py#L292) Inputs: `self`.
- [`CatalogTests.test_disallowed_cross_guild_and_invalid_config_prevent_command_side_effect`](../test_cogs.py#L367) Async Inputs: `self`. Calls `AsyncMock`, `time.monotonic`, `self.bot.tree.get_command`, `command.callback`.

## [policy_v2.py](../policy_v2.py)

Pure, deny-only V2 policy decisions; no Discord or Media operations.

- [`_snowflake`](../policy_v2.py#L24) Inputs: `value`. Calls `type`, `_SNOWFLAKE.fullmatch`, `int`.
- [`_revision`](../policy_v2.py#L29) Inputs: `value`. Calls `type`.
- [`_capability_name`](../policy_v2.py#L33) Inputs: `value`. Calls `type`, `len`, `_CAPABILITY_NAME.fullmatch`.
- [`_exact_fields`](../policy_v2.py#L38) Inputs: `value, fields`. Calls `type`, `set`.
- [`CapabilityCatalog.__post_init__`](../policy_v2.py#L49) Inputs: `self`. Calls `_revision`, `type`, `len`, `all`.
- [`_target_valid`](../policy_v2.py#L62) Inputs: `target`. Calls `type`, `_snowflake`.
- [`parse_policy`](../policy_v2.py#L88). Parse the exact V2 document; legacy V1 must use a separate payload. Inputs: `document, catalog`. Calls `type`, `PolicyError`, `_exact_fields`, `_revision`.
- [`_context_valid`](../policy_v2.py#L187) Inputs: `context, home_guild_id, revision`. Calls `type`, `_snowflake`, `_revision`, `len`.
- [`_references_valid`](../policy_v2.py#L203) Inputs: `resolved, home_guild_id, revision`. Calls `type`, `_snowflake`, `_revision`, `len`.
- [`_matches`](../policy_v2.py#L212) Inputs: `target, context`.
- [`_resolve_document`](../policy_v2.py#L223) Inputs: `document, catalog, home_guild_id, current_revision`. Calls `_snowflake`, `_revision`, `PolicyError`, `parse_policy`.
- [`_evaluate_snapshot`](../policy_v2.py#L232) Inputs: `capability, snapshot, catalog, home_guild_id, current_revision, context, resolved`. Calls `_capability_name`, `Decision`, `_context_valid`, `_references_valid`.
- [`evaluate`](../policy_v2.py#L248). Never grant a command that the existing native/service guard denied. Inputs: `capability, *, hard_allowed, document, catalog, home_guild_id, current_revision, context, resolved`. Calls `Decision`, `_resolve_document`, `_evaluate_snapshot`.
- [`evaluate_alias`](../policy_v2.py#L265). Validate dispatch intent only; do not execute or call any command. Inputs: `name, *, alias_hard_allowed, target_hard_allowed, target_capability, document, catalog, home_guild_id, current_revision, context, resolved`. Calls `AliasDecision`, `_resolve_document`, `type`, `len`.

## [policy_config_adapter_v2.py](../policy_config_adapter_v2.py)

Pure projection of an already validated Media V2 envelope to deny policy.

- [`_match`](../policy_config_adapter_v2.py#L33). Inputs: `pattern, value`.
- [`_id`](../policy_config_adapter_v2.py#L37). Inputs: `value`.
- [`_revision`](../policy_config_adapter_v2.py#L41). Inputs: `value`.
- [`_exact`](../policy_config_adapter_v2.py#L45). Inputs: `value, fields`.
- [`_canonical`](../policy_config_adapter_v2.py#L49). Inputs: `value`.
- [`MediaPolicyCatalog.__post_init__`](../policy_config_adapter_v2.py#L69). Inputs: `self`.
- [`MediaPolicyCatalog.digest`](../policy_config_adapter_v2.py#L92). Inputs: `self`.
- [`_lease_valid`](../policy_config_adapter_v2.py#L120). Inputs: `lease`.
- [`_project`](../policy_config_adapter_v2.py#L127). Inputs: `validated_envelope, catalog, lease`.
- [`to_policy_document`](../policy_config_adapter_v2.py#L208). Projection for offline inspection/testing, not an authorization grant. Inputs: `validated_envelope, *, catalog, lease`.
- [`evaluate_media_capability`](../policy_config_adapter_v2.py#L214). Narrow an existing guard using validated desired policy and live evidence. Inputs: `capability, *, hard_allowed, validated_envelope, catalog, lease, context, resolved`.

## [warning_points_v2.py](../warning_points_v2.py)

Isolated, staff-only warning point review. No Discord actions are performed.

- [`ReviewSummary.threshold_met`](../warning_points_v2.py#L148). Inputs: `self`.
- [`_bounded_int`](../warning_points_v2.py#L152). Inputs: `value, minimum, maximum`.
- [`_id`](../warning_points_v2.py#L157). Inputs: `value`.
- [`_transaction`](../warning_points_v2.py#L163). Inputs: `db, *, write`.
- [`_table_names`](../warning_points_v2.py#L175). Inputs: `db`.
- [`_assert_schema`](../warning_points_v2.py#L180). Inputs: `db`.
- [`install_schema`](../warning_points_v2.py#L188). Explicit additive installation for isolated synthetic test state only. Inputs: `db`.
- [`WarningPoints.__init__`](../warning_points_v2.py#L209). Inputs: `self, db, *, clock=lambda: time.time_ns() // 1000000000`.
- [`WarningPoints._guard`](../warning_points_v2.py#L213). Inputs: `self, access, policy, *, ref=_NO_REF, write=False`.
- [`WarningPoints._now`](../warning_points_v2.py#L233). Inputs: `self, policy`.
- [`WarningPoints._source_created`](../warning_points_v2.py#L239). Inputs: `self, ref`.
- [`WarningPoints._row`](../warning_points_v2.py#L261). Inputs: `self, ref`.
- [`WarningPoints._point`](../warning_points_v2.py#L272). Inputs: `ref, row, now`.
- [`WarningPoints._total`](../warning_points_v2.py#L279). Inputs: `self, guild, subject, now`.
- [`WarningPoints._audit`](../warning_points_v2.py#L290). Inputs: `self, access, policy, ref, *, operation, reason_code, old, new, now`.
- [`WarningPoints._recommend`](../warning_points_v2.py#L299). Inputs: `self, policy, ref, new, before, now`.
- [`WarningPoints.add`](../warning_points_v2.py#L311). Score an explicit new warning; duplicate adds cannot create another award. Inputs: `self, access, policy, ref, *, weight`.
- [`WarningPoints.correct`](../warning_points_v2.py#L345). Inputs: `self, access, policy, ref, *, weight, expected_revision, reason_code`.
- [`WarningPoints.void`](../warning_points_v2.py#L351). Inputs: `self, access, policy, ref, *, expected_revision, reason_code`.
- [`WarningPoints._change`](../warning_points_v2.py#L355). Inputs: `self, access, policy, ref, expected_revision, reason_code, *, weight`.
- [`WarningPoints.get`](../warning_points_v2.py#L391). Inputs: `self, access, policy, ref`.
- [`WarningPoints.audit`](../warning_points_v2.py#L403). Inputs: `self, access, policy, ref, *, before_revision=MAX_CASE, limit=50`.
- [`WarningPoints.review`](../warning_points_v2.py#L423). Current score with historical threshold crossings, not a sanction queue. Inputs: `self, access, policy, subject, *, before_id=MAX_CASE, limit=50`.

## [anilist.py](../anilist.py)

Bounded, unofficial AniList metadata client; no accounts or disk cache.

- [`AniListRateLimited.__init__`](../anilist.py#L110). Inputs: `self, retry_after`.
- [`positive_int`](../anilist.py#L119). Inputs: `value, upper=2 ** 31 - 1`.
- [`clean_title`](../anilist.py#L123). Inputs: `value`.
- [`Media.url`](../anilist.py#L151). Inputs: `self`.
- [`parse_airing`](../anilist.py#L165). Inputs: `record, media_id, title`.
- [`parse_media`](../anilist.py#L174). Inputs: `record, expected`.
- [`RateGate.__init__`](../anilist.py#L194). Inputs: `self, monotonic=time.monotonic, wall_clock=time.time`.
- [`RateGate.check_block`](../anilist.py#L203). Inputs: `self`.
- [`RateGate.admit`](../anilist.py#L207). Inputs: `self`.
- [`RateGate._number`](../anilist.py#L224). Inputs: `value`.
- [`RateGate.cooldown`](../anilist.py#L231). Inputs: `self, headers, default=60`.
- [`RateGate.observe`](../anilist.py#L248). Inputs: `self, headers`.
- [`AniListClient.__init__`](../anilist.py#L263). Inputs: `self, *, session=None, gate=None`.
- [`AniListClient.close`](../anilist.py#L269). Async Inputs: `self`.
- [`AniListClient._session_for_request`](../anilist.py#L275). Inputs: `self`.
- [`AniListClient._request`](../anilist.py#L284). Async Inputs: `self, query, variables`.
- [`AniListClient._page`](../anilist.py#L333). Inputs: `data, field, maximum`.
- [`AniListClient._get`](../anilist.py#L340). Async Inputs: `self, query, variables, parse, *, cache=True`.
- [`AniListClient._parse_results`](../anilist.py#L358). Inputs: `cls, data, kind, maximum`.
- [`AniListClient.lookup`](../anilist.py#L372). Async Inputs: `self, kind, term`.
- [`AniListClient.lookup_id`](../anilist.py#L381). Async Inputs: `self, kind, media_id`.
- [`AniListClient.discover`](../anilist.py#L390). Async Inputs: `self, kind`.
- [`AniListClient.seasonal`](../anilist.py#L396). Async Inputs: `self, season, year`.
- [`AniListClient.selected_schedule`](../anilist.py#L402). Async Inputs: `self, ids, now`.
- [`AniListClient.selected_schedule.parse`](../anilist.py#L410). Inputs: `data`.
- [`AniListClient.premieres`](../anilist.py#L417). Async Inputs: `self, now, confirm_ids=()`.
- [`AniListClient.premieres.parse`](../anilist.py#L425). Inputs: `data`.
- [`render_results`](../anilist.py#L457). Inputs: `results, now`.

## [anilist_announcements.py](../anilist_announcements.py)

Opt-in scheduled airing notices, not streaming release notifications.

- [`snowflake`](../anilist_announcements.py#L32). Inputs: `value`.
- [`AnnouncementStore.__init__`](../anilist_announcements.py#L61). Inputs: `self, path, home_guild`.
- [`AnnouncementStore.close`](../anilist_announcements.py#L112). Inputs: `self`.
- [`AnnouncementStore._check_guild`](../anilist_announcements.py#L115). Inputs: `self, guild_id`.
- [`AnnouncementStore._decode`](../anilist_announcements.py#L120). Inputs: `row`.
- [`AnnouncementStore.preferences`](../anilist_announcements.py#L135). Inputs: `self, guild_id`.
- [`AnnouncementStore._get`](../anilist_announcements.py#L145). Inputs: `self, channel_id`.
- [`AnnouncementStore.preference`](../anilist_announcements.py#L151). Inputs: `self, guild_id, channel_id`.
- [`AnnouncementStore.claim_count`](../anilist_announcements.py#L157). Inputs: `self, guild_id`.
- [`AnnouncementStore.claim_status`](../anilist_announcements.py#L161). Inputs: `self, guild_id`.
- [`AnnouncementStore.configure`](../anilist_announcements.py#L165). Inputs: `self, guild_id, channel_id, selected, premieres, *, now, authorized=False, expected_revision=_UNSET`.
- [`AnnouncementStore.claim`](../anilist_announcements.py#L202). Inputs: `self, guild_id, pref, events, source, *, now`.
- [`AnnouncementStore.finish`](../anilist_announcements.py#L238). Inputs: `self, guild_id, channel_id, events, state`.
- [`render_airings`](../anilist_announcements.py#L256). Inputs: `events, source`.
- [`AiringDispatcher.__init__`](../anilist_announcements.py#L275). Inputs: `self, client, store, *, clock=time.time, monotonic=time.monotonic`.
- [`AiringDispatcher.reset`](../anilist_announcements.py#L286). Inputs: `self`.
- [`AiringDispatcher._confirm_delivery`](../anilist_announcements.py#L293). Inputs: `event, confirmed, reported`.
- [`AiringDispatcher._destination_matches`](../anilist_announcements.py#L312). Inputs: `dest, guild_id, channel_id`.
- [`AiringDispatcher.tick`](../anilist_announcements.py#L316). Async Inputs: `self, guild_id, *, enabled=None, resolve_channel, send`.
- [`AiringDispatcher.tick.active`](../anilist_announcements.py#L319). Inputs: ``.
- [`AiringDispatcher.tick.still_allowed`](../anilist_announcements.py#L424). Inputs: `pref=pref, claimed=claimed`.

## [anilist_cog_v2.py](../anilist_cog_v2.py)

Isolated V2 group adapter. No import-time registration or background tasks.

- [`DiscordAniListAuthority.__init__`](../anilist_cog_v2.py#L34). Inputs: `self, bot, home_guild`.
- [`DiscordAniListAuthority._guild`](../anilist_cog_v2.py#L39). Async Inputs: `self, guild_id`.
- [`DiscordAniListAuthority.can_manage`](../anilist_cog_v2.py#L45). Async Inputs: `self, guild_id, actor_id`.
- [`DiscordAniListAuthority._channel`](../anilist_cog_v2.py#L58). Async Inputs: `self, guild_id, channel_id`.
- [`DiscordAniListAuthority.destination`](../anilist_cog_v2.py#L76). Async Inputs: `self, guild_id, channel_id`.
- [`DiscordAniListAuthority.send`](../anilist_cog_v2.py#L80). Async Inputs: `self, destination, content, *, allowed_mentions, active, authorize`.
- [`AniListAdapter.__init__`](../anilist_cog_v2.py#L99). Inputs: `self, client, store, authority, *, home_guild, enabled=None, capability_enabled=None, worker_active=None, worker_enabled=None, reply=send_reply, clock=time.time, monotonic=time.monotonic, sleep=asyncio.sleep`.
- [`AniListAdapter.active`](../anilist_cog_v2.py#L121). Inputs: `self, guild_id`.
- [`AniListAdapter._reply`](../anilist_cog_v2.py#L128). Async Inputs: `self, interaction, text, *, warning=False`.
- [`AniListAdapter._check`](../anilist_cog_v2.py#L133). Async Inputs: `self, interaction`.
- [`AniListAdapter._permit`](../anilist_cog_v2.py#L139). Async Inputs: `self, interaction, capability`.
- [`AniListAdapter._defer`](../anilist_cog_v2.py#L157). Async Inputs: `interaction`.
- [`AniListAdapter._error`](../anilist_cog_v2.py#L161). Async Inputs: `self, interaction, error`.
- [`AniListAdapter._lookup`](../anilist_cog_v2.py#L174). Async Inputs: `self, interaction, capability, operation`.
- [`AniListAdapter.search`](../anilist_cog_v2.py#L188). Async Inputs: `self, interaction, kind, title`.
- [`AniListAdapter.discover`](../anilist_cog_v2.py#L193). Async Inputs: `self, interaction, kind`.
- [`AniListAdapter.seasonal`](../anilist_cog_v2.py#L198). Async Inputs: `self, interaction, season, year`.
- [`AniListAdapter.next`](../anilist_cog_v2.py#L202). Async Inputs: `self, interaction, media_id`.
- [`AniListAdapter._manager`](../anilist_cog_v2.py#L225). Async Inputs: `self, interaction, channel, capability, *, needs_send=False, final=False`.
- [`AniListAdapter.follow`](../anilist_cog_v2.py#L266). Async Inputs: `self, interaction, channel, media_id`.
- [`AniListAdapter.unfollow`](../anilist_cog_v2.py#L292). Async Inputs: `self, interaction, channel, media_id`.
- [`AniListAdapter.premieres`](../anilist_cog_v2.py#L311). Async Inputs: `self, interaction, channel, enabled`.
- [`AniListAdapter.subscriptions`](../anilist_cog_v2.py#L329). Async Inputs: `self, interaction, channel`.
- [`AniListAdapter._worker_local`](../anilist_cog_v2.py#L343). Inputs: `self, guild_id`.
- [`AniListAdapter._worker_allowed`](../anilist_cog_v2.py#L353). Async Inputs: `self`.
- [`AniListAdapter.tick`](../anilist_cog_v2.py#L362). Async Inputs: `self`.
- [`AniListAdapter._tick_once`](../anilist_cog_v2.py#L366). Async Inputs: `self`.
- [`AniListAdapter._tick_once.authorize`](../anilist_cog_v2.py#L369). Async Inputs: ``.
- [`AniListAdapter._tick_once.active`](../anilist_cog_v2.py#L376). Inputs: `guild_id`.
- [`AniListAdapter._tick_once.resolve`](../anilist_cog_v2.py#L387). Async Inputs: `guild_id, channel_id`.
- [`AniListAdapter._tick_once.send`](../anilist_cog_v2.py#L403). Async Inputs: `destination, content, *, allowed_mentions, still_allowed`.
- [`AniListAdapter._run`](../anilist_cog_v2.py#L416). Async Inputs: `self`.
- [`AniListAdapter.start`](../anilist_cog_v2.py#L433). One worker per adapter; call only after a compatible revision ACK. Async Inputs: `self`.
- [`AniListAdapter.close`](../anilist_cog_v2.py#L444). Stop the supervised task before closing its owned HTTP/SQLite state. Async Inputs: `self`.
- [`groups`](../anilist_cog_v2.py#L467). Create the static slash-command groups without installing or syncing. Inputs: `adapter`.
- [`groups.anime_search`](../anilist_cog_v2.py#L475). Async Inputs: `i: discord.Interaction, title: str`.
- [`groups.manga_search`](../anilist_cog_v2.py#L479). Async Inputs: `i: discord.Interaction, title: str`.
- [`groups.anime_discover`](../anilist_cog_v2.py#L483). Async Inputs: `i: discord.Interaction`.
- [`groups.manga_discover`](../anilist_cog_v2.py#L487). Async Inputs: `i: discord.Interaction`.
- [`groups.next_airing`](../anilist_cog_v2.py#L491). Async Inputs: `i: discord.Interaction, media_id: MediaId`.
- [`groups.season`](../anilist_cog_v2.py#L495). Async Inputs: `i: discord.Interaction, season: Literal['WINTER', 'SPRING', 'SUMMER', 'FALL'], year: Year`.
- [`groups.follow`](../anilist_cog_v2.py#L500). Async Inputs: `i: discord.Interaction, channel: discord.TextChannel, media_id: MediaId`.
- [`groups.unfollow`](../anilist_cog_v2.py#L504). Async Inputs: `i: discord.Interaction, channel: discord.TextChannel, media_id: MediaId`.
- [`groups.premieres`](../anilist_cog_v2.py#L508). Async Inputs: `i: discord.Interaction, channel: discord.TextChannel, enabled: bool`.
- [`groups.subscriptions`](../anilist_cog_v2.py#L512). Async Inputs: `i: discord.Interaction, channel: discord.TextChannel`.
- [`install_anilist_groups`](../anilist_cog_v2.py#L518). Future V2 registry calls this explicit installer; never syncs itself. Inputs: `tree, adapter`.

## [test_policy_v2.py](../test_policy_v2.py)

Synthetic decisions only. No Discord client, service, or filesystem state.

- [`rule`](../test_policy_v2.py#L27) Inputs: `capability='ping', kind='role', id=ROLE`.
- [`document`](../test_policy_v2.py#L31) Inputs: `*rules, aliases=(), revision=7, guild_id=HOME`. Calls `list`.
- [`actor`](../test_policy_v2.py#L36) Inputs: `**kwargs`. Calls `ActorContext`, `replace`.
- [`references`](../test_policy_v2.py#L42) Inputs: `*targets, **kwargs`. Calls `ResolvedTargets`, `frozenset`, `replace`.
- [`alias`](../test_policy_v2.py#L47) Inputs: `name='latency', target='ping'`.
- [`check`](../test_policy_v2.py#L51) Inputs: `doc=None, capability='ping', **kwargs`. Calls `document`, `actor`, `references`, `inputs.update`.
- [`alias_check`](../test_policy_v2.py#L59) Inputs: `doc=None, name='latency', **kwargs`. Calls `document`, `alias`, `actor`, `references`.
- [`PolicyDocumentTests.test_valid_snapshot_is_typed_and_immutable`](../test_policy_v2.py#L70) Inputs: `self`. Calls `parse_policy`, `document`, `rule`, `alias`.
- [`PolicyDocumentTests.test_catalog_must_be_bounded_and_canonical`](../test_policy_v2.py#L79) Inputs: `self`. Calls `set`, `frozenset`, `range`, `self.subTest`.
- [`PolicyDocumentTests.test_document_requires_exact_fields_and_version`](../test_policy_v2.py#L87) Inputs: `self`. Calls `document`, `int`, `self.subTest`, `self.assertFalse`.
- [`PolicyDocumentTests.test_catalog_version_must_match_and_be_known`](../test_policy_v2.py#L102) Inputs: `self`. Calls `self.subTest`, `document`, `self.assertEqual`, `check`.
- [`PolicyDocumentTests.test_rule_is_deny_only_exact_fields`](../test_policy_v2.py#L114) Inputs: `self`. Calls `rule`, `int`, `str`, `self.subTest`.
- [`PolicyDocumentTests.test_duplicate_rules_and_oversized_collections_rejected`](../test_policy_v2.py#L128) Inputs: `self`. Calls `document`, `rule`, `str`, `range`.
- [`PolicyDocumentTests.test_maximum_revision_and_rules_are_valid`](../test_policy_v2.py#L137) Inputs: `self`. Calls `tuple`, `rule`, `str`, `range`.
- [`EvaluationTests.test_allows_only_explicit_hard_permission`](../test_policy_v2.py#L144) Inputs: `self`. Calls `self.assertTrue`, `check`, `self.subTest`, `self.assertEqual`.
- [`EvaluationTests.test_unknown_capabilities_denied`](../test_policy_v2.py#L150) Inputs: `self`. Calls `self.subTest`, `self.assertFalse`, `check`.
- [`EvaluationTests.test_missing_document_or_catalog_is_not_empty_policy`](../test_policy_v2.py#L155) Inputs: `self`. Calls `self.assertFalse`, `check`.
- [`EvaluationTests.test_role_and_member_overlap_any_deny_wins`](../test_policy_v2.py#L159) Inputs: `self`. Calls `document`, `rule`, `references`, `TargetReference`.
- [`EvaluationTests.test_role_deny_includes_everyone`](../test_policy_v2.py#L167) Inputs: `self`. Calls `document`, `rule`, `self.assertFalse`, `check`.
- [`EvaluationTests.test_scope_is_exact_and_unresolved_unrelated_rule_does_not_grant_or_deny`](../test_policy_v2.py#L171) Inputs: `self`. Calls `document`, `rule`, `self.assertTrue`, `check`.
- [`EvaluationTests.test_deleted_or_unverified_ref_quarantines_relevant_command`](../test_policy_v2.py#L177) Inputs: `self`. Calls `document`, `rule`, `self.assertEqual`, `check`.
- [`EvaluationTests.test_channel_deny_inherits_into_threads`](../test_policy_v2.py#L185) Inputs: `self`. Calls `document`, `rule`, `references`, `TargetReference`.
- [`EvaluationTests.test_thread_deny_is_exact_not_parent_or_other_threads`](../test_policy_v2.py#L192) Inputs: `self`. Calls `document`, `rule`, `references`, `TargetReference`.
- [`EvaluationTests.test_missing_thread_parent_and_malformed_channel_denied`](../test_policy_v2.py#L201) Inputs: `self`. Calls `actor`, `self.subTest`, `self.assertEqual`, `check`.
- [`EvaluationTests.test_missing_dm_or_stale_identity_denied`](../test_policy_v2.py#L211) Inputs: `self`. Calls `actor`, `frozenset`, `self.subTest`, `self.assertEqual`.
- [`EvaluationTests.test_missing_stale_or_cross_guild_policy_denied`](../test_policy_v2.py#L221) Inputs: `self`. Calls `document`, `self.subTest`, `self.assertEqual`, `check`.
- [`EvaluationTests.test_reference_proof_must_be_verified_current_and_same_guild`](../test_policy_v2.py#L231) Inputs: `self`. Calls `references`, `TargetReference`, `set`, `self.subTest`.
- [`EvaluationTests.test_configured_owner_cannot_bypass_hard_or_policy_denial`](../test_policy_v2.py#L240) Inputs: `self`. Calls `document`, `rule`, `references`, `TargetReference`.
- [`AliasTests.test_only_curated_read_only_alias_targets`](../test_policy_v2.py#L251) Inputs: `self`. Calls `self.subTest`, `self.assertFalse`, `alias_check`, `document`.
- [`AliasTests.test_alias_names_collisions_duplicates_and_args_rejected`](../test_policy_v2.py#L258) Inputs: `self`. Calls `self.subTest`, `self.assertFalse`, `alias_check`, `document`.
- [`AliasTests.test_alias_no_nested_execution_and_target_guard_binding`](../test_policy_v2.py#L268) Inputs: `self`. Calls `alias_check`, `self.assertTrue`, `self.assertEqual`, `self.assertIsNone`.
- [`AliasTests.test_alias_and_target_use_actual_invoker_and_same_policy`](../test_policy_v2.py#L279) Inputs: `self`. Calls `actor`, `references`, `TargetReference`, `document`.
- [`AliasTests.test_missing_target_reference_or_stale_policy_blocks_alias`](../test_policy_v2.py#L290) Inputs: `self`. Calls `document`, `rule`, `alias`, `self.assertEqual`.

## [test_policy_config_adapter_v2.py](../test_policy_config_adapter_v2.py)

Synthetic contract projection; no endpoint, runtime, or real identities.

- [`digest`](../test_policy_config_adapter_v2.py#L33) Inputs: `value`. Calls `json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode`, `json.dumps`, `hashlib.sha256(encoded).hexdigest`, `hashlib.sha256`.
- [`deny`](../test_policy_config_adapter_v2.py#L39) Inputs: `**targets`. Calls `list`, `targets.get`.
- [`desired`](../test_policy_config_adapter_v2.py#L44) Inputs: `*, denies=None, utilities=True`.
- [`envelope`](../test_policy_config_adapter_v2.py#L52) Inputs: `data=None, catalog=CATALOG`. Calls `copy.deepcopy`, `desired`, `digest`, `catalog.digest`.
- [`proof`](../test_policy_config_adapter_v2.py#L59) Inputs: `data=None`. Calls `envelope`, `CurrentMediaLease`.
- [`actor`](../test_policy_config_adapter_v2.py#L64) Inputs: `**kwargs`. Calls `replace`, `ActorContext`, `frozenset`.
- [`references`](../test_policy_config_adapter_v2.py#L69) Inputs: `*targets, **kwargs`. Calls `replace`, `ResolvedTargets`, `frozenset`.
- [`check`](../test_policy_config_adapter_v2.py#L73) Inputs: `data=None, capability=PING, **kwargs`. Calls `envelope`, `proof`, `actor`, `references`.
- [`AdapterTests.test_projection_preserves_every_typed_target_and_version`](../test_policy_config_adapter_v2.py#L83) Inputs: `self`. Calls `envelope`, `desired`, `deny`, `copy.deepcopy`.
- [`AdapterTests.test_exact_catalog_digest_and_qualified_capability`](../test_policy_config_adapter_v2.py#L102) Inputs: `self`. Calls `digest`, `sorted`, `self.assertEqual`, `CATALOG.digest`.
- [`AdapterTests.test_untrusted_catalog_subset_cannot_ignore_deny`](../test_policy_config_adapter_v2.py#L110) Inputs: `self`. Calls `MediaPolicyCatalog`, `CapabilityCatalog`, `frozenset`, `envelope`.
- [`AdapterTests.test_hard_denial_disables_projection_even_if_policy_allows`](../test_policy_config_adapter_v2.py#L119) Inputs: `self`. Calls `self.subTest`, `self.assertEqual`, `check`, `self.assertFalse`.
- [`AdapterTests.test_desired_disabled_module_cannot_be_authorized`](../test_policy_config_adapter_v2.py#L125) Inputs: `self`. Calls `envelope`, `desired`, `self.assertEqual`, `check`.
- [`AdapterTests.test_member_role_overlap_and_unresolved_refs`](../test_policy_config_adapter_v2.py#L130) Inputs: `self`. Calls `envelope`, `desired`, `deny`, `self.assertEqual`.
- [`AdapterTests.test_matching_held_nondefault_role_alone_denies`](../test_policy_config_adapter_v2.py#L141) Inputs: `self`. Calls `envelope`, `desired`, `deny`, `references`.
- [`AdapterTests.test_channel_and_thread_semantics_preserved`](../test_policy_config_adapter_v2.py#L149) Inputs: `self`. Calls `envelope`, `desired`, `deny`, `references`.
- [`AdapterTests.test_context_and_resolution_must_be_verified_current`](../test_policy_config_adapter_v2.py#L163) Inputs: `self`. Calls `actor`, `frozenset`, `self.subTest`, `self.assertFalse`.
- [`AdapterTests.test_missing_or_stale_current_lease_denies`](../test_policy_config_adapter_v2.py#L175) Inputs: `self`. Calls `proof`, `replace`, `self.subTest`, `self.assertEqual`.
- [`AdapterTests.test_envelope_mismatch_and_wrong_wire_types`](../test_policy_config_adapter_v2.py#L187) Inputs: `self`. Calls `envelope`, `self.subTest`, `self.assertFalse`, `check`.
- [`AdapterTests.test_changed_document_with_same_revision_and_digest_is_denied`](../test_policy_config_adapter_v2.py#L196) Inputs: `self`. Calls `envelope`, `copy.deepcopy`, `deny`, `self.assertFalse`.
- [`AdapterTests.test_shape_mismatch_cannot_drop_rules_or_activate_aliases`](../test_policy_config_adapter_v2.py#L204) Inputs: `self`. Calls `deny`, `int`, `str`, `self.subTest`.
- [`AdapterTests.test_aggregate_rule_cap_rejects_instead_of_truncating`](../test_policy_config_adapter_v2.py#L222) Inputs: `self`. Calls `frozenset`, `range`, `MediaPolicyCatalog`, `CapabilityCatalog`.

## [test_warning_points_v2.py](../test_warning_points_v2.py)

Synthetic V1 warning cases and isolated SQLite review-only fixtures.

- [`new_source`](../test_warning_points_v2.py#L32). Inputs: `cases, *, guild=GUILD, subject=MEMBER, action='warn', created=BASE + 1`.
- [`WarningPointsTests.setUp`](../test_warning_points_v2.py#L41). Inputs: `self`.
- [`WarningPointsTests.counts`](../test_warning_points_v2.py#L49). Inputs: `self`.
- [`WarningPointsTests.add`](../test_warning_points_v2.py#L53). Inputs: `self, ref, weight=2, policy=POLICY`.
- [`WarningPointsTests.review`](../test_warning_points_v2.py#L56). Inputs: `self`.
- [`WarningPointsTests.test_add_idempotent_and_v1_reason_history_untouched`](../test_warning_points_v2.py#L59). Inputs: `self`.
- [`WarningPointsTests.test_threshold_crossing_once_and_correction_can_cross_again`](../test_warning_points_v2.py#L73). Inputs: `self`.
- [`WarningPointsTests.test_wrong_guild_wrong_subject_wrong_policy`](../test_warning_points_v2.py#L98). Inputs: `self`.
- [`WarningPointsTests.test_same_case_number_separate_guilds_and_subjects`](../test_warning_points_v2.py#L115). Inputs: `self`.
- [`WarningPointsTests.test_non_applied_or_non_warning_rejected`](../test_warning_points_v2.py#L129). Inputs: `self`.
- [`WarningPointsTests.test_no_backfill_cutoff_or_future_case`](../test_warning_points_v2.py#L143). Inputs: `self`.
- [`WarningPointsTests.test_malformed_source_date_rejected`](../test_warning_points_v2.py#L152). Inputs: `self`.
- [`WarningPointsTests.test_disabled_missing_invalid_policy_and_denied_access`](../test_warning_points_v2.py#L161). Inputs: `self`.
- [`WarningPointsTests.test_staff_read_only_cannot_write`](../test_warning_points_v2.py#L189). Inputs: `self`.
- [`WarningPointsTests.test_weight_and_identifiers_strictly_bounded`](../test_warning_points_v2.py#L202). Inputs: `self`.
- [`WarningPointsTests.test_expiry_anchored_to_source_and_not_reset_by_correction`](../test_warning_points_v2.py#L216). Inputs: `self`.
- [`WarningPointsTests.test_void_and_optimistic_revision_audit`](../test_warning_points_v2.py#L243). Inputs: `self`.
- [`WarningPointsTests.test_noop_correction_and_invalid_reason_pagination`](../test_warning_points_v2.py#L269). Inputs: `self`.
- [`WarningPointsTests.test_source_reason_edit_does_not_rescore_and_missing_source_excluded`](../test_warning_points_v2.py#L288). Inputs: `self`.
- [`WarningPointsTests.test_mutated_noncanonical_source_date_cannot_count_or_be_corrected`](../test_warning_points_v2.py#L305). Inputs: `self`.
- [`WarningPointsTests.test_clock_before_source_never_returns_active_points`](../test_warning_points_v2.py#L331). Inputs: `self`.
- [`WarningPointsTests.test_atomic_rollback_if_audit_insert_fails`](../test_warning_points_v2.py#L344). Inputs: `self`.
- [`WarningPointsTests.test_schema_additive_idempotent_and_unknown_version_denied`](../test_warning_points_v2.py#L355). Inputs: `self`.
- [`WarningPointsTests.test_constructor_does_not_install_or_migrate`](../test_warning_points_v2.py#L370). Inputs: `self`.
- [`WarningPointsConcurrencyTests.setUp`](../test_warning_points_v2.py#L390). Inputs: `self`.
- [`WarningPointsConcurrencyTests.parallel`](../test_warning_points_v2.py#L399). Inputs: `self, count, operation`.
- [`WarningPointsConcurrencyTests.parallel.run`](../test_warning_points_v2.py#L402). Inputs: `index`.
- [`WarningPointsConcurrencyTests.test_duplicate_add_with_concurrent_retries`](../test_warning_points_v2.py#L415). Inputs: `self`.
- [`WarningPointsConcurrencyTests.test_distinct_concurrent_add_crosses_threshold_once`](../test_warning_points_v2.py#L423). Inputs: `self`.
- [`WarningPointsConcurrencyTests.test_concurrent_corrections_at_same_revision_allow_one_editor`](../test_warning_points_v2.py#L429). Inputs: `self`.
- [`WarningPointsConcurrencyTests.test_concurrent_corrections_at_same_revision_allow_one_editor.change`](../test_warning_points_v2.py#L434). Inputs: `store, i`.

## [test_anilist.py](../test_anilist.py)

Synthetic public API/clock/transport tests. No external HTTP or Discord.

- [`Clock.__init__`](../test_anilist.py#L26). Inputs: `self`.
- [`Clock.wall`](../test_anilist.py#L30). Inputs: `self`.
- [`Clock.monotonic`](../test_anilist.py#L33). Inputs: `self`.
- [`Clock.advance`](../test_anilist.py#L36). Inputs: `self, seconds`.
- [`media`](../test_anilist.py#L41). Inputs: `media_id=1, *, kind='ANIME', adult=False, title='Sample anime', event=None`.
- [`Response.__init__`](../test_anilist.py#L47). Inputs: `self, payload=None, *, status=200, headers=None, raw=None, content_type='application/json', declared=None`.
- [`Response.iter_chunked`](../test_anilist.py#L56). Async Inputs: `self, count`.
- [`Response.__aenter__`](../test_anilist.py#L60). Async Inputs: `self`.
- [`Response.__aexit__`](../test_anilist.py#L63). Async Inputs: `self, *_`.
- [`results`](../test_anilist.py#L67). Inputs: `*items`.
- [`Session.__init__`](../test_anilist.py#L72). Inputs: `self, *responses`.
- [`Session.post`](../test_anilist.py#L76). Inputs: `self, url, **kwargs`.
- [`ClientTests.setUp`](../test_anilist.py#L84). Inputs: `self`.
- [`ClientTests.client`](../test_anilist.py#L88). Inputs: `self, *responses`.
- [`ClientTests.test_lookup_uses_variables_and_renders_bounded_no_mentions`](../test_anilist.py#L92). Async Inputs: `self`.
- [`ClientTests.test_provider_titles_neutralize_links_invites_and_list_markers`](../test_anilist.py#L111). Async Inputs: `self`.
- [`ClientTests.test_empty_distinguished_from_malformed_and_adult_unknown`](../test_anilist.py#L120). Async Inputs: `self`.
- [`ClientTests.test_403_latches_across_clients_even_cache`](../test_anilist.py#L129). Async Inputs: `self`.
- [`ClientTests.test_retry_after_and_reset_respected_without_retry`](../test_anilist.py#L143). Async Inputs: `self`.
- [`ClientTests.test_graphql_429_respects_cooldown_and_partial_data_not_used`](../test_anilist.py#L157). Async Inputs: `self`.
- [`ClientTests.test_empty_budget_headers_pause_subsequent_queries`](../test_anilist.py#L167). Async Inputs: `self`.
- [`ClientTests.test_one_process_gate_serializes_clients`](../test_anilist.py#L179). Async Inputs: `self`.
- [`ClientTests.test_cache_expires_and_only_fixed_size_page`](../test_anilist.py#L186). Async Inputs: `self`.
- [`ClientTests.test_cache_stays_bounded_if_clock_and_gate_are_separate`](../test_anilist.py#L196). Async Inputs: `self`.
- [`ClientTests.test_response_limit_wrong_content_type_redirect_and_malformed_json`](../test_anilist.py#L207). Async Inputs: `self`.
- [`ClientTests.test_discovery_manga_season_and_selected_episodes`](../test_anilist.py#L219). Async Inputs: `self`.
- [`ClientTests.test_premiere_query_fixed_window_and_nonadult`](../test_anilist.py#L231). Async Inputs: `self`.
- [`ClientTests.test_premiere_confirm_only_prior_ids_and_preserve_past_replacements`](../test_anilist.py#L242). Async Inputs: `self`.
- [`ClientTests.test_lookup_id_and_next_schedule`](../test_anilist.py#L253). Async Inputs: `self`.
- [`ClientTests.test_server_outage_cools_down_without_retry`](../test_anilist.py#L262). Async Inputs: `self`.
- [`ClientTests.test_rate_budget_and_spacing`](../test_anilist.py#L273). Async Inputs: `self`.
- [`ClientTests.test_bad_inputs_never_call_http`](../test_anilist.py#L287). Async Inputs: `self`.
- [`ClientTests.test_production_session_has_no_cookie_or_proxy_auth`](../test_anilist.py#L296). Async Inputs: `self`.
- [`Schedule.__init__`](../test_anilist.py#L309). Inputs: `self, selected=(), premieres=()`.
- [`Schedule.selected_schedule`](../test_anilist.py#L315). Async Inputs: `self, ids, now`.
- [`Schedule.premieres`](../test_anilist.py#L323). Async Inputs: `self, now, confirm_ids=()`.
- [`DispatcherTests.setUp`](../test_anilist.py#L333). Inputs: `self`.
- [`DispatcherTests.tearDown`](../test_anilist.py#L344). Inputs: `self`.
- [`DispatcherTests.make_dispatcher`](../test_anilist.py#L348). Inputs: `self`.
- [`DispatcherTests.subscribe`](../test_anilist.py#L352). Inputs: `self, selected=(1,), premieres=False, channel=CHANNEL`.
- [`DispatcherTests.resolve`](../test_anilist.py#L356). Async Inputs: `self, guild, channel`.
- [`DispatcherTests.send`](../test_anilist.py#L359). Async Inputs: `self, destination, message, *, allowed_mentions, still_allowed`.
- [`DispatcherTests.tick`](../test_anilist.py#L367). Async Inputs: `self, **kwargs`.
- [`DispatcherTests.test_optin_future_observation_single_delivery_and_restart_dedup`](../test_anilist.py#L373). Async Inputs: `self`.
- [`DispatcherTests.test_uncertain_does_not_retry_after_restart`](../test_anilist.py#L389). Async Inputs: `self`.
- [`DispatcherTests.test_uncertain_does_not_retry_after_restart.uncertain`](../test_anilist.py#L394). Async Inputs: `*_, **__`.
- [`DispatcherTests.test_process_crash_claim_is_not_replayed`](../test_anilist.py#L409). Async Inputs: `self`.
- [`DispatcherTests.test_no_backfill_new_subscription_restart_and_stale_observation`](../test_anilist.py#L423). Async Inputs: `self`.
- [`DispatcherTests.test_preference_change_does_not_inherit_observation`](../test_anilist.py#L439). Async Inputs: `self`.
- [`DispatcherTests.test_no_config_permission_wrong_home_or_module_disabled`](../test_anilist.py#L448). Async Inputs: `self`.
- [`DispatcherTests.test_wrong_destination_or_revoke_during_resolve_no_send`](../test_anilist.py#L462). Async Inputs: `self`.
- [`DispatcherTests.test_wrong_destination_or_revoke_during_resolve_no_send.wrong`](../test_anilist.py#L467). Async Inputs: `guild, channel`.
- [`DispatcherTests.test_wrong_destination_or_revoke_during_resolve_no_send.revoke`](../test_anilist.py#L476). Async Inputs: `guild, channel`.
- [`DispatcherTests.test_preference_revoked_while_resolving_channel`](../test_anilist.py#L484). Async Inputs: `self`.
- [`DispatcherTests.test_preference_revoked_while_resolving_channel.changed`](../test_anilist.py#L489). Async Inputs: `guild, channel`.
- [`DispatcherTests.test_preference_revoked_after_claim_before_actual_send`](../test_anilist.py#L497). Async Inputs: `self`.
- [`DispatcherTests.test_preference_revoked_after_claim_before_actual_send.revoked`](../test_anilist.py#L502). Async Inputs: `destination, message, *, allowed_mentions, still_allowed`.
- [`DispatcherTests.test_selected_episode_rescheduled_outside_horizon_is_not_announced`](../test_anilist.py#L512). Async Inputs: `self`.
- [`DispatcherTests.test_selected_reclassified_adult_missing_or_unknown_never_announces`](../test_anilist.py#L521). Async Inputs: `self`.
- [`DispatcherTests.test_premiere_reclassified_or_missing_confirmation_never_announces`](../test_anilist.py#L545). Async Inputs: `self`.
- [`DispatcherTests.test_reschedule_timestamp_passing_during_api_response_drops_old_notice`](../test_anilist.py#L561). Async Inputs: `self`.
- [`DispatcherTests.test_reschedule_timestamp_passing_during_api_response_drops_old_notice.delayed`](../test_anilist.py#L567). Async Inputs: `ids, now`.
- [`DispatcherTests.test_uncertain_one_channel_does_not_block_other_destinations`](../test_anilist.py#L578). Async Inputs: `self`.
- [`DispatcherTests.test_uncertain_one_channel_does_not_block_other_destinations.partial`](../test_anilist.py#L585). Async Inputs: `destination, message, *, allowed_mentions, still_allowed`.
- [`DispatcherTests.test_reschedule_and_api_failure_drop_old_notice`](../test_anilist.py#L607). Async Inputs: `self`.
- [`DispatcherTests.test_premiere_digest_does_not_duplicate_selected_and_is_bounded`](../test_anilist.py#L622). Async Inputs: `self`.
- [`DispatcherTests.test_claim_capacity_fails_closed_without_eviction`](../test_anilist.py#L639). Async Inputs: `self`.
- [`DispatcherTests.test_state_created_private_and_symlink_refused`](../test_anilist.py#L653). Async Inputs: `self`.
- [`DispatcherTests.test_configuration_limits_and_idempotent_activation`](../test_anilist.py#L665). Async Inputs: `self`.

## [test_anilist_cog_v2.py](../test_anilist_cog_v2.py)

Static groups and synthetic permission/reply/worker tests; no Discord sync.

- [`Interaction.__init__`](../test_anilist_cog_v2.py#L32). Inputs: `self, guild=GUILD, actor=ACTOR`.
- [`Client.__init__`](../test_anilist_cog_v2.py#L39). Inputs: `self`.
- [`Client.close`](../test_anilist_cog_v2.py#L48). Async Inputs: `self`.
- [`Client.call`](../test_anilist_cog_v2.py#L51). Inputs: `self, *args`.
- [`Client.lookup`](../test_anilist_cog_v2.py#L59). Async Inputs: `self, *args`.
- [`Client.lookup_id`](../test_anilist_cog_v2.py#L63). Async Inputs: `self, *args`.
- [`Client.discover`](../test_anilist_cog_v2.py#L66). Async Inputs: `self, *args`.
- [`Client.seasonal`](../test_anilist_cog_v2.py#L70). Async Inputs: `self, *args`.
- [`Client.selected_schedule`](../test_anilist_cog_v2.py#L74). Async Inputs: `self, ids, now`.
- [`Client.premieres`](../test_anilist_cog_v2.py#L80). Async Inputs: `self, now, confirm_ids=()`.
- [`Authority.__init__`](../test_anilist_cog_v2.py#L86). Inputs: `self`.
- [`Authority.can_manage`](../test_anilist_cog_v2.py#L92). Async Inputs: `self, guild, actor`.
- [`Authority.destination`](../test_anilist_cog_v2.py#L96). Async Inputs: `self, guild, channel`.
- [`Authority.send`](../test_anilist_cog_v2.py#L99). Async Inputs: `self, destination, content, *, allowed_mentions, active, authorize`.
- [`AdapterTests.setUp`](../test_anilist_cog_v2.py#L107). Inputs: `self`.
- [`AdapterTests.policy`](../test_anilist_cog_v2.py#L133). Async Inputs: `self, interaction, capability, hard_allowed`.
- [`AdapterTests.worker_policy`](../test_anilist_cog_v2.py#L137). Async Inputs: `self, guild_id`.
- [`AdapterTests.sleep`](../test_anilist_cog_v2.py#L141). Async Inputs: `self, interval`.
- [`AdapterTests.asyncTearDown`](../test_anilist_cog_v2.py#L146). Async Inputs: `self`.
- [`AdapterTests.test_static_guild_groups_and_options_no_global_or_sync`](../test_anilist_cog_v2.py#L150). Async Inputs: `self`.
- [`AdapterTests.test_default_off_wrong_guild_and_stale_config_do_not_call_api`](../test_anilist_cog_v2.py#L177). Async Inputs: `self`.
- [`AdapterTests.test_lookup_next_season_and_rate_warning_ephemeral`](../test_anilist_cog_v2.py#L189). Async Inputs: `self`.
- [`AdapterTests.test_lookup_disabled_during_provider_await_suppresses_results`](../test_anilist_cog_v2.py#L204). Async Inputs: `self`.
- [`AdapterTests.test_wire3_shared_fixture_exact_anilist_catalog_and_worker_default`](../test_anilist_cog_v2.py#L212). Async Inputs: `self`.
- [`AdapterTests.test_all_static_capabilities_independently_gate_command_and_private_reply`](../test_anilist_cog_v2.py#L230). Async Inputs: `self`.
- [`AdapterTests.test_capability_default_denied_and_native_denial_cannot_be_overridden`](../test_anilist_cog_v2.py#L245). Async Inputs: `self`.
- [`AdapterTests.test_command_denied_after_metadata_await_or_native_permission_revoked`](../test_anilist_cog_v2.py#L264). Async Inputs: `self`.
- [`AdapterTests.test_command_denied_after_metadata_await_or_native_permission_revoked.revoke_native`](../test_anilist_cog_v2.py#L272). Async Inputs: `interaction, capability, hard_allowed`.
- [`AdapterTests.test_final_remote_proof_cannot_preserve_revoked_native_manager`](../test_anilist_cog_v2.py#L283). Async Inputs: `self`.
- [`AdapterTests.test_final_remote_proof_cannot_preserve_revoked_native_manager.revoke_on_final`](../test_anilist_cog_v2.py#L287). Async Inputs: `interaction, capability, hard_allowed`.
- [`AdapterTests.test_final_remote_proof_cannot_preserve_revoked_destination`](../test_anilist_cog_v2.py#L300). Async Inputs: `self`.
- [`AdapterTests.test_final_remote_proof_cannot_preserve_revoked_destination.revoke_on_final`](../test_anilist_cog_v2.py#L303). Async Inputs: `interaction, capability, hard_allowed`.
- [`AdapterTests.test_follow_denies_non_manager_and_other_guild_or_destination`](../test_anilist_cog_v2.py#L314). Async Inputs: `self`.
- [`AdapterTests.test_follow_rechecks_authority_after_provider_and_stale_config`](../test_anilist_cog_v2.py#L324). Async Inputs: `self`.
- [`AdapterTests.test_follow_unfollow_premiere_list_all_admin_private`](../test_anilist_cog_v2.py#L334). Async Inputs: `self`.
- [`AdapterTests.test_channel_prefs_revision_cas`](../test_anilist_cog_v2.py#L347). Async Inputs: `self`.
- [`AdapterTests.test_live_tick_rechecks_preference_at_send_boundary`](../test_anilist_cog_v2.py#L357). Async Inputs: `self`.
- [`AdapterTests.test_live_tick_rechecks_preference_at_send_boundary.revoke`](../test_anilist_cog_v2.py#L363). Async Inputs: `destination, content, *, allowed_mentions, active, authorize`.
- [`AdapterTests.test_actorless_worker_local_switch_remote_authority_and_no_history_on_reenable`](../test_anilist_cog_v2.py#L374). Async Inputs: `self`.
- [`AdapterTests.test_worker_authority_rejected_during_poll_clears_observation`](../test_anilist_cog_v2.py#L396). Async Inputs: `self`.
- [`AdapterTests.test_worker_rechecks_remote_authority_at_last_send_boundary`](../test_anilist_cog_v2.py#L408). Async Inputs: `self`.
- [`AdapterTests.test_worker_rechecks_remote_authority_at_last_send_boundary.revoke`](../test_anilist_cog_v2.py#L414). Async Inputs: `destination, content, *, allowed_mentions, active, authorize`.
- [`AdapterTests.test_worker_rechecks_destination_after_remote_authority_before_claim`](../test_anilist_cog_v2.py#L428). Async Inputs: `self`.
- [`AdapterTests.test_worker_rechecks_destination_after_remote_authority_before_claim.revoke_destination`](../test_anilist_cog_v2.py#L435). Async Inputs: `guild`.
- [`AdapterTests.test_worker_revoked_during_final_destination_lookup_cannot_claim`](../test_anilist_cog_v2.py#L447). Async Inputs: `self`.
- [`AdapterTests.test_worker_revoked_during_final_destination_lookup_cannot_claim.destination`](../test_anilist_cog_v2.py#L455). Async Inputs: `guild, channel`.
- [`AdapterTests.test_local_revocation_seen_during_send_latches_tick_even_if_reenabled`](../test_anilist_cog_v2.py#L479). Async Inputs: `self`.
- [`AdapterTests.test_local_revocation_seen_during_send_latches_tick_even_if_reenabled.revoke`](../test_anilist_cog_v2.py#L485). Async Inputs: `destination, content, *, allowed_mentions, active, authorize`.
- [`AdapterTests.test_supervised_worker_starts_once_after_ack_and_closes_owned_state`](../test_anilist_cog_v2.py#L498). Async Inputs: `self`.
- [`AdapterTests.test_403_worker_terminal_until_explicit_operator_recreation`](../test_anilist_cog_v2.py#L515). Async Inputs: `self`.
- [`AdapterTests.test_live_tick_uses_config_authority_and_no_mentions`](../test_anilist_cog_v2.py#L525). Async Inputs: `self`.
- [`DiscordAuthorityTests.setUp`](../test_anilist_cog_v2.py#L539). Inputs: `self`.
- [`DiscordAuthorityTests.test_native_owner_manage_server_and_wrong_actor`](../test_anilist_cog_v2.py#L549). Async Inputs: `self`.
- [`DiscordAuthorityTests.test_channel_resolution_and_send_recheck`](../test_anilist_cog_v2.py#L561). Async Inputs: `self`.
- [`DiscordAuthorityTests.test_channel_resolution_and_send_recheck.revoke_then_allow`](../test_anilist_cog_v2.py#L583). Async Inputs: ``.
- [`DiscordAuthorityTests.test_worker_revoked_during_final_channel_resolution_cannot_send`](../test_anilist_cog_v2.py#L593). Async Inputs: `self`.
- [`DiscordAuthorityTests.test_worker_revoked_during_final_channel_resolution_cannot_send.fetch_channel`](../test_anilist_cog_v2.py#L603). Async Inputs: `channel_id`.
- [`DiscordAuthorityTests.test_worker_revoked_during_final_channel_resolution_cannot_send.authorize`](../test_anilist_cog_v2.py#L608). Async Inputs: ``.

## [test_v2_integration.py](../test_v2_integration.py)

Synthetic integration boundary tests, never called by normal V1 startup.

- [`verified_media_contract`](../test_v2_integration.py#L72). Load two hash-pinned files in a temporary test package, not the bot runtime. Inputs: `root`.
- [`canonical_capability`](../test_v2_integration.py#L103). Inputs: `record`.
- [`SyntheticMediaAuthority.__init__`](../test_v2_integration.py#L120). Inputs: `self, contract, clock, desired`.
- [`SyntheticMediaAuthority.commit`](../test_v2_integration.py#L125). Inputs: `self, desired, *, initial=False`.
- [`SyntheticMediaAuthority.envelope`](../test_v2_integration.py#L132). Inputs: `self`.
- [`SyntheticMediaAuthority.lease`](../test_v2_integration.py#L141). Inputs: `self`.
- [`SyntheticMediaAuthority.validate`](../test_v2_integration.py#L151). Inputs: `self, value`.
- [`deny`](../test_v2_integration.py#L165). Inputs: `**values`.
- [`SyntheticBotCase.asyncSetUp`](../test_v2_integration.py#L173). Async Inputs: `self`.
- [`SyntheticBotCase.finish_bot`](../test_v2_integration.py#L189). Async Inputs: `self`.
- [`SyntheticBotCase.catalog`](../test_v2_integration.py#L194). Inputs: `self`.
- [`CurrentContractIntegrationTests.asyncSetUp`](../test_v2_integration.py#L206). Async Inputs: `self`.
- [`CurrentContractIntegrationTests.config_runtime`](../test_v2_integration.py#L218). Actual isolated runtime with reviewed validators and independent mock authority. Inputs: `self, *, status_overrides=None, transport_override=None`.
- [`CurrentContractIntegrationTests.config_runtime.transport`](../test_v2_integration.py#L221). Inputs: `poll`.
- [`CurrentContractIntegrationTests.config_runtime.assess`](../test_v2_integration.py#L231). Inputs: `prepared`.
- [`CurrentContractIntegrationTests.test_config_runtime_real_ping_callback_and_ack_gate`](../test_v2_integration.py#L258). Async Inputs: `self`.
- [`CurrentContractIntegrationTests.test_config_runtime_real_ping_callback_and_ack_gate.checked`](../test_v2_integration.py#L296). Async Inputs: `i, module, perm=None, target=None`.
- [`CurrentContractIntegrationTests.test_runtime_rejects_invalid_contract_and_blocks_readiness`](../test_v2_integration.py#L352). Inputs: `self`.
- [`CurrentContractIntegrationTests.test_actual_home_capabilities_match_independent_media_catalog`](../test_v2_integration.py#L372). Inputs: `self`.
- [`CurrentContractIntegrationTests.actor`](../test_v2_integration.py#L392). Inputs: `self, revision=None`.
- [`CurrentContractIntegrationTests.resolved`](../test_v2_integration.py#L404). Inputs: `self, *targets`.
- [`CurrentContractIntegrationTests.decision`](../test_v2_integration.py#L409). Inputs: `self, capability, *, hard_allowed=True, context=None, resolved=None`.
- [`CurrentContractIntegrationTests.test_actual_ping_callback_is_narrowed_by_validated_current_policy`](../test_v2_integration.py#L420). Async Inputs: `self`.
- [`CurrentContractIntegrationTests.test_actual_ping_callback_is_narrowed_by_validated_current_policy.checked`](../test_v2_integration.py#L438). Async Inputs: `interaction, module, perm=None, target=None`.
- [`CurrentContractIntegrationTests.test_current_contract_cannot_enable_reserved_features_or_authorize_aliases`](../test_v2_integration.py#L487). Inputs: `self`.
- [`CurrentContractIntegrationTests.test_test_only_anilist_installer_respects_current_reserved_off_contract`](../test_v2_integration.py#L502). Async Inputs: `self`.
- [`CurrentContractIntegrationTests.test_warning_schema_and_explicit_activation_remain_separate_review_only`](../test_v2_integration.py#L534). Inputs: `self`.
- [`StandaloneAniListGroupIntegrationTests.test_test_only_groups_preserve_original_home_commands_and_future_mock_gate`](../test_v2_integration.py#L617). Async Inputs: `self`.

## [cogs/__init__.py](../cogs/__init__.py)


## [config_runtime_v2.py](../config_runtime_v2.py)

- [`_match`](../config_runtime_v2.py#L37). Inputs: `pattern, value`.
- [`_snowflake`](../config_runtime_v2.py#L41). Inputs: `value`.
- [`_integer`](../config_runtime_v2.py#L45). Inputs: `value, minimum=1`.
- [`_canonical`](../config_runtime_v2.py#L49). Inputs: `value, limit`.
- [`_decode`](../config_runtime_v2.py#L60). Inputs: `raw`.
- [`_decode.pairs`](../config_runtime_v2.py#L64). Inputs: `items`.
- [`_decode.constant`](../config_runtime_v2.py#L72). Inputs: `_value`.
- [`_invocation_valid`](../config_runtime_v2.py#L98). Inputs: `evidence, interaction_id, capability, now`.
- [`PreparedSnapshot.envelope`](../config_runtime_v2.py#L124). A fresh copy. Mutating it cannot mutate the candidate. Inputs: `self`.
- [`AppliedSnapshot.module_active`](../config_runtime_v2.py#L134). Inputs: `self, module`.
- [`_normalize_statuses`](../config_runtime_v2.py#L145). Inputs: `statuses, catalog, desired`.
- [`ConfigRuntimeV2.__init__`](../config_runtime_v2.py#L175). Inputs: `self, *, mode, catalog, guild_id, instance_id, lease_epoch, last_ack_sequence, transport, validate_envelope, validate_ack, authority, status_resolver, clock, min_revision=1, previous_digest=None`.
- [`ConfigRuntimeV2._invalidate`](../config_runtime_v2.py#L208). Inputs: `self`.
- [`ConfigRuntimeV2._now`](../config_runtime_v2.py#L213). Inputs: `self`.
- [`ConfigRuntimeV2._poll`](../config_runtime_v2.py#L231). Inputs: `self`.
- [`ConfigRuntimeV2._lookup_authority`](../config_runtime_v2.py#L238). Schema 3 requires an exact independently checked revision and digest. Inputs: `self, revision, digest`.
- [`ConfigRuntimeV2._matches_authority`](../config_runtime_v2.py#L244). Inputs: `self, proof, revision, digest`.
- [`ConfigRuntimeV2._failed`](../config_runtime_v2.py#L252). Inputs: `self, generation, reason`.
- [`ConfigRuntimeV2.refresh`](../config_runtime_v2.py#L259). Fetch, validate and atomically apply a snapshot or leave V2 denied. Inputs: `self`.
- [`ConfigRuntimeV2._current`](../config_runtime_v2.py#L357). Fresh immutable snapshot and current authority, or (None, None). Inputs: `self`.
- [`ConfigRuntimeV2.invalidate`](../config_runtime_v2.py#L389). Close the optional runtime on an uncertain acknowledgement or shutdown. Inputs: `self`.
- [`ConfigRuntimeV2.local_snapshot`](../config_runtime_v2.py#L395). Metadata-only freshness check; never a remote authority proof. Inputs: `self`.
- [`ConfigRuntimeV2.current_snapshot`](../config_runtime_v2.py#L406). Fresh immutable readiness/config metadata, never command permission. Inputs: `self`.
- [`ConfigRuntimeV2.optional_module_ready`](../config_runtime_v2.py#L411). Extra readiness gate for optional workers, not their hard authorization. Inputs: `self, module`.
- [`ConfigRuntimeV2._allow_window_error`](../config_runtime_v2.py#L425). Inputs: `self, snapshot, generation, evidence, interaction_id, capability`.
- [`ConfigRuntimeV2.permit`](../config_runtime_v2.py#L442). Only narrow an existing hard guard for a managed canonical capability. Inputs: `self, capability, *, hard_allowed, interaction_id, evidence`.
- [`ConfigRuntimeV2.take_acknowledgement`](../config_runtime_v2.py#L504). Return the next applied revision acknowledgement at most once. Inputs: `self`.

## [private_reports_v2.py](../private_reports_v2.py)

- [`_int`](../private_reports_v2.py#L219). Inputs: `value, low, high`.
- [`_id`](../private_reports_v2.py#L223). Inputs: `value`.
- [`_opaque`](../private_reports_v2.py#L228). Inputs: `value, length, pattern`.
- [`_validate_body`](../private_reports_v2.py#L232). Inputs: `body`.
- [`_hash`](../private_reports_v2.py#L245). Inputs: `token`.
- [`_mac`](../private_reports_v2.py#L249). Inputs: `token, body, notify`.
- [`_transaction`](../private_reports_v2.py#L256). Inputs: `db`.
- [`_tables`](../private_reports_v2.py#L268). Inputs: `db`.
- [`_check_schema`](../private_reports_v2.py#L272). Inputs: `db`.
- [`install_schema`](../private_reports_v2.py#L280). Explicit additive installer for synthetic state. No V1 schema or user_version writes. Inputs: `db`.
- [`PrivateReports.__init__`](../private_reports_v2.py#L292). Inputs: `self, db, *, home_guild, clock=lambda: time.time_ns() // 1000000000`.
- [`PrivateReports._policy`](../private_reports_v2.py#L299). Inputs: `self, policy`.
- [`PrivateReports._member`](../private_reports_v2.py#L307). Inputs: `self, access, now`.
- [`PrivateReports._staff`](../private_reports_v2.py#L314). Inputs: `self, access, policy, now`.
- [`PrivateReports._worker`](../private_reports_v2.py#L324). Inputs: `self, access, now, *, retain=False`.
- [`PrivateReports._now`](../private_reports_v2.py#L331). Inputs: `self`.
- [`PrivateReports._operation`](../private_reports_v2.py#L341). Inputs: `self, policy, access, kind`.
- [`PrivateReports._cursor`](../private_reports_v2.py#L375). Inputs: `self`.
- [`PrivateReports._row`](../private_reports_v2.py#L380). Inputs: `self, ref, *, actor=None`.
- [`PrivateReports._snapshot`](../private_reports_v2.py#L391). Inputs: `self, row`.
- [`PrivateReports._rate`](../private_reports_v2.py#L400). Inputs: `self, actor, kind, now`.
- [`PrivateReports._audit`](../private_reports_v2.py#L411). Inputs: `self, report_id, actor, operation, now, *, flow=None`.
- [`PrivateReports._new_staff_action`](../private_reports_v2.py#L417). Inputs: `self, access`.
- [`PrivateReports._message`](../private_reports_v2.py#L424). Inputs: `self, report_id, kind, body, now`.
- [`PrivateReports._notify`](../private_reports_v2.py#L433). Inputs: `self, row, event, now`.
- [`PrivateReports._cancel_notifications`](../private_reports_v2.py#L440). Inputs: `self, report_id`.
- [`PrivateReports._drop_content`](../private_reports_v2.py#L446). Inputs: `self, report_id`.
- [`PrivateReports._sweep`](../private_reports_v2.py#L454). Inputs: `self, now`.
- [`PrivateReports.sweep`](../private_reports_v2.py#L476). Fixed retention cleanup, even while reporting is disabled; no content returned. Inputs: `self, worker`.
- [`PrivateReports.request_consent`](../private_reports_v2.py#L484). Inputs: `self, access, policy, body, *, notify=False`.
- [`PrivateReports.confirm`](../private_reports_v2.py#L505). Inputs: `self, access, policy, token, body, *, notify=False`.
- [`PrivateReports.status`](../private_reports_v2.py#L530). Submitter-only private status, including replies if still retained. Inputs: `self, access, policy, ref`.
- [`PrivateReports.withdraw`](../private_reports_v2.py#L535). Verified submitter may erase own retained content even when reporting is off. Inputs: `self, access, policy, ref`.
- [`PrivateReports.disable_notifications`](../private_reports_v2.py#L547). Inputs: `self, access, policy, ref`.
- [`PrivateReports.staff_read`](../private_reports_v2.py#L557). Inputs: `self, access, policy, ref`.
- [`PrivateReports.staff_reply`](../private_reports_v2.py#L564). Inputs: `self, access, policy, ref, body`.
- [`PrivateReports.staff_close`](../private_reports_v2.py#L576). Inputs: `self, access, policy, ref`.
- [`PrivateReports.staff_audit`](../private_reports_v2.py#L591). Inputs: `self, access, policy, ref, *, before_id=MAX_ROW_ID, limit=50`.
- [`PrivateReports.claim_notification`](../private_reports_v2.py#L603). Claim generic metadata once. Abandoned claims are never automatically retried. Inputs: `self, worker, policy`.
- [`PrivateReports._claim_valid`](../private_reports_v2.py#L620). Inputs: `self, claim`.
- [`PrivateReports.check_notification`](../private_reports_v2.py#L634). Future transport must recheck immediately before any send; this sends nothing. Inputs: `self, worker, policy, claim`.
- [`PrivateReports.finish_notification`](../private_reports_v2.py#L639). Inputs: `self, worker, policy, claim, *, outcome`.

## [test_config_runtime_v2.py](../test_config_runtime_v2.py)

- [`raw`](../test_config_runtime_v2.py#L34). Inputs: `value`.
- [`envelope`](../test_config_runtime_v2.py#L38). Inputs: `revision=5, utilities=True, denies=None`.
- [`authority_for`](../test_config_runtime_v2.py#L49). Inputs: `value`.
- [`actor`](../test_config_runtime_v2.py#L53). Inputs: `revision=5, **kwargs`.
- [`references`](../test_config_runtime_v2.py#L58). Inputs: `revision=5, *targets, **kwargs`.
- [`statuses`](../test_config_runtime_v2.py#L62). Inputs: `prepared, utility_state='active', utility_reason='none'`.
- [`validator_stub`](../test_config_runtime_v2.py#L69). Inputs: `document, *, guild_id, instance_id, lease_epoch, min_revision, previous_digest`.
- [`ack_stub`](../test_config_runtime_v2.py#L80). Inputs: `ack, *, expected, last_sequence, lease_current`.
- [`Harness.__init__`](../test_config_runtime_v2.py#L91). Inputs: `self, value=None, last_sequence=0`.
- [`Harness.transport`](../test_config_runtime_v2.py#L110). Inputs: `self, poll`.
- [`Harness.validate`](../test_config_runtime_v2.py#L116). Inputs: `self, value, **options`.
- [`Harness.validate_ack`](../test_config_runtime_v2.py#L121). Inputs: `self, value, **options`.
- [`Harness.authority`](../test_config_runtime_v2.py#L126). Inputs: `self`.
- [`Harness.status`](../test_config_runtime_v2.py#L129). Inputs: `self, prepared`.
- [`Harness.change`](../test_config_runtime_v2.py#L132). Inputs: `self, value`.
- [`Harness.permit`](../test_config_runtime_v2.py#L136). Inputs: `self, capability=PING, revision=5, **kwargs`.
- [`RuntimeTests.test_only_explicit_v2_mode_and_valid_binding`](../test_config_runtime_v2.py#L147). Inputs: `self`.
- [`RuntimeTests.test_no_lease_no_optional_execution_or_ack`](../test_config_runtime_v2.py#L162). Inputs: `self`.
- [`RuntimeTests.test_valid_application_immutable_snapshot_and_one_ack_sequence`](../test_config_runtime_v2.py#L170). Inputs: `self`.
- [`RuntimeTests.test_requires_hard_guard_and_managed_capability`](../test_config_runtime_v2.py#L194). Inputs: `self`.
- [`RuntimeTests.test_inactive_module_does_not_execute_even_if_desired_enabled`](../test_config_runtime_v2.py#L202). Inputs: `self`.
- [`RuntimeTests.test_invalid_status_cannot_ack_or_apply`](../test_config_runtime_v2.py#L211). Inputs: `self`.
- [`RuntimeTests.test_invalid_ack_validator_response_cannot_publish`](../test_config_runtime_v2.py#L227). Inputs: `self`.
- [`RuntimeTests.test_deadline_no_more_than_90_seconds_from_request_start`](../test_config_runtime_v2.py#L236). Inputs: `self`.
- [`RuntimeTests.test_deadline_no_more_than_90_seconds_from_request_start.slow`](../test_config_runtime_v2.py#L239). Inputs: `_poll`.
- [`RuntimeTests.test_response_received_at_deadline_never_applies`](../test_config_runtime_v2.py#L253). Inputs: `self`.
- [`RuntimeTests.test_response_received_at_deadline_never_applies.too_slow`](../test_config_runtime_v2.py#L256). Inputs: `_poll`.
- [`RuntimeTests.test_invalid_wire_response_never_refreshes_old_lease`](../test_config_runtime_v2.py#L264). Inputs: `self`.
- [`RuntimeTests.test_malformed_unknown_and_larger_lease_hint_rejected`](../test_config_runtime_v2.py#L279). Inputs: `self`.
- [`RuntimeTests.test_revision_floor_and_equivocation_even_after_failed_application`](../test_config_runtime_v2.py#L291). Inputs: `self`.
- [`RuntimeTests.test_resumed_lease_preserves_trusted_revision_floor`](../test_config_runtime_v2.py#L306). Inputs: `self`.
- [`RuntimeTests.test_malformed_or_stale_authority_immediately_revokes_optional_state`](../test_config_runtime_v2.py#L316). Inputs: `self`.
- [`RuntimeTests.test_policy_evaluation_requires_current_actor_roles_and_thread_parent`](../test_config_runtime_v2.py#L331). Inputs: `self`.
- [`RuntimeTests.test_invocation_evidence_is_bound_and_monotonically_fresh`](../test_config_runtime_v2.py#L346). Inputs: `self`.
- [`RuntimeTests.test_evaluation_pause_at_exact_evidence_cutoff_denies`](../test_config_runtime_v2.py#L366). Inputs: `self`.
- [`RuntimeTests.test_evaluation_pause_at_exact_evidence_cutoff_denies.advancing`](../test_config_runtime_v2.py#L372). Inputs: `*args, **kwargs`.
- [`RuntimeTests.test_evaluation_pause_at_exact_lease_cutoff_denies`](../test_config_runtime_v2.py#L386). Inputs: `self`.
- [`RuntimeTests.test_evaluation_pause_at_exact_lease_cutoff_denies.advancing`](../test_config_runtime_v2.py#L393). Inputs: `*args, **kwargs`.
- [`RuntimeTests.test_authority_revision_change_during_evaluation_denies`](../test_config_runtime_v2.py#L407). Inputs: `self`.
- [`RuntimeTests.test_authority_revision_change_during_evaluation_denies.changed`](../test_config_runtime_v2.py#L413). Inputs: `*args, **kwargs`.
- [`RuntimeTests.test_final_authority_lookup_can_expire_evidence`](../test_config_runtime_v2.py#L428). Inputs: `self`.
- [`RuntimeTests.test_final_authority_lookup_can_expire_evidence.advancing_authority`](../test_config_runtime_v2.py#L433). Inputs: ``.
- [`RuntimeTests.test_final_authority_lookup_can_expire_lease`](../test_config_runtime_v2.py#L443). Inputs: `self`.
- [`RuntimeTests.test_final_authority_lookup_can_expire_lease.advancing_authority`](../test_config_runtime_v2.py#L449). Inputs: ``.
- [`RuntimeTests.test_allow_recheck_preserves_new_generation_during_authority_lookup`](../test_config_runtime_v2.py#L460). Inputs: `self`.
- [`RuntimeTests.test_allow_recheck_preserves_new_generation_during_authority_lookup.pause_final_authority`](../test_config_runtime_v2.py#L469). Inputs: ``.
- [`RuntimeTests.test_evaluation_pause_below_both_cutoffs_can_allow`](../test_config_runtime_v2.py#L492). Inputs: `self`.
- [`RuntimeTests.test_evaluation_pause_below_both_cutoffs_can_allow.advancing`](../test_config_runtime_v2.py#L499). Inputs: `*args, **kwargs`.
- [`RuntimeTests.test_malformed_evaluator_return_fails_closed`](../test_config_runtime_v2.py#L511). Inputs: `self`.
- [`RuntimeTests.test_clock_backward_and_nonfinite_fail_closed`](../test_config_runtime_v2.py#L526). Inputs: `self`.
- [`RuntimeTests.test_ack_sequence_cannot_overflow`](../test_config_runtime_v2.py#L535). Inputs: `self`.
- [`RuntimeTests.test_older_concurrent_refresh_cannot_erase_newer_application`](../test_config_runtime_v2.py#L542). Inputs: `self`.
- [`RuntimeTests.test_older_concurrent_refresh_cannot_erase_newer_application.slow`](../test_config_runtime_v2.py#L549). Inputs: `_poll`.
- [`RuntimeTests.test_permit_inflight_cannot_return_from_replaced_snapshot`](../test_config_runtime_v2.py#L572). Inputs: `self`.
- [`RuntimeTests.test_permit_inflight_cannot_return_from_replaced_snapshot.slow_authority`](../test_config_runtime_v2.py#L580). Inputs: ``.
- [`RuntimeTests.test_transport_failure_does_not_fall_back_to_v1`](../test_config_runtime_v2.py#L601). Inputs: `self`.
- [`RuntimeTests.test_transport_failure_does_not_fall_back_to_v1.fail`](../test_config_runtime_v2.py#L605). Inputs: `_poll`.

## [test_private_reports_v2.py](../test_private_reports_v2.py)

- [`member`](../test_private_reports_v2.py#L27). Inputs: `now=BASE, *, flow='501', actor=MEMBER`.
- [`staff`](../test_private_reports_v2.py#L31). Inputs: `now=BASE, *, flow='601'`.
- [`worker`](../test_private_reports_v2.py#L36). Inputs: `now=BASE, **permissions`.
- [`PrivateReportTests.setUp`](../test_private_reports_v2.py#L41). Inputs: `self`.
- [`PrivateReportTests.count`](../test_private_reports_v2.py#L50). Inputs: `self, table`.
- [`PrivateReportTests.request`](../test_private_reports_v2.py#L53). Inputs: `self, access=None, body=BODY, *, notify=False, policy=POLICY`.
- [`PrivateReportTests.submit`](../test_private_reports_v2.py#L56). Inputs: `self, access=None, body=BODY, *, notify=False`.
- [`PrivateReportTests.test_preconsent_keeps_no_body_or_raw_token_and_single_use`](../test_private_reports_v2.py#L61). Inputs: `self`.
- [`PrivateReportTests.test_consent_bound_to_exact_actor_guild_flow_content_policy_and_opt_in`](../test_private_reports_v2.py#L83). Inputs: `self`.
- [`PrivateReportTests.test_expired_consent_and_stale_context_not_reused`](../test_private_reports_v2.py#L104). Inputs: `self`.
- [`PrivateReportTests.test_unverified_dm_cross_guild_and_unconfigured_fail_closed`](../test_private_reports_v2.py#L126). Inputs: `self`.
- [`PrivateReportTests.test_expiry_cleanup_survives_other_denied_confirmation`](../test_private_reports_v2.py#L145). Inputs: `self`.
- [`PrivateReportTests.test_everyone_role_rejected_even_with_native_permission`](../test_private_reports_v2.py#L158). Inputs: `self`.
- [`PrivateReportTests.test_body_limit_mentions_references_and_no_attachment_argument`](../test_private_reports_v2.py#L175). Inputs: `self`.
- [`PrivateReportTests.test_submitter_ownership_and_wrong_guild_all_reads_generic`](../test_private_reports_v2.py#L193). Inputs: `self`.
- [`PrivateReportTests.test_reviewer_requires_current_configured_role_and_hard_permission`](../test_private_reports_v2.py#L207). Inputs: `self`.
- [`PrivateReportTests.test_staff_read_reply_close_and_audit_no_notification_by_default`](../test_private_reports_v2.py#L233). Inputs: `self`.
- [`PrivateReportTests.test_rate_limits_requests_and_submissions_separate`](../test_private_reports_v2.py#L257). Inputs: `self`.
- [`PrivateReportTests.test_request_rate_exact_window_and_staff_rate`](../test_private_reports_v2.py#L273). Inputs: `self`.
- [`PrivateReportTests.test_withdraw_deletes_content_cancels_notifications_and_preserves_metadata`](../test_private_reports_v2.py#L289). Inputs: `self`.
- [`PrivateReportTests.test_notification_generic_opt_in_claim_once_uncertain_never_resent`](../test_private_reports_v2.py#L313). Inputs: `self`.
- [`PrivateReportTests.test_opt_out_abandoned_and_worker_role_is_not_staff`](../test_private_reports_v2.py#L336). Inputs: `self`.
- [`PrivateReportTests.test_active_content_expiry_and_metadata_deadline`](../test_private_reports_v2.py#L355). Inputs: `self`.
- [`PrivateReportTests.test_closed_content_expiry_max_seven_days_and_no_extension`](../test_private_reports_v2.py#L379). Inputs: `self`.
- [`PrivateReportTests.test_retention_worker_only_and_disabled_access_still_denied`](../test_private_reports_v2.py#L397). Inputs: `self`.
- [`PrivateReportTests.test_disabled_privacy_path_is_identity_bound_and_cannot_read_or_create`](../test_private_reports_v2.py#L412). Inputs: `self`.
- [`PrivateReportTests.test_clock_backward_fails_closed`](../test_private_reports_v2.py#L454). Inputs: `self`.
- [`PrivateReportTests.test_rollback_on_content_or_audit_failure_preserves_consent`](../test_private_reports_v2.py#L462). Inputs: `self`.
- [`PrivateReportTests.test_schema_version_additive_and_home_guild_hard_boundary`](../test_private_reports_v2.py#L478). Inputs: `self`.
- [`PrivateReportTests.test_constructor_does_not_install_and_partial_schema_rejected`](../test_private_reports_v2.py#L492). Inputs: `self`.
- [`PrivateReportConcurrencyTests.setUp`](../test_private_reports_v2.py#L508). Inputs: `self`.
- [`PrivateReportConcurrencyTests.parallel`](../test_private_reports_v2.py#L517). Inputs: `self, count, operation`.
- [`PrivateReportConcurrencyTests.parallel.run`](../test_private_reports_v2.py#L520). Inputs: `index`.
- [`PrivateReportConcurrencyTests.test_parallel_confirm_one_source_report`](../test_private_reports_v2.py#L532). Inputs: `self`.
- [`PrivateReportConcurrencyTests.test_parallel_confirm_one_source_report.confirm`](../test_private_reports_v2.py#L535). Inputs: `store, _`.
- [`PrivateReportConcurrencyTests.test_parallel_staff_reply_and_notification_claim_once`](../test_private_reports_v2.py#L548). Inputs: `self`.
- [`PrivateReportConcurrencyTests.test_parallel_staff_reply_and_notification_claim_once.reply`](../test_private_reports_v2.py#L552). Inputs: `store, _`.
## [discord_evidence_v2.py](../discord_evidence_v2.py)

- [`_snowflake`](../discord_evidence_v2.py#L46). Inputs: `value`.
- [`_text_id`](../discord_evidence_v2.py#L50). Inputs: `value`.
- [`_capability`](../discord_evidence_v2.py#L55). Inputs: `value`.
- [`_binding_key`](../discord_evidence_v2.py#L73). Inputs: `binding`.
- [`_command_key`](../discord_evidence_v2.py#L86). Inputs: `data`.
- [`_clock_value`](../discord_evidence_v2.py#L116). Inputs: `value`.
- [`_role_signature`](../discord_evidence_v2.py#L123). Inputs: `role`.
- [`_Resolution.__init__`](../discord_evidence_v2.py#L135). Inputs: `self, guild, roles, bot_id`.
- [`_Resolution._same_guild`](../discord_evidence_v2.py#L143). Inputs: `self, obj`.
- [`_Resolution.member`](../discord_evidence_v2.py#L148). Async Inputs: `self, member_id`.
- [`_Resolution.member_roles`](../discord_evidence_v2.py#L159). Inputs: `self, member`.
- [`_Resolution.channel`](../discord_evidence_v2.py#L181). Async Inputs: `self, channel_id`.
- [`_Resolution.parent`](../discord_evidence_v2.py#L192). Async Inputs: `self, thread`.
- [`_Resolution._private_thread_access`](../discord_evidence_v2.py#L202). Async Inputs: `thread, member, signed, fresh`.
- [`_Resolution.permissions`](../discord_evidence_v2.py#L212). Async Inputs: `self, channel, parent, member, signed, permissions`.
- [`_Resolution.target_reference`](../discord_evidence_v2.py#L228). Async Inputs: `self, kind, id`.
- [`DiscordEvidenceResolver.__init__`](../discord_evidence_v2.py#L249). Inputs: `self, *, mode, bot, guild_id, bindings, component_bindings=(), clock=time.monotonic`.
- [`DiscordEvidenceResolver._bound`](../discord_evidence_v2.py#L276). Inputs: `self, interaction, capability`.
- [`DiscordEvidenceResolver._snapshot_rules`](../discord_evidence_v2.py#L298). Inputs: `self, snapshot, capability, started`.
- [`DiscordEvidenceResolver._resolve`](../discord_evidence_v2.py#L332). Async Inputs: `self, interaction, capability, snapshot, started, perm, target`.
- [`DiscordEvidenceResolver._resolve.reference`](../discord_evidence_v2.py#L416). Async Inputs: `kind, id`.
- [`DiscordEvidenceResolver.resolve`](../discord_evidence_v2.py#L435). Complete current evidence or None; never substitutes for hard authorization. Async Inputs: `self, interaction, capability, snapshot, *, perm=None, target=None`.

## [media_contract/__init__.py](../media_contract/__init__.py)


## [media_contract/bot_configuration.py](../media_contract/bot_configuration.py)

- [`defaults`](../media_contract/bot_configuration.py#L31). Inputs: ``.
- [`validate`](../media_contract/bot_configuration.py#L37). Inputs: `data`.

## [media_contract/bot_configuration_v2.py](../media_contract/bot_configuration_v2.py)

- [`_record`](../media_contract/bot_configuration_v2.py#L110). Inputs: `value, fields, label`.
- [`_int`](../media_contract/bot_configuration_v2.py#L115). Inputs: `value, minimum, maximum, label`.
- [`_id`](../media_contract/bot_configuration_v2.py#L121). Inputs: `value, label, *, empty=False`.
- [`_hex`](../media_contract/bot_configuration_v2.py#L129). Inputs: `value, pattern, label`.
- [`_schema`](../media_contract/bot_configuration_v2.py#L135). Inputs: `value`.
- [`_text`](../media_contract/bot_configuration_v2.py#L139). Inputs: `value, maximum, label`.
- [`_canonical_json`](../media_contract/bot_configuration_v2.py#L147). Inputs: `value`.
- [`_bound`](../media_contract/bot_configuration_v2.py#L157). Inputs: `value, limit, label`.
- [`decode_json`](../media_contract/bot_configuration_v2.py#L165). Decode a bounded UTF-8 body; reject duplicate keys and non-JSON numbers. Inputs: `raw, max_bytes`.
- [`decode_json.pairs`](../media_contract/bot_configuration_v2.py#L170). Inputs: `items`.
- [`decode_json.constant`](../media_contract/bot_configuration_v2.py#L178). Inputs: `_value`.
- [`defaults`](../media_contract/bot_configuration_v2.py#L189). Inputs: ``.
- [`_setting`](../media_contract/bot_configuration_v2.py#L204). Inputs: `field, value`.
- [`_deny_ids`](../media_contract/bot_configuration_v2.py#L226). Inputs: `value`.
- [`validate_desired`](../media_contract/bot_configuration_v2.py#L235). Return a fresh, normalized snapshot; unknown or unsafe input fails closed. Inputs: `value`.
- [`canonical_desired`](../media_contract/bot_configuration_v2.py#L282). Inputs: `value`.
- [`desired_digest`](../media_contract/bot_configuration_v2.py#L286). Inputs: `value`.
- [`catalog_digest`](../media_contract/bot_configuration_v2.py#L290). Inputs: ``.
- [`from_v1`](../media_contract/bot_configuration_v2.py#L305). Preserve valid current intent. Unsafe legacy values require owner review. Inputs: `value`.
- [`legacy_preview`](../media_contract/bot_configuration_v2.py#L319). Offline parity test only. Refuse lossy conversion; never a V2 runtime fallback. Inputs: `value`.
- [`validate_lease_request`](../media_contract/bot_configuration_v2.py#L331). Validate a trusted service's request for an operator-gated lease. Inputs: `value, *, guild_id`.
- [`validate_poll`](../media_contract/bot_configuration_v2.py#L345). Check poll shape and its server-side authorized instance context. Inputs: `value, *, guild_id, instance_id, lease_epoch`.
- [`envelope`](../media_contract/bot_configuration_v2.py#L371). Build a canonical response from committed server state; no persistence. Inputs: `desired, *, guild_id, instance_id, lease_epoch, revision`.
- [`validate_envelope`](../media_contract/bot_configuration_v2.py#L387). Consumer validates context and content before atomically accepting a snapshot. Inputs: `value, *, guild_id, instance_id, lease_epoch, min_revision=1, previous_digest=None`.
- [`_supported`](../media_contract/bot_configuration_v2.py#L433). Inputs: `value, allowed, label`.
- [`supported_modules`](../media_contract/bot_configuration_v2.py#L443). Exact canonical nonreserved capability declaration, distinct from readiness. Inputs: `value`.
- [`supported_capabilities`](../media_contract/bot_configuration_v2.py#L448). Inputs: `modules, commands, workers`.
- [`validate_authority`](../media_contract/bot_configuration_v2.py#L457). Verify a metadata-only current-envelope authority request. Inputs: `value, *, expected`.
- [`validate_ack`](../media_contract/bot_configuration_v2.py#L475). Pure acknowledgement gate; caller must atomically fence and persist status only. Inputs: `value, *, expected, last_sequence, lease_current`.

## [media_transport_v2.py](../media_transport_v2.py)

- [`MediaTransportError.__init__`](../media_transport_v2.py#L33). Inputs: `self, reason, status=None`.
- [`_hex`](../media_transport_v2.py#L39). Inputs: `pattern, value`.
- [`_id`](../media_transport_v2.py#L43). Inputs: `value`.
- [`_revision`](../media_transport_v2.py#L47). Inputs: `value, minimum=1`.
- [`_origin`](../media_transport_v2.py#L51). Inputs: `value`.
- [`_canonical`](../media_transport_v2.py#L65). Inputs: `value, limit`.
- [`_decode`](../media_transport_v2.py#L76). Inputs: `raw, limit`.
- [`_decode.pairs`](../media_transport_v2.py#L80). Inputs: `items`.
- [`_decode.constant`](../media_transport_v2.py#L88). Inputs: `_`.
- [`_timeout`](../media_transport_v2.py#L99). Inputs: `value`.
- [`_session_safe`](../media_transport_v2.py#L106). Inputs: `session`.
- [`MediaConfigTransportV2.__init__`](../media_transport_v2.py#L132). Inputs: `self, *, mode, session, origin, guild_id, instance_id, config_key, contract, timeout_seconds=3.0`.
- [`MediaConfigTransportV2._config_metadata`](../media_transport_v2.py#L170). Inputs: `self`.
- [`MediaConfigTransportV2._binding_metadata`](../media_transport_v2.py#L174). Inputs: `self, binding`.
- [`MediaConfigTransportV2._same_fields`](../media_transport_v2.py#L181). Inputs: `value, expected`.
- [`MediaConfigTransportV2._post`](../media_transport_v2.py#L186). Async Inputs: `self, endpoint, payload, request_limit, response_limit`.
- [`MediaConfigTransportV2.acquire_lease`](../media_transport_v2.py#L231). Async Inputs: `self`.
- [`MediaConfigTransportV2._validated_envelope`](../media_transport_v2.py#L252). Inputs: `self, binding, value, min_revision=1, previous_digest=None`.
- [`MediaConfigTransportV2.poll`](../media_transport_v2.py#L289). Async Inputs: `self, binding, *, min_revision=1, previous_digest=None`.
- [`MediaConfigTransportV2.confirm_authority`](../media_transport_v2.py#L306). Fresh scoped server confirmation; no cached envelope self-proof. Async Inputs: `self, binding, revision, digest`.
- [`MediaConfigTransportV2.acknowledge`](../media_transport_v2.py#L319). Async Inputs: `self, binding, report, *, expected, last_sequence`.

## [test_discord_evidence_v2.py](../test_discord_evidence_v2.py)

- [`snow`](../test_discord_evidence_v2.py#L21). Inputs: `value`.
- [`SyntheticDiscord.__init__`](../test_discord_evidence_v2.py#L27). Inputs: `self`.
- [`SyntheticDiscord.__init__.get_thread_member`](../test_discord_evidence_v2.py#L57). Inputs: `id`.
- [`SyntheticDiscord.snapshot`](../test_discord_evidence_v2.py#L86). Inputs: `cap=CAP, rules=None, deadline=190, revision=4, guild=GUILD`.
- [`SyntheticDiscord.resolve`](../test_discord_evidence_v2.py#L93). Async Inputs: `self, cap=CAP, snapshot=None, **kwargs`.
- [`DiscordEvidenceTests.asyncSetUp`](../test_discord_evidence_v2.py#L99). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_complete_authoritative_context`](../test_discord_evidence_v2.py#L102). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_group_and_context_command_binding`](../test_discord_evidence_v2.py#L119). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_component_binding_exact`](../test_discord_evidence_v2.py#L129). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_wrong_guild_dm_or_wrong_capability`](../test_discord_evidence_v2.py#L137). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_signed_or_rest_permission_missing`](../test_discord_evidence_v2.py#L146). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_missing_role_target_or_actor_role_fails_closed`](../test_discord_evidence_v2.py#L155). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_deleted_member_foreign_channel_and_wrong_kind`](../test_discord_evidence_v2.py#L163). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_thread_parent_and_private_membership`](../test_discord_evidence_v2.py#L173). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_moderation_hierarchy_both_sides`](../test_discord_evidence_v2.py#L189). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_anilist_native_permission_no_extra_bot_privilege`](../test_discord_evidence_v2.py#L205). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_failed_fetch_cancels_sibling_tasks_before_return`](../test_discord_evidence_v2.py#L214). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_failed_fetch_cancels_sibling_tasks_before_return.fetch`](../test_discord_evidence_v2.py#L218). Async Inputs: `id`.
- [`DiscordEvidenceTests.test_expiry_and_snapshot_identity`](../test_discord_evidence_v2.py#L233). Async Inputs: `self`.
- [`DiscordEvidenceTests.test_expiry_and_snapshot_identity.roles`](../test_discord_evidence_v2.py#L237). Inputs: ``.

## [test_media_transport_v2.py](../test_media_transport_v2.py)

- [`wire`](../test_media_transport_v2.py#L23). Inputs: `value`.
- [`FakeContent.__init__`](../test_media_transport_v2.py#L28). Inputs: `self, body`.
- [`FakeContent.iter_chunked`](../test_media_transport_v2.py#L32). Async Inputs: `self, size`.
- [`FakeResponse.__init__`](../test_media_transport_v2.py#L42). Inputs: `self, body=b'{}', status=200, *, content_type='application/json', content_length=_DEFAULT_LENGTH, delay=0, headers=()`.
- [`FakeResponse.__aenter__`](../test_media_transport_v2.py#L51). Async Inputs: `self`.
- [`FakeResponse.__aexit__`](../test_media_transport_v2.py#L56). Async Inputs: `self, *_`.
- [`FakeSession.__init__`](../test_media_transport_v2.py#L61). Inputs: `self, handler`.
- [`FakeSession.post`](../test_media_transport_v2.py#L71). Inputs: `self, url, **kwargs`.
- [`ContractStub.catalog_digest`](../test_media_transport_v2.py#L87). Inputs: ``.
- [`ContractStub.desired_digest`](../test_media_transport_v2.py#L91). Inputs: `value`.
- [`ContractStub.validate_lease_request`](../test_media_transport_v2.py#L95). Inputs: `value, *, guild_id`.
- [`ContractStub.validate_poll`](../test_media_transport_v2.py#L101). Inputs: `value, *, guild_id, instance_id, lease_epoch`.
- [`ContractStub.validate_envelope`](../test_media_transport_v2.py#L109). Inputs: `cls, value, *, guild_id, instance_id, lease_epoch, min_revision=1, previous_digest=None`.
- [`ContractStub.validate_ack`](../test_media_transport_v2.py#L123). Inputs: `report, *, expected, last_sequence, lease_current`.
- [`envelope`](../test_media_transport_v2.py#L137). Inputs: `revision=4, epoch=2`.
- [`report`](../test_media_transport_v2.py#L144). Inputs: `expected`.
- [`Harness.__init__`](../test_media_transport_v2.py#L152). Inputs: `self`.
- [`Harness.make`](../test_media_transport_v2.py#L158). Inputs: `self, **kwargs`.
- [`Harness.respond`](../test_media_transport_v2.py#L165). Inputs: `self, url, request`.
- [`TransportTests.test_exact_private_config_transport_endpoints`](../test_media_transport_v2.py#L185). Async Inputs: `self`.
- [`TransportTests.test_construction_scope_origin_mode_session_fail_closed`](../test_media_transport_v2.py#L207). Async Inputs: `self`.
- [`TransportTests.test_proxy_and_compression_fail_before_body_read`](../test_media_transport_v2.py#L228). Async Inputs: `self`.
- [`TransportTests.test_invalid_lease_response_identity_schema_and_types`](../test_media_transport_v2.py#L253). Async Inputs: `self`.
- [`TransportTests.test_unexpected_status_does_not_read_response_or_redirect`](../test_media_transport_v2.py#L262). Async Inputs: `self`.
- [`TransportTests.test_duplicate_json_invalid_encoding_and_size`](../test_media_transport_v2.py#L274). Async Inputs: `self`.
- [`TransportTests.test_poll_revision_floor_and_digest_changes_denied`](../test_media_transport_v2.py#L284). Async Inputs: `self`.
- [`TransportTests.test_authority_requires_exact_current_response_and_new_request`](../test_media_transport_v2.py#L298). Async Inputs: `self`.
- [`TransportTests.test_ack_requires_valid_report_and_exact_receipt`](../test_media_transport_v2.py#L312). Async Inputs: `self`.
- [`TransportTests.test_new_lease_fences_old_binding`](../test_media_transport_v2.py#L328). Async Inputs: `self`.
- [`TransportTests.test_bounded_timeout_and_sanitized_transport_exception`](../test_media_transport_v2.py#L339). Async Inputs: `self`.
- [`TransportTests.test_bounded_timeout_and_sanitized_transport_exception.fail`](../test_media_transport_v2.py#L346). Inputs: `*_`.

## [test_v2_consumer.py](../test_v2_consumer.py)

- [`deny`](../test_v2_consumer.py#L25). Inputs: `**ids`.
- [`MediaFixture.__init__`](../test_v2_consumer.py#L32). Inputs: `self, clock, guild_id=GUILD`.
- [`MediaFixture.commit`](../test_v2_consumer.py#L46). Inputs: `self`.
- [`MediaFixture.acquire_lease`](../test_v2_consumer.py#L50). Async Inputs: `self`.
- [`MediaFixture.envelope`](../test_v2_consumer.py#L57). Inputs: `self`.
- [`MediaFixture.poll`](../test_v2_consumer.py#L61). Async Inputs: `self, binding`.
- [`MediaFixture.confirm_authority`](../test_v2_consumer.py#L72). Async Inputs: `self, binding, revision, digest`.
- [`MediaFixture.acknowledge`](../test_v2_consumer.py#L82). Async Inputs: `self, binding, report, *, expected, last_sequence`.
- [`ResolverFixture.__init__`](../test_v2_consumer.py#L95). Inputs: `self, clock`.
- [`ResolverFixture.resolve`](../test_v2_consumer.py#L101). Async Inputs: `self, interaction, capability, snapshot, *, perm=None, target=None`.
- [`GroupFixture.__init__`](../test_v2_consumer.py#L118). Inputs: `self`.
- [`SharedContractTests.test_exact_vendored_fixture_hash_and_contract`](../test_v2_consumer.py#L124). Inputs: `self`.
- [`V2EntryTests.asyncSetUp`](../test_v2_consumer.py#L148). Async Inputs: `self`.
- [`V2EntryTests.interaction`](../test_v2_consumer.py#L178). Inputs: `self, name='ping', guild=GUILD`.
- [`V2EntryTests.test_setup_syncs_only_after_exact_ack_and_preserves_protected_worker`](../test_v2_consumer.py#L184). Async Inputs: `self`.
- [`V2EntryTests.test_setup_syncs_only_after_exact_ack_and_preserves_protected_worker.sync`](../test_v2_consumer.py#L185). Async Inputs: `**kwargs`.
- [`V2EntryTests.test_actual_ping_and_policy_revoke_freshness_denials`](../test_v2_consumer.py#L206). Async Inputs: `self`.
- [`V2EntryTests.test_disabled_unsupported_commands_and_invalid_catalog_closed`](../test_v2_consumer.py#L237). Async Inputs: `self`.
- [`V2EntryTests.test_v2_startup_rejects_schema_catalog_lease_or_ack_failures_without_sync`](../test_v2_consumer.py#L250). Async Inputs: `self`.
- [`V2EntryTests.test_ack_uncertainty_and_worker_setting_gate`](../test_v2_consumer.py#L258). Async Inputs: `self`.
- [`V2EntryTests.test_actual_native_evidence_resolver_and_real_callback`](../test_v2_consumer.py#L272). Async Inputs: `self`.
- [`V2EntryTests.test_real_anilist_group_under_schema_three_and_revision_gate`](../test_v2_consumer.py#L310). Async Inputs: `self`.
- [`V2EntryTests.test_real_anilist_group_under_schema_three_and_revision_gate.revoke`](../test_v2_consumer.py#L355). Inputs: ``.
- [`V2EntryTests.test_real_scoped_transport_with_exact_media_wire_and_entrypoint`](../test_v2_consumer.py#L365). Async Inputs: `self`.
- [`V2EntryTests.test_real_scoped_transport_with_exact_media_wire_and_entrypoint.respond`](../test_v2_consumer.py#L371). Inputs: `url, options`.
- [`V2EntryTests.test_same_revision_refresh_and_lost_ack_sequence_recovery`](../test_v2_consumer.py#L413). Async Inputs: `self`.
- [`V2EntryTests.test_event_loop_resuming_after_evidence_cutoff_denies`](../test_v2_consumer.py#L429). Async Inputs: `self`.
- [`V2EntryTests.test_event_loop_resuming_after_evidence_cutoff_denies.delay_result`](../test_v2_consumer.py#L434). Async Inputs: `function, *args, **kwargs`.
- [`V2EntryTests.test_response_ack_precedes_slow_policy_and_real_followup_visibility`](../test_v2_consumer.py#L442). Async Inputs: `self`.
- [`V2EntryTests.test_response_ack_precedes_slow_policy_and_real_followup_visibility.ordered`](../test_v2_consumer.py#L449). Async Inputs: `interaction, *args, **kwargs`.
- [`V2EntryTests.test_response_ack_precedes_slow_policy_and_real_followup_visibility.actual`](../test_v2_consumer.py#L453). Inputs: `name`.
- [`V2EntryTests.test_response_ack_precedes_slow_policy_and_real_followup_visibility.actual.initial`](../test_v2_consumer.py#L456). Async Inputs: `*args, **kwargs`.
- [`V2EntryTests.test_unexpected_refresh_task_stop_immediately_closes_gate`](../test_v2_consumer.py#L482). Async Inputs: `self`.
- [`V2EntryTests.test_close_cancels_inflight_thread_bridge`](../test_v2_consumer.py#L491). Async Inputs: `self`.
- [`V2EntryTests.test_close_cancels_inflight_thread_bridge.waiting`](../test_v2_consumer.py#L495). Async Inputs: ``.
- [`V2EntryTests.test_every_legacy_home_callback_reaches_explicit_guard`](../test_v2_consumer.py#L508). Async Inputs: `self`.
- [`V2EntryTests.test_shutdown_drains_sdk_ingress_before_gateway_and_store_close`](../test_v2_consumer.py#L530). Async Inputs: `self`.
- [`V2EntryTests.test_shutdown_drains_sdk_ingress_before_gateway_and_store_close.protected_command`](../test_v2_consumer.py#L538). Async Inputs: `tree, interaction`.
- [`V2EntryTests.test_shutdown_drains_sdk_ingress_before_gateway_and_store_close.protected_event`](../test_v2_consumer.py#L545). Async Inputs: ``.
- [`V2EntryTests.test_shutdown_drains_sdk_ingress_before_gateway_and_store_close.gateway_close`](../test_v2_consumer.py#L555). Async Inputs: `bot`.
- [`V2EntryTests.test_shutdown_drains_sdk_ingress_before_gateway_and_store_close.store_close`](../test_v2_consumer.py#L558). Inputs: ``.
- [`V2EntryTests.test_sdk_finally_cleans_transient_on_command_exception`](../test_v2_consumer.py#L578). Async Inputs: `self`.
- [`V2EntryTests.test_sdk_finally_cleans_transient_on_command_exception.broken`](../test_v2_consumer.py#L583). Async Inputs: `tree, interaction`.
- [`V2EntryTests.test_reply_exception_still_cleans_only_transient_original`](../test_v2_consumer.py#L592). Async Inputs: `self`.
- [`V2EntryTests.test_protected_worker_cancellation_drains_before_state_close`](../test_v2_consumer.py#L607). Async Inputs: `self`.
- [`V2EntryTests.test_protected_worker_cancellation_drains_before_state_close.protected_worker`](../test_v2_consumer.py#L612). Async Inputs: ``.
- [`V2EntryTests.test_closed_bridge_refuses_and_closes_unscheduled_coroutine`](../test_v2_consumer.py#L630). Async Inputs: `self`.
- [`V2EntryTests.test_closed_bridge_refuses_and_closes_unscheduled_coroutine.work`](../test_v2_consumer.py#L633). Async Inputs: ``.
- [`V2EntryTests.test_unsupported_precheck_and_partial_help`](../test_v2_consumer.py#L640). Async Inputs: `self`.
- [`V2EntryTests.test_local_adapter_failure_does_not_acquire_lease`](../test_v2_consumer.py#L654). Async Inputs: `self`.
- [`V2EntryTests.test_ack_after_acquisition_fails_closed_and_closes_adapter`](../test_v2_consumer.py#L661). Async Inputs: `self`.
- [`V2EntryTests.test_gateway_ready_starts_worker_directly_without_another_poll`](../test_v2_consumer.py#L671). Async Inputs: `self`.
- [`V2EntryTests.test_explicit_lease_conflict_does_not_fall_back`](../test_v2_consumer.py#L681). Async Inputs: `self`.

## [test_warning_cog_v2.py](../test_warning_cog_v2.py)

- [`WarningAdapterTests.setUp`](../test_warning_cog_v2.py#L25). Inputs: `self`.
- [`WarningAdapterTests.record`](../test_warning_cog_v2.py#L47). Async Inputs: `self, revision=1, subject=int(MEMBER)`.
- [`WarningAdapterTests.test_record_and_private_command_flow`](../test_warning_cog_v2.py#L51). Async Inputs: `self`.
- [`WarningAdapterTests.test_disabled_missing_invalid_role_native_or_deny`](../test_warning_cog_v2.py#L75). Async Inputs: `self`.
- [`WarningAdapterTests.test_wrong_guild_actor_member_revision_and_age`](../test_warning_cog_v2.py#L95). Async Inputs: `self`.
- [`WarningAdapterTests.test_config_changes_while_fetching_authority`](../test_warning_cog_v2.py#L113). Async Inputs: `self`.
- [`WarningAdapterTests.test_config_changes_while_fetching_authority.staff`](../test_warning_cog_v2.py#L114). Async Inputs: `*args`.
- [`WarningAdapterTests.test_correction_requires_current_revision`](../test_warning_cog_v2.py#L121). Async Inputs: `self`.
- [`WarningAdapterTests.test_group_installs_only_home_and_callback_uses_adapter`](../test_warning_cog_v2.py#L129). Async Inputs: `self`.
- [`WarningAdapterTests.test_native_permission_and_current_role_required_no_owner_bypass`](../test_warning_cog_v2.py#L142). Async Inputs: `self`.

## [v2_consumer.py](../v2_consumer.py)

- [`statuses`](../v2_consumer.py#L50). Report implemented paths, not gateway health or provider availability. Inputs: `prepared`.
- [`V2Consumer.__init__`](../v2_consumer.py#L67). Inputs: `self, bot, transport, resolver, state_path, *, clock=time.monotonic, anilist_factory=None`.
- [`V2Consumer._bridge`](../v2_consumer.py#L87). Only invoked by the off-loop policy engine; never block Discord I/O. Inputs: `self, coroutine`.
- [`V2Consumer._bridge.only_while_open`](../v2_consumer.py#L91). Async Inputs: ``.
- [`V2Consumer._bridge.close_unscheduled`](../v2_consumer.py#L112). Inputs: `_`.
- [`V2Consumer._poll`](../v2_consumer.py#L125). Inputs: `self, request`.
- [`V2Consumer._authority`](../v2_consumer.py#L133). Inputs: `self, revision, digest`.
- [`V2Consumer._register_commands`](../v2_consumer.py#L136). Map actual installed command objects to the canonical manifest. Inputs: `self`.
- [`V2Consumer._command_type`](../v2_consumer.py#L178). Inputs: `value`.
- [`V2Consumer._adapter`](../v2_consumer.py#L182). Inputs: `self`.
- [`V2Consumer.initialize`](../v2_consumer.py#L200). Acquire and apply current compatible config before a Discord tree sync. Async Inputs: `self`.
- [`V2Consumer.refresh`](../v2_consumer.py#L219). Disable execution while refreshing; require confirmed ack before reopening. Async Inputs: `self`.
- [`V2Consumer._local`](../v2_consumer.py#L256). Inputs: `self`.
- [`V2Consumer.enabled`](../v2_consumer.py#L262). Inputs: `self, guild_id`.
- [`V2Consumer.worker_active`](../v2_consumer.py#L266). Inputs: `self, guild_id`.
- [`V2Consumer.worker_enabled`](../v2_consumer.py#L271). Async Inputs: `self, guild_id`.
- [`V2Consumer.permit`](../v2_consumer.py#L278). Async Inputs: `self, interaction, capability, *, hard_allowed, perm=None, target=None`.
- [`V2Consumer.legacy_capability`](../v2_consumer.py#L302). Inputs: `self, interaction, module`.
- [`V2Consumer.legacy_ready`](../v2_consumer.py#L307). Metadata-only denial before native role/hierarchy checks; never grants access. Inputs: `self, interaction, module`.
- [`V2Consumer.begin_response`](../v2_consumer.py#L313). Meet Discord response timing while preserving private denials/public success. Async Inputs: `self, interaction, module`.
- [`V2Consumer.permit_legacy`](../v2_consumer.py#L328). Async Inputs: `self, interaction, module, *, perm=None, target=None`.
- [`V2Consumer.permit_anilist`](../v2_consumer.py#L332). Async Inputs: `self, interaction, capability, hard_allowed`.
- [`V2Consumer.catalog`](../v2_consumer.py#L336). Public, non-authorizing catalog. No private settings or role IDs. Inputs: `self`.
- [`V2Consumer._run`](../v2_consumer.py#L356). Async Inputs: `self`.
- [`V2Consumer.start`](../v2_consumer.py#L362). Async Inputs: `self`.
- [`V2Consumer._refresh_stopped`](../v2_consumer.py#L369). Inputs: `self, task`.
- [`V2Consumer.gateway_ready`](../v2_consumer.py#L378). Start eligible delivery directly on gateway readiness (idempotent adapter). Async Inputs: `self`.
- [`V2Consumer.close`](../v2_consumer.py#L387). Async Inputs: `self`.

## [warning_cog_v2.py](../warning_cog_v2.py)

- [`snowflake`](../warning_cog_v2.py#L19). Inputs: `value`.
- [`bounded`](../warning_cog_v2.py#L23). Inputs: `value, minimum, maximum`.
- [`WarningConfig.valid`](../warning_cog_v2.py#L35). Inputs: `self, guild_id`.
- [`DiscordWarningAuthority.__init__`](../warning_cog_v2.py#L57). Inputs: `self, bot, home_guild`.
- [`DiscordWarningAuthority.staff`](../warning_cog_v2.py#L62). Async Inputs: `self, guild_id, actor_id, reviewer_role_id`.
- [`WarningAdapter.__init__`](../warning_cog_v2.py#L83). Inputs: `self, points, authority, *, home_guild, configuration=None, allows=None, reply=send_reply`.
- [`WarningAdapter.active_config`](../warning_cog_v2.py#L91). Inputs: `self, guild_id`.
- [`WarningAdapter._authorize`](../warning_cog_v2.py#L100). Async Inputs: `self, interaction, operation`.
- [`WarningAdapter._defer`](../warning_cog_v2.py#L122). Async Inputs: `self, interaction`.
- [`WarningAdapter._reply`](../warning_cog_v2.py#L126). Async Inputs: `self, interaction, message, *, warning=False`.
- [`WarningAdapter._run`](../warning_cog_v2.py#L130). Async Inputs: `self, interaction, operation, action`.
- [`WarningAdapter._ref`](../warning_cog_v2.py#L144). Inputs: `access, case_number, member`.
- [`WarningAdapter._point_text`](../warning_cog_v2.py#L150). Inputs: `point`.
- [`WarningAdapter.summary`](../warning_cog_v2.py#L156). Async Inputs: `self, interaction, member`.
- [`WarningAdapter.summary.read`](../warning_cog_v2.py#L157). Inputs: `access, policy`.
- [`WarningAdapter.case`](../warning_cog_v2.py#L170). Async Inputs: `self, interaction, member, case_number`.
- [`WarningAdapter.correct`](../warning_cog_v2.py#L175). Async Inputs: `self, interaction, member, case_number, weight, revision, reason`.
- [`WarningAdapter.void`](../warning_cog_v2.py#L181). Async Inputs: `self, interaction, member, case_number, revision, reason`.
- [`WarningAdapter.record_applied`](../warning_cog_v2.py#L187). Internal post-commit hook only; caller captures revision before V1 warning. Async Inputs: `self, interaction, case_number, subject_id, *, expected_policy_revision`.
- [`group`](../warning_cog_v2.py#L222). Construct static commands without sync, registration or schema changes. Inputs: `adapter`.
- [`group.points`](../warning_cog_v2.py#L230). Async Inputs: `i: discord.Interaction, member: discord.Member`.
- [`group.case`](../warning_cog_v2.py#L234). Async Inputs: `i: discord.Interaction, member: discord.Member, case_number: CaseNumber`.
- [`group.correct`](../warning_cog_v2.py#L238). Async Inputs: `i: discord.Interaction, member: discord.Member, case_number: CaseNumber, weight: Weight, revision: CaseNumber, reason: Reason`.
- [`group.void`](../warning_cog_v2.py#L243). Async Inputs: `i: discord.Interaction, member: discord.Member, case_number: CaseNumber, revision: CaseNumber, reason: Reason`.
- [`install_warning_group`](../warning_cog_v2.py#L250). Explicit home-only installation; caller owns sync and rollout gates. Inputs: `tree, adapter`.
## [v2_ingress.py](../v2_ingress.py)

- [`cleanup_pending_response`](../v2_ingress.py#L17). Best-effort cleanup of only our transient private checking response. Async Inputs: `interaction`.
- [`V2CommandTree._call`](../v2_ingress.py#L32). Async Inputs: `self, interaction`.
- [`V2CommandTree._dispatch_error`](../v2_ingress.py#L43). Async Inputs: `self, interaction, error`.
