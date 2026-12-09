# bot_trade: signal bot (paper run, Binance USDⓈ-M public data) + management dashboard in one
# image (DEC-OPS-003). The dashboard is the container process; it starts / stops the bot
# (scripts/12_paper_run.py) as a child process. See docs/docker.md.
#
# Nothing secret is baked in: .env, data/ and logs/ are excluded (.dockerignore); compose
# passes .env as environment and mounts data/, logs/, configs/.

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GOLD_FORECAST_ROOT=/app \
    GOLDBOT_CONTAINER=1 \
    TZ=UTC

# libgomp1: xgboost (core dependency of the package); tzdata: zoneinfo
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first (cached layer), then the code.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install -e .

COPY scripts ./scripts
COPY configs ./configs

RUN useradd --create-home --uid 1000 bot \
    && mkdir -p /app/data /app/logs \
    && chown -R bot:bot /app/data /app/logs
USER bot

EXPOSE 3001

# /api/status answers for the loopback Host header the server accepts
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:3001/api/status', timeout=4); sys.exit(0)"

CMD ["python", "scripts/14_management_dashboard.py"]
