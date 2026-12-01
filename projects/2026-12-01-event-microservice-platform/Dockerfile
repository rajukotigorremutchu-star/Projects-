# syntax=docker/dockerfile:1
# Services image (REST, gRPC, outbox relay). Spark jobs use Dockerfile.spark.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
# Optional build secret for networks behind a TLS-intercepting proxy:
#   docker build --secret id=pip_ca,src=/path/to/ca.crt .
RUN --mount=type=secret,id=pip_ca,required=false \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi; \
    pip install --no-cache-dir -r requirements.txt
COPY eventplane ./eventplane
ENV PYTHONUNBUFFERED=1
EXPOSE 8080 50051
CMD ["python", "-m", "eventplane", "serve-rest", "--workers", "2"]
