# The C++ memory core, built and tested before it goes into the image.
FROM gcc:13 AS native
RUN apt-get update && apt-get install -y --no-install-recommends cmake
COPY native/ /src/
RUN cmake -S /src -B /build -DCMAKE_EXE_LINKER_FLAGS=-static && cmake --build /build -j && /build/test_klmem

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    KERNELLAB_DB=/data/kernellab.db

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY kernellab/ kernellab/
COPY --from=native /build/klmem /usr/local/bin/klmem
RUN pip install . \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin kernellab \
    && mkdir /data && chown kernellab /data
USER kernellab

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:%s/health' % os.getenv('PORT', '8000'), timeout=2).status != 200)"
CMD ["sh", "-c", "exec uvicorn kernellab.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
