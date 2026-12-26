FROM python:3.11-slim

WORKDIR /app

COPY src/backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/backend/ ./backend/
COPY src/frontend/ ./frontend/

RUN mkdir -p /app/data/uploads /app/data/processed /app/data/batches

ENV DATA_DIR=/app/data
EXPOSE 5000

# One worker on purpose: the app keeps a lock-protected in-memory/JSON state. Threads give concurrency.
CMD ["gunicorn", "--chdir", "/app/backend", "-w", "1", "--threads", "4", "--timeout", "180", "-b", "0.0.0.0:5000", "app:app"]
