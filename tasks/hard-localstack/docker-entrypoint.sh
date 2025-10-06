#!/bin/bash
# Docker Entrypoint for Integration Task - In-memory PostgreSQL Setup + LocalStack Kinesis producer
set -euo pipefail

echo "Starting hard integration task with in-memory PostgreSQL + LocalStack Kinesis"

############################
# Section 1: PostgreSQL
############################
echo "Setting up PostgreSQL..."
export POSTGRES_USER="${POSTGRES_USER:-testuser}"
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-testpass}"
export POSTGRES_DB="${POSTGRES_DB:-testdb}"

echo "Starting PostgreSQL service..."
service postgresql start

echo "Waiting for PostgreSQL to be ready..."
for i in $(seq 1 30); do
  if sudo -u postgres pg_isready -h localhost -p 5432 >/dev/null 2>&1; then
    echo "PostgreSQL ready!"
    break
  fi
  echo "   PostgreSQL not ready, waiting... ($i/30)"
  sleep 2
done

echo "Creating database and user..."
sudo -u postgres createuser --createdb --login "$POSTGRES_USER" 2>/dev/null || echo "User may already exist"
sudo -u postgres createdb -O "$POSTGRES_USER" "$POSTGRES_DB" 2>/dev/null || echo "Database may already exist"
sudo -u postgres psql -c "ALTER USER $POSTGRES_USER PASSWORD '$POSTGRES_PASSWORD';"

export POSTGRES_HOST=127.0.0.1
export POSTGRES_PORT=5432
export DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}"

echo "🔄 Creating fact_login table..."
PGPASSWORD=$POSTGRES_PASSWORD psql -h $POSTGRES_HOST -U $POSTGRES_USER -d $POSTGRES_DB << 'SQL'
CREATE TABLE IF NOT EXISTS fact_login (
  event_id UUID PRIMARY KEY,
  user_id TEXT NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL,
  session_id TEXT,
  method TEXT NOT NULL,
  success BOOLEAN NOT NULL,
  mfa_used BOOLEAN,
  failure_reason TEXT
);
SQL

echo "PostgreSQL setup complete!"
echo "Database URL: $DATABASE_URL"

# stop Postgres on container stop
trap 'echo "🔻 Stopping PostgreSQL service..."; service postgresql stop || true' EXIT

# Signal postgres ready
touch /tmp/postgres_ready

############################
# Section 2: LocalStack + Kinesis stream + Producer
############################
# Defaults if not provided by compose
export AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID:-test}"
export AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY:-test}"
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"
export AWS_ENDPOINT_URL="${AWS_ENDPOINT_URL:-http://localstack:4566}"

STREAM_NAME="${KINESIS_STREAM_NAME:-user-events}"
SHARD_COUNT="${KINESIS_SHARD_COUNT:-1}"

echo "Waiting for LocalStack to be healthy at ${AWS_ENDPOINT_URL} ..."
# Hit LS health endpoint via Docker DNS name
for i in $(seq 1 60); do
  if curl -sf "${AWS_ENDPOINT_URL}/_localstack/health" >/dev/null 2>&1; then
    echo "LocalStack is healthy."
    break
  fi
  echo "   LocalStack not ready, waiting... ($i/60)"
  sleep 2
done

aws_cli() {
  aws --endpoint-url "${AWS_ENDPOINT_URL}" "$@"
}

echo "Ensuring Kinesis stream '${STREAM_NAME}' exists..."
set +e
aws_cli kinesis describe-stream-summary --stream-name "${STREAM_NAME}" >/dev/null 2>&1
DESCRIBE_RC=$?
set -e

if [ $DESCRIBE_RC -ne 0 ]; then
  echo "Creating Kinesis stream '${STREAM_NAME}' (shards=${SHARD_COUNT}) ..."
  aws_cli kinesis create-stream --stream-name "${STREAM_NAME}" --shard-count "${SHARD_COUNT}" || true
fi

# Wait for ACTIVE
for i in $(seq 1 60); do
  STATUS=$(aws_cli kinesis describe-stream-summary --stream-name "${STREAM_NAME}" \
    --query 'StreamDescriptionSummary.StreamStatus' --output text 2>/dev/null || echo "")
  if [ "$STATUS" = "ACTIVE" ]; then
    echo "Stream '${STREAM_NAME}' is ACTIVE."
    break
  fi
  echo "   Waiting for stream to become ACTIVE ($i/60) ..."
  sleep 1
done

# Write producer script (idempotent)
PRODUCER_PATH="/app/producer.py"
if [ ! -f "$PRODUCER_PATH" ]; then
  cat > "$PRODUCER_PATH" <<'PY'
import json, os, random, string, time, uuid, datetime
import boto3
import datetime

def utc_now_z():
    # timezone-aware, UTC, no microseconds, with trailing Z
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
endpoint_url = os.getenv("AWS_ENDPOINT_URL", "http://localstack:4566")
region_name  = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
stream_name  = os.getenv("KINESIS_STREAM_NAME", "user-events")

kinesis = boto3.client(
    "kinesis",
    endpoint_url=endpoint_url,
    region_name=region_name,
    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "test"),
    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "test"),
)

def rid(prefix):  # random id
    import string, random
    return prefix + "_" + "".join(random.choices(string.ascii_lowercase + string.digits, k=6))

def login_event(user_id):
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "login",
        "occurred_at": utc_now_z(),
        "user_id": user_id,
        "session_id": rid("s"),
        "schema_version": 1,
        "app": {"name": "storefront", "version": "2.4.1"},
        "context": {"ip": "203.0.113.10", "user_agent": "Mozilla/5.0", "device": {"platform": "web"}},
        "payload": {"success": True, "method": "password", "mfa_used": False},
    }

print(f"[producer] Starting for stream={stream_name} endpoint={endpoint_url}", flush=True)
print("[producer] Producing login events only", flush=True)

while True:
    user_id = "u_" + random.choice(["123", "456", "789", "abc", "xyz"])
    batch = []
    for _ in range(3):
        evt = login_event(user_id)
        batch.append({
            "Data": (json.dumps(evt) + "\n").encode("utf-8"),
            "PartitionKey": evt["user_id"]
        })
    try:
        resp = kinesis.put_records(StreamName=stream_name, Records=batch)
        failed = resp.get("FailedRecordCount", 0)
        if failed:
            print(f"[producer] WARNING: {failed} records failed", flush=True)
    except Exception as e:
        print("[producer] ERROR:", e, flush=True)
    time.sleep(3)
PY
  chmod +x "$PRODUCER_PATH"
fi

echo "Launching Kinesis producer in background..."
nohup python3 "$PRODUCER_PATH" > /var/log/kinesis_producer.log 2>&1 & echo $! > /var/run/kinesis_producer.pid
echo "Producer started (log: /var/log/kinesis_producer.log, pid: $(cat /var/run/kinesis_producer.pid))"

############################
# Section 3: Hand off to CMD
############################
echo "Environment initialization completed! (PostgreSQL + Kinesis with data stream)"
exec "$@"
