# TSA — single-container app (FastAPI serves the API + the static frontend).

# syntax=docker/dockerfile:1.6

# ---- Runtime stage ---------------------------------------------------------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src PORT=3001 DATA_DIR=/var/lib/tsa/data
WORKDIR /app

# Create non-root user and directories
RUN useradd -r svc_tsa && \
    mkdir -p /var/lib/tsa/data /var/lib/tsa/state && \
    chown -R svc_tsa:svc_tsa /var/lib/tsa/data /var/lib/tsa/state

# Install dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY src ./src
COPY webui ./webui

# Switch to non-root user
USER svc_tsa

# Expose the port
EXPOSE 3001

# Run the application
CMD ["python", "-m", "tsa"]
