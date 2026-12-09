#!/usr/bin/env bash
# Откат на коммит, сохранённый перед последним деплоем.
set -euo pipefail
cd "$(dirname "$0")/.."
git reset --hard "$(cat .previous_commit)"
bash deploy/deploy.sh
