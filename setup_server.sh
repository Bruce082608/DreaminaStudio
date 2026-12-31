#!/usr/bin/env bash
# Dreamina Studio single-server deployer for OpenCloudOS 8 / CentOS 8 / RHEL 8.
# Run as root from any working directory. TLS is handled separately; see README.md.

set -Eeuo pipefail
umask 027

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
FRONTEND_SOURCE="${SCRIPT_DIR}/dist"
BACKEND_SOURCE="${SCRIPT_DIR}/backend"
NGINX_SOURCE="${SCRIPT_DIR}/dreamina_studio.conf"

FRONTEND_DIR="${DREAMINA_FRONTEND_DIR:-/var/www/dreamina_studio}"
BACKEND_DIR="${DREAMINA_BACKEND_DIR:-/var/www/dreamina_studio_backend}"
ACME_DIR="${DREAMINA_ACME_DIR:-/var/www/certbot}"
NGINX_TARGET="${DREAMINA_NGINX_CONFIG:-/etc/nginx/conf.d/dreamina_studio.conf}"
CONTAINER_UID="${DREAMINA_CONTAINER_UID:-10001}"
CONTAINER_GID="${DREAMINA_CONTAINER_GID:-10001}"
BACKUP_ROOT="${DREAMINA_BACKUP_ROOT:-/var/backups/dreamina_studio}"
DEPLOY_TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="${BACKUP_ROOT}/${DEPLOY_TIMESTAMP}"

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

validate_deploy_dir() {
    local label="$1"
    local path="$2"
    local resolved

    [[ "$path" == /* ]] || die "${label} must be an absolute path."
    resolved="$(readlink -m -- "$path")"
    case "$resolved" in
        /|/bin|/boot|/dev|/etc|/home|/opt|/root|/run|/srv|/tmp|/usr|/var|/var/www)
            die "Refusing unsafe ${label}: ${resolved}"
            ;;
    esac
    printf '%s' "$resolved"
}

read_env_value() {
    local key="$1"
    local file="$2"
    local line value

    line="$(grep -E "^[[:space:]]*${key}[[:space:]]*=" "$file" | tail -n 1 || true)"
    value="${line#*=}"
    value="$(printf '%s' "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]\r]*$//')"
    if [[ ${#value} -ge 2 ]]; then
        if [[ "${value:0:1}" == '"' && "${value: -1}" == '"' ]] \
            || [[ "${value:0:1}" == "'" && "${value: -1}" == "'" ]]; then
            value="${value:1:${#value}-2}"
        fi
    fi
    printf '%s' "$value"
}

reject_placeholder() {
    local key="$1"
    local value="$2"
    local minimum="$3"
    local normalized

    [[ -n "$value" ]] || die "${key} is empty in the deployment .env file."
    (( ${#value} >= minimum )) || die "${key} must contain at least ${minimum} characters."
    normalized="$(printf '%s' "$value" | tr '[:upper:]' '[:lower:]')"
    case "$normalized" in
        *replace-with*|*change-me*|*changeme*|*placeholder*|*example*|*local-dev-secret*|password|admin123)
            die "${key} still contains an obvious placeholder value."
            ;;
    esac
}

[[ "${EUID}" -eq 0 ]] || die "Run this script as root."
FRONTEND_DIR="$(validate_deploy_dir DREAMINA_FRONTEND_DIR "$FRONTEND_DIR")"
BACKEND_DIR="$(validate_deploy_dir DREAMINA_BACKEND_DIR "$BACKEND_DIR")"
ACME_DIR="$(validate_deploy_dir DREAMINA_ACME_DIR "$ACME_DIR")"
[[ "$FRONTEND_DIR" != "$BACKEND_DIR" ]] || die "Frontend and backend deployment directories must differ."
[[ "$BACKEND_DIR/" != "$FRONTEND_DIR/"* ]] || die "Backend deployment directory cannot be inside the frontend directory."
[[ "$FRONTEND_DIR/" != "$BACKEND_DIR/"* ]] || die "Frontend deployment directory cannot be inside the backend directory."
[[ "$CONTAINER_UID" =~ ^[0-9]+$ && "$CONTAINER_GID" =~ ^[0-9]+$ ]] \
    || die "Container UID and GID must be numeric."
[[ -d "$FRONTEND_SOURCE" ]] || die "Frontend build output was not found at ${FRONTEND_SOURCE}. Run npm run build first."
[[ -f "$BACKEND_SOURCE/docker-compose.yml" ]] || die "Missing backend/docker-compose.yml."
[[ -f "$BACKEND_SOURCE/.dockerignore" ]] || die "Missing backend/.dockerignore."
[[ -f "$NGINX_SOURCE" ]] || die "Missing dreamina_studio.conf."
command -v docker >/dev/null 2>&1 || die "Docker is not installed. Install Docker Engine and the Compose plugin first."
docker info >/dev/null 2>&1 || die "The Docker daemon is not running or is not accessible."

if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
else
    die "Docker Compose was not found. Install the Docker Compose plugin."
fi

SOURCE_ENV="${BACKEND_SOURCE}/.env"
TARGET_ENV="${BACKEND_DIR}/.env"
if [[ -f "$SOURCE_ENV" ]]; then
    DEPLOY_ENV="$SOURCE_ENV"
elif [[ -f "$TARGET_ENV" ]]; then
    DEPLOY_ENV="$TARGET_ENV"
else
    die "Create backend/.env from backend/.env.example and set production credentials before deploying."
fi

if [[ -v DREAMINA_AUTH_SECRET ]]; then
    AUTH_SECRET="$DREAMINA_AUTH_SECRET"
else
    AUTH_SECRET="$(read_env_value DREAMINA_AUTH_SECRET "$DEPLOY_ENV")"
fi
if [[ -v DREAMINA_ADMIN_PASSWORD ]]; then
    ADMIN_PASSWORD="$DREAMINA_ADMIN_PASSWORD"
else
    ADMIN_PASSWORD="$(read_env_value DREAMINA_ADMIN_PASSWORD "$DEPLOY_ENV")"
fi
reject_placeholder DREAMINA_AUTH_SECRET "$AUTH_SECRET" 32
reject_placeholder DREAMINA_ADMIN_PASSWORD "$ADMIN_PASSWORD" 12
[[ "$AUTH_SECRET" != "$ADMIN_PASSWORD" ]] || die "The auth secret and admin password must be different."
unset AUTH_SECRET ADMIN_PASSWORD

missing_packages=()
command -v nginx >/dev/null 2>&1 || missing_packages+=(nginx)
command -v rsync >/dev/null 2>&1 || missing_packages+=(rsync)
if (( ${#missing_packages[@]} > 0 )); then
    if command -v dnf >/dev/null 2>&1; then
        dnf install -y "${missing_packages[@]}"
    elif command -v yum >/dev/null 2>&1; then
        yum install -y "${missing_packages[@]}"
    else
        die "Install these required packages manually: ${missing_packages[*]}"
    fi
fi

if docker container inspect dreamina_backend >/dev/null 2>&1; then
    die "An existing dreamina_backend container was detected. Use the documented maintenance-window upgrade procedure so container-only data is stopped, copied, and verified consistently."
fi

RELEASE_IMAGE="dreamina-studio-backend:${DEPLOY_TIMESTAMP}"
printf 'Building backend image before changing the live frontend...\n'
docker build --tag "$RELEASE_IMAGE" "$BACKEND_SOURCE"
export DREAMINA_BACKEND_IMAGE="$RELEASE_IMAGE"

printf 'Backing up existing deployment files...\n'
install -d -m 0700 "$BACKUP_DIR"
if [[ -d "$FRONTEND_DIR" ]]; then
    tar -C "$FRONTEND_DIR" -czf "$BACKUP_DIR/frontend.tgz" .
fi
if [[ -d "$BACKEND_DIR" ]]; then
    tar -C "$BACKEND_DIR" \
        --exclude='./data' --exclude='./outputs' --exclude='./dreamina-cli-home' \
        -czf "$BACKUP_DIR/backend-source.tgz" .
fi
if [[ -f "$NGINX_TARGET" ]]; then
    cp -a "$NGINX_TARGET" "$BACKUP_DIR/nginx.conf"
fi
install -d -m 0755 "$FRONTEND_DIR" "$ACME_DIR"

printf 'Deploying backend application without runtime data...\n'
install -d -m 0755 "$BACKEND_DIR"
rsync -a --delete \
    --exclude='/.env' \
    --exclude='/.venv/' \
    --exclude='/data/' \
    --exclude='/outputs/' \
    --exclude='/dreamina-cli-home/' \
    --exclude='**/__pycache__/' \
    --exclude='*.py[cod]' \
    "$BACKEND_SOURCE/" "$BACKEND_DIR/"

if [[ "$DEPLOY_ENV" == "$SOURCE_ENV" ]]; then
    install -m 0600 "$SOURCE_ENV" "$TARGET_ENV"
fi
install -d -m 0770 \
    "$BACKEND_DIR/data" \
    "$BACKEND_DIR/outputs" \
    "$BACKEND_DIR/dreamina-cli-home"

if [[ -n "$(find "$BACKEND_DIR/data" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    tar -C "$BACKEND_DIR/data" -czf "$BACKUP_DIR/backend-data.tgz" .
fi
chown -R "${CONTAINER_UID}:${CONTAINER_GID}" \
    "$BACKEND_DIR/data" \
    "$BACKEND_DIR/outputs" \
    "$BACKEND_DIR/dreamina-cli-home"

printf 'Validating and starting backend containers...\n'
cd "$BACKEND_DIR"
"${COMPOSE[@]}" config --quiet
"${COMPOSE[@]}" up -d --no-build --remove-orphans

container_id="$("${COMPOSE[@]}" ps -q backend)"
[[ -n "$container_id" ]] || die "Compose did not create the backend container."

health_status="starting"
for _ in $(seq 1 40); do
    health_status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container_id")"
    if [[ "$health_status" == "healthy" ]]; then
        break
    fi
    if [[ "$health_status" == "unhealthy" || "$health_status" == "exited" || "$health_status" == "dead" ]]; then
        "${COMPOSE[@]}" logs --tail=100 backend >&2 || true
        die "Backend container entered state: ${health_status}."
    fi
    sleep 3
done
if [[ "$health_status" != "healthy" ]]; then
    "${COMPOSE[@]}" logs --tail=100 backend >&2 || true
    die "Backend did not become healthy within 120 seconds (last state: ${health_status})."
fi

printf 'Deploying frontend assets after backend readiness succeeds...\n'
rsync -a --delete "$FRONTEND_SOURCE/" "$FRONTEND_DIR/"

printf 'Installing and validating Nginx configuration...\n'
if [[ -f "$NGINX_TARGET" && "${DREAMINA_REPLACE_NGINX_CONFIG:-false}" != "true" ]]; then
    printf 'Preserving existing Nginx configuration at %s (backup: %s).\n' \
        "$NGINX_TARGET" "$BACKUP_DIR/nginx.conf"
else
    install -m 0644 "$NGINX_SOURCE" "$NGINX_TARGET"
fi
if command -v restorecon >/dev/null 2>&1; then
    restorecon -RF "$FRONTEND_DIR" "$ACME_DIR" "$NGINX_TARGET" || true
fi
nginx -t
systemctl enable --now nginx
systemctl reload nginx

printf '\nDeployment completed. Backend health: %s\n' "$health_status"
printf 'The origin Nginx config listens on HTTP port 80. Terminate TLS at a trusted upstream,\n'
printf 'or issue a real certificate locally before exposing the server to public traffic.\n'
