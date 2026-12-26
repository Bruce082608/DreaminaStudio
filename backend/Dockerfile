FROM alpine:3.22 AS inspiration-downloader
ARG TARGETARCH
RUN mkdir -p /opt/bbdown \
    && if [ "${TARGETARCH}" = "amd64" ]; then \
        apk add --no-cache ca-certificates curl libgcc libstdc++ zlib libssl3 libcrypto3 \
        && curl -fsSL --retry 2 -o /opt/bbdown/BBDown \
            https://github.com/KaiHuaDou/BBDownNext/releases/download/v2.3.1/BBDown-linux-musl-x64 \
        && echo 'a8bd7f3ee652ddf3eba5fa9235f45c62770abbf1dded933ea4080d24f8295622  /opt/bbdown/BBDown' | sha256sum -c - \
        && chmod 0755 /opt/bbdown/BBDown \
        && cp /lib/ld-musl-x86_64.so.1 /opt/bbdown/ \
        && for lib in libz.so.1 libgcc_s.so.1 libstdc++.so.6 libssl.so.3 libcrypto.so.3; do \
            entry="$(find /lib /usr/lib -maxdepth 1 -name "$lib" -print -quit)" \
            && test -n "$entry" && cp -L "$entry" /opt/bbdown/ || exit 1; \
        done; \
    fi

FROM python:3.10-slim-bookworm

ARG APP_UID=10001
ARG APP_GID=10001
ARG JIMENG_CLI_VERSION=0.3.9
ARG INSTALL_DREAMINA_CLI=true
# jimeng-novel (即梦短剧 CLI): pinned official package and the checksum of its
# linux-amd64 archive (checksums.txt inside the package). For another
# architecture or version override all three arguments together.
ARG INSTALL_JIMENG_NOVEL_CLI=true
ARG JIMENG_NOVEL_VERSION=1.0.24
ARG JIMENG_NOVEL_PACKAGE_URL=https://lf3-static.bytednsdoc.com/obj/eden-cn/psj_slcvu_hupthlyk/ljhwZthlaukjlkulzlp/jimeng-novel/versions/1.0.24/scm-1.0.0.1142/general/package.tar.gz
ARG JIMENG_NOVEL_ARCHIVE=jimeng-novel-1.0.24-linux-amd64.tar.gz
ARG JIMENG_NOVEL_ARCHIVE_SHA256=852e18ee9e24f1eed02ae5e1f249b769dc0f2017522576cb5ef5cc4402cf8678

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/app/runtime-home \
    XDG_CONFIG_HOME=/app/runtime-home/.config \
    CHROME_PATH=/usr/bin/chromium \
    DREAMINA_HEALTHCHECK_PATH=/health/ready \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache

COPY --from=inspiration-downloader /opt/bbdown /opt/bbdown
RUN if [ -x /opt/bbdown/BBDown ]; then \
        install -m 0755 /opt/bbdown/ld-musl-x86_64.so.1 /lib/ld-musl-x86_64.so.1 \
        && printf '%s\n' '#!/bin/sh' 'export LD_LIBRARY_PATH=/opt/bbdown DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1' \
            'exec /opt/bbdown/BBDown "$@"' > /usr/local/bin/bbdown-next \
        && chmod 0755 /usr/local/bin/bbdown-next \
        && /usr/local/bin/bbdown-next --version; \
    fi

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates chromium curl ffmpeg nodejs npm passwd \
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

# jimeng-novel (entry command `jimeng-novel`): the official CLI that still gets
# new Jimeng models (Seedream 5.5, Seedance 2.5 Flash / sample mode, HappyWan,
# Kling, PixVerse, video upscale). A native binary plus a Node.js runtime folder that must stay next
# to it, so it lives in /opt and is started through a small wrapper. The
# nodejs package above (18.x) satisfies its Node 18+ requirement. For offline
# builds set INSTALL_JIMENG_NOVEL_CLI=false, mount the unpacked folder and
# point the JIMENG_NOVEL_CLI env var at its `jimeng-novel` binary.
RUN if [ "${INSTALL_JIMENG_NOVEL_CLI}" = "true" ]; then \
        mkdir -p /tmp/jimeng-novel /opt/jimeng-novel \
        && curl -fsSL "${JIMENG_NOVEL_PACKAGE_URL}" -o /tmp/jimeng-novel/package.tar.gz \
        && tar -xzf /tmp/jimeng-novel/package.tar.gz -C /tmp/jimeng-novel "${JIMENG_NOVEL_ARCHIVE}" \
        && echo "${JIMENG_NOVEL_ARCHIVE_SHA256}  /tmp/jimeng-novel/${JIMENG_NOVEL_ARCHIVE}" | sha256sum -c - \
        && tar -xzf "/tmp/jimeng-novel/${JIMENG_NOVEL_ARCHIVE}" -C /opt/jimeng-novel --strip-components=1 \
        && chmod -R a+rX /opt/jimeng-novel \
        && printf '#!/bin/sh\nexec /opt/jimeng-novel/jimeng-novel "$@"\n' > /usr/local/bin/jimeng-novel \
        && chmod 0755 /usr/local/bin/jimeng-novel \
        && HOME=/tmp/jimeng-novel JIMENG_NOVEL_DISABLE_TELEMETRY=1 /usr/local/bin/jimeng-novel --version \
        && rm -rf /tmp/jimeng-novel; \
    fi

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install -r requirements.txt

# Runtime rootfs is read-only; install the estimation vocabulary at build time.
RUN mkdir -p /opt/tiktoken-cache \
    && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" \
    && chmod -R a+rX /opt/tiktoken-cache

COPY --chown=${APP_UID}:${APP_GID} . ./
# The runtime rootfs is read-only and PYTHONDONTWRITEBYTECODE is set, so without
# this every start compiles the whole application again.
RUN python -m compileall -q -x '/(\._|test_)' /app
RUN mkdir -p /app/data /app/logs /app/outputs /app/runtime-home/.config /app/runtime-home/.jimeng \
    && chown -R "${APP_UID}:${APP_GID}" /app/data /app/logs /app/outputs /app/runtime-home

USER ${APP_UID}:${APP_GID}

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=6s --start-period=20s --retries=5 \
    CMD curl --fail --silent --show-error --max-time 5 \
        "http://127.0.0.1:8000$DREAMINA_HEALTHCHECK_PATH" >/dev/null || exit 1

STOPSIGNAL SIGTERM

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-server-header"]
