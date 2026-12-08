FROM python:3.13-slim@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
COPY requirements.lock .
RUN python -m pip --isolated --disable-pip-version-check install \
    --no-cache-dir --require-hashes --only-binary=:all: \
    --index-url https://pypi.org/simple -r requirements.lock \
    && python -m pip check \
    && install -d -o 65532 -g 65532 /work \
    && install -o 65532 -g 65532 /dev/null /work/.academic-private-volume
COPY model.py parquet_store.py verify.py compare.py ./
USER 65532:65532
CMD ["python", "compare.py", "--snapshot", "/snapshot", "--work", "/work/trial-results-v01"]
