FROM node:22-bookworm-slim AS web
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ENV NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=1024 RAYON_NUM_THREADS=2
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends fonts-liberation && rm -rf /var/lib/apt/lists/*
COPY --from=web /usr/local/bin/node /usr/local/bin/node
ENV JOBPILOT_TYPESCRIPT_PATH=/app/frontend/node_modules/typescript/lib/typescript.js
COPY --from=web /build/node_modules/typescript/lib/typescript.js ${JOBPILOT_TYPESCRIPT_PATH}
COPY backend/requirements.runtime.lock /app/backend/requirements.runtime.lock
RUN pip install --no-cache-dir -r backend/requirements.runtime.lock
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
RUN pip install --no-cache-dir 'playwright==1.64.0' && playwright install --with-deps chromium
COPY backend/ /app/backend/
RUN pip install --no-deps --no-cache-dir /app/backend
COPY --from=web /build/.next/standalone /app/web/
COPY --from=web /build/.next/static /app/web/.next/static
COPY --from=web /build/public /app/web/public
COPY scripts/serve_cloud.py /app/scripts/serve_cloud.py
COPY scripts/migrate_cloud_data.py /app/scripts/migrate_cloud_data.py
COPY scripts/evaluate_cv_experience.py /app/scripts/evaluate_cv_experience.py
COPY scripts/prepare_cv_learning.py /app/scripts/prepare_cv_learning.py
RUN useradd --create-home --uid 10001 app && mkdir -p /app/data && chown -R app:app /app
USER app
RUN python -c "from jobpilot.development_agent import validate; validate('frontend/check.tsx', 'const view = <div/>')"
ENV PYTHONUNBUFFERED=1 NEXT_TELEMETRY_DISABLED=1 NODE_ENV=production DATA_DIR=/app/data APPLICATION_BROWSER_HEADLESS=true
EXPOSE 10000
CMD ["python", "scripts/serve_cloud.py"]
