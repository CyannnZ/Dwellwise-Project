FROM node:24-bookworm-slim AS ui
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --include=dev --registry=https://registry.npmjs.org --replace-registry-host=always --no-audit --no-fund
COPY frontend/tsconfig.json frontend/vite.config.ts frontend/vitest.config.ts frontend/index.html frontend/ops.html ./
COPY frontend/public/ public/
COPY frontend/src/ src/
RUN npm run build -- --mode railway

FROM python:3.11-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# The existing listing reader optionally renders dynamic pages using Node and Chromium.
COPY --from=ui /usr/local/bin/node /usr/local/bin/node
COPY --from=ui /app/frontend/node_modules/@playwright/test/ frontend/node_modules/@playwright/test/
COPY --from=ui /app/frontend/node_modules/playwright/ frontend/node_modules/playwright/
COPY --from=ui /app/frontend/node_modules/playwright-core/ frontend/node_modules/playwright-core/
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 libstdc++6 tzdata \
    && node frontend/node_modules/playwright/cli.js install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ui /app/frontend/dist/ frontend/dist/
COPY backend/__init__.py backend/
COPY backend/app/ backend/app/
COPY scripts/railway_sources.py scripts/railway_start.py scripts/
COPY data_pipeline/*.py data_pipeline/
COPY data/sources.lock.json data/
COPY data/pricing/*.json data/pricing/
RUN useradd --create-home --uid 10001 dwellwise \
    && mkdir -p data/external/raw data/rejections \
    && touch data/data_quality_report.json \
    && chown dwellwise data/external/raw data/rejections data/data_quality_report.json data \
    && ln -s /persist/warehouse data/warehouse \
    && ln -s /persist/private data/private \
    && ln -s /persist/runs runs
CMD ["python", "-m", "scripts.railway_start"]
