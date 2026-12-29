<div align="center">

# Tikit

Self-hosted support tickets for Discord. Open a private channel, bring in a moderator, and keep the conversation as an HTML transcript.

[![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![discord.py 2.7.1](https://img.shields.io/badge/discord.py-2.7.1-5865F2?logo=discord&logoColor=white)](uv.lock)
[![MongoDB 8](https://img.shields.io/badge/MongoDB-8-237A45?logo=mongodb&logoColor=white)](compose.yaml)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-1769AA?logo=docker&logoColor=white)](compose.yaml)

[Quick start](#quick-start) · [Commands](#commands) · [Transcripts](#transcripts) · [Local development](#local-development)

</div>

## How it works

1. **Open a ticket.** A member enters a title and description. Tikit pins both in a new private channel and posts a notification in the moderators’ channel.
2. **Accept or hand off.** A configured moderator clicks **Accept ticket** to gain access. **Release ticket** returns it to the queue so another moderator can take over.
3. **Bring someone in.** The assigned moderator can invite another member or moderator without transferring the ticket.
4. **Close and archive.** Tikit posts the transcript in the moderators’ channel, sends a copy to the author by DM, and deletes the ticket channel.

Each server has its own pool of four-character ticket IDs, such as `kp2c`. By default, members can have multiple tickets open at once.

## Quick start

### 1. Prepare Discord

Create a bot in the [Discord Developer Portal](https://discord.com/developers/applications). Under **Bot → Privileged Gateway Intents**, enable **Presence**, **Server Members**, and **Message Content**. Tikit currently requests all gateway intents.

Invite the bot with the `bot` and `applications.commands` scopes. Give it permission to manage channels and permission overwrites (Manage Roles), view channels, send messages, read message history, pin messages, and attach files.

### 2. Configure Docker Compose

Install Docker with Compose. From the repository root, copy the example if you don’t already have a `.env` file.

```sh
cp -n .env.example .env
```

Fill in any missing values from [`.env.example`](.env.example).

| Variable | Value |
| --- | --- |
| `BOT_TOKEN` | Bot token from the Discord Developer Portal |
| `MONGODB_USERNAME` | Application user, defaults to `tikit`. The name `root` is reserved. |
| `MONGODB_PASS` | Password for the application user |
| `MONGO_INITDB_ROOT_PASSWORD` | Separate password for the MongoDB administrator |
| `MAX_OPEN_TICKETS` | Active tickets per member per server. `0` allows unlimited tickets. |
| `HISTORY_RETENTION_DAYS` | Days to keep archived tickets in MongoDB. `0` disables automatic deletion. |

Run `openssl rand -hex 32` twice to generate independent passwords. Keep `.env` private.

```sh
docker compose up -d --build
docker compose ps
docker compose logs -f bot
```

Compose connects the bot to `mongodb:27017` on its internal network. It leaves the database port unpublished and ignores any local `MONGODB_URI`.

### 3. Configure your server

As the **server owner**, run `/setup`. Choose a ticket category, a private text channel for moderator notifications and transcripts, and up to 25 moderators. Click **Save settings**. Only the owner can change these settings.

Deny **View Channel** to `@everyone` in the moderator channel. Give access to Tikit and all selected moderators. Tikit checks for other viewers, including access granted through roles. Server owners and administrators always have access. The bot needs **Read Message History**, **Send Messages**, and **Attach Files**. If Tikit cannot verify membership or permissions, it blocks delivery.

Try `/create ticket` and check that the moderators’ channel receives an **Accept ticket** button.

## Commands

| Command | Who can use it | What it does |
| --- | --- | --- |
| `/setup` | Server owner | Configure the server or update its settings |
| `/create ticket` | Any member | Open the ticket form |
| `/add member` | Assigned moderator | Invite someone to the current ticket |
| `/remove member` | Assigned moderator | Revoke an invitation. Autocomplete lists only members added to this ticket. |
| `/export number` | Author, assigned moderator, or server owner | Download a private transcript without closing the ticket. Search by ID or title and select a match. |
| `/close ticket` | Author or assigned moderator | Archive and close the current ticket |

Run `/add`, `/remove`, and `/close ticket` inside the ticket channel.

## Transcripts

The Discord-style HTML export includes the original request, who accepted and closed it, and a timeline of messages, moderator handoffs, and participant changes. It also shows avatars, replies, and media where available.

> [!IMPORTANT]
> Transcripts include edits and deleted messages captured while Tikit was online. Tell members what is recorded and restrict access to the moderators’ channel. The ticket author also receives a copy.

Tikit requires a confirmed moderator archive before deleting the ticket channel. The author’s DM is **best effort**. If the bot stops after archiving but before claiming the DM, retrying `/close ticket` resumes that step. Tikit claims a single send attempt to avoid duplicates. If Discord rejects the DM or the bot stops during that attempt, the author can use `/export` while the record is retained.

### Retrying a failed closure

Tikit makes the channel read-only before taking the transcript snapshot. Discord administrators can bypass channel restrictions. If Tikit records a late message, edit, or deletion during export, it cancels the closure and restores the previous send permissions so you can retry. A successfully archived channel stays read-only until deletion.

Tikit reserves the ticket number and user slot while the ticket is in `Closing`. If the upload fails, fix the channel permissions or delivery issue and run `/close ticket` again. A retry reuses the pending archive message when available. After a bot crash, allow five minutes for the previous attempt to expire. If only the channel deletion failed, retrying skips completed steps.

## Database maintenance

Run a single bot instance for each server. Access changes and closure share an in-process lock.

With `HISTORY_RETENTION_DAYS` set to a positive value, Tikit checks for expired tickets at startup and hourly. It permanently removes the ticket, its messages and activity, and its server configuration reference. Cleanup requires both a confirmed archive and confirmation that Discord deleted the ticket channel. Records missing either confirmation are preserved. Discord copies remain available until deleted separately. Expired tickets disappear from `/export`.

`docker compose down` stops the services and preserves the `mongo_data` volume. MongoDB creates users only when it first starts with an empty volume. To rotate credentials, update the passwords in MongoDB and in `.env`.

## Local development

Use Python 3.13+, [uv](https://docs.astral.sh/uv/), and a reachable MongoDB instance. Set `BOT_TOKEN` and `MONGODB_URI` in `.env`. The URI takes precedence over the individual connection settings. Tikit stores its data in the `tikit` database.

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests -v
uv run --locked python main.py
```

### MongoDB integration tests

Set `TIKIT_TEST_MONGODB_URI` to a disposable MongoDB 8 instance before running the test suite. The tests create randomly named databases and drop them on completion. Without this variable, the MongoDB tests are skipped.

## License

Tikit is source-available under the [MIT License with Commons Clause 1.0](LICENSE). You may use, modify, and redistribute the software subject to the combined license terms. Selling the software as defined by the Commons Clause, including paid offerings substantially derived from its functionality, requires separate permission from the licensor. For licensing inquiries, contact [Sonki](https://sonki.dev).

See [LICENSE](LICENSE) for the complete terms. Third-party dependencies remain subject to their respective licenses.
