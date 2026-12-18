# Evanescent Discord bridge

Check your Evanescent Media storage from Discord. Replies are private, and the bot works in one server.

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

1. Generate two independent random URL-safe 32-byte tokens with Python's `secrets.token_urlsafe(32)`. Put them in the service environment as `EVANESCENT_DISCORD_MEMBER_KEY` and `EVANESCENT_DISCORD_PUBLISHER_KEY`. Set `EVANESCENT_DISCORD_GUILD_ID` to the one approved server's Discord ID. Leave any of the three unset on the website to turn the bridge off. Keep all keys and the bot token out of Git and chat.
2. In `app/`, point `SHAREX_STATE` at a fresh local directory, then run `python manage.py migrate` and start Django on `127.0.0.1:8000`. Use synthetic accounts. The public Blog host does not serve the bot API.
3. In this repository, install `requirements.lock` in a separate virtual environment. The bot needs the same guild ID/API keys, plus `DISCORD_BOT_TOKEN`. Set `EVANESCENT_MEDIA_ORIGIN=http://127.0.0.1:8000` for local testing. Run `python main.py` only after the bot owner approves a test-server install. For the production hostname, omit the origin override.
4. Run `python -m unittest -v` in this repository and `python manage.py test host` in `app/`. Tests use fake Discord replies. A real server still needs an install and a permission check before production.

## API boundary

This API is for the trusted bot, not for a public client. The bot takes the actor ID from the Discord interaction, never from a text option. Its member key can assert that identity, so keep it on the bot host and rotate it if exposed. Discord roles don't replace Media account checks. When a security action rotates the Media session, unlink Discord and link it again. The separate publisher key can only claim and acknowledge public blog notices. Browser actions still need a signed-in Media session and CSRF; owner settings also need MFA.

Start with one worker and configure its destination before publishing. Restrict the bot API routes to the bot’s network at the proxy before deploying; don’t expose them to the Internet when the bot and Media share a server. Don't log bearer tokens, link codes, or receipts. Keep the existing release approval and rollback process for the website migration and bot service.


## Owner actions

Use the member ID from `/host-storage`. Media emails a one-time code from its configured no-reply address to your verified owner address. It expires after five minutes or five wrong guesses, and only approves the operation you requested. A new request replaces the previous code. Paste the code into `/host-confirm`, not a channel message. The bot never emails invitations to the invitee.

Suspension stops sign-in and revokes upload keys. Deletion also turns off share links and starts a 30-day recovery window. Restore access before the deadline if needed; old share links and keys stay off. The website retains files privately during recovery. Set up a daily `python manage.py purge_deleted_members --apply` job only after staging and approving the release. It removes expired inactive member accounts and vault files, not backups. Run it without `--apply` to see the count without deleting anything.
