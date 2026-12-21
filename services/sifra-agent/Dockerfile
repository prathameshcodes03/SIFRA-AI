FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Credentials are injected at runtime; .env is never baked into the image.
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install .

# Production worker mode (not `dev`). Requires LIVEKIT_* and provider keys.
CMD ["python", "-m", "app.voice.worker", "start"]
