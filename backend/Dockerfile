# Backend image: Python 3.12 + FastAPI served by Uvicorn
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CACHE_DIR=/app/cache \
    LOCATIONS_CSV=/app/data/locations.csv

WORKDIR /app

# Unprivileged user that will run the application.
RUN groupadd --system app && useradd --system --gid app --no-create-home --home-dir /app app

# Install dependencies first so this layer is reused when only the code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .
COPY app ./app
COPY data ./data

# The cache directory must belong to the app user BEFORE the volume is mounted:
# an empty named volume copies this ownership when it is first created.
RUN mkdir -p /app/cache && chown -R app:app /app/cache

USER app

VOLUME ["/app/cache"]
EXPOSE 8000

# The slim image has no curl, so the healthcheck uses Python's standard library.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# A single worker process: the in-memory cache and the refresh lock live in it.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
