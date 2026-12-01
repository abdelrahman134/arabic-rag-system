# syntax=docker/dockerfile:1
# Backend image: API, ingestion worker and CLI (one image, different commands).
#   docker build -t rag-backend:<version> backend/                    (default: CUDA 13.2)
#   docker build --build-arg TORCH_FLAVOR=cu126 -t rag-backend:<version>-cu12 backend/
#                                                       (fallback: CUDA 12.6, older drivers)
#   docker build --build-arg TORCH_FLAVOR=cpu -t rag-backend:<version>-cpu backend/
# Driver / GPU requirements per flavour: docs/INSTALL.md, "CUDA compatibility".
# Model weights are NOT in the image: they are mounted read-only at /models.
FROM python:3.12.15-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    DO_NOT_TRACK=1

# LibreOffice (legacy formats, Office page rendering), Tesseract (optional OCR backend),
# fonts with Arabic coverage (all OFL / free licences) so rendered pages look right,
# GL/GLib for the layout models.
# Behind a TLS-inspecting proxy: docker build --secret id=ca,src=<ca-bundle.pem> plus the
# standard HTTPS_PROXY/HTTP_PROXY build arguments. The CA is used only during the network
# steps and is never stored in the image.
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    if [ -f /run/secrets/ca ]; then echo 'Acquire::https::CaInfo "/run/secrets/ca";' > /etc/apt/apt.conf.d/99ca; fi; \
    sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources; \
    apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-writer-nogui libreoffice-impress-nogui libreoffice-calc-nogui \
      tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng \
      fonts-noto-core fonts-hosny-amiri fonts-crosextra-carlito fonts-crosextra-caladea \
      fonts-liberation2 fonts-dejavu-core \
      libgl1 libglib2.0-0 ca-certificates \
 && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/99ca

RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir uv==0.11.32 \
 && useradd --uid 10001 --create-home --shell /usr/sbin/nologin rag

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; \
    uv sync --frozen --no-dev --no-install-project
# declared here (not at the top) so a CPU and a GPU build share every earlier layer
ARG TORCH_FLAVOR=cu132
# GPU build: swap the CPU torch from the lock for a CUDA build; every other package stays
# at its locked version (constraints).
#   cu132 (default): torch 2.15.0 (= the lock), CUDA 13.2: driver >= 580, Turing or newer
#   cu126 (fallback): torch 2.15.0 has no CUDA 12 wheel, so the previous release 2.14.1
#                     with CUDA 12.6: driver >= 560 (>= 525 with minor-version
#                     compatibility), Maxwell to Hopper (not Blackwell)
RUN --mount=type=secret,id=ca,required=false,mode=0444 \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; \
    case "$TORCH_FLAVOR" in \
      cpu) ;; \
      cu132) TORCH=2.15.0; VISION=0.29.1 ;; \
      cu126) TORCH=2.14.1; VISION=0.29.1 ;; \
      *) echo "unsupported TORCH_FLAVOR=$TORCH_FLAVOR (cpu, cu132, cu126)" >&2; exit 1 ;; \
    esac; \
    if [ "$TORCH_FLAVOR" != "cpu" ]; then \
      uv export --frozen --no-dev --no-hashes --no-emit-project \
        | grep -vE '^(torch|torchvision)==' > /tmp/constraints.txt \
      && uv pip install --python /app/.venv/bin/python --reinstall \
           "torch==${TORCH}+${TORCH_FLAVOR}" "torchvision==${VISION}+${TORCH_FLAVOR}" \
           --constraint /tmp/constraints.txt \
           --index-url "https://download.pytorch.org/whl/${TORCH_FLAVOR}" \
           --extra-index-url https://pypi.org/simple \
           --index-strategy unsafe-best-match \
      && rm /tmp/constraints.txt; \
    fi

COPY alembic.ini ./
COPY app ./app
# (no second `uv sync`: it would put the locked CPU torch back; the app runs from /app)
RUN mkdir -p /data/storage && chown -R rag:rag /data \
 && echo "$TORCH_FLAVOR" > /app/TORCH_FLAVOR

ENV PATH="/app/.venv/bin:$PATH" \
    STORAGE_ROOT=/data/storage \
    DUCKDB_PATH=/data/tables.duckdb
USER rag
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"
CMD ["python", "-m", "app.cli", "api", "--host", "0.0.0.0", "--port", "8000"]
