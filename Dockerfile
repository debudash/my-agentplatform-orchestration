# One image for every Python service: `yuno api|worker|gateway|tools|sandbox-tools|ingress|migrate|seed`.
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --group dev
COPY src ./src
COPY seeds ./seeds
COPY tests ./tests
COPY evals ./evals
COPY services ./services
COPY docs/openapi.json ./docs/openapi.json
COPY compose.yaml compose.test.yaml Makefile README.md ./
COPY scripts/clean_clone.sh ./scripts/clean_clone.sh
COPY scripts/tunnel.sh ./scripts/tunnel.sh
RUN uv sync --frozen --group dev
RUN useradd --create-home --uid 1000 yuno && mkdir -p /workspace/steps /sandbox-workspace /app/data/released \
    && chown -R yuno /workspace /sandbox-workspace /app
USER yuno
ENTRYPOINT ["yuno"]
