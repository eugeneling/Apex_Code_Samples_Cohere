#!/bin/bash

# Startup script to run both Django test server and task web wrapper
# Don't exit on error for background processes
set +e

# Function to handle shutdown
cleanup() {
    echo "Shutting down..."
    if [ ! -z "$DJANGO_PID" ]; then
        kill $DJANGO_PID 2>/dev/null
    fi
    if [ ! -z "$WRAPPER_PID" ]; then
        kill $WRAPPER_PID 2>/dev/null
    fi
    exit 0
}

# Ensure script stays running
trap cleanup SIGTERM SIGINT SIGHUP

echo "Starting Django #13297 observability test environment..."

# Wait for Grafana to be ready before setting up MCP config
echo "⏳ Waiting for Grafana to be ready..."
for i in {1..60}; do
    if curl -s http://grafana:3000/api/health 2>/dev/null | grep -q '"database":"ok"'; then
        echo "✅ Grafana is ready"
        break
    fi
    if [ $i -eq 60 ]; then
        echo "⚠️ Grafana not ready after 60 seconds, continuing anyway"
    else
        echo -n "."
        sleep 1
    fi
done

# Ensure MCP config and tokens are prepared (creates /config/mcp-config.txt and API keys if possible)
if [ -x "/app/setup-observability-mcp.sh" ]; then
    echo "Preparing MCP configuration..."
    /app/setup-observability-mcp.sh || true
fi

# MCP config is pre-created at build time, just verify it exists
echo "🔍 Verifying MCP configuration..."
if [ -f "/config/mcp-config.txt" ]; then
    echo "✅ MCP config found and ready"
    echo "📋 Available MCP services: $(grep -c "export.*=" /config/mcp-config.txt) configured"
else
    echo "⚠️ MCP config missing - this shouldn't happen"
fi

# Git timestamp is pre-generated in data directory
echo "🔍 Using pre-generated git commit timestamp for data filtering..."
if [ -f "/data/git_commit_timestamp.txt" ]; then
    echo "✅ Pre-generated timestamp found: $(cat /data/git_commit_timestamp.txt)"
else
    echo "⚠️  Pre-generated timestamp not found, creating fallback timestamp..."
    echo "2024-01-01T10:00:00+00:00" > /data/git_commit_timestamp.txt
    echo "✅ Fallback timestamp created for Django issue #13297 (allows 2023 Discord data)"
fi

# Start Django test server in background
echo "Starting Django test server..."
cd /testbed
# Run test_bug_13297.py directly, which will use Django from /testbed
python /app/observability/test_bug_13297.py > /tmp/django.log 2>&1 &
DJANGO_PID=$!

# Wait for Django to start
echo "Waiting for Django to initialize..."
# Give Django time to start and run migrations
sleep 5

# Now check if Django is responding
for i in {1..30}; do
    if curl -s http://localhost:8000/health/ > /dev/null 2>&1; then
        echo "✓ Django is responding on port 8000"
        break
    fi
    echo -n "."
    sleep 1
done

# Final check
if ! curl -s http://localhost:8000/health/ > /dev/null 2>&1; then
    echo "Warning: Django failed to start properly. Checking if process is running..."
    if ps aux | grep -v grep | grep "test_bug_13297.py" > /dev/null; then
        echo "Django process is running but not responding on port 8000 yet"
        echo "Last logs:"
        tail -20 /tmp/django.log || echo "No logs available yet"
    else
        echo "Django process died. Last logs:"
        tail -20 /tmp/django.log || echo "No logs available"
        echo "Attempting to restart Django..."
        cd /testbed && python /app/observability/test_bug_13297.py > /tmp/django.log 2>&1 &
        DJANGO_PID=$!
        sleep 10
    fi
    # Don't exit - let the monitoring loop handle restarts
fi

echo "Django server started on port 8000 (PID: $DJANGO_PID)"

# Now start the task web wrapper on a different port
echo "Starting task web wrapper on port 8001..."
export FLASK_PORT=8001
python /app/observability/task_web_wrapper.py &
WRAPPER_PID=$!

echo "Task web wrapper started on port 8001 (PID: $WRAPPER_PID)"

# Wait a moment for other services to initialize, then check observability stack
echo ""
echo "🔍 Checking observability stack status..."
sleep 5

# Check Loki
echo -n "🗂️  Loki (logs): "
if curl -s http://loki:3100/ready | grep -q "ready"; then
    echo "✅ READY (http://loki:3100)"
else
    echo "❌ NOT READY"
fi

# Check Prometheus
echo -n "📊 Prometheus (metrics): "
if curl -s http://prometheus:9090/-/ready | grep -q "Ready"; then
    echo "✅ READY (http://prometheus:9090)"
else
    echo "❌ NOT READY"
fi

# Check Grafana
echo -n "📈 Grafana (dashboards): "
GRAFANA_RESPONSE=$(curl -s http://grafana:3000/api/health 2>/dev/null)
if echo "$GRAFANA_RESPONSE" | grep -q '"database":"ok"'; then
    GRAFANA_VERSION=$(echo "$GRAFANA_RESPONSE" | jq -r '.version // "unknown"' 2>/dev/null || echo "unknown")
    echo "✅ READY v$GRAFANA_VERSION (http://grafana:3000)"

    # Ensure Grafana token exists in /config/mcp-config.txt for Loki MCP (Grafana v12 service accounts)
    ensure_grafana_token() {
        local GF_ADMIN_USER="${GRAFANA_ADMIN_USER:-admin}"
        local GF_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-admin}"
        # Validate existing token
        local existing_key
        existing_key=$(grep -E '^export GRAFANA_API_KEY=' /config/mcp-config.txt 2>/dev/null | tail -n 1 | cut -d'=' -f2-)
        if [ -n "$existing_key" ] && ! echo "$existing_key" | grep -qi 'placeholder'; then
            local code
            code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $existing_key" http://grafana:3000/api/datasources)
            if [ "$code" = "200" ]; then
                echo "ℹ️ Grafana token already valid in /config/mcp-config.txt"
                return 0
            fi
        fi

        echo "🔄 Creating/locating Grafana service account token for MCP (admin:admin)..."
        # Create or locate service account
        local sa_resp sa_id sa_list
        sa_resp=$(curl -s -u "${GF_ADMIN_USER}:${GF_ADMIN_PASSWORD}" -H 'Content-Type: application/json' \
            -X POST http://grafana:3000/api/serviceaccounts \
            -d '{"name":"mcp-loki","role":"Admin"}')
        sa_id=$(echo "$sa_resp" | jq -r '.id // empty')
        if [ -z "$sa_id" ] || [ "$sa_id" = "null" ]; then
            sa_list=$(curl -s -u "${GF_ADMIN_USER}:${GF_ADMIN_PASSWORD}" 'http://grafana:3000/api/serviceaccounts?perpage=500')
            sa_id=$(echo "$sa_list" | jq -r '.[]? | select(.name=="mcp-loki") | .id' | head -n 1)
            if [ -z "$sa_id" ] || [ "$sa_id" = "null" ]; then
                sa_id=$(echo "$sa_list" | jq -r '.serviceAccounts[]? | select(.name=="mcp-loki") | .id' | head -n 1)
            fi
        fi
        if [ -z "$sa_id" ] || [ "$sa_id" = "null" ]; then
            echo "⚠️ Failed to create or locate Grafana service account; Loki MCP may return 401"
            return 1
        fi

        # Create token
        local token_resp token
        token_resp=$(curl -s -u "${GF_ADMIN_USER}:${GF_ADMIN_PASSWORD}" -H 'Content-Type: application/json' \
            -X POST http://grafana:3000/api/serviceaccounts/${sa_id}/tokens \
            -d "{\"name\":\"mcp-loki-token-$(date +%s)\"}")
        token=$(echo "$token_resp" | jq -r '.key // .token // empty')
        if [ -z "$token" ] || [ "$token" = "null" ]; then
            echo "⚠️ Failed to create Grafana token; Loki MCP may return 401"
            return 1
        fi

        # Persist token
        if [ -f "/config/mcp-config.txt" ]; then
            sed -i '/^export GRAFANA_URL=/d' /config/mcp-config.txt || true
            sed -i '/^export GRAFANA_API_KEY=/d' /config/mcp-config.txt || true
            sed -i '/^export GRAFANA_DATASOURCE_UID=/d' /config/mcp-config.txt || true
            echo "export GRAFANA_URL=http://grafana:3000" >> /config/mcp-config.txt
            echo "export GRAFANA_API_KEY=$token" >> /config/mcp-config.txt
            echo "export GRAFANA_DATASOURCE_UID=${GRAFANA_DATASOURCE_UID:-loki}" >> /config/mcp-config.txt
            echo "✅ Wrote fresh Grafana token to /config/mcp-config.txt"
        else
            echo "⚠️ /config/mcp-config.txt not found; cannot persist Grafana token"
        fi
    }

    if [ -f "/config/mcp-config.txt" ]; then
        ensure_grafana_token || echo "⚠️ Could not validate or create Grafana token at startup"
    else
        echo "⚠️ /config/mcp-config.txt not found; cannot persist Grafana token"
    fi
else
    echo "❌ NOT READY"
fi

# Check Locust
echo -n "🔥 Locust (load testing): "
if curl -s http://locust:8089/ 2>/dev/null | grep -q "Locust"; then
    echo "✅ READY (http://locust:8089)"
elif curl -s http://localhost:8089/ 2>/dev/null | grep -q "Locust"; then
    echo "✅ READY (http://localhost:8089)"
else
    echo "❌ NOT READY (still starting)"
fi

echo ""
echo "🎯 Observability stack health check complete!"
echo "📋 Available services:"
echo "   • Django app: http://localhost:8000"
echo "   • Task wrapper: http://localhost:8001"
echo "   • Loki logs: http://loki:3100"
echo "   • Prometheus metrics: http://prometheus:9090"
echo "   • Grafana dashboards: http://grafana:3000"
echo "   • Locust load testing: http://locust:8089"
echo ""

# (cleanup function already defined at the top of the script)

# Keep the script running and monitor both processes
echo "Entering monitoring loop to keep services running..."
LOOP_COUNT=0
while true; do
    LOOP_COUNT=$((LOOP_COUNT + 1))

    # Every 30 loops (5 minutes), log status
    if [ $((LOOP_COUNT % 30)) -eq 0 ]; then
        echo "[$(date)] Status check #$LOOP_COUNT - Django PID: $DJANGO_PID, Wrapper PID: $WRAPPER_PID"
    fi

    # Check if Django is still running
    if ! kill -0 $DJANGO_PID 2>/dev/null; then
        echo "[$(date)] Django process died, restarting..."
        cd /testbed && python /app/observability/test_bug_13297.py > /tmp/django.log 2>&1 &
        DJANGO_PID=$!
        sleep 5
    fi

    # Check if wrapper is still running
    if ! kill -0 $WRAPPER_PID 2>/dev/null; then
        echo "[$(date)] Web wrapper died, restarting..."
        export FLASK_PORT=8001
        python /app/observability/task_web_wrapper.py > /tmp/wrapper.log 2>&1 &
        WRAPPER_PID=$!
    fi

    # Use interruptible sleep to allow proper signal handling
    sleep 10 &
    wait $!
done
