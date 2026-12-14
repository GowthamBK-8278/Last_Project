FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    COOKIE_SECURE=true \
    DATABASE_PATH=/var/data/edubot.db \
    UPLOAD_FOLDER=/var/data/documents \
    CHROMA_PERSIST_DIRECTORY=/var/data/chroma_db

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /var/data/documents /var/data/chroma_db

EXPOSE 8000

CMD ["sh", "-c", "gunicorn --preload --workers 2 --threads 4 --timeout 120 --bind 0.0.0.0:${PORT} backend.app:app"]
