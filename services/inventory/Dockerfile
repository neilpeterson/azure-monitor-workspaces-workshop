# Build from the services/ directory so the shared package is in the build context:
#   docker build --platform linux/amd64 -f inventory/Dockerfile -t inventory-api .
FROM python:3.12-alpine3.25

# Microsoft ODBC Driver 18 for SQL Server, required by pyodbc to reach Azure SQL.
RUN apk upgrade --no-cache \
    && apk add --no-cache ca-certificates libstdc++ krb5-libs unixodbc \
    && apk add --no-cache --virtual .driver-download curl gnupg \
    && case "$(uname -m)" in \
         x86_64) architecture=amd64 ;; \
         aarch64) architecture=arm64 ;; \
         *) exit 1 ;; \
       esac \
    && package="msodbcsql18_18.7.2.1-1_${architecture}" \
    && url="https://download.microsoft.com/download/5b705670-6f53-4df8-a084-d6c6098d95d7" \
    && curl -fsSL "${url}/${package}.apk" -o /tmp/driver.apk \
    && curl -fsSL "${url}/${package}.sig" -o /tmp/driver.sig \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc -o /tmp/microsoft.asc \
    && GNUPGHOME=/tmp/odbc-gnupg \
    && export GNUPGHOME \
    && mkdir -m 700 "$GNUPGHOME" \
    && gpg --batch --import /tmp/microsoft.asc \
    && gpg --batch --verify /tmp/driver.sig /tmp/driver.apk \
    && ACCEPT_EULA=Y apk add --no-cache --allow-untrusted /tmp/driver.apk \
    && apk del .driver-download \
    && rm -f /tmp/driver.apk /tmp/driver.sig /tmp/microsoft.asc \
    && rm -rf /tmp/odbc-gnupg

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OTEL_SERVICE_NAME=inventory-api \
    OTEL_PYTHON_FASTAPI_EXCLUDED_URLS="healthz"

WORKDIR /app
COPY inventory/requirements.txt .
RUN apk add --no-cache --virtual .python-build build-base unixodbc-dev \
    && pip install -r requirements.txt \
    && apk del .python-build

COPY shared ./shared
COPY inventory/app ./app

USER 10001
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
