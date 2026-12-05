# Production image for Render (or any Docker host).
# Stage 1 builds the React UI (and copies the Pyodide runtime into it); stage 2 runs FastAPI.

FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY app/ app/
COPY _template.py ./
COPY --from=ui /ui/dist frontend/dist
RUN useradd --create-home --uid 10001 coach
USER coach
# Render sets PORT. --proxy-headers makes the visitor's IP (for sign-in throttling) come from Render's proxy.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips='*'"]
