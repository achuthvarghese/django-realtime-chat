# Relay · Django Real-Time Chat

A real-time chat app built with Django and Django Channels. Conversations read
like a transcript: one line per message on a vertical spine, with names only
when the speaker changes.

![Chat screen in the default Graphite + Coral palette](./docs/images/chat-desktop.png)

## Features

- **Direct and group chats**: search people by name or username, reuse an
  existing direct chat, or name a group and add members.
- **Live messaging** over WebSockets with automatic reconnect and a connection
  status in the header.
- **Edit and delete** your own messages; press ↑ in an empty composer to edit
  the last one.
- **Replies**: reply to any message; the reply shows a live quote of the
  original, and clicking the quote jumps to it. People who can't see the
  original only see "Original message unavailable".
- **Whispers**: in a group, send a message to some of its members only, with
  `/whisper @name text` or the **Whisper** button on someone's message. Only
  you and the people you picked see it; late joiners don't. Replies to a
  whisper stay with the same people. See
  [Whispers](./docs/screens.md#whispers).
- **Reactions**: react to any text or `/me` message with one of six emoji
  (👍 ❤️ 😂 😮 😢 🎉). Chips show the count and who reacted, and update live
  for everyone who can see the message.
- **Mentions**: type `@` to pick a member from a list; their name is
  highlighted in the message. Group chats with unread mentions of you, or
  replies to you, show an "@" next to the unread count.
- **Command palette and search**: press Ctrl K (⌘K on a Mac) on the chat page
  to search your chats, people and messages. Type `/` in the composer for
  `/clear`, `/invite`, `/leave`, `/me` and `/whisper`. See
  [The command palette](./docs/screens.md#command-palette-and-search).
- **Keyboard shortcuts**: press ? on the chat page for a sheet that lists
  every shortcut. See [Keyboard shortcuts](./docs/screens.md#keyboard-shortcuts).
- **Group colours**: admins pick one of eight colours for a group's avatar in
  the Details panel. Everyone sees the change live.
- **Mute and notifications**: mute a chat to hide its unread count (mentions
  and replies still get through), and get desktop browser notifications for
  direct messages, mentions, replies and reactions while Relay is in a
  background tab. Choose the events, and whether they show message text, in
  Settings.
- **Account recovery**: opt-in recovery codes let you reset a forgotten
  password yourself. Changing a password signs out your other devices. See
  [Recover account](./docs/screens.md#recover-account).
- **Authenticator app (optional)**: a second sign-in step with a 6-digit code
  from an app such as Google Authenticator or 1Password. Turn it on in
  Settings → Security. See [Two-step sign-in](./docs/screens.md#two-step-sign-in).
- **Infinite scroll** through history, 50 messages at a time.
- **Presence, typing and unread**: online dots, "… is typing…", per-room unread
  badges and a count in the tab title.
- **Themes**: six palettes, light/dark/system mode and compact/comfortable
  density, saved to your account so they follow you across devices.
- **Responsive**: full sidebar on desktop, icon rail on tablets, one pane at a
  time on phones.
- **Accessible**: keyboard focus everywhere, labelled controls, reduced-motion
  support.

| | |
| --- | --- |
| ![Home page](./docs/images/home.png) | ![Create account](./docs/images/signup.png) |
| ![Slate palette in dark mode](./docs/images/chat-dark-slate.png) | ![New chat dialog](./docs/images/new-chat.png) |
| ![Settings → Security](./docs/images/settings.png) | <img src="./docs/images/phone-chat.png" alt="Chat on a phone" width="45%"> <img src="./docs/images/phone-list.png" alt="Chat list on a phone" width="45%"> |

## Quick start

```sh
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver
```

Open http://localhost:8000, create an account, then use **New chat** to
message someone or start a group. Open a second browser (or a private window)
with another account to see messages, typing and presence live.

With Docker: `docker compose up --build` (includes Redis). In debug mode it
also loads [demo data](./docs/demo-data.md): sign in as `maya` with password
`relay-demo-123`. Without Docker, run `python manage.py seed_demo`.

## Stack

| Part | Version |
| --- | --- |
| Python | 3.12, 3.13 |
| Django | 5.2 LTS |
| Channels / Daphne | 4.x |
| Channel layer | In-memory by default, Redis when `REDIS_URL` is set |
| Database | SQLite by default; PostgreSQL with `DATABASE_URL` |
| Production | Docker image, Cloudflare Tunnel, release tags; see [deploy](./docs/deploy.md) |
| Front end | Plain CSS and JavaScript, no build step |

## Documentation

Start with the [documentation index](./docs/README.md).

- [Setup](./docs/setup.md): local, Docker, environment variables, production notes
- [Deploy](./docs/deploy.md): running Relay on a home server behind a Cloudflare Tunnel: install, releases, rollback, backups
- [Architecture](./docs/architecture.md): how the pieces fit together, rate limits, health check, security model
- [Screens and URLs](./docs/screens.md): every page and endpoint
- [WebSocket protocol](./docs/websocket-protocol.md): room and inbox sockets
- [Data model](./docs/data-model.md): rooms, messages, read state, presence, preferences
- [Design system](./docs/design-system.md): Signal tokens, palettes, components
- [Demo data](./docs/demo-data.md): sample users, chats and sign-in details
- [Testing](./docs/testing.md): running the suite, Postgres and Redis runs, browser smoke test, CI
- [Claude Code agents](./docs/agents.md): reviewer and builder agents, and how they work as a team
- [Contributing](./CONTRIBUTING.md): branches, commits, checks, what to update
- [Changelog](./CHANGELOG.md)

Background notes: [Channels setup][config_channels.md],
[channel layers][config_channel_layers.md], [static files][config_static_files.md].

## Project layout

```
account/            sign in, create account, sign out, settings, recovery codes, authenticator app, Preference model
chat/               rooms, messages, chat screen, starting chats, history
chat/channels/      ChatConsumer (one room) and InboxConsumer (presence, activity)
chat/presence.py    online status, unread and mention counts
chat/mentions.py    finding @username mentions in message text
core/               design system, base template, home page, error pages, health check, rate limits
realtime_chat/      settings, URL and WebSocket routing, ASGI/WSGI
Dockerfile          production image; Dockerfile.dev is the development image
docker-compose*.yml development stack (docker-compose.yml) and production stack (docker-compose.prod.yml)
scripts/            deploy.sh (release), backup.sh (database backups), healthcheck.py
e2e/                browser smoke test (Playwright)
docs/               documentation and screenshots
.claude/agents/     Claude Code subagents (reviewers and builders)
readme/             background notes on Channels and static files
```

## License

See [LICENSE](./LICENSE).

<!-- File links -->
[config_channels.md]: ./readme/config_channels.md
[config_static_files.md]: ./readme/config_static_files.md
[config_channel_layers.md]: ./readme/config_channel_layers.md
