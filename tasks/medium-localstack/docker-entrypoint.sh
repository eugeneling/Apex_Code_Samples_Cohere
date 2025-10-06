#!/bin/bash
# Docker Entrypoint for Easy LocalStack Task - Simple S3 bucket creation
set -euo pipefail

echo "Starting medium-localstack task"

############################
# Section 1: LocalStack
############################
# Defaults if not provided by compose
export AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-test}"
export AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-test}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"
export AWS_ENDPOINT_URL="${AWS_ENDPOINT_URL:-http://localstack:4566}"

echo "🔄 Waiting for LocalStack to be healthy at ${AWS_ENDPOINT_URL} ..."
# Hit LS health endpoint via Docker DNS name
for i in $(seq 1 60); do
  if curl -sf "${AWS_ENDPOINT_URL}/_localstack/health" >/dev/null 2>&1; then
    echo "✅ LocalStack is healthy."
    break
  fi
  echo "   LocalStack not ready, waiting... ($i/60)"
  sleep 2
done

############################
# Section 2: Hand off to CMD
############################
echo "Environment initialization completed! LocalStack is ready for S3 operations."
exec "$@"
