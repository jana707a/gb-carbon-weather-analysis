FROM python:3.13-slim@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.lock ./
RUN python -m pip --isolated --disable-pip-version-check install \
        --no-cache-dir --require-hashes --only-binary=:all: \
        --index-url https://pypi.org/simple -r requirements.lock \
    && python -m pip check

COPY ingest_data.py run_hourly.py validation_schemas.py ingestion_metadata.py fetch_retry.py ./

USER 65532:65532
CMD ["python", "run_hourly.py"]
