#!/usr/bin/env bash
# Запускается на сервере (из GitHub Actions или вручную) под пользователем domkapital.
set -euo pipefail
cd "$(dirname "$0")/.."
export XDG_RUNTIME_DIR="/run/user/$(id -u)"

git rev-parse HEAD > .previous_commit
git pull --ff-only origin main
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.lock
mkdir -p "$HOME/.config/systemd/user"
cp deploy/domkapital.service "$HOME/.config/systemd/user/domkapital.service"
systemctl --user daemon-reload
systemctl --user enable domkapital >/dev/null 2>&1
systemctl --user restart domkapital
sleep 3
systemctl --user --no-pager status domkapital | head -8
