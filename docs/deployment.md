# CI and deployment

The [Tikit CI/CD workflow](../.github/workflows/ci-cd.yml) runs on pull requests
to `main`, pushes to `main`, and manual runs. It installs Python 3.13 and
locked uv dependencies, starts a throwaway MongoDB 8 service, and runs the
unittest suite with `TIKIT_TEST_MONGODB_URI` set. No production database or bot
token is needed in CI. Deploy runs only after a successful test job, only for
`main` pushes/manual runs, and only when explicitly enabled.

## One-time setup

On a fresh VPS, an administrator must first provision Docker Engine and the
Compose plugin using the [official Ubuntu instructions](https://docs.docker.com/engine/install/ubuntu/)
for the supported OS version, then install Git, Bash, and util-linux
(`flock`). This requires administrator access on the VPS. Do not install
automatically if passwordless sudo is unavailable or the host OS is not
supported. Use [rootless mode](https://docs.docker.com/engine/security/rootless/)
where possible under a dedicated non-root service account. Create a private
checkout owned by that account:

```sh
install -d -m 700 "$HOME/projects"
git clone https://github.com/sonkidev/tikit.git "$HOME/projects/tikit"
cd "$HOME/projects/tikit"
umask 077
cp -n .env.example .env
chmod 600 .env
```

Edit `.env` locally on the VPS with the Discord token and independent random
passwords as described in the README. No application secrets are required
on GitHub. If a checkout or container already exists, **do not** run clone or
bootstrap again; first verify the existing deployment.

1. Back up the server's MongoDB and verify the intended Compose project name
   (`docker compose ls`), existing containers and absolute clone path. A
   clean checkout of this repository and an existing working Compose
   deployment are required. Start it manually once using the same
   checkout, project name and local `.env`:
   `docker compose --project-name YOUR_PROJECT up -d --build`.
   Never create a second Compose project against a different DB volume
   accidentally. Don't run this bootstrap against an existing deployment
   until its project name and data are verified.
2. Use a non-root deployment identity dedicated to Tikit. Rootless Docker is
   preferred. Docker group access on a rootful daemon is effectively root
   access; never grant it to a separate CI login casually. Use an account
   that already owns the deployment and can run the intended Compose
   project; avoid reusing a general-purpose SSH identity.
3. Install a reviewed copy of `scripts/deploy-main.sh` **outside** the Git
   checkout, with owner-controlled permissions. For example,
   `/usr/local/libexec/tikit-deploy-main`; a trusted admin should own this
   copy and its parent directory. It takes the fixed absolute repo path and
   existing Compose project name. Linux `bash`, `git`, `flock`,
   `realpath`, Docker and Compose with `--wait` are required. Use a clean
   direct GitHub origin (`https://github.com/sonkidev/tikit.git` or
   `git@github.com:sonkidev/tikit.git`); if SSH is used for that origin,
   set up separate read access and verify the GitHub host key.
4. Generate a new key solely for the Actions-to-VPS connection, e.g.
   `ssh-keygen -t ed25519 -f tikit-ci-deploy -C tikit-ci-deploy -N ''`.
   Keep the private key out of Git. Restrict **that public key** in the
   deployment account's `~/.ssh/authorized_keys` to the fixed command
   (replace placeholders with verified values before installing):

   ```
   restrict,command="/usr/local/libexec/tikit-deploy-main /ABSOLUTE/TIKIT/PATH COMPOSE_PROJECT" ssh-ed25519 AAAA... tikit-ci-deploy
   ```

   Choose a fixed checkout path with no spaces for this example. This disables
   interactive sessions and forwarding for that key and permits only the
   command parsed by the script. Test that an arbitrary command is refused.
   Do not replace existing authorized keys or disable interactive access
   for the server administrator.
5. Verify the server's SSH host key independently from Actions. For an
   Ed25519 key, read the public host key on a trusted VPS console (not the
   private key) and verify its fingerprint:
   `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.
   Build the matching `known_hosts` entry with the exact connect hostname:
   `HOST ssh-ed25519 PUBLIC_KEY_DATA` (port 22) or
   `[HOST]:PORT ssh-ed25519 PUBLIC_KEY_DATA` (non-default port).
   Do not rely on unauthenticated `ssh-keyscan` at deploy time.
6. In **GitHub → Settings → Environments**, create `production` and limit
   deployment branches to `main`. Add these environment variables and
   secrets:

   | Type | Name | Value |
   | --- | --- | --- |
   | Variable | `TIKIT_DEPLOY_HOST` | VPS host |
   | Variable | `TIKIT_DEPLOY_PORT` | SSH port (optional; defaults to 22) |
   | Variable | `TIKIT_DEPLOY_USER` | Non-root deployment user |
   | Secret | `TIKIT_DEPLOY_SSH_KEY` | Full dedicated private key, not the public key |
   | Secret | `TIKIT_DEPLOY_KNOWN_HOSTS` | Independently verified known_hosts line |

   In **Settings → Secrets and variables → Actions → Variables** (repository
   scope, not environment scope), leave `TIKIT_DEPLOY_ENABLED` unset or
   `false` until the other steps are complete. Ensure CI is green, protect
   `main` with the test status check/required review as applicable, and
   only then set it to `true`. Code merged to `main` will run on the
   server, so this trust boundary matters. Use a manual workflow run on
   `main` to verify initial deployment without an unrelated code change.

## Behavior and recovery

Deploy fetches main, rejects unexpected/dirty/diverged checkouts, skips an
outdated tested SHA, checks the existing project's container labels and
MongoDB health, checks out the exact tested SHA, and builds the bot image.
It checks main again before recreating **only** the bot via
`docker compose up -d --no-deps --no-build --wait ... bot`. No `down`,
volume removal, database container recreation, or writes to `.env`.
Server-side locking and Actions concurrency prevent overlapping deploys.
The checkout remains detached at the deployed commit; local branches are
not force-reset. The build can update the local image tag, but until
`up` the running bot container retains its previous image.

A build failure before restart restores the previous checkout and leaves the
running bot alone. If startup fails after restart begins, automatic rollback
is deliberately not attempted because data/schema compatibility needs review.
The logs give the previous checkout SHA and previous image ID; diagnose with
server-side Compose status/logs (avoid posting logs containing user data).
Disable automatic deployment while recovering, acquire the same checkout
lock, and if safe for the current DB, manually check out the previous SHA,
build it and recreate only the existing bot using the same Compose project
and `.env`. Restore backups only after verifying the requested data loss.
A later successful push deploys only if main and the current checkout are
compatible; manual intervention is required for a forced main rewrite.
A normal successful run verifies the process is running, not that the bot
has authenticated with Discord. Check Discord readiness after initial setup.
Updating the database service, its credentials, or storage layout requires
an independent migration.

References: [uv in GitHub Actions](https://docs.astral.sh/uv/guides/integration/github/),
[workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax),
[Compose in production](https://docs.docker.com/compose/how-tos/production/).
