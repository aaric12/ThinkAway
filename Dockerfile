FROM node:24-slim AS ui
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src/ src/
RUN npm run build

FROM python:3.11-slim
LABEL org.opencontainers.image.title="ThinkAway" \
      org.opencontainers.image.description="Multi-Agent AI Travel Planning Platform"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 COOKIE_SECURE=true
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home planner
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
COPY common/ common/
COPY app/ app/
COPY mcp_server/ mcp_server/
COPY --from=ui /build/dist/ frontend/dist/
USER planner
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/health',timeout=4)"
CMD ["sh", "-c", "exec uvicorn app.main:app --workers 1 --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
