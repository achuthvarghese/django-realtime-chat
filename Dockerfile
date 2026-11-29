# Production image. The development image is Dockerfile.dev (see
# docker-compose.yml).
#
#   docker build --build-arg RELAY_VERSION=1.2.3 -t relay:1.2.3 .

# ---- build stage: wheels for the runtime requirements only ----
FROM python:3.12-slim AS build

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.txt .
RUN pip wheel --wheel-dir /wheels -r requirements.txt

# ---- runtime stage ----
FROM python:3.12-slim

ARG RELAY_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RELAY_VERSION=${RELAY_VERSION} \
    SQLITE_PATH=/data/db.sqlite3

LABEL org.opencontainers.image.title="Relay" \
      org.opencontainers.image.version="${RELAY_VERSION}" \
      org.opencontainers.image.source="https://github.com/achuthvarghese/django-realtime-chat"

# Non-root user; /data holds the SQLite file (mount a volume there).
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /code --shell /usr/sbin/nologin app \
    && mkdir /data && chown app:app /data

WORKDIR /code

COPY --from=build /wheels /wheels
COPY requirements.txt .
RUN pip install --no-index --find-links=/wheels -r requirements.txt && rm -rf /wheels

# Code stays root-owned and read-only for the app user; only /data is writable.
COPY . /code/

# Static files are collected at build time and served by WhiteNoise. The key
# below is a throwaway used only for this command; it is not stored in the
# image environment.
RUN DJANGO_SECRET_KEY=build-only-not-a-secret DJANGO_DEBUG=false \
    python manage.py collectstatic --noinput

USER app
VOLUME ["/data"]
EXPOSE 8000

# Sends the first allowed host as the Host header, so the check passes
# ALLOWED_HOSTS validation. /healthz is exempt from the HTTPS redirect.
COPY scripts/healthcheck.py /usr/local/bin/relay-healthcheck
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "/usr/local/bin/relay-healthcheck"]

CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "realtime_chat.asgi:application"]
