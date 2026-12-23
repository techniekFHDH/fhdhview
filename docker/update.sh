#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Installs the newest version when somebody clicked "Update" on /admin.
# Runs on the server itself, every minute from cron:
#   * * * * * bash /path/to/fhdhview/docker/update.sh
# The app can only leave a request; it has no access to Docker or this folder.

set -u
export PATH="$PATH:/usr/local/bin:/usr/bin:/bin"

compose() { docker compose -f docker/docker-compose.yml "$@"; }

in_app() { compose exec -T app sh -c "$1"; }

report() {   # state, message
    printf '%s\n%s\n%s\n' "$1" "$(git log -1 --format='%h, %cd' --date=format:'%d-%m-%Y %H:%M')" "$2" |
        in_app 'cat > /data/update/status.new && mv /data/update/status.new /data/update/status'
}

start() { compose build && compose up -d --wait --wait-timeout 180; }

main() {
    cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
    exec 9> .git/update.lock
    flock -n 9 || exit 0        # the previous run is still busy

    # tell the app that this script is installed, and see if there is a request
    in_app 'mkdir -p /data/update && touch /data/update/seen && rm /data/update/request 2>/dev/null' \
        < /dev/null > /dev/null 2>&1 || exit 0

    echo "$(date '+%F %T') update requested"
    local old new image
    old=$(git rev-parse HEAD)
    image=$(compose images -q app)
    report busy "Downloading the newest version"
    if ! git fetch -q || ! new=$(git rev-parse '@{upstream}'); then
        report failed "Could not reach GitHub. Nothing was changed."
        return
    fi
    if [ "$old" = "$new" ]; then
        report done "This was already the newest version."
        return
    fi
    if ! git merge -q --ff-only "$new"; then
        report failed "The files on the server were changed by hand. Nothing was updated."
        return
    fi
    report busy "Installing the newest version"
    if start; then
        report done "Updated to the newest version."
        docker image rm "$image" > /dev/null 2>&1
    else
        echo "the new version does not start, going back to $old"
        git reset -q --keep "$old"
        start
        report failed "The newest version did not start. The previous version is back."
    fi
}

main "$@"
exit    # bash must not read on: this file may just have been replaced
