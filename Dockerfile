FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.lock backend/
RUN pip install --no-cache-dir -r backend/requirements.lock
COPY backend/agentsentinel backend/agentsentinel
COPY benchmarks benchmarks
COPY --from=web /web/dist frontend/dist
RUN useradd --create-home app && mkdir data && chown app data
USER app
ENV PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
HEALTHCHECK CMD python -c "import os,urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz')"
CMD ["sh", "-c", "exec uvicorn --factory agentsentinel.api:create_app --host 0.0.0.0 --port $PORT"]
