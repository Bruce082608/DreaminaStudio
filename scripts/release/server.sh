#!/usr/bin/env bash
# Server side of a release. Runs from an unpacked release folder:
#   server.sh prepare   builds the image and drills it offline; nothing live changes
#   server.sh publish   backs up, swaps backend and website, undoes everything on any failure
#   server.sh rollback  returns to the version that was live before "publish"
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
stage=$PWD
release=${stage##*/}
live=${LIVE_BACKEND:-/var/www/dreamina_studio_backend}
front=${LIVE_FRONTEND:-/var/www/dreamina_studio}
nginx_config=${LIVE_NGINX:-/etc/nginx/conf.d/dreamina_studio.conf}
backups=${LIVE_BACKUPS:-/var/backups/dreamina_studio}
domain=dreamer3.com
site=https://$domain
db=$live/data/dreamina_studio.sqlite3
container=dreamina_backend
image=dreamina-studio-backend:$release
exec 9>/run/lock/dreamina-studio-deploy.lock
flock -n 9 || { echo '另一个发布正在进行' >&2; exit 1; }
exec 8>/run/lock/dreamina-studio-release.lock
flock -n 8 || { echo '另一个发布正在进行' >&2; exit 1; }

say() { printf '%s %s\n' "$(date +%T)" "$*"; }
die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }
trap 'printf "FAILED at line %s\n" "$LINENO" >&2' ERR
normalized_hash() { tr -d '\r' < "$1" | sha256sum | cut -d' ' -f1; }
public_curl() { curl -sS --max-time 12 --resolve "$domain:443:127.0.0.1" "$@"; }

# The live site must be exactly what this release was merged from. Anything else
# means work that is only on the server, and publishing would silently drop it.
check_baseline() {
    [[ $(docker inspect -f '{{.State.Health.Status}}' "$container") == healthy ]] || die '线上后端当前不健康'
    docker exec -i "$container" python - < check_baseline.py > live-hashes.txt
    python3 - <<'PY'
from pathlib import Path
def table(name):
    return dict(reversed(line.split("  ", 1)) for line in Path(name).read_text().splitlines() if line)
live, base, new = table("live-hashes.txt"), table("baseline.sha256"), table("candidate.sha256")
changed = [path for path, digest in live.items() if path in base and digest not in (base[path], new.get(path))]
extra = [path for path in live if path not in base and path not in new]
if extra:
    print("NOTE: only on the server, not used by this release:", *extra)
if changed or len(live) < 40:
    raise SystemExit("STOPPED: 线上后端有未合并的改动：" + " ".join(changed or ["(文件太少)"]))
print(f"Backend baseline verified: {len(live)} files")
PY
    [[ " $(cat baseline-compose.sha256) $(normalized_hash docker-compose.yml) " == *" $(normalized_hash "$live/docker-compose.yml") "* ]] \
        || die '线上 docker-compose.yml 有未合并的改动'
    [[ " $(cat baseline-index.sha256) $(normalized_hash dist/index.html) " == *" $(normalized_hash "$front/index.html") "* ]] \
        || die '线上网页不是预期的版本'
    say 'Baseline matches the live site'
}

active_tasks() {
    sqlite3 -readonly -cmd '.timeout 5000' "$db" "
        SELECT (SELECT count(*) FROM agent_runs WHERE status IN ('queued','generating','reconciling','planning','processing','stitching')
                    AND NOT (status = 'reconciling' AND stage = 'late_reconciliation'))
             + (SELECT count(*) FROM worker_jobs WHERE status IN ('pending','queued','claimed','running'))
             + (SELECT count(*) FROM studio_inspiration_reports WHERE status IN ('queued','running'))
             + (SELECT count(*) FROM studio_agent_actions WHERE status = 'running');"
}
wait_idle() {
    local count
    for ((i = 0; i < ${1:-1}; i++)); do
        count=$(active_tasks)
        [[ $count == 0 ]] && return 0
        say "有 $count 个任务正在生成，等待完成"
        sleep 15
    done
    printf 'ACTIVE_TASKS=%s\n' "$count" >&2
    return 75
}

prepare() {
    rm -f staging-passed
    check_baseline
    (( $(df --output=avail -m "$live" "$(docker info -f '{{.DockerRootDir}}')" | tail -n +2 | sort -n | head -1) > 1500 )) || die '服务器剩余空间不足 1.5 GB'
    docker inspect -f '{{.Image}}' "$container" > base-image.id
    docker inspect -f '{{.Config.Image}}' "$container" > base-image.name
    docker tag "$(cat base-image.id)" "dreamina-studio-backend:base-$release"
    chmod -R a+rX backend
    say 'Building the backend image'
    DOCKER_BUILDKIT=1 docker build --network "${BUILD_NETWORK:-default}" --build-arg "BASE=dreamina-studio-backend:base-$release" -q -t "$image" backend > /dev/null
    docker image inspect -f '{{.Id}}' "$image" > candidate-image.id
    local format='{{json .Config.User}} {{json .Config.Cmd}} {{json .Config.WorkingDir}} {{json .Config.Entrypoint}}'
    [[ $(docker image inspect -f "$format" "$image") == "$(docker image inspect -f "$format" "$(cat base-image.id)")" ]]
    docker run -i --rm --network none "$image" sh -ec 'cd /app && sha256sum --quiet -c -' < candidate.sha256
    docker run --rm --network none --read-only --tmpfs /tmp -e HOME=/tmp -e JIMENG_NOVEL_DISABLE_TELEMETRY=1 "$image" jimeng-novel --version | tee cli-version.txt
    grep -qF "$(cat cli-version.expected)" cli-version.txt || die '即梦短剧 CLI 版本不对'

    say 'Offline drill on a copy of the live database'
    drill=$(mktemp -d /var/tmp/dreamina-drill.XXXXXX)
    drill_name=drill-$release
    trap 'docker rm -f "$drill_name" >/dev/null 2>&1 || true; rm -rf "$drill"' EXIT
    sqlite3 -readonly -cmd '.timeout 5000' "$db" ".backup '$drill/dreamina_studio.sqlite3'"
    chown -R 10001:10001 "$drill"
    docker run -d --name "$drill_name" --init --network none --read-only -m 500m --cpus 1 --oom-score-adj 900 \
        --tmpfs /tmp --tmpfs /app/logs:uid=10001 --tmpfs /app/outputs:uid=10001 --tmpfs /app/runtime-home:uid=10001 \
        -v "$drill:/app/data" \
        -e DREAMINA_DATABASE_URL=sqlite:////app/data/dreamina_studio.sqlite3 -e ENV=production \
        -e DREAMINA_DATA_DIR=/app/data -e DREAMINA_OUTPUTS_DIR=/app/outputs -e TOKEN_POOL_FILE=/app/runtime-home/.jimeng/token-pool.json \
        -e DREAMINA_AUTH_SECRET="$(openssl rand -hex 32)" -e DREAMINA_ADMIN_PASSWORD="$(openssl rand -hex 16)" \
        -e DREAMINA_ADMIN_EMAIL=drill@example.com "$image" > /dev/null
    local alive=0
    for _ in $(seq 1 60); do
        if docker exec "$drill_name" curl -fsS --max-time 2 http://127.0.0.1:8000/health 2>/dev/null | grep -q alive; then alive=1; break; fi
        sleep 1
    done
    docker logs "$drill_name" > drill.log 2>&1
    if [[ $alive != 1 ]] || grep -q Traceback drill.log; then tail -40 drill.log; die '演练启动失败'; fi
    smoke docker exec "$drill_name" curl
    touch staging-passed
    say STAGING_PASSED
}

# The same questions for the drill container and for the live backend.
smoke() {
    local path code
    "$@" -fsS --max-time 8 http://127.0.0.1:8000/creation-contract > contract.json
    python3 - <<'PY'
import json
contract = json.load(open("contract.json"))
for key in ("videoTaskModels", "zexiModels", "zexiPricing", "image2imageModels"):
    assert contract.get(key), key
assert "modelLabels" in contract
assert "novel_kling4.5" in contract["videoModelSpecs"]
PY
    "$@" -fsS --max-time 8 http://127.0.0.1:8000/models/availability | python3 -c '
import json, sys
data = json.load(sys.stdin)
assert isinstance(data["enabled"], dict) and set(data["locked"].values()) <= {"服务器功能维护中，请稍等"}'
    for path in /notifications/banner /auth/me/settings /admin/jimeng/accounts /studio-agent/conversations \
        /admin/provider-locks /admin/models/official /admin/providers/zexi /local-agent/bridges; do
        code=$("$@" -sS --max-time 8 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8000$path")
        [[ $code == 401 ]] || die "$path 返回 $code，应为 401"
    done
}

readiness() {
    docker exec "$container" curl -fsS --max-time 3 http://127.0.0.1:8000/health/ready 2>/dev/null |
        python3 -c 'import json, sys; print(json.load(sys.stdin)["status"])' 2>/dev/null
}
ready() {  # at least as ready as the site was before the release
    local status
    for _ in $(seq 1 90); do
        status=$(readiness || true)
        if [[ $status == ready || ( -n $status && $status == "$(cat ready-before.txt)" ) ]]; then return 0; fi
        sleep 1
    done
    return 1
}
install_file() {  # mode source target: never leaves a half-written file
    install -m "$1" "$2" "$3.$release" && mv -f "$3.$release" "$3"
}
activate_proxy() { install_file 0644 "$1" "$nginx_config" && nginx -t 2>/dev/null && systemctl reload nginx; }
restore_proxy() { activate_proxy "$backup/nginx.conf"; }
restore_front() { cp -a "$backup/front/." "$front/"; }
restore_backend() {
    install_file 0600 "$backup/production.env" "$live/.env" && install_file 0644 "$backup/docker-compose.yml" "$live/docker-compose.yml" &&
        (cd "$live" && docker compose up -d --no-deps --no-build backend) && ready
}
copy_front() {  # new assets first, the pages that use them last; old assets stay for open tabs
    chmod -R a+rX dist
    (cd dist && tar --exclude=./index.html --exclude=./sw.js -cf - .) | tar --no-same-owner -xf - -C "$front"
    install_file 0644 dist/sw.js "$front/sw.js"
    install_file 0644 dist/index.html "$front/index.html"
}

publish() {
    [[ -f staging-passed && ! -f published-at ]] || die '请先运行 prepare（或本版本已经发布过）'
    [[ $(docker inspect -f '{{.Image}}' "$container") == "$(cat base-image.id)" ]] || die '演练之后线上版本又变了，请重新 prepare'
    [[ $(docker image inspect -f '{{.Id}}' "$image") == "$(cat candidate-image.id)" ]]
    check_baseline
    nginx -t 2>/dev/null
    readiness > ready-before.txt
    wait_idle 40

    install -d -m 0700 "$backups/$release"
    backup=$(mktemp -d "$backups/$release/attempt.XXXXXX")
    cp -p "$nginx_config" "$backup/nginx.conf"
    cp -p "$live/.env" "$backup/production.env"
    cp -p "$live/docker-compose.yml" "$backup/docker-compose.yml"
    cp -a "$front" "$backup/front"
    cp base-image.name "$backup/old-image.txt"
    # The compose file pins the image by tag; make sure it still names this one.
    python3 - "$backup" "$image" <<'PY'
from pathlib import Path
import re, sys
backup, image = Path(sys.argv[1]), sys.argv[2]
config = (backup / "nginx.conf").read_bytes().decode()
marker = "    location /api/ {"
assert config.count(marker) == 1, "Unexpected proxy configuration"
start = config.index(marker)
end = config.index("\n    }", start)
gate = '''    location ^~ /api/ {
        default_type application/json;
        add_header Retry-After 5 always;
        return 503 '{"detail":"服务正在更新，请稍后重试。"}';'''
(backup / "maintenance.conf").write_text((config[:start] + gate + config[end:]).replace(
    "error_page 500 502 503 504", "error_page 500 502 504"))
# The normal site denies framing and inline scripts. Only install the isolated
# preview location when absent, preserving all other site-specific directives.
preview = Path("agent-preview.conf").read_text()
assert 'location = /agent-preview.html {' in preview and 'sandbox allow-scripts;' in preview
if not re.search(r'(?m)^\s*location\s*=\s*/agent-preview\.html\s*\{', config):
    config = config[:start] + preview + "\n" + config[start:]
(backup / "nginx-next.conf").write_bytes(config.encode())
env = (backup / "production.env").read_bytes()
env, count = re.subn(rb"(?m)^DREAMINA_BACKEND_IMAGE=[^\r\n]*", b"DREAMINA_BACKEND_IMAGE=" + image.encode(), env)
assert count == 1, "Expected one backend image setting"
# First release of the feature: administrators only, unless already decided.
if not re.search(rb"(?m)^DREAMINA_LOCAL_AGENT_ADMIN_ONLY=", env):
    env = env.rstrip(b"\r\n") + b"\nDREAMINA_LOCAL_AGENT_ADMIN_ONLY=true\n"
(backup / "production-next.env").write_bytes(env)
PY
    [[ $(docker compose --project-directory "$live" -f "$stage/docker-compose.yml" --env-file "$backup/production-next.env" config --images) == "$image" ]]
    [[ $(docker image inspect -f '{{.Id}}' "$(cd "$live" && docker compose config --images)") == "$(cat base-image.id)" ]] || die '.env 里的镜像不是正在运行的镜像'

    maintenance=0 backend_swapped=0 front_swapped=0
    undo() {
        local code=$?
        trap - EXIT ERR
        (( code == 0 )) && return
        set +e
        say '发布出错，正在恢复旧版本' >&2
        if (( front_swapped )); then restore_front && echo PREVIOUS_FRONTEND_RESTORED >&2 || echo FRONTEND_REQUIRES_ATTENTION >&2; fi
        if (( backend_swapped )); then restore_backend && echo PREVIOUS_BACKEND_RESTORED >&2 || echo BACKEND_REQUIRES_ATTENTION >&2; fi
        if (( maintenance )); then restore_proxy && echo PROXY_RESTORED >&2 || echo PROXY_REQUIRES_ATTENTION >&2; fi
        exit "$code"
    }
    trap undo EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM HUP

    say 'Maintenance page on'
    maintenance=1
    install_file 0644 "$backup/maintenance.conf" "$nginx_config"
    nginx -t 2>/dev/null
    systemctl reload nginx
    code=
    for _ in $(seq 1 10); do
        code=$(public_curl -o /dev/null -w '%{http_code}' "$site/api/health" || true)
        [[ $code == 503 ]] && break
        sleep 1
    done
    [[ $code == 503 ]]
    wait_idle 1
    sqlite3 -readonly -cmd '.timeout 5000' "$db" ".backup '$backup/database.sqlite3'"
    [[ $(sqlite3 -readonly "$backup/database.sqlite3" 'PRAGMA quick_check') == ok ]]

    say 'Swapping the backend'
    backend_swapped=1
    install_file 0644 docker-compose.yml "$live/docker-compose.yml"
    install_file 0600 "$backup/production-next.env" "$live/.env"
    (cd "$live" && docker compose up -d --no-deps --no-build backend)
    ready
    [[ $(docker inspect -f '{{.Image}}' "$container") == "$(cat candidate-image.id)" ]]
    docker exec -i "$container" sh -ec 'cd /app && sha256sum --quiet -c -' < candidate.sha256
    [[ $(docker exec "$container" printenv DREAMINA_LOCAL_AGENT_ADMIN_ONLY) == "$(sed -n 's/^DREAMINA_LOCAL_AGENT_ADMIN_ONLY=//p' "$backup/production-next.env" | tr -d '\r')" ]]
    smoke curl
    [[ $(sqlite3 -readonly -cmd '.timeout 5000' "$db" 'PRAGMA quick_check') == ok ]]
    for _ in $(seq 1 30); do
        docker logs --since 5m "$container" > backend-start.log 2>&1 || true
        grep -q 'Generation scheduler started' backend-start.log && break
        sleep 1
    done
    grep -q 'Generation scheduler started' backend-start.log
    if grep -q Traceback backend-start.log; then grep -A12 Traceback backend-start.log | head -40; false; fi

    say 'Swapping the website'
    front_swapped=1
    copy_front
    activate_proxy "$backup/nginx-next.conf"
    alive=0
    for _ in $(seq 1 20); do
        if public_curl -f "$site/api/health" 2>/dev/null | grep -q '"status":"alive"'; then alive=1; break; fi
        sleep 1
    done
    [[ $alive == 1 ]]
    public_curl -f "$site/" | cmp - dist/index.html
    public_curl -f "$site/downloads/dreamina-agent-bridge.mjs" | cmp - dist/downloads/dreamina-agent-bridge.mjs
    public_curl -f "$site/agent-preview.html" | cmp - dist/agent-preview.html
    public_curl -fI "$site/agent-preview.html" | grep -i '^content-security-policy:.*sandbox allow-scripts;' >/dev/null
    asset=$(grep -o '/assets/index-[^"]*\.js' dist/index.html | head -1)
    public_curl -f "$site$asset" | cmp - "dist$asset"
    [[ $(public_curl -o /dev/null -w '%{http_code}' "$site/api/studio-agent/conversations") == 401 ]]
    ready

    maintenance=0
    printf '%s\n' "$backup" > backup-path
    date -Is > published-at
    trap - EXIT
    # Keep the source folder on the server in step with the running image.
    while read -r _ path; do
        [[ -e "$live/$path" ]] && install -D -m 0600 "$live/$path" "$backup/source/$path"
        install -D -m 0644 "backend/app/$path" "$live/$path"
    done < candidate.sha256
    say RELEASE_PUBLISHED_OK
}

rollback() {
    [[ -f backup-path ]] || die '本版本没有发布过'
    [[ $(docker inspect -f '{{.Image}}' "$container") == "$(cat candidate-image.id)" ]] || die '线上已经是别的版本，不自动回滚'
    backup=$(cat backup-path)
    wait_idle 40
    # The database stays as it is: new tasks and credits must not be lost.
    restore_front
    restore_backend
    if cmp -s "$nginx_config" "$backup/nginx-next.conf"; then restore_proxy; fi
    if [[ -d $backup/source ]]; then cp -a "$backup/source/." "$live/"; fi
    rm -f published-at staging-passed
    say ROLLED_BACK
}

case ${1:-} in
    prepare | publish | rollback) "$1" ;;
    *) die '用法：server.sh prepare | publish | rollback' ;;
esac
