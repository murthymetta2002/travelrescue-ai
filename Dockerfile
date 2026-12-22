FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY fixtures ./fixtures
COPY --from=frontend /app/frontend/dist ./frontend/dist
RUN useradd --create-home appuser && mkdir -p /app/runtime && chown -R appuser:appuser /app/runtime
USER appuser
ENV TRAVELRESCUE_PUBLIC_DEMO=1
CMD ["sh", "-c", "uvicorn backend.api:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips '*'"]
