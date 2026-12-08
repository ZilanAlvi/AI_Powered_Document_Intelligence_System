FROM python:3.11-slim-bookworm

# System libraries needed by PyTorch, PaddlePaddle and OpenCV
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    gcc g++ libgomp1 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install requirements first so this layer is cached between code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir --prefer-binary -r requirements.txt

# Backend code and database migrations (run: python database_migrations/migrate.py)
COPY app/ ./app/
COPY database_migrations/ ./database_migrations/

# Settings come from environment variables (e.g. docker run --env-file .env).
EXPOSE 8080
CMD ["uvicorn", "app.apis.main:app", "--host", "0.0.0.0", "--port", "8080"]
