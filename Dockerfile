FROM python:3.11-slim

RUN pip install --no-cache-dir uv==0.12.9

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    DOCLING_ARTIFACTS_PATH=/app/models \
    STORAGE_DIR=/app/storage/invoices

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project

RUN docling-tools models download layout tableformer rapidocr -o /app/models

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY scripts ./scripts
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked

RUN useradd --create-home appuser \
    && mkdir -p /app/storage/invoices \
    && chown -R appuser /app/storage
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
