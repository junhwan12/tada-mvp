#!/usr/bin/env bash
# Runs on the VM.
#   ./tada.sh deploy <tag>   back up, switch the image, return to the old one if it is not ready
#   ./tada.sh backup         write one more snapshot (for cron)
set -euo pipefail
cd "$(dirname "$0")"

read -ra compose <<<"${COMPOSE:-docker compose}"
backups=/var/backups/tada
current=$(cat .deployed-tag 2>/dev/null || true)

run() { TADA_TAG=$1 "${compose[@]}" "${@:2}"; }
one_off() { run "$1" run --rm --no-deps -T app python -m app.backup "${@:2}"; }

ready() {
  local check="import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=2)"
  for _ in $(seq "${READY_ATTEMPTS:-30}"); do
    run "$1" exec -T app python -c "$check" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

deploy() {
  local tag=$1 backup=""
  run "$tag" pull app proxy
  if [[ -n $current ]]; then
    # Stop first, so nothing is written between the snapshot and the switch.
    run "$current" stop app
    if ! backup=$(one_off "$current" create "$backups" | tail -n 1) || [[ -z $backup ]]; then
      run "$current" up -d app
      echo "Backup failed. $current is still running." >&2
      return 1
    fi
  fi
  if run "$tag" up -d && ready "$tag"; then
    echo "$tag" >.deployed-tag
    echo "Deployed $tag"
    return 0
  fi

  echo "$tag did not become ready." >&2
  run "$tag" logs --tail 30 app >&2 || true
  if [[ -n $current ]]; then
    run "$tag" stop app || true
    # The new version may have migrated the database, which the old one cannot open.
    one_off "$current" restore "$backup"
    run "$current" up -d
    if ready "$current"; then
      echo "Returned to $current with $backup" >&2
    else
      echo "Return to $current failed. Database copy: $backup" >&2
    fi
  fi
  return 1
}

case ${1:-} in
  deploy)
    [[ ${2:-} =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] || { echo "usage: $0 deploy <tag>" >&2; exit 2; }
    deploy "$2"
    ;;
  backup)
    [[ -n $current ]] || { echo "Nothing is deployed yet." >&2; exit 1; }
    run "$current" exec -T app python -m app.backup create "$backups"
    ;;
  *)
    echo "usage: $0 deploy <tag> | backup" >&2
    exit 2
    ;;
esac
