FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home app
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
USER app
RUN curl -fsSL https://claude.ai/install.sh | bash -s 2.1.289
ENV PATH="/home/app/.local/bin:${PATH}" DISABLE_AUTOUPDATER=1 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
COPY src/ src/
COPY --from=web /web/dist web/dist
CMD ["uvicorn", "api:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
