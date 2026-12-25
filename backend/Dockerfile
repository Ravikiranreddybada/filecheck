# One image for the API, both workers and the scheduler. The command picks the role (infra/docker-compose.yml).
# Works on x86 and on ARM (Oracle Ampere): every native package used has an ARM wheel (PLAN.md 5.2).
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
# libegl1 and libgles2: MediaPipe's face detector loads libEGL even on CPU
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libegl1 libgles2 libglib2.0-0 && rm -rf /var/lib/apt/lists/*

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH=/app/.venv/bin:$PATH
WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations ./migrations
COPY models ./models
COPY app ./app

RUN useradd --uid 10001 --create-home filecheck && mkdir -p /data/files && chown -R filecheck /data
USER filecheck
ENV STORAGE_DIR=/data/files
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
