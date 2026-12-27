FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.10.2 /uv /usr/local/bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache \
    && useradd --system --no-create-home tikit \
    && chown tikit /app

COPY main.py ./
COPY src/ ./src/
USER tikit
CMD ["/app/.venv/bin/python", "main.py"]
