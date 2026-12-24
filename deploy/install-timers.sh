#!/bin/bash
# Install the systemd units for the directory this project lives in and the current user.
# Run from the project root:  bash deploy/install-timers.sh
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(id -un)"
for f in "$DIR"/deploy/ki-events-*.service "$DIR"/deploy/ki-events-*.timer; do
    sed -e "s#/opt/ki-events#$DIR#g" -e "s#^User=.*#User=$USER_NAME#" "$f" | sudo tee "/etc/systemd/system/$(basename "$f")" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now ki-events-daily.timer ki-events-weekly.timer
systemctl list-timers 'ki-events-*' --no-pager
