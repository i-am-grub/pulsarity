# ---- Stage 1: Build frontend ----
FROM oven/bun:1-slim AS frontend-builder

WORKDIR /pulsarity

COPY package.json bun.lock vite.config.ts tsconfig.json tsconfig.app.json ./
COPY frontend ./frontend

RUN bun install --frozen-lockfile && bun run build

# ---- Stage 2: Build documentation ----
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS docs-builder

WORKDIR /pulsarity

COPY pyproject.toml uv.lock README.md ./
COPY backend ./backend
COPY localization ./localization
COPY docs ./docs

RUN uv sync --frozen --no-dev --group docs && \
    uv run sphinx-build -b html -d /tmp/doctrees docs backend/pulsarity/docs

# ---- Stage 3: Install Python dependencies ----
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim AS installer

WORKDIR /pulsarity

COPY pyproject.toml uv.lock ./

# Install production deps + uv itself into the venv
# uv is included to mainly assist with downloading plugins
RUN uv sync --frozen --no-dev --no-install-project --extra uv

# ---- Stage 4: Runtime ----
FROM python:3.14-slim AS runtime

WORKDIR /pulsarity

COPY --from=installer /pulsarity/.venv /pulsarity/.venv

# Set for the application to read
ENV DOCKER=1

# Makes uv an accessible command line tool
ENV PATH="/pulsarity/.venv/bin:$PATH"

COPY . .
COPY --from=frontend-builder /pulsarity/backend/pulsarity/frontend /pulsarity/backend/pulsarity/frontend
COPY --from=docs-builder /pulsarity/backend/pulsarity/docs /pulsarity/backend/pulsarity/docs

# Install the application source code with uv
RUN uv pip install --no-deps .[uv]

# Non-root user
RUN useradd --create-home pulsarity && \
    chown -R pulsarity:pulsarity /pulsarity
USER pulsarity

EXPOSE 5000

# Run the installed application directly from the venv
CMD ["pulsarity"]