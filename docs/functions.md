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

- [`Bridge.__init__`](../main.py#L30) Inputs: `self, session, origin, guild, member_key, publisher_key`.
- [`Bridge.call`](../main.py#L36) Async Inputs: `self, scope, action, **data`. Calls `self.session.post`, `BridgeError`, `response.json`, `value.get`.
- [`Bridge.member`](../main.py#L64) Async Inputs: `self, action, interaction, **data`. Calls `BridgeError`, `self.call`.
- [`gigabytes`](../main.py#L70). Formats stored byte totals for display in command replies. Inputs: `size`.
- [`allowed_channel`](../main.py#L74). Checks that the announcement destination belongs to the guild and can receive embeds. Inputs: `channel, guild, member`. Calls `channel.permissions_for`.
- [`EvanescentBot.__init__`](../main.py#L82) Inputs: `self, bridge, guild_id, state_path=None, *, alert_targets=frozenset(), owner_discord_id=None`. Calls `frozenset`, `discord.Intents.none`, `os.getenv`, `SNOWFLAKE.fullmatch`.
- [`EvanescentBot.__init__.command_error`](../main.py#L101) Async Inputs: `interaction, error`. Calls `LOG.warning`, `type`, `send_reply`.
- [`EvanescentBot.setup_hook`](../main.py#L116) Async Inputs: `self`. Calls `self.tree.sync`, `sorted`, `discord.Object`, `self.announce.start`.
- [`EvanescentBot.is_home_owner`](../main.py#L134) Inputs: `self, interaction`.
- [`EvanescentBot.refuse_owner`](../main.py#L140) Async Inputs: `self, interaction`. Calls `send_reply`.
- [`EvanescentBot.register_commands`](../main.py#L143) Inputs: `self`.
- [`EvanescentBot.register_commands.reply`](../main.py#L144) Async Inputs: `interaction, action, formatter, **data`. Calls `self.is_home_owner`, `self.refuse_owner`, `interaction.response.defer`, `formatter`.
- [`EvanescentBot.register_commands.link`](../main.py#L162) Async Inputs: `interaction: discord.Interaction, code: str`. Calls `reply`, `code.strip`, `self.tree.command`, `app_commands.default_permissions`.
- [`EvanescentBot.register_commands.link.lambda at line 163`](../main.py#L163) Inputs: `_`.
- [`EvanescentBot.register_commands.storage`](../main.py#L169) Async Inputs: `interaction: discord.Interaction`. Calls `reply`, `self.tree.command`, `app_commands.default_permissions`.
- [`EvanescentBot.register_commands.storage.lambda at line 173`](../main.py#L173) Inputs: `row`. Calls `gigabytes`.
- [`EvanescentBot.register_commands.host`](../main.py#L183) Async Inputs: `interaction: discord.Interaction`. Calls `reply`, `self.tree.command`, `app_commands.default_permissions`.
- [`EvanescentBot.register_commands.host.overview`](../main.py#L184) Inputs: `result`. Calls `gigabytes`, `discord.utils.escape_markdown`, `lines.append`, `row.get`.
- [`EvanescentBot.register_commands.pending`](../main.py#L206) Inputs: `result`.
- [`EvanescentBot.register_commands.invite`](../main.py#L213) Async Inputs: `interaction: discord.Interaction, email: str`. Calls `reply`, `email.strip`, `self.tree.command`, `app_commands.default_permissions`.
- [`EvanescentBot.register_commands.account`](../main.py#L229) Async Inputs: `interaction: discord.Interaction, member_id: int, operation: app_commands.Choice[str]`. Calls `reply`, `self.tree.command`, `app_commands.choices`, `app_commands.Choice`.
- [`EvanescentBot.register_commands.confirm`](../main.py#L246) Async Inputs: `interaction: discord.Interaction, code: str`. Calls `reply`, `code.strip`, `self.tree.command`, `app_commands.default_permissions`.
- [`EvanescentBot.register_commands.confirm.completed`](../main.py#L247) Inputs: `result`.
- [`EvanescentBot.register_commands.channel`](../main.py#L266) Async Inputs: `interaction: discord.Interaction, destination: discord.TextChannel`. Calls `self.is_home_owner`, `self.refuse_owner`, `allowed_channel`, `send_reply`.
- [`EvanescentBot.register_commands.channel.lambda at line 286`](../main.py#L286) Inputs: `_`.
- [`EvanescentBot.announce`](../main.py#L291) Async Inputs: `self`. Calls `self.claim_notice`, `LOG.warning`, `self.send_notice`, `self.bridge.call`.
- [`EvanescentBot.claim_notice`](../main.py#L312) Async Inputs: `self`. Calls `self.bridge.call`, `BridgeError`, `type`, `row.get`.
- [`EvanescentBot.send_notice`](../main.py#L330) Async Inputs: `self, row`. Calls `self.fetch_channel`, `allowed_channel`, `self.bridge.call`, `all`.
- [`EvanescentBot.wait_until_online`](../main.py#L365) Async Inputs: `self`. Calls `self.wait_until_ready`.
- [`EvanescentBot.on_member_join`](../main.py#L368) Async Inputs: `self, member`. Calls `self.modules.member_join`.
- [`EvanescentBot.on_member_remove`](../main.py#L372) Async Inputs: `self, member`. Calls `self.modules.member_remove`.
- [`EvanescentBot.on_message`](../main.py#L376) Async Inputs: `self, message`. Calls `self.modules.message`.
- [`EvanescentBot.on_voice_state_update`](../main.py#L380) Async Inputs: `self, member, before, after`. Calls `self.modules.voice`.
- [`EvanescentBot.on_raw_message_delete`](../main.py#L384) Async Inputs: `self, payload`. Calls `self.modules.log`.
- [`EvanescentBot.on_raw_message_edit`](../main.py#L389) Async Inputs: `self, payload`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_role_create`](../main.py#L393) Async Inputs: `self, role`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_role_delete`](../main.py#L397) Async Inputs: `self, role`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_role_update`](../main.py#L401) Async Inputs: `self, before, after`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_channel_create`](../main.py#L405) Async Inputs: `self, channel`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_channel_delete`](../main.py#L409) Async Inputs: `self, channel`. Calls `self.modules.log`.
- [`EvanescentBot.on_guild_channel_update`](../main.py#L413) Async Inputs: `self, before, after`. Calls `self.modules.log`.
- [`EvanescentBot.close`](../main.py#L417) Async Inputs: `self`. Calls `self.announce.cancel`, `loop.cancel`, `self.modules.store.close`.
- [`main`](../main.py#L427) Async No declared inputs. Calls `os.environ.get`, `urlsplit`, `SNOWFLAKE.fullmatch`, `SECRET.fullmatch`.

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

Registers optional commands and handles their settings, permission checks, and background work.

- [`Modules.__init__`](../modules.py#L30) Inputs: `self, bot, state_path`. Calls `Store`, `ModerationCases`, `os.getenv`, `ValueError`.
- [`Modules.guild`](../modules.py#L58) Inputs: `self`. Calls `self.bot.get_guild`.
- [`Modules.enabled`](../modules.py#L61) Inputs: `self, module`. Calls `time.monotonic`.
- [`Modules.channel`](../modules.py#L64) Inputs: `self, key`. Calls `guild.get_channel`.
- [`Modules.role`](../modules.py#L68) Inputs: `self, key`. Calls `guild.get_role`, `role.is_default`, `any`, `channel.overwrites_for`.
- [`Modules.send`](../modules.py#L77) Async Inputs: `self, interaction, message, **options`. Calls `send_reply`.
- [`Modules.check`](../modules.py#L80) Async Inputs: `self, interaction, module, perm=None, target=None`. Calls `self.enabled`, `self.send`, `self.bot.is_home_owner`.
- [`Modules.defer`](../modules.py#L99) Async Inputs: `self, interaction`. Calls `interaction.response.is_done`, `interaction.response.defer`.
- [`Modules.case_lines`](../modules.py#L104) Inputs: `rows`. Calls `discord.utils.escape_markdown`.
- [`Modules.apply_case`](../modules.py#L111) Async Inputs: `self, interaction, member, action, reason, perform=None`. Calls `clean_reason`, `self.send`, `self.defer`, `self.cases.begin`.
- [`Modules.log`](../modules.py#L140) Async Inputs: `self, message`. Calls `self.enabled`, `self.channel`, `channel.send`, `LOG.warning`.
- [`Modules.install`](../modules.py#L151) Inputs: `self`. Calls `os.getenv`.
- [`Modules.install.command`](../modules.py#L153) Inputs: `name, description`. Calls `tree.command`.
- [`Modules.install.ban`](../modules.py#L157). Ban a member. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `self.check`, `self.apply_case`, `command`.
- [`Modules.install.ban.lambda at line 161`](../modules.py#L161) Inputs: `audit_reason`. Calls `member.ban`.
- [`Modules.install.kick`](../modules.py#L165). Kick a member. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `self.check`, `self.apply_case`, `command`.
- [`Modules.install.kick.lambda at line 168`](../modules.py#L168) Inputs: `audit_reason`. Calls `member.kick`.
- [`Modules.install.timeout`](../modules.py#L172). Timeout a member; zero minutes removes it. Async Inputs: `i: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 0, 40320], reason: str`. Calls `self.check`, `self.defer`, `member.timeout`, `timedelta`.
- [`Modules.install.warn`](../modules.py#L180). Record a moderation warning. Async Inputs: `i: discord.Interaction, member: discord.Member, reason: str`. Calls `self.check`, `self.apply_case`, `command`.
- [`Modules.install.history`](../modules.py#L185). View recent moderation cases for a member. Async Inputs: `i: discord.Interaction, member: discord.Member`. Calls `self.check`, `self.cases.list`, `self.store.items`, `self.case_lines`.
- [`Modules.install.cases`](../modules.py#L196). List moderation cases, including departed members. Async Inputs: `i: discord.Interaction, user_id: str='', before: app_commands.Range[int, 1] | None=None`. Calls `self.check`, `user_id.strip`, `re.fullmatch`, `self.send`.
- [`Modules.install.case`](../modules.py#L212). View a moderation case and its latest reason edits. Async Inputs: `i: discord.Interaction, number: app_commands.Range[int, 1]`. Calls `self.check`, `self.cases.get`, `self.send`, `self.cases.edits`.
- [`Modules.install.case_edit`](../modules.py#L235). Correct a reason without overwriting its edit history. Async Inputs: `i: discord.Interaction, number: app_commands.Range[int, 1], reason: str`. Calls `self.check`, `self.cases.revise`, `self.bot.is_home_owner`, `self.send`.
- [`Modules.install.purge`](../modules.py#L250). Delete recent messages in this channel. Async Inputs: `i: discord.Interaction, count: app_commands.Range[int, 1, 100]`. Calls `self.check`, `i.response.defer`, `i.channel.purge`, `self.log`.
- [`Modules.install.purge.lambda at line 253`](../modules.py#L253) Inputs: `m`.
- [`Modules.install.slowmode`](../modules.py#L258). Set channel slowmode in seconds. Async Inputs: `i: discord.Interaction, seconds: app_commands.Range[int, 0, 21600]`. Calls `self.check`, `self.defer`, `i.channel.edit`, `self.send`.
- [`Modules.install.lock_channel`](../modules.py#L264) Async Inputs: `i, locked`. Calls `self.check`, `self.defer`, `i.channel.overwrites_for`, `self.store.get`.
- [`Modules.install.lock`](../modules.py#L285). Lock the default role's send permission. Async Inputs: `i: discord.Interaction`. Calls `lock_channel`, `command`.
- [`Modules.install.unlock`](../modules.py#L289). Restore the previous default-role send permission. Async Inputs: `i: discord.Interaction`. Calls `lock_channel`, `command`.
- [`Modules.install.userinfo`](../modules.py#L293). View basic member information. Async Inputs: `i: discord.Interaction, user: discord.User`. Calls `self.check`, `self.send`, `user.created_at.timestamp`, `command`.
- [`Modules.install.avatar`](../modules.py#L299). View a profile avatar. Async Inputs: `i: discord.Interaction, user: discord.User`. Calls `self.check`, `self.send`, `command`.
- [`Modules.install.banner`](../modules.py#L305). View a profile banner. Async Inputs: `i: discord.Interaction, user: discord.User`. Calls `self.check`, `asyncio.wait_for`, `self.bot.fetch_user`, `self.send`.
- [`Modules.install.serverinfo`](../modules.py#L315). View server information and statistics. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `command`.
- [`Modules.install.ping`](../modules.py#L322). Check bot latency. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `command`.
- [`Modules.install.uptime`](../modules.py#L327). Check how long the bot has been running. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `timedelta`, `time.monotonic`.
- [`Modules.install.timestamp`](../modules.py#L332). Create a Discord timestamp from an ISO 8601 date. Async Inputs: `i: discord.Interaction, date: str`. Calls `self.check`, `datetime.fromisoformat`, `dt.timestamp`, `self.send`.
- [`Modules.install.my_ping`](../modules.py#L348) Async Inputs: `i: discord.Interaction`. Calls `self.enabled`, `self.send`, `tree.command`, `app_commands.allowed_installs`.
- [`Modules.install.my_avatar`](../modules.py#L357) Async Inputs: `i: discord.Interaction`. Calls `self.enabled`, `self.send`, `tree.command`, `app_commands.allowed_installs`.
- [`Modules.install.universal_bookmark`](../modules.py#L367) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `self.enabled`, `self.store.put`, `self.send`, `tree.context_menu`.
- [`Modules.install.my_bookmarks`](../modules.py#L377) Async Inputs: `i: discord.Interaction`. Calls `self.enabled`, `self.send`, `self.store.items`, `tree.command`.
- [`Modules.install.help_command`](../modules.py#L384). List enabled modules. Async Inputs: `i: discord.Interaction`. Calls `self.enabled`, `self.send`, `command`.
- [`Modules.install.poll`](../modules.py#L393). Create a two-option poll. Async Inputs: `i: discord.Interaction, question: str, first: str, second: str`. Calls `self.check`, `discord.Poll`, `timedelta`, `p.add_answer`.
- [`Modules.install.afk`](../modules.py#L402). Set or clear your AFK status. Async Inputs: `i: discord.Interaction, reason: str=''`. Calls `self.check`, `self.afk.pop`, `self.send`, `command`.
- [`Modules.install.afk_status`](../modules.py#L411). Check a member's AFK status. Async Inputs: `i: discord.Interaction, member: discord.Member`. Calls `self.check`, `self.send`, `self.afk.get`, `command`.
- [`Modules.install.remind`](../modules.py#L416). Schedule a personal DM reminder. Async Inputs: `i: discord.Interaction, minutes: app_commands.Range[int, 1, 43200], text: str`. Calls `self.check`, `sum`, `job.get`, `self.store.items`.
- [`Modules.install.schedule`](../modules.py#L425). Schedule a one-time channel announcement. Async Inputs: `i: discord.Interaction, channel: discord.TextChannel, minutes: app_commands.Range[int, 1, 43200], text: str, repeat_minutes: app_commands.Range[int, 60, 43200] | None=None`. Calls `self.check`, `channel.permissions_for`, `uuid.uuid4`, `self.store.put`.
- [`Modules.install.cancel`](../modules.py#L432). Cancel your scheduled job or a server announcement. Async Inputs: `i: discord.Interaction, job_id: str`. Calls `self.check`, `self.store.get`, `job.get`, `self.store.delete`.
- [`Modules.install.custom_set`](../modules.py#L441). Save an administrator-defined text response. Async Inputs: `i: discord.Interaction, name: str, text: str`. Calls `self.check`, `re.fullmatch`, `self.send`, `self.store.put`.
- [`Modules.install.custom`](../modules.py#L449). Run a saved text response. Async Inputs: `i: discord.Interaction, name: str`. Calls `self.check`, `self.store.get`, `self.send`, `command`.
- [`Modules.install.custom_delete`](../modules.py#L458). Remove a custom response. Async Inputs: `i: discord.Interaction, name: str`. Calls `self.check`, `self.store.delete`, `self.send`, `command`.
- [`Modules.install.bookmark`](../modules.py#L464) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `self.check`, `self.store.put`, `self.send`, `tree.context_menu`.
- [`Modules.install.bookmarks`](../modules.py#L470). View your private message bookmarks. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `self.store.items`, `command`.
- [`Modules.install.bookmark_delete`](../modules.py#L475). Remove a private bookmark. Async Inputs: `i: discord.Interaction, message_id: str`. Calls `self.check`, `self.store.delete`, `self.send`, `command`.
- [`Modules.install.role`](../modules.py#L481). Toggle the self-service role. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.toggle_role`, `command`.
- [`Modules.install.panel`](../modules.py#L486). Post a self-service role button. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.send`, `self.role_view`, `command`.
- [`Modules.install.ticket`](../modules.py#L492). Open a private support ticket. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `self.channel`, `self.send`, `self.defer`.
- [`Modules.install.transcript`](../modules.py#L503). Export the messages you can see in this ticket. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `next`, `self.store.items`, `self.send`.
- [`Modules.install.close_ticket`](../modules.py#L520). Close a ticket channel. Async Inputs: `i: discord.Interaction`. Calls `self.check`, `next`, `self.store.items`, `self.send`.
- [`Modules.install.translate`](../modules.py#L531). Translate explicitly supplied text using configured provider. Async Inputs: `i: discord.Interaction, language: str, text: str, consent: bool`. Calls `self.check`, `self.send`, `self.translate`, `command`.
- [`Modules.install.report`](../modules.py#L538) Async Inputs: `i: discord.Interaction, message: discord.Message`. Calls `self.check`, `self.defer`, `self.log`, `self.send`.
- [`Modules.open_ticket`](../modules.py#L544) Async Inputs: `self, i, category`. Calls `self.store.get`, `i.guild.get_channel`, `self.send`, `discord.PermissionOverwrite`.
- [`Modules.role_view`](../modules.py#L557) Inputs: `self`. Calls `RoleView`.
- [`Modules.role_view.RoleView.__init__`](../modules.py#L560) Inputs: `self`.
- [`Modules.role_view.RoleView.toggle`](../modules.py#L563) Async Inputs: `self, interaction, button`. Calls `modules.check`, `modules.toggle_role`, `discord.ui.button`.
- [`Modules.toggle_role`](../modules.py#L568) Async Inputs: `self, i`. Calls `self.role`, `self.send`, `self.defer`, `i.user.remove_roles`.
- [`Modules.translate`](../modules.py#L579) Async Inputs: `self, i, language, text`. Calls `os.getenv`, `origin.startswith`, `re.fullmatch`, `self.send`.
- [`Modules.sync_moderation`](../modules.py#L593) Async Inputs: `self`. Calls `self.bot.is_ready`, `self.moderation_sync.run`, `LOG.warning`, `tasks.loop`.
- [`Modules.check_appeals`](../modules.py#L602) Async Inputs: `self`. Calls `self.bot.is_ready`, `self.appeals.run`, `LOG.warning`, `tasks.loop`.
- [`Modules.refresh`](../modules.py#L611) Async Inputs: `self`. Calls `os.getenv`, `self.bot.is_ready`, `response.raise_for_status`, `validate`.
- [`Modules.dispatch`](../modules.py#L628) Async Inputs: `self`. Calls `self.enabled`, `self.store.items`, `self.guild.get_channel`, `self.store.delete`.
- [`Modules.feeds`](../modules.py#L669) Async Inputs: `self`. Calls `self.enabled`, `self.channel`, `sources.append`, `sources.extend`.
- [`Modules.member_join`](../modules.py#L714) Async Inputs: `self, member`. Calls `self.log`, `self.enabled`, `self.channel`, `channel.send`.
- [`Modules.member_remove`](../modules.py#L738) Async Inputs: `self, member`. Calls `self.log`, `self.channel`, `self.enabled`, `channel.send`.
- [`Modules.message`](../modules.py#L745) Async Inputs: `self, message`. Calls `self.enabled`, `time.monotonic`, `self.messages.clear`, `recent.append`.
- [`Modules.voice`](../modules.py#L767) Async Inputs: `self, member, before, after`. Calls `self.enabled`, `self.channel`, `member.guild.create_voice_channel`, `self.store.put`.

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
