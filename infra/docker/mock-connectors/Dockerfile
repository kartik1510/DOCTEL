# DocIntel — Mock connector server.
#
# Replaces the upstream ``stoplight/prism`` 5.15.10 image, which crashes
# on startup with ``TypeError: Cannot read properties of undefined
# (reading 'isPrimary')`` in ``createMultiProcessPrism``. The base image
# is python:3.12-slim so we have a small, known-good runtime for the
# canned-response server (``server.py``) and zero extra dependencies.

FROM python:3.12-slim

WORKDIR /app

# Copy the server entrypoint. The OpenAPI spec is bind-mounted at
# runtime from ``infra/docker/mock-connectors.yaml`` so the routes can
# be edited without rebuilding the image.
COPY server.py /app/server.py

# PyYAML is the only runtime dependency — the upstream spec is YAML
# and PyYAML is the only library that parses both YAML and JSON
# uniformly via ``yaml.safe_load``.
RUN pip install --no-cache-dir pyyaml==6.0.1

ENV PORT=4010 \
    HOST=0.0.0.0 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

EXPOSE 4010

# ``-u`` keeps stdout unbuffered so the readiness log lands before the
# curl-based healthcheck in compose runs.
CMD ["python", "-u", "/app/server.py"]
