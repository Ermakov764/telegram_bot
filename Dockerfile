# Application image for the CRM API and the Telegram Service (same code, different commands).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY bot ./bot
COPY services/telegram_service ./services/telegram_service
COPY services/crm ./services/crm
COPY webapp ./webapp
COPY scripts ./scripts

RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data \
    && chown -R app:app /app/data

USER app

CMD ["python", "-m", "bot.crm_api_main"]
