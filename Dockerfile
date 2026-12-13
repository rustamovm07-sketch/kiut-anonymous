FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 bot && mkdir -p /app/logs /app/data && chown -R bot /app/logs /app/data
USER bot

ENV WEB_HOST=0.0.0.0 WEB_PORT=8080
EXPOSE 8080

CMD ["sh", "-c", "python -m alembic upgrade head && python run.py"]
