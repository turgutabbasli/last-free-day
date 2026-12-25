# The whole app in one container. It needs DATABASE_URL and the model settings from .env.example.
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
# OpenCV, which the OCR library uses, needs these two.
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/lfd ./lfd
RUN uv sync --frozen --no-dev
COPY --from=web /web/dist /app/frontend/dist
RUN useradd --create-home app
USER app
ENV HOST=0.0.0.0 PATH="/app/backend/.venv/bin:$PATH"
CMD ["python", "-m", "lfd.serve"]
