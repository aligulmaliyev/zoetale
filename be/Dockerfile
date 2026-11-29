# syntax=docker/dockerfile:1
# Zoetale API (M48): the FastAPI app with its job runner, ffmpeg, and fonts. Built by
# the release workflow (not included) and run by the production compose file.

FROM ghcr.io/astral-sh/uv:0.12.19 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim-bookworm AS run
# ffmpeg with drawtext (title cards, placeholders), subtitles and libass (burned-in and
# word-by-word captions); DejaVu has the Azerbaijani letters (ə ğ ı ş) and Cyrillic, and
# fontconfig gives it to drawtext and libass as "Sans".
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fontconfig fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && fc-cache -f \
    && ffmpeg -hide_banner -filters | grep -qE ' drawtext ' \
    && ffmpeg -hide_banner -filters | grep -qE ' subtitles ' \
    && ffmpeg -hide_banner -filters | grep -qE ' ass '
RUN groupadd --system --gid 10001 zoetale \
    && useradd --system --uid 10001 --gid zoetale --home-dir /app --shell /usr/sbin/nologin zoetale \
    && mkdir -p /data/storage \
    && chown -R zoetale:zoetale /data
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY scripts ./scripts
COPY docker/app/migrate /usr/local/bin/migrate

ARG APP_VERSION=dev
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_VERSION=$APP_VERSION \
    STORAGE_ROOT=/data/storage \
    XDG_CACHE_HOME=/tmp/cache
USER zoetale
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=4 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)"]
# The proxies whose X-Forwarded-For is trusted come from FORWARDED_ALLOW_IPS (the `web`
# network's subnet): a --forwarded-allow-ips flag here would override it.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
