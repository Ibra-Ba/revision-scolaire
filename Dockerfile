FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Installer uv
COPY --from=ghcr.io/astral-sh/uv:0.11.30 /uv /uvx /bin/

# Copier les fichiers de dépendances
COPY pyproject.toml uv.lock ./

# Installer les dépendances verrouillées, sans les dépendances de développement
RUN uv sync --frozen --no-dev --no-install-project

# Copier le code source
COPY alembic.ini ./
COPY alembic ./alembic
COPY api ./api
COPY app ./app
COPY core ./core
COPY worker ./worker

# Créer un utilisateur non privilégié
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app

USER appuser

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000 8501
