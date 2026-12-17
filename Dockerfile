FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# System deps for psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev && \
    rm -rf /var/lib/apt/lists/*

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code
COPY . .

# Collect static at build time (WhiteNoise serves them)
RUN python assignment_portal/manage.py collectstatic --noinput

# Non-root user for security
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Railway injects $PORT; default to 8000 locally
CMD ["sh", "-c", "python assignment_portal/manage.py migrate --noinput && gunicorn assignment_portal.wsgi:application --chdir assignment_portal --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 120"]