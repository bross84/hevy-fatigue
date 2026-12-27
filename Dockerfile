# ─────────────────────────────────────────────────────────
#  Hevy Fatigue Monitor — Dockerfile
#  Multi-stage build: keeps the final image lean.
# ─────────────────────────────────────────────────────────

# Stage 1: install dependencies
FROM python:3.15-slim AS builder

WORKDIR /app

# Install dependencies into a separate prefix so we can copy
# just the site-packages into the final image
COPY requirements.txt .
RUN pip install --upgrade pip \
 && pip install --prefix=/install --no-cache-dir -r requirements.txt



# Stage 2: final runtime image
FROM python:3.15-slim

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application source
COPY . .

# Install system utilities
RUN apt-get update && apt-get install -y sqlite3 && rm -rf /var/lib/apt/lists/*

# Create the data directory for the SQLite volume mount point
RUN mkdir -p /data /training-data

# Set the DB path to the persistent volume location
ENV DB_PATH=/data/hevy_fatigue.db
ENV RACKBOOK_DB_PATH=/training-data/rackbook.db
ENV HEVY_FATIGUE_DB_PATH=/data/hevy_fatigue.db
ENV HEVY_WRITES_ENABLED=0

# Expose the FastAPI port
EXPOSE 8000

# Run the app
# One process only: save recovery and the sync lock assume it (docs/release-and-rollback.md, #148).
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
