#!/usr/bin/env bash
# Install a reviewed copy OUTSIDE the Git checkout. Use a restricted SSH key.
set -euo pipefail
umask 077

die() { printf 'Deploy refused: %s\n' "$*" >&2; exit 1; }

[[ $# == 2 ]] || die "expected fixed checkout path and Compose project name"
[[ $EUID != 0 ]] || die "do not deploy as root"
[[ $1 == /* && $2 =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "invalid configured target"
repo=$(realpath -e -- "$1")
project=$2
[[ -d "$repo/.git" ]] || die "target must be a regular Git clone"

# OpenSSH supplies the original command even for a forced command. Never eval it.
[[ ${SSH_ORIGINAL_COMMAND:-} =~ ^deploy\ ([0-9a-f]{40})$ ]] || die "expected an exact commit SHA"
sha=${BASH_REMATCH[1]}
cd -- "$repo"
[[ $(git rev-parse --show-toplevel) == "$repo" ]] || die "unexpected Git root"
[[ $(git config --get remote.origin.url) =~ ^(https://github\.com/sonkidev/tikit(\.git)?|git@github\.com:sonkidev/tikit(\.git)?)$ ]] ||
  die "unexpected Git origin"

# Server-side lock also covers retries and runs from other runners.
exec 9>.git/tikit-deploy.lock
flock -w 1200 9 || die "deployment is busy"
[[ -z $(git status --porcelain=v1) ]] || die "checkout has local changes"
[[ -f .env && ! -L .env ]] || die "local .env is missing or a symlink"
[[ -f compose.yaml && ! -L compose.yaml ]] || die "expected compose.yaml"
if git ls-files --error-unmatch .env >/dev/null 2>&1; then die ".env must not be tracked"; fi

git fetch --no-tags origin refs/heads/main:refs/remotes/origin/main
tip=$(git rev-parse refs/remotes/origin/main)
if [[ "$tip" != "$sha" ]]; then
  printf 'Skipping superseded main commit %s (current main %s).\n' "$sha" "$tip"
  exit 0
fi
old_sha=$(git rev-parse HEAD)
git merge-base --is-ancestor "$old_sha" "$sha" || die "checkout is ahead of/diverged from tested main"
if git cat-file -e "$sha:.env" 2>/dev/null; then die "target commit tracks .env"; fi

# Explicit target: neither .env nor a Compose default can change the project name.
compose=(docker compose --project-directory "$repo" --project-name "$project" --env-file "$repo/.env" -f "$repo/compose.yaml")
"${compose[@]}" config --quiet

# Bootstrap is manual. Reject unknown or relocated Compose projects rather
# than accidentally create a fresh database or restart a different bot.
for service in bot mongodb; do
  container=$("${compose[@]}" ps --all --quiet "$service")
  [[ "$container" =~ ^[0-9a-f]{12,64}$ ]] || die "expected one existing $project/$service container"
  working_dir=$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' "$container")
  config_file=$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.project.config_files" }}' "$container")
  [[ "$working_dir" == "$repo" && "$config_file" == "$repo/compose.yaml" ]] || die "unexpected Compose container location"
  if [[ "$service" == mongodb ]]; then
    [[ $(docker inspect --format '{{.State.Health.Status}}' "$container") == healthy ]] || die "MongoDB is not healthy"
  else
    old_image=$(docker inspect --format '{{.Image}}' "$container")
  fi
done
printf 'Previous checkout: %s; previous bot image: %s\n' "$old_sha" "$old_image"

# On failures before restart, restore source files; the old running bot and
# database are untouched. If restart was attempted, keep the new source for
# debugging and require an explicit (database-compatible) manual rollback.
restore_source=0
cleanup() {
  local result=$?
  if (( restore_source )); then
    git switch --detach "$old_sha" >/dev/null || printf 'Failed to restore previous checkout %s\n' "$old_sha" >&2
  fi
  return "$result"
}
trap cleanup EXIT
git switch --detach "$sha"
restore_source=1
[[ $(git rev-parse HEAD) == "$sha" ]] || die "checkout does not match tested commit"
[[ -f .env && ! -L .env ]] || die "local .env lost during checkout"
"${compose[@]}" config --quiet
"${compose[@]}" build bot

# A push during a long build may supersede this run. Do not start the old
# build; a later successful run will build and start the newer tested commit.
git fetch --no-tags origin refs/heads/main:refs/remotes/origin/main
tip=$(git rev-parse refs/remotes/origin/main)
if [[ "$tip" != "$sha" ]]; then
  printf 'Skipping superseded main commit after build: %s\n' "$sha"
  exit 0
fi

restore_source=0
"${compose[@]}" up -d --no-deps --no-build --wait --wait-timeout 60 bot
# Compose has no app-level health check for the bot. Verify process state
# only, not successful login to Discord. Do not print potentially private logs.
sleep 5
container=$("${compose[@]}" ps --status running --quiet bot)
[[ "$container" =~ ^[0-9a-f]{12,64}$ ]] || die "bot process is not running"
[[ $(docker inspect --format '{{.State.Running}} {{.State.Restarting}}' "$container") == "true false" ]] || die "bot process is not stable"
printf 'Started tested main commit %s (process running).\n' "$sha"
