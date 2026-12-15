FROM node:22-alpine AS frontend
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/ ./
RUN npm test && npm run build

FROM python:3.12-slim AS backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY --chown=10001:10001 app/ app/
COPY --chown=10001:10001 sql/ sql/
COPY --chown=10001:10001 openapi.json .

FROM backend AS tests
COPY requirements-test.txt .
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements-test.txt
COPY --chown=10001:10001 tests/ tests/
COPY --from=frontend /web/dist/ web/dist/
USER 10001:10001
CMD ["python", "-m", "unittest", "discover", "-v"]

FROM backend AS runtime
COPY --from=frontend /web/dist/ web/dist/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
