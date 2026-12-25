FROM node:22-slim AS console
WORKDIR /c
COPY console/package.json console/package-lock.json ./
RUN npm ci
COPY console/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv
COPY pyproject.toml ./
COPY app ./app
COPY migrations ./migrations
COPY eval ./eval
RUN pip install --no-cache-dir .
COPY --from=console /c/dist ./console/dist
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
# web: uvicorn app.main:app ; worker: python -m app.runner  (same image, two processes)
CMD ["sh", "-c", "python -c 'from app import db; c=db.connect(); db.migrate(c); c.close()' && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
