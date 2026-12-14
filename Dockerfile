# BhavSetu: one container with the API, the console and the setup page.
FROM python:3.12-slim

# ffmpeg converts and splits WhatsApp voice notes for Sarvam's speech API
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend backend
COPY console console
COPY shared shared
RUN mkdir -p /data console/media

ENV PYTHONUNBUFFERED=1 \
    BHAVSETU_DB=/data/bhavsetu.db \
    PORT=8000

WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health')"
CMD ["sh", "-c", "uvicorn bhavsetu.agent.app:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
