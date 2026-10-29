FROM python:3.10-slim-bookworm

ARG APP_UID=10001
ARG APP_GID=10001
ARG JIMENG_CLI_VERSION=0.3.9
ARG INSTALL_DREAMINA_CLI=true

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/app/runtime-home \
    XDG_CONFIG_HOME=/app/runtime-home/.config \
    CHROME_PATH=/usr/bin/chromium \
    DREAMINA_HEALTHCHECK_PATH=/health/ready \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates chromium curl nodejs npm passwd \
    && npm install --global --omit=dev "jimeng-cli@${JIMENG_CLI_VERSION}" \
    && npm cache clean --force \
    && groupadd --gid "${APP_GID}" dreamina \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --no-log-init \
        --home-dir /app/runtime-home --shell /usr/sbin/nologin dreamina \
    && rm -rf /var/lib/apt/lists/*

COPY patch_jimeng_cli.py /tmp/patch_jimeng_cli.py
RUN python /tmp/patch_jimeng_cli.py /usr/local/lib/node_modules/jimeng-cli \
    && rm /tmp/patch_jimeng_cli.py

# Official Dreamina CLI (entry command `dreamina`): powers all generation task
# types; the patched npm jimeng-cli above stays as the legacy fallback backend.
# Install to /usr/local/bin because /app/runtime-home is bind-mounted at run
# time and would shadow anything placed there during the build. For offline
# builds set INSTALL_DREAMINA_CLI=false and mount a binary, then point the
# DREAMINA_CLI env var at it.
RUN if [ "${INSTALL_DREAMINA_CLI}" = "true" ]; then \
        HOME=/tmp/dreamina-install DREAMINA_INSTALL_DIR=/usr/local/bin \
            bash -c "curl -fsSL https://jimeng.jianying.com/cli | bash" \
        && test -x /usr/local/bin/dreamina \
        && /usr/local/bin/dreamina --version \
        && rm -rf /tmp/dreamina-install; \
    fi

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install -r requirements.txt

# Runtime rootfs is read-only; install the estimation vocabulary at build time.
RUN mkdir -p /opt/tiktoken-cache \
    && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" \
    && chmod -R a+rX /opt/tiktoken-cache

COPY --chown=${APP_UID}:${APP_GID} . ./
RUN mkdir -p /app/data /app/logs /app/outputs /app/runtime-home/.config /app/runtime-home/.jimeng \
    && chown -R "${APP_UID}:${APP_GID}" /app/data /app/logs /app/outputs /app/runtime-home

USER ${APP_UID}:${APP_GID}

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=6s --start-period=20s --retries=5 \
    CMD curl --fail --silent --show-error --max-time 5 \
        "http://127.0.0.1:8000$DREAMINA_HEALTHCHECK_PATH" >/dev/null || exit 1

STOPSIGNAL SIGTERM

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-server-header"]
