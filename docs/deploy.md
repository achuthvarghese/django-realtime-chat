# Deploy

How to run Relay on a home Ubuntu server with Docker, behind a Cloudflare
Tunnel that you already run. Cloudflare terminates HTTPS at its edge. The
tunnel sends plain HTTP to the app on the server, and the app publishes its
port on `127.0.0.1` only, so nothing else can reach it.

```text
Browser ── https://chat.<domain> ──> Cloudflare edge (TLS)
                                        │  Cloudflare Tunnel
                                        ▼
                           http://localhost:8000  (app container, Daphne)
                                        │  internal Docker network
                                        ├── redis (always)
                                        └── postgres (optional)
```

Relay runs as three containers from `docker-compose.prod.yml`: `app`, a
one-shot `migrate` that runs before it, and `redis`. The image comes from
GitHub Container Registry (`ghcr.io/<owner>/relay`). The server only pulls
released versions; it never builds code.

## What you need

- An Ubuntu server with Docker Engine, Docker Compose v2 (`docker compose
  version`), `curl` and `git`. Docker must start at boot (`sudo systemctl
  enable docker`); the containers use `restart: unless-stopped`.
- A domain managed by Cloudflare, and a running `cloudflared` tunnel on this
  server.
- Read access to the image. See [a private GHCR package](#a-private-ghcr-package).

## 1. Route the hostname through the tunnel

In the Cloudflare dashboard, open **Zero Trust → Networks → Tunnels**, choose
your tunnel, and add a public hostname:

| Field | Value |
| --- | --- |
| Subdomain | `chat` |
| Domain | your domain, for example `example.com` |
| Service type | `HTTP` |
| URL | `localhost:8000` |

Leave WebSockets on. Cloudflare allows WebSocket connections by default, and
the chat needs them for live messages. If `cloudflared` runs in a container,
`localhost` means that container, so use an address the container can reach
for the host instead.

Do not open any inbound port on your router. The tunnel makes the outbound
connection.

## 2. Get the deployment files

```sh
sudo mkdir -p /srv/relay && sudo chown "$USER" /srv/relay
git clone https://github.com/<owner>/django-realtime-chat.git /srv/relay
cd /srv/relay
```

The server needs only `docker-compose.prod.yml`, `scripts/` and `.env` from
this checkout. The application code comes from the image.

## 3. Create the env file

```sh
cp .env.example .env
chmod 600 .env
python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # DJANGO_SECRET_KEY
openssl rand -hex 32                                           # REDIS_PASSWORD
```

`.env` holds secrets. Never commit it. Set these values, and keep the rest of
the example as it is:

| Variable | Set it to |
| --- | --- |
| `RELAY_IMAGE_OWNER` | The GitHub owner of the image, in lower case |
| `RELAY_VERSION` | The version you run, for example `1.2.3`. See [the version label](#the-version-shown-is-the-old-one) |
| `DJANGO_SECRET_KEY` | The generated value above |
| `DJANGO_ALLOWED_HOSTS` | `chat.<domain>` (never `*`) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://chat.<domain>` |
| `DJANGO_ADMIN_PATH` | A private path. Replace the placeholder in `.env.example` with your own, for example `admin-7f3k2/`, keep the trailing slash. The admin is not at `/admin/` |
| `REDIS_PASSWORD` | The generated value above |
| `REDIS_URL` | `redis://:<the same password>@redis:6379/0`. Use only URL-safe characters, or percent-encode the password |
| `RELAY_HEALTH_HOST` | Optional. The `Host` header for the health check; it must be in `DJANGO_ALLOWED_HOSTS`. Leave it unset to use the first allowed host |

The example also sets `DJANGO_DEBUG=false`, `DJANGO_SECURE_SSL_REDIRECT=true`,
`DJANGO_SECURE_COOKIES=true`, `RELAY_TRUST_CLOUDFLARE=true` and
`DJANGO_SECURE_HSTS_SECONDS=3600`. Keep them.

`RELAY_TRUST_CLOUDFLARE=true` makes Relay believe the `CF-Connecting-IP` header
(the visitor's address) only from the proxies in `RELAY_TRUSTED_PROXIES`. The
default is loopback and `172.16.0.0/12`, the Docker bridge range, so the tunnel
daemon is covered on this server. The app port is bound to `127.0.0.1`, so only
local processes can reach it. If you turn the setting off, `check --deploy`
warns (`relay.W002`) and every visitor shares one address for the address-based
limits. Every variable is described in
[setup.md](./setup.md#environment-variables).

## 4. First install

Use the version you want to run (the latest release tag, for example `1.2.3`):

```sh
scripts/deploy.sh 1.2.3
```

The script pulls the image, starts Redis, runs migrations, starts the app
and waits up to 90 seconds for `/healthz` to answer. When it succeeds it
prints the health JSON:

```json
{"status": "ok", "version": "1.2.3", "db": "ok", "redis": "ok"}
```

Create the first administrator:

```sh
docker compose -f docker-compose.prod.yml exec app python manage.py createsuperuser
```

Check the public site. Open `https://chat.<domain>/account/login/`, sign in
as that user, and send a message to yourself in a group. Then check the
health endpoint through the tunnel:

```sh
curl -fsS https://chat.<domain>/healthz
```

The health endpoint needs no login and shows no secrets. It returns `503`
when the database or Redis is down.

## 5. Release a version

Releases are semantic version tags (`vX.Y.Z`) on `master`. Pushing a tag
starts `.github/workflows/release.yml`, which runs the checks, builds the
image, pushes `ghcr.io/<owner>/relay:X.Y.Z` and `:latest`, and creates the
GitHub Release.

Work reaches `master` only through a release pull request from `dev`
(see [branching.md](./branching.md)).

1. On a branch off `dev`, add a heading for the release at the top of
   `CHANGELOG.md`, above the phase headings, and merge it into `dev` by
   pull request:

   ```markdown
   ## v1.2.3 (2026-12-01)

   ### Added
   - …
   ```

   The text under the heading becomes the GitHub Release notes. The heading
   must be in the commit you tag, because the workflow reads the changelog
   from the tag.
2. Open a pull request from `dev` into `master` titled `Release v1.2.3`
   and merge it once CI passes.
3. Tag the merge commit on `master` and push the tag:

   ```sh
   git checkout master && git pull
   git tag v1.2.3
   git push origin v1.2.3
   ```

The workflow refuses a tag that is not on `master`. A pre-release tag such
as `v1.2.3-rc.1` pushes its own image tag and creates a pre-release. It does
not move `:latest`. If the changelog heading is missing, the image is still
pushed but the release step fails: add the heading, then re-run the workflow
or create the release by hand.

Releases are not deployed automatically. Deploy them yourself (next section).

## 6. Deploy a release

On the server:

```sh
cd /srv/relay
git pull                      # keeps the compose file and scripts current
scripts/deploy.sh 1.2.3
```

`scripts/deploy.sh <version>` takes a version without the `v`. It:

1. Pulls `ghcr.io/<owner>/relay:<version>` and the Redis image.
2. Runs `manage.py check --deploy` in the new image, with this `.env`. Errors stop
   the deploy here, before anything changes, so the running version stays up.
   Warnings are printed and don't stop it.
3. Runs `docker compose up -d --remove-orphans`. The `migrate` service runs
   first, and `app` starts only after it succeeds.
4. Polls `http://127.0.0.1:8000/healthz` for up to 90 seconds (set
   `HEALTH_TIMEOUT` to change it), sending `RELAY_HEALTH_HOST`, or the first
   `DJANGO_ALLOWED_HOSTS` value, as the `Host` header.

If the health check fails, the script prints the last 50 lines of the `app`
and `migrate` logs and exits with status 1. Fix the cause, then run the same
command again.

## 7. Roll back

Rolling back means deploying the previous version:

```sh
cd /srv/relay
git checkout v1.2.2           # only if the compose file or scripts changed
scripts/deploy.sh 1.2.2
```

Rollback does not reverse migrations. Because of the rule in the next
section, the older version runs correctly on the newer database. After a
rollback, the checkout stays on the old tag; check out the new tag again
before you deploy the next release.

## Migrations stay backward-compatible for one release

A rollback runs the previous image on the database that the newer release
migrated. So every migration must work with the code of the release before it.
Contributors follow these rules:

- Add tables and nullable columns, or columns with a default. Both are safe.
- Do not drop, rename or change the meaning of a column or table in the same
  release that stops using it. Remove it in the next release.
- Do not write data in a migration in a way that the previous release can't
  read.

If a migration can't follow these rules, say so in the pull request and in
the CHANGELOG entry, and plan a restore from backup as the rollback.

## 8. Backups and restore

Back up the database with:

```sh
scripts/backup.sh
```

The script writes one file to `./backups` (or `BACKUP_DIR`), and deletes
files older than `BACKUP_KEEP_DAYS` (14 by default):

| Database | File |
| --- | --- |
| SQLite (default) | `backups/relay-<UTC time>.sqlite3.gz`, made with SQLite's online backup, so it is safe while the app runs |
| Postgres | `backups/relay-<UTC time>.sql.gz`, made with `pg_dump` |

The `app` container (SQLite) or the `postgres` container (Postgres) must be
running. To back up every night, add a cron entry:

```cron
30 3 * * * cd /srv/relay && scripts/backup.sh >> /var/log/relay-backup.log 2>&1
```

A backup on the same disk as the database is not a safe backup. Copy the
files to another machine or drive regularly.

### Restore a SQLite backup

Stop the app so nothing writes during the restore. Replace the file name
with the backup you want:

```sh
cd /srv/relay
docker compose -f docker-compose.prod.yml stop app
docker compose -f docker-compose.prod.yml run --rm --no-deps \
  -v "$PWD/backups:/backups:ro" migrate \
  sh -c 'rm -f /data/db.sqlite3-wal /data/db.sqlite3-shm && gunzip -c /backups/relay-20261201T030000Z.sqlite3.gz > /data/db.sqlite3'
scripts/deploy.sh 1.2.3
```

The `rm` removes the old write-ahead log so SQLite can't replay it onto the
restored file. Use the version that matches the backup, or a later one.
Migrations run again on start, so an older backup is brought up to date.

### Restore a Postgres backup

Stop the app, then restore into an empty database. The dump has no `DROP`
statements, so an existing schema makes the restore fail.

```sh
cd /srv/relay
docker compose -f docker-compose.prod.yml stop app
docker compose -f docker-compose.prod.yml exec postgres \
  sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
gunzip -c backups/relay-20261201T030000Z.sql.gz \
  | docker compose -f docker-compose.prod.yml exec -T postgres \
      sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
scripts/deploy.sh 1.2.3
```

Redis holds no data you need: channel messages and rate-limit counters are
short-lived. Test a restore on a spare machine now and then. A backup you
have never restored is a guess.

## Container hardening

The `app`, `migrate` and `redis` containers run with:

- a read-only root filesystem, with a small `/tmp` in memory. Only the named
  volumes are writable: `relay-data` (the SQLite file, the app's only state),
  `redis-data` and, with Postgres, `postgres-data`;
- all Linux capabilities dropped (`cap_drop: ALL`) and `no-new-privileges`;
- the app as a non-root user (`app`, uid 10001).

Redis reads its password from a config file in memory (mode 600), written at
start. It is not on the command line, so `ps` and `docker top` don't show it.
The `REDIS_URL` in `.env` must still carry the same password.

The `postgres` container keeps its default capabilities, because its own
entrypoint needs them.

## Postgres (optional)

SQLite is the default. It suits one server with one app process. Use Postgres
when you want a database server of your own, or your own tools on the data.

1. In `.env`, set a long random `POSTGRES_PASSWORD`.
2. Uncomment `DATABASE_URL` and use the same password in it. Percent-encode
   the password if it has special characters:

   ```sh
   DATABASE_URL=postgres://relay:<password>@postgres:5432/relay
   ```

3. Add the Postgres profile, so Compose starts the `postgres` service:

   ```sh
   COMPOSE_PROFILES=postgres
   ```

4. Deploy the version again: `scripts/deploy.sh 1.2.3`.

Postgres connections are opened per request by default (`DJANGO_CONN_MAX_AGE=0`).
Set `DJANGO_CONN_MAX_AGE=60` in `.env` to reuse them for 60 seconds.

`DATABASE_URL` switches the app to Postgres, and `scripts/backup.sh` switches
to `pg_dump` by itself.

Switching does not copy data. The new Postgres database starts empty, and
Relay has no tool to copy the SQLite data across. If you have data to keep,
plan and test the copy on a separate machine before you switch. Keep the
SQLite file in the `relay-data` volume until you no longer need it.

## Raise HSTS later

`DJANGO_SECURE_HSTS_SECONDS` starts at `3600` (one hour) in `.env.example`.
This limits the damage if HTTPS ever breaks. Once every page of the site
works over HTTPS:

1. Set `DJANGO_SECURE_HSTS_SECONDS=31536000` (one year) in `.env`.
2. Redeploy the same version so the containers pick up the change:
   `scripts/deploy.sh 1.2.3`.

Browsers that have seen the header keep HTTPS for the whole period, even if
you later turn it off. Raise it only when you are sure.

`DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` is `true` by default, so the header
covers every subdomain of your domain. If another subdomain is served over
plain HTTP, set `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS=false` first. Relay
does not ask for HSTS preload.

## Reset a user's password

Users who have recovery codes reset their own password on the sign-in page
(see [Recover account](./screens.md#recover-account)). An authenticator app
code doesn't reset a password. For a user without codes, an operator resets it
from the command line:

```sh
docker compose -f docker-compose.prod.yml exec app python manage.py reset_password <username>
```

The command sets a random temporary password and prints it once, on standard
output. It signs the user out everywhere, and the user should change the
password after signing in. Pass the password to the user over a channel you
trust. The command doesn't store it anywhere else.

| Command | Result |
| --- | --- |
| `reset_password <username>` | New temporary password; all sessions and open sockets of the user end |
| `reset_password <username> --revoke-codes` | The same, and the user's recovery codes are deleted. Use it when the codes may have been seen by someone else |
| `reset_password <username> --remove-2fa` | The same, and the user's authenticator app is removed. Use it when the phone is lost and no recovery code is left. The user then signs in with the temporary password only, so change it at once |
| Unknown username | `CommandError`: `No user named '<username>'.`, nothing changes |

Admin:

- Setting a user's password in the Django admin signs that user out of every
  other session and socket. If you change your own password, your other
  sessions end and yours stays signed in.
- **Recovery codes** in the admin is a read-only list of who has codes, when
  they were made and when each was used. The hash is never shown, and codes
  can't be added or edited there.
- The action **Revoke codes** deletes all codes of the selected users. Only
  superusers can run it.
- The action **Remove authenticator app** deletes the authenticator app of the
  selected users. Only superusers can run it. The **2FA** column of the user
  list shows who has the app on.

Keep `DJANGO_RECOVERY_CODE_KEY` in `.env` next to `DJANGO_SECRET_KEY`. If the
secret key changes without it, every recovery code stops working, and users
need a new set. See [setup.md](./setup.md#environment-variables).

Keep `DJANGO_TOTP_KEY` in `.env` in the same way. Without it, a changed secret
key makes the stored authenticator app keys unreadable: those users can sign in
with a recovery code only, until they turn the app off or an operator runs
`reset_password --remove-2fa`.

## Troubleshooting

### Redirect loop (`ERR_TOO_MANY_REDIRECTS`)

With `DJANGO_SECURE_SSL_REDIRECT=true`, the app redirects any request that
does not look like HTTPS. It decides from the `X-Forwarded-Proto: https`
header that Cloudflare sends. Test the app directly on the server:

```sh
# Expect 301 to https:// (no header sent)
curl -sI -H "Host: chat.<domain>" http://127.0.0.1:8000/account/login/
# Expect 200 (the header a proxy would send)
curl -sI -H "Host: chat.<domain>" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/account/login/
```

If the second request is `200` and the public site still loops, the redirect
is coming from Cloudflare as well. Check **Rules** (Always Use HTTPS, Redirect
Rules, Page Rules) for a rule that redirects `chat.<domain>` to HTTPS again.
Two redirects that point at each other loop. To get the site back quickly,
set `DJANGO_SECURE_SSL_REDIRECT=false` in `.env`, redeploy, and fix the
Cloudflare side before you turn it back on.

### `/healthz` returns 400, or the wrong host

Django accepts only the hosts in `DJANGO_ALLOWED_HOSTS`. A request to
`http://localhost:8000/healthz` gets `400 Bad Request` for that reason. Send
the public host instead:

```sh
curl -fsS -H "Host: chat.<domain>" http://127.0.0.1:8000/healthz
```

`scripts/deploy.sh` and the container's own health check already do this. A
`503` means the database or Redis failed. The JSON shows which one reports
`"error"`; check `docker compose -f docker-compose.prod.yml logs app`.

The answer is reused for 5 seconds, so a fix shows within that time.

### A private GHCR package

If `pull` fails with `denied` or `unauthorized`, the package is private. Either
make the package public (GitHub → your profile → **Packages** → `relay` →
**Package settings** → **Change visibility**), or log in on the server with a
token that has the `read:packages` scope:

```sh
read -rs GHCR_TOKEN          # paste the token, then press Enter
echo "$GHCR_TOKEN" | docker login ghcr.io -u <github-user> --password-stdin
unset GHCR_TOKEN
```

A `manifest unknown` error means the tag was not pushed. Check the version
spelling (no `v`) and the release run in GitHub Actions.

### The version shown is the old one

The app takes its version from `RELAY_VERSION`. Compose also passes `.env`
into the container, and that value overrides the version baked into the
image. So `/healthz` and the Settings footer show the `RELAY_VERSION` line in
`.env`, not the image you pulled. `scripts/deploy.sh` sets the image tag
for the pull, but it does not edit `.env`. Keep `RELAY_VERSION` in `.env` equal
to the version you deploy.

### Rate limits treat everyone as one visitor

`check --deploy` warns with `relay.W002` when `RELAY_TRUST_CLOUDFLARE` is off, or
when the tunnel is not in `RELAY_TRUSTED_PROXIES`. Then every request has the
tunnel's address, so one person's failed sign-ins lock out the others from the
same address. Set `RELAY_TRUST_CLOUDFLARE=true`, and add the tunnel's address to
`RELAY_TRUSTED_PROXIES` if it is not on loopback or the Docker bridge range.

### Fonts or styles are blocked

The Content Security Policy allows Google Fonts and the site itself. The browser
console shows the blocked URL as a violation. To allow another host, set
`DJANGO_CSP` in `.env` to the full policy (see
[setup.md](./setup.md#content-security-policy)), then redeploy.

### A deploy stops at `check --deploy`

`scripts/deploy.sh` prints the errors and exits before it changes anything. Fix
the value in `.env` (the messages name the variable), then run the same command
again.

### Forms or the chat fail with 403

Form posts and WebSocket connections are checked against
`DJANGO_CSRF_TRUSTED_ORIGINS` and `DJANGO_ALLOWED_HOSTS`. Both must name the
exact public host, `https://chat.<domain>`. The system check warns about an
empty `DJANGO_CSRF_TRUSTED_ORIGINS` when you run `manage.py check`. After
editing `.env`, redeploy.

### The health check fails during deploy

The script prints the last logs of `app` and `migrate`. Common causes:

- `REDIS_URL` has a different password from `REDIS_PASSWORD`, so Redis never
  becomes healthy and `app` does not start.
- `DJANGO_SECRET_KEY` is empty or still `change-me`.
- `DJANGO_ALLOWED_HOSTS` does not match the host you test with.

### Admin page not found

The admin is at `/<DJANGO_ADMIN_PATH>`, not `/admin/`. Use the path you set in
`.env`. Sign-in attempts there share the counters with the site.

## Logs

The app writes to standard output, so Docker keeps the logs:

```sh
docker compose -f docker-compose.prod.yml logs -f app
```

The app logs warnings and above to the console. Server errors (HTTP 500)
are logged as `django.request` errors.
