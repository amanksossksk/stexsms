FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md /app/
COPY strex_bot /app/strex_bot

RUN pip install --upgrade pip && pip install .

# SQLite DB lives here. Mount a volume to persist across restarts.
VOLUME ["/app/data"]
ENV DATABASE_PATH=/app/data/strex_bot.db

CMD ["python", "-m", "strex_bot"]
