FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=UTC

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY . .

# Значения можно переопределить через docker run -e
ENV HOST=0.0.0.0 \
    PORT=8000 \
    DEBUG=0 \
    URL_PREFIX="" \
    AUTO_CLEAN_TTL=900 \
    AUTO_CLEAN_INTERVAL=5

EXPOSE 8000

# Gunicorn WSGI entrypoint
CMD ["gunicorn", "wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--threads", "4", "--timeout", "180"]
