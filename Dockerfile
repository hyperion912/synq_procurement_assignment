FROM ghcr.io/astral-sh/uv:python3.13-trixie-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
  PYTHONDONTWRITEBYTECODE=1 \
  UV_PYTHON_DOWNLOADS=never \
  UV_LINK_MODE=copy \
  PATH="/app/.venv/bin:$PATH"

# Install production dependencies.
COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-dev --no-install-project

# Copy application source and migration files.
COPY app/ ./app/
COPY migrations/ ./migrations/
COPY scripts/ ./scripts/

# Run the application as a non-root user.
RUN useradd --create-home --uid 10001 appuser

USER appuser

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
