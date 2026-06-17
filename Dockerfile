# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Stage: runtime
# ---------------------------------------------------------------------------
FROM python:3.11-slim

# Install git — required for subprocess calls to git diff
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy only the application package; no requirements needed (stdlib only)
COPY smart_trigger/ ./smart_trigger/

ENTRYPOINT ["python", "-m", "smart_trigger.main"]
