# GuitarTracker on Railway: the app's files and its API in one small service.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Railway's private network is IPv6, hence ::.
CMD uvicorn server.main:app --host :: --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'
