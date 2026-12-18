FROM ghcr.io/astral-sh/uv:0.11.6 AS uv
FROM python:3.14-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY core core
COPY service service
COPY alembic.ini .
COPY migrations migrations
COPY ui.py .
COPY workspace /app/workspace
ENV PATH="/app/.venv/bin:$PATH" HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 65532:65532
CMD ["uvicorn","service.api:app","--host","0.0.0.0"]
