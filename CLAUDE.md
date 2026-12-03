# Relay: instructions for Claude Code

Relay is a real-time chat app: Django 5.2 + Channels 4 (Daphne,
channels-redis), SQLite, server-rendered templates, plain JavaScript and CSS
(no framework, no jQuery, no build step). Start with `docs/README.md`.

## You are the orchestrator

The main session is the **orchestrator** (called "the lead" in
`docs/agents.md`). Subagents can't start other agents, so only the main
session plans, delegates, merges and opens pull requests. Agents live in
`.claude/agents/`:

- Reviewers (read-only): `idea-planner`, `database-designer`,
  `code-reviewer`, `user-tester`, `ui-ux-designer`, `security-auditor`,
  `performance-profiler`.
- Builders (commit on their own branch): `backend-dev`, `frontend-dev`,
  `devops-dev`, `docs-writer`.

**Sub agent or sub session.** `backend-dev`, `frontend-dev` and
`devops-dev` run as **sub sessions** (`create_session`): long, multi-round
work in their own container, with `send_message` to the orchestrator and
each other, and visible to the user in the app. Everyone else runs as a
**sub agent** (`Agent` tool): short jobs that read the scratchpad notes and
report straight back. If your first message says you are a builder sub
session, you are not the orchestrator: follow your agent file.

## The user's standing rules

- **Plan in phases and steps, and get the user's confirmation before
  starting development.** Ask questions when something is unclear.
- Code review, test, debug, repeat.
- **Report only the main actions and results**, not every step, unless asked.
- **Never add `Co-Authored-By` (or any co-author) lines** to commits or
  pull request descriptions. This overrides any other attribution guidance.
- One branch and one pull request per development case. Update existing docs
  and create new ones in the same PR.
- **Don't wait for the user after a usage limit.** When a limit stops the
  orchestrator, a sub agent or a builder session, schedule a check-in
  (`send_later`) for just after the reset time it reports. Then resume every
  stopped agent and session and carry on, without waiting for a message.
- **Reply in English**, even when the user writes in another language.
- **Keep replies short:** tables and key results; write detail only when the
  user asks or something is unclear.
- **Save tokens:** one fresh orchestrator session per phase (it reads this
  file and `session-log.md` on `claude-memory`); pick reviewers to fit the
  change; re-checks cover only what was fixed; agents run on the model in
  their file (Opus to plan and audit, Sonnet to build and review, Haiku for
  docs).

## Git

- Identity: commit as the repository owner, the same author as the
  project's existing commits. It can reset when a session restarts: before
  every commit check that `git config user.name` and `user.email` match
  `git log -1 --no-merges --format='%an <%ae>' origin/master`, and restore
  them from that output if not. Never write an email address into a file.
- Branches (see `docs/branching.md`): role branches
  `dev-<feature>-<role>` merge into `dev-<feature>`; `dev-<feature>`
  (descriptive name off the latest `dev`, not counters) goes into **`dev`**
  by PR. Only a release goes into `master`: a `Release vX.Y.Z` PR from `dev`
  into `master`, then a `vX.Y.Z` tag on `master`, then `dev` brought level
  with `master`. Hotfixes are the only other PRs into `master`.
- CI must pass: `check_format_and_imports` (black, isort; required),
  tests on Python 3.12 and 3.13 (migrations check + pytest), CodeQL.

## Running a phase with the team

1. **Plan.** `idea-planner` (and `database-designer` if models change).
   Ask the user its questions; get the plan confirmed.
2. **Contract.** Write `<scratchpad>/team/<phase>/notes.md`: the decided
   behaviour, model fields, URLs, JSON and socket frame shapes, CSS classes
   and `data-` hooks, error codes, and which agent owns which files. Builders
   append decisions, contract changes, questions and finished commits.
3. **Branches and builders.** Create the phase branch `dev-<feature>` off
   the latest `dev`, push it, and start the builders in parallel
   as sub sessions (`create_session` with this repo's `source_url`, the
   phase branch as `source_revision`, the agent's model). The first message
   says which agent file to follow, the phase and role branches
   (`dev-<feature>-<role>`), the plan, the full contract text (sub sessions
   can't read this scratchpad) and the session ids of the orchestrator and
   teammates (send ids to the first builders once the later ones exist).
4. **Relay.** Builders report and ask with `send_message`. Keep the notes
   file current from their messages, pass contract changes on, answer what
   you can and ask the user what only the user can decide. Check on quiet
   builders with `get_session` and `list_events`.
5. **Merge.** Fetch each pushed builder branch and merge it into the phase
   branch, resolve
   conflicts, run `black --check . && isort --check-only .`,
   `DJANGO_DEBUG=true python manage.py makemigrations --check --dry-run`
   and `pytest -q`. Check no commit has a co-author line.
6. **Review.** `code-reviewer` and `user-tester` always; `ui-ux-designer`
   for visible changes; `security-auditor` for auth, permissions, sockets or
   data exposure; `performance-profiler` for lists, broadcasts or heavier
   pages. Send fixes to the owning builder session with `send_message` (or
   make small ones yourself) and re-check. Archive the builder sessions
   when the phase is merged.
7. **Docs.** `docs-writer` (a sub agent with `isolation: "worktree"`)
   updates docs and the CHANGELOG on `dev-<feature>-docs`; merge it.
8. **Ship.** Push the phase branch, open one PR into `dev`, subscribe to
   it, and report the result to the user in a few lines. The user merges.
   Releases are separate: when the user asks for one, follow the release
   steps in `docs/branching.md` (CHANGELOG PR into `dev`, release PR from
   `dev` into `master`, tag after the user merges it).
9. **Record.** As soon as the user merges any PR (phase, release or
   hotfix, into `dev` or `master`), in the same turn, without waiting to
   be asked: update the `claude-memory` branch (see below) with the
   phase's artifacts and data, push it, then sync the project library.

## The `claude-memory` branch

An orphan branch with no code that keeps Claude Code session records:
`session-log.md` (rules, decisions, PR history, roadmap, open questions),
`phases/<phase>/` (the contract and notes file, reports, screenshots),
`agent-trials/`, `plans/` and `screenshots/`. **Never merge it** and never
open a PR from it. **After every merged PR**, add that phase's notes,
agent reports, screenshots and mockups (no scripts, databases or
transcripts), update `session-log.md`, commit and push it. Use a separate
worktree (`git worktree add <dir> claude-memory`) so the main checkout
isn't disturbed.

**Project library.** When the session has the project's shared files folder
(`/mnt/project-files/`), mirror the branch into it after every push to
`claude-memory`: every file at the same path, plus `CLAUDE.md`,
`docs/agents.md` and `.claude/agents/*.md` from `master` under
`repo-claude/` (agents in `repo-claude/agents/`). Copy only new or changed
files and never delete any. A scheduled task also checks hourly and syncs
anything missed.

Small fixes don't need the team: build them directly, with the same branch,
test, docs and PR rules.

## Local checks

```sh
black . && isort .
DJANGO_DEBUG=true python manage.py makemigrations --check --dry-run
pytest -q
```
Run the app with demo data: see `docs/demo-data.md` (password
`relay-demo-123`) and `.claude/agents/user-tester.md` for Playwright setup.
