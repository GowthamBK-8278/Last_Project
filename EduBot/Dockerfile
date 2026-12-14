FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    COOKIE_SECURE=true \
    DATABASE_PATH=/data/edubot.db \
    UPLOAD_DIR=/data/documents \
    CHROMA_DIR=/data/chroma_db

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /data/documents /data/chroma_db

EXPOSE 8000

CMD ["sh", "-c", "gunicorn --workers 2 --threads 4 --timeout 120 --bind 0.0.0.0:${PORT} backend.app:app"]
