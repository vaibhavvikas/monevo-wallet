FROM node:24-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY backend/ ./backend/
RUN uv sync --locked --no-editable --no-install-project
COPY --from=frontend /app/frontend/dist ./frontend/dist
ENV PYTHONPATH=/app/backend WALLET_DB_PATH=/data/wallet.sqlite3
VOLUME ["/data"]
EXPOSE 8000
CMD ["sh", "-c", "/app/.venv/bin/python -m wallet.migrate && exec /app/.venv/bin/uvicorn wallet.api:app --host 0.0.0.0 --port 8000"]
