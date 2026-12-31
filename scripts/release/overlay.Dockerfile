# Adds one release to the image that is live now: Python packages it lacks, the
# pinned jimeng-novel CLI (values come from backend/Dockerfile) and the sources.
ARG BASE
FROM ${BASE}
USER 0
COPY app/requirements.txt /tmp/requirements.txt
RUN python -m pip install -r /tmp/requirements.txt && python -m pip check && rm /tmp/requirements.txt
ARG JIMENG_NOVEL_VERSION=@VERSION@
ARG JIMENG_NOVEL_PACKAGE_URL=@PACKAGE_URL@
ARG JIMENG_NOVEL_ARCHIVE=@ARCHIVE@
ARG JIMENG_NOVEL_ARCHIVE_SHA256=@ARCHIVE_SHA256@
RUN export HOME=/tmp/jimeng-novel JIMENG_NOVEL_DISABLE_TELEMETRY=1; mkdir -p $HOME; \
    if ! jimeng-novel --version 2>/dev/null | grep -qF "${JIMENG_NOVEL_VERSION}"; then \
        curl -fsSL --retry 3 "${JIMENG_NOVEL_PACKAGE_URL}" -o /tmp/jimeng-novel/package.tar.gz \
        && tar -xzf /tmp/jimeng-novel/package.tar.gz -C /tmp/jimeng-novel "${JIMENG_NOVEL_ARCHIVE}" \
        && echo "${JIMENG_NOVEL_ARCHIVE_SHA256}  /tmp/jimeng-novel/${JIMENG_NOVEL_ARCHIVE}" | sha256sum -c - \
        && rm -rf /opt/jimeng-novel && mkdir -p /opt/jimeng-novel \
        && tar -xzf "/tmp/jimeng-novel/${JIMENG_NOVEL_ARCHIVE}" -C /opt/jimeng-novel --strip-components=1 \
        && chmod -R a+rX /opt/jimeng-novel \
        && printf '#!/bin/sh\nexec /opt/jimeng-novel/jimeng-novel "$@"\n' > /usr/local/bin/jimeng-novel \
        && chmod 0755 /usr/local/bin/jimeng-novel \
        && jimeng-novel --version; \
    fi && rm -rf /tmp/jimeng-novel
COPY --chown=10001:10001 app/ /app/
RUN python -m compileall -q -x '/(\._|test_)' /app
USER 10001:10001
