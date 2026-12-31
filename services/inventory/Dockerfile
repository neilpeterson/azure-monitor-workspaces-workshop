# Build from the services/ directory so the shared package is in the build context:
#   docker build --platform linux/amd64 -f inventory/Dockerfile -t inventory-api .
FROM python:3.12-slim-bookworm

ARG DEBIAN_FRONTEND=noninteractive

# Microsoft ODBC Driver 18 for SQL Server, required by pyodbc to reach Azure SQL.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && curl -fsSL https://packages.microsoft.com/config/debian/12/prod.list -o /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 \
    && apt-get purge -y --auto-remove curl gnupg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OTEL_SERVICE_NAME=inventory-api \
    OTEL_PYTHON_FASTAPI_EXCLUDED_URLS="healthz,readyz"

WORKDIR /app
COPY inventory/requirements.txt .
RUN pip install -r requirements.txt

COPY shared ./shared
COPY inventory/app ./app

USER 10001
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
