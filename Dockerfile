# One image for the API, the worker and the migrations; the command decides which one runs.
FROM ghcr.io/astral-sh/uv:0.11.32 AS uv

FROM python:3.13-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies change less often than our code. Installing them first lets Docker reuse the layer.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY alembic.ini ./
COPY alembic alembic
COPY src src
# The file system is read-only at run time, so Python could not save its bytecode then.
RUN python -m compileall -q src alembic

FROM python:3.13-slim
# Logs appear at once instead of waiting in a buffer that a crash would lose.
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
# Owned by root: the application can read its code but not change it.
COPY --from=build /app /app
USER 10001
EXPOSE 8000
# No access log: it would write visitors' addresses, which we only keep as keyed hashes.
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "8"]
