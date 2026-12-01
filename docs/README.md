# Relay documentation

| Guide | What's in it |
| --- | --- |
| [Setup](./setup.md) | Local and Docker setup, environment variables, production notes |
| [Deploy](./deploy.md) | Home server with Docker behind a Cloudflare Tunnel: install, releases, rollback, backups, Postgres, troubleshooting |
| [Architecture](./architecture.md) | How the apps, views, sockets, database and channel layer fit together; security model |
| [Screens and URLs](./screens.md) | Every page and endpoint and how it behaves |
| [WebSocket protocol](./websocket-protocol.md) | Room and inbox sockets: connection rules, frames, close codes |
| [Data model](./data-model.md) | Rooms, messages, reactions, read state, connections, preferences |
| [Design system](./design-system.md) | Signal tokens, palettes, modes, density, components |
| [Demo data](./demo-data.md) | Sample users, chats and sign-in details loaded in debug mode |
| [Testing](./testing.md) | Running the suite, what each test file covers, CI |
| [Branches and releases](./branching.md) | Role, feature, `dev` and `master` branches; pull requests, releases, tags and hotfixes |
| [Claude Code agents](./agents.md) | Reviewer and builder agents in `.claude/agents/` and the team workflow |

Also see [CONTRIBUTING.md](../CONTRIBUTING.md) and the
[changelog](../CHANGELOG.md). Screenshots live in [images/](./images/).

Older background notes on Channels and static files are in
[`readme/`](../readme/).
