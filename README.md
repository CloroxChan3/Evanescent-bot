# Evanescent Discord bridge

Check your Evanescent Media storage from Discord. Media replies are private and the bridge is scoped to one home server. Optional moderation alerts are the only feature that posts across servers.

| Command | What it does |
| --- | --- |
| `/link` | Redeems a five-minute code from Media → Settings → Discord. Enter it as a slash-command option, not a normal message. |
| `/storage` | Shows your own used and remaining storage. |
| `/host-invite` | Request a 48-hour Media invite. The signup link is shown only to the confirmed owner. |
| `/host-account` | Request suspension, restoration, or deletion by member ID. |
| `/host-confirm` | Enter the eight-digit code from your verified Media email. |
| `/host-storage` | Shows the Media owner's total, member usage by handle, and pending invite count. It doesn't expose emails, files, or links. |
| `/blog-channel` | Sets the announcement channel. Requires Manage Server in Discord, a linked Media owner account, and a channel the bot can post in. |

The owner can also set or disable the channel on the website after MFA. Website channel setup takes a channel ID; the bot checks the actual permission before it posts. The Discord app needs **View Channel**, **Send Messages**, and **Embed Links** only in the announcement channel. Don't grant Administrator or enable Message Content. Use the `bot` and `applications.commands` install scopes. See [Discord's permission guide](https://discord.com/developers/docs/topics/permissions).

## What gets posted

Only a post published after a channel is set is queued. No backlog. Saving edits doesn't announce it again, and unpublishing cancels a pending notice. Changing the channel cancels notices that haven’t reached the send step. The bot checks the destination and publication status again just before posting. An in-flight send can finish. The bot sends the title, summary and public URL, with mentions off.

The website shows each notice's status. A missing channel or permission is a failure. A change you make before sending is a cancellation. If Discord might have accepted the message, the website marks it uncertain and the bot does not retry. Unpublishing after a notice has already been sent does not remove that Discord message. Keep the Media dashboard for deleting individual files and inspecting private uploads. The bot can request member account changes, but it can’t open any private file.

## Local setup

1. Generate two independent random URL-safe 32-byte tokens with Python's `secrets.token_urlsafe(32)`. Put them in the service environment as `EVANESCENT_DISCORD_MEMBER_KEY` and `EVANESCENT_DISCORD_PUBLISHER_KEY`. Set `EVANESCENT_DISCORD_GUILD_ID` to the one approved server's Discord ID. Missing member or publisher key or guild ID disables those bridge services. Generate a third independent `EVANESCENT_DISCORD_OWNER_KEY` for owner-only API commands; leave it unset to disable owner API commands without disabling ordinary linking or publishing. Keep all keys and the bot token out of Git and chat.
2. In `app/`, point `SHAREX_STATE` at a fresh local directory, then run `python manage.py migrate` and start Django on `127.0.0.1:8000`. Use synthetic accounts. The public Blog host does not serve the bot API.
3. In this repository, install `requirements.lock` in a separate virtual environment. The bot needs the same guild ID/API keys, plus `DISCORD_BOT_TOKEN`. Set `EVANESCENT_MEDIA_ORIGIN=http://127.0.0.1:8000` for local testing. Run `python main.py` only after the bot owner approves a test-server install. For the production hostname, omit the origin override.
4. Run `python -m unittest -v` in this repository and `python manage.py test host` in `app/`. Tests use fake Discord replies. A real server still needs an install and a permission check before production.

## API boundary

This API is for the trusted bot, not for a public client. The bot takes the actor ID from the Discord interaction, never from a text option. Its member key can assert that identity for linking and personal storage only. A separate owner service key is used at `/api/discord/v1/owner/` for owner-only actions, never falling back to the member scope. Keep both keys on the bot host and rotate them if exposed. Discord roles don't replace Media account checks. When a security action rotates the Media session, unlink Discord and link it again. The separate publisher key can only claim and acknowledge public blog notices. Browser actions still need a signed-in Media session and CSRF; owner settings also need MFA.

Start with one worker and configure its destination before publishing. Restrict the bot API routes to the bot’s network at the proxy before deploying; don’t expose them to the Internet when the bot and Media share a server. Don't log bearer tokens, link codes, or receipts. Keep the existing release approval and rollback process for the website migration and bot service.


## Owner actions

Use the member ID from `/host-storage`. Media emails a one-time code from its configured no-reply address to your verified owner address. It expires after five minutes or five wrong guesses, and only approves the operation you requested. A new request replaces the previous code. Paste the code into `/host-confirm`, not a channel message. The bot never emails invitations to the invitee.

Suspension stops sign-in and revokes upload keys. Deletion also turns off share links and starts a 30-day recovery window. Restore access before the deadline if needed; old share links and keys stay off. The website retains files privately during recovery. Set up a daily `python manage.py purge_deleted_members --apply` job only after staging and approving the release. It removes expired inactive member accounts and retries queued individual vault removals, not backups. Run it without `--apply` to see counts without deleting anything.

## Modular server features

The existing Media commands keep their original identity checks, owner email approval, and publisher key. Server modules are separate and default **off**. The module configuration is fetched from the owner-only dashboard at `https://img.evanescent.cool/admin/bot/`; the apex site can link there without sharing session cookies. Modules are scoped to the configured home server. Optional global user-install commands are restricted to non-administrative utilities.

Set a dedicated independent 43-character secret, `EVANESCENT_DISCORD_CONFIG_KEY`, in **both** services. With the key absent or configuration stale for 90 seconds, new modules fail closed. The existing Media bridge still works. The dashboard shows configuration sync, not guaranteed gateway health.

| Module | Commands or events |
| --- | --- |
| Moderation | ban, kick, timeout, warn, history, purge, slowmode, lock, unlock |
| AutoMod | Message-rate detection, blocked terms, common links; join-rate alert (not an automatic raid lockdown) |
| Logs | Member joins/leaves, message edits/deletes (IDs only), role and channel changes, reports, moderation events |
| Welcome | Configurable welcome/farewell messages |
| Roles | Automatic zero-permission role, self-service role and persistent button |
| Voice | Join-to-create temporary channel and empty-room cleanup |
| Utilities | avatar, banner, userinfo, serverinfo, ping, uptime, timestamp, poll, AFK and AFK status, help |
| Tickets | Private channel, explicit transcript export (latest 500 messages, no attachments), close |
| Scheduled | Personal DM reminder, one-time or recurring channel announcement, cancel |
| Bookmarks | Private message context-menu bookmark, list, delete |
| Custom | Saved administrator-defined text responses |
| Feeds | Approved RSS feeds, public GitHub latest release and default-branch commit polling; no backlog |
| Translation | Consent-required explicit text via configured HTTPS LibreTranslate-compatible endpoint |

Modules need granular Discord permissions (Manage Messages, Moderate Members, Kick/Ban Members, Manage Roles, Manage Channels, Move Members, Read Message History as applicable). Do not grant Administrator. Enable the **Server Members** privileged intent in Discord's developer portal and set `EVANESCENT_MEMBER_INTENT=1` for joins, welcomes, autoroles. Enable the **Message Content** privileged intent and set `EVANESCENT_MESSAGE_INTENT=1` for content filtering and ticket transcripts. Configure logging with a private moderation-only channel for join-rate alerts and reports. Role automation rejects any role with server permissions or explicit channel permission grants. Temporary rooms inherit the lobby's category visibility. Members with explicit channel permissions may still send in a locked default-role channel.

Global user-install utilities are opt-in with `EVANESCENT_USER_INSTALL=1`; enable User Install in the Developer Portal. Commands: `/my-ping`, `/my-avatar`, `/my-bookmarks`, and Save private bookmark. Translation requires `EVANESCENT_TRANSLATION_URL` (prefer a self-hosted LibreTranslate HTTPS endpoint); only submit text you are permitted to share. No message context-menu translation sends other people's text automatically. The bot stores bookmark URLs, warnings, pending jobs, custom responses, feed cursors and temporary channel IDs in `EVANESCENT_BOT_STATE` (default `state/bot.sqlite3`). Protect/backup that file, do not commit it, and configure deletion/retention policies before a public rollout. No raw chat bodies are collected by event logs. Ticket transcripts are explicitly exported by a participant, not retained in bot storage.

Run one bot process per state database. Test on a private server first; live Discord and production web deployment require separate approval and credentials. If upgrading from the bridge-only release, install the website migration first. Bot modules default off; enable one at a time after checking permissions. Community engagement systems (leveling, starboard, birthday automation, giveaways and daily questions) are excluded.

### Built-in feature registry (V2 phase 1)

The bot still uses the existing Discord application-command tree and the same
13 dashboard switches, default off. Each command-owning feature has a small
registration file in [`cogs/`](cogs), with a static allowlist in
[`cogs/registry.py`](cogs/registry.py). These are built-in feature registrars,
not dynamically loaded third-party extensions. The registry records command
ownership from the actual tree registrations. AutoMod, welcome, voice and feeds
are explicitly listed as hook-only features; their existing handlers and
background tasks remain in the `Modules` runtime facade for phase 1. The
facade also retains the permissions, store, worker, and configuration boundaries.
Media and federation command registration and independent service scopes are
unchanged.

Commands are registered once at startup. Dashboard switches gate execution, not
command registration, so toggling does not trigger a Discord sync or dynamically
unload a cog. Running background tasks retain their existing invocation checks;
switching does not cancel already-started work. Malformed successful config
responses, explicit configuration access denial and missing credentials disable
modules until a valid refresh; transport failures retain only the bounded,
90-second last-valid snapshot. No new permission or storage schema is introduced.

`/help` remains public in the home guild and shows the read-only module catalog:
configured on/off (or last known state) and available, disabled, stale or
unavailable. Here “available” means enabled with fresh valid settings, not that
Discord permissions, a configured resource or an external provider are healthy.
No private configuration values or owner command details are exposed.

To compare command registrations locally without a Discord connection, run
`python command_contract.py` with the pinned dependencies. The offline test
suite compares all five synthetic home/global/federation scenarios to the
captured baseline fixture and checks actual feature ownership, picker defaults,
lookup safety, invalid config and no per-toggle registration/sync.

### Explicit V2 staging consumer

The [V2 consumer guide](docs/v2-consumer.md) documents the actual opt-in schema-three
consumer, exact shared dashboard contract, supported/blocked command matrix,
lease and authority checks, state and rollout prerequisites. Default V1 remains
unchanged; V2 has no automatic fallback and is not deployed.

### Prior V2 experimental components

The [V2 roadmap](docs/V2_ROADMAP.md) tracks implementation status. The current
source snapshot also contains standalone deny-only policy and Media projection,
warning-points review, inactive configuration runtime, private report core,
and an unofficial AniList client/announcement/group prototype. Warning points, private reports, modmail and aliases remain reserved, unregistered
and inactive. The prior schema-two prototype is retained for regression tests.
The schema-three consumer is explicit opt-in and not deployed; its partial
compatibility matrix lists the exact supported paths. The existing V1 command
contract remains unchanged.

Prior schema-two cross-contract regression uses the exact archived Media schema-two
validator, which reserved reports, modmail and AniList off. The new schema-three
consumer always tests its exact vendored shared fixture independently. To include
the seven previous compatibility regressions, point the test-only environment variable
at the archived schema-two Media candidate's `app/host` directory and run the pinned suite:

```sh
EVANESCENT_TEST_MEDIA_CONTRACT_ROOT=/path/to/archived/schema2/media/app/host \
EVANESCENT_TEST_ANILIST_SCHEMA3_FIXTURE=tests/bot_config_v2_shared_fixture.json \
python -m unittest -v
```

The test harness verifies both Media source file hashes before loading its
pure validator. It does not run Django, request a service lease, contact Discord
or AniList, or authorize a live command. Without the Media path the cross-contract
cases are skipped by design. The prior r4 snapshot passed 241 tests with the archived schema-two Media
validator supplied and received unanimous staging GO, not approval to activate V2.
The current r7 candidate passed 311/311 with both exact fixtures, zero skips.
Its new runtime integration is separately reviewed; nothing has been deployed. Production cutover and GitHub publication are not part of this
experimental snapshot.

## Reply visibility

Command replies use blue Evanescent embeds; permission errors use amber private cards. Public utilities include ping, uptime, avatars, basic user/server information, timestamps, and help. A public reply falls back to plain text if the bot cannot embed links in that channel. Polls include an embed and keep Discord's native voting controls. The role panel keeps its button.

Media linking, storage, owner actions, personal settings, bookmarks, and ticket contents stay private. The embed change does not enable modules, grant permissions, or change where scheduled posts go.

## Moderation cases

Warn, ban, and kick require a reason and record a number for the case in that server. The reason stays in the private case record rather than the log channel. A failed or uncertain Discord action is not reported as applied.

- `/cases`: list recent cases. Filter by Discord user ID even after a member leaves, or use `before` to page back.
- `/case`: read the reason and its most recent edits.
- `/case-edit`: correct the reason. Only the moderator who issued the case or a server manager can edit it. The old reason, editor, and time stay in the record. This does not rewrite Discord’s own audit log.

Older warnings still appear under `/history`; the case log covers new actions. The case log uses the bot’s existing SQLite database. Back up that state before upgrading.

### Appeal notifications

The appeal worker is disabled until its dedicated `EVANESCENT_DISCORD_APPEAL_KEY` is set. Set `EVANESCENT_DISCORD_OWNER_ID` to the Discord user who should receive appeals. Use a separate key from member, publisher, and bot configuration credentials. Only confirmed ban references are uploaded; the export omits case reasons and evidence. An appeal DM contains a case number when available and a link to the private website inbox. The worker does not decide appeals or unban members.
## Cross-server moderation alerts

Off by default. To stage the one-way relay, set `EVANESCENT_ALERT_TARGET_GUILDS` to a comma-separated list of approved receiving server IDs (up to ten). The existing Media and moderation commands stay in the home server. Give the bot **View Channel** and **Send Messages** in each receiving channel; the relay rejects receiving bots with Administrator, Kick Members, or Ban Members. Do not enable extra intents on its behalf.

1. The home server owner runs `/alert-opt-in` with the receiving server ID.
2. The receiving server owner runs `/alert-intake` and selects a private text channel. Explicitly deny **View Channel** to `@everyone` and allow only moderation roles with **Ban Members** or **Moderate Members**, the receiving owner, and the bot. Discord administrators can still view private channels. The bot rechecks channel access at send time.
3. A home server moderator with **Ban Members** runs `/alert-share` with an applied ban case number, the receiving server ID, and a separately written reason. Set **confirm** to true only after checking that the reason is safe to share. Do not include private details, evidence, or links. The bot does not copy the case reason, attachments, case history, or moderator identity.

The alert includes the home server ID, Discord user ID, historical ban time and shared reason. Mentions and previews are suppressed. It never bans, kicks or times out anyone in the receiving server, and it does not share cases automatically. Each case can be attempted once per receiving server, up to five attempts per server pair in ten minutes. The local audit records the pair, case number, issuing user, destination channel, timestamp, and outcome, not the shareable reason. Restrict access to the database and protect its backups. An uncertain delivery is not retried by the app; discord.py uses a nonce to deduplicate its transport retries.

Either owner can run `/alert-opt-out` to reset both votes; on the home server include the receiving ID. This blocks new sends, not those already in flight. Editing the local case does not alter an earlier alert; earlier alerts are snapshots. Contact the receiving moderators to post a correction or remove their copy if needed. Neither the case editor nor opt-out deletes a sent alert. For a permanent disconnect, revoke while still connected, remove the target from the environment, and remove the bot from the receiving server to clear its command menu. Removing a target only from the environment prevents processing but can leave its old commands visible until removed. There is no separate dashboard or automatic retention job in this staged version.

Before enabling live, test with two private guilds and a synthetic case. Check both owners' opt-in and opt-out, confirm partner members cannot view the intake channel, and verify that the destination receives only the alert above. Local tests use fakes and do not verify Discord's live interaction registration or permissions.

### Moderation dashboard

Set a dedicated `EVANESCENT_DISCORD_MODERATION_KEY` on both the bot and the website to mirror case records into the private dashboard and process its unban queue. This key must differ from the member, publisher, bot settings, and appeal keys. Case reasons are visible only in the staff tools and Discord's own audit log.

The worker checks its own case log and fetches the current Discord ban before unbanning. It checks the original Discord audit reason, not an edited case note, so an unrelated or newer ban is left alone. An uncertain result is not retried automatically. Do not enable the worker in production before a private test guild verifies the bot's permission and the actual Discord ban reason round trip.

### Owner Discord account

Set `EVANESCENT_DISCORD_OWNER_ID` to the same Discord user ID in the bot and Media service and provision a fresh matching `EVANESCENT_DISCORD_OWNER_KEY` for the owner API. Without either, owner Media commands cannot run. All configured service keys must be pairwise distinct. The bot checks the actual interaction user and home server; Media independently checks the configured ID and the verified owner account link. Invite and account actions still need the email confirmation code.

In the home server only, the configured owner can pass the bot's moderation-role check even if a lower moderator role would not. Discord's server command settings, the bot's own permissions and role hierarchy, disabled modules, appeal review rules, and receiving-server consent still apply.

### Command visibility

Non-Media commands are visible by default in the servers where their modules are registered. Visibility does not grant permission to run a moderation command or enable a module. Regular utility results and voting cards are public; errors, case details, reminders, bookmarks, tickets, and Evanescent Media replies stay private. If Discord won't allow a public embed in a channel, the bot uses a plain-text fallback.

Discord hides Media commands from ordinary members by default. Discord administrators may still see those command names; the bot and website reject owner commands unless the actual user is the configured owner. Server integrations can override picker visibility, not the bot's authorization.

## Code reference

See the [function index](docs/functions.md) for source links, signatures, and test coverage by file.

Coordinate the owner-scope bot change with the Media security migration in the website repository. Stage the new key and private-network route restriction, then update Media and bot together. An old member-key owner API is deliberately denied; do not restore it as a fallback.
