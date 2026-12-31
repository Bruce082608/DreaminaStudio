#!/usr/bin/env bash
# pack.sh <live commit> <output folder>: package HEAD for server.sh.
# <live commit> is what production runs now; its hashes guard against
# overwriting changes that exist only on the server.
set -Eeuo pipefail
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
base=$(git rev-parse "$1^{commit}"); out=$2
release=$(date -u +%Y%m%d)-$(git rev-parse --short=8 HEAD)
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo 'Commit first' >&2; exit 1; }
mkdir -p "$out"; out=$(cd "$out" && pwd)
work=$(mktemp -d); trap 'rm -rf "$work"; git worktree prune' EXIT
stage=$work/$release
mkdir -p "$stage/backend/app" "$work/base"
git archive HEAD backend | tar -xf - -C "$work"
git archive "$base" | tar -xf - -C "$work/base"
rm -f "$work"/backend/test_*.py "$work"/base/backend/test_*.py "$work"/backend/{Dockerfile,.dockerignore,.env.example}
mv "$work/backend/docker-compose.yml" "$stage/docker-compose.yml"
cp -R "$work/backend/." "$stage/backend/app/"
# Git Bash marks binary input with "*" while the server reads two-space
# manifests. Normalize only the delimiter, never the actual file bytes.
manifest_hashes() { xargs -d '\n' sha256sum | sed -E 's/^([[:xdigit:]]{64}) \*/\1  /'; }
hashes() { (cd "$1" && find . -type f \( -name '*.py' -o -name '*.json' \) -printf '%P\n' | sort | manifest_hashes); }
hashes "$work/base/backend" > "$stage/baseline.sha256"
(cd "$stage/backend/app" && find . -type f -printf '%P\n' | sort | manifest_hashes) > "$stage/candidate.sha256"
sha256sum < "$work/base/backend/docker-compose.yml" | cut -d' ' -f1 > "$stage/baseline-compose.sha256"

npm run build -- --outDir "$stage/dist" --emptyOutDir > /dev/null
ln -s "$PWD/node_modules" "$work/base/node_modules"
(cd "$work/base" && npm run build > /dev/null)
sha256sum < "$work/base/dist/index.html" | cut -d' ' -f1 > "$stage/baseline-index.sha256"

arg() { sed -n "s/^ARG $1=//p" backend/Dockerfile; }
sed -e "s|@VERSION@|$(arg JIMENG_NOVEL_VERSION)|" -e "s|@PACKAGE_URL@|$(arg JIMENG_NOVEL_PACKAGE_URL)|" \
    -e "s|@ARCHIVE@|$(arg JIMENG_NOVEL_ARCHIVE)|" -e "s|@ARCHIVE_SHA256@|$(arg JIMENG_NOVEL_ARCHIVE_SHA256)|" \
    scripts/release/overlay.Dockerfile > "$stage/backend/Dockerfile"
if grep -q '=@' "$stage/backend/Dockerfile"; then echo 'CLI version missing in backend/Dockerfile' >&2; exit 1; fi
arg JIMENG_NOVEL_VERSION > "$stage/cli-version.expected"
cp scripts/release/{server.sh,check_baseline.py} "$stage/"
# Carry only the new frame's location, never overwrite the site's TLS or API settings.
sed -n '/^    location = \/agent-preview\.html {$/,/^    }$/p' dreamina_studio_tls.conf > "$stage/agent-preview.conf"
test -s "$stage/agent-preview.conf"
chmod +x "$stage/server.sh"
tar --owner=0 --group=0 -C "$work" -czf "$out/$release.tgz" "$release"
(cd "$out" && sha256sum "$release.tgz" | tee "$release.tgz.sha256")
