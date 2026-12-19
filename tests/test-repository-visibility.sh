#!/usr/bin/env bash
set -Eeuo pipefail
root=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d /tmp/edge-release-check.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
git -C "$root" archive HEAD | tar -x -C "$work"
cd "$work"
cp "$root/scripts/verify.sh" scripts/verify.sh
git init -q
git config user.name "Fixture"
git config user.email fixture@example.org
git config commit.gpgsign false
git add -- .gitignore versions.env
git commit -qm "Local fixture"
mkdir -p private
marker=$(printf 'Bearer %032d' 1)
printf '%s\n' "$marker" > private/offline.txt
./scripts/verify.sh >/dev/null
reject() {
  if ./scripts/verify.sh > private/result 2>&1; then
    echo 'publishable marker was missed' >&2
    exit 1
  fi
  grep -q 'Potential secret' private/result
  if grep -Fq "$marker" private/result; then
    echo 'scanner echoed a matched line' >&2
    exit 1
  fi
}
cp private/offline.txt new-file.txt
reject
git add new-file.txt
printf 'safe\n' > new-file.txt
reject
git commit -qm "Synthetic marker"
git add new-file.txt
git commit -qm "Remove synthetic marker"
reject
echo 'test-repository-visibility: passed'
