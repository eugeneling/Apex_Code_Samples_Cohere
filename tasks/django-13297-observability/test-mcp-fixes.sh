#!/bin/bash
# Test script to verify MCP fixes for Loki and Prometheus

echo "=== Testing MCP Fixes for Django-13297 Observability ==="
echo ""

# Step 1: Check if config exists and source it
echo "1. Checking MCP config..."
if [ -f "/config/mcp-config.txt" ]; then
    source /config/mcp-config.txt
    echo "✅ Config sourced from /config/mcp-config.txt"
    echo "   GRAFANA_URL: $GRAFANA_URL"
    echo "   GRAFANA_API_KEY: ${GRAFANA_API_KEY:0:20}..."
    echo "   PROMETHEUS_URL: $PROMETHEUS_URL"
    
    # Check if API key is still placeholder
    if echo "$GRAFANA_API_KEY" | grep -qi "placeholder"; then
        echo "⚠️  WARNING: Grafana API key is still a placeholder!"
    else
        echo "✅ Grafana API key appears to be valid (not a placeholder)"
    fi
else
    echo "❌ /config/mcp-config.txt not found!"
    exit 1
fi

echo ""
echo "2. Testing Prometheus MCP..."
PROM_RESULT=$(
{
    echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","clientInfo":{"name":"test","version":"1.0"},"capabilities":{}}}'
    echo '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}'
    echo '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"health_check","arguments":{}}}'
    echo '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"execute_query","arguments":{"query":"up"}}}'
} | mcp-prometheus 2>&1 | tee /tmp/test-prometheus.raw
)

# Check for Prometheus success
if echo "$PROM_RESULT" | grep -q '"isError":true'; then
    echo "❌ Prometheus MCP returned errors"
else
    if echo "$PROM_RESULT" | grep -q "resultType"; then
        echo "✅ Prometheus MCP working correctly"
        # Extract a sample result
        SAMPLE=$(cat /tmp/test-prometheus.raw | tail -n +2 | jq -r 'select(.id==3) | .result.content[0].text' | jq -r '.result[0] // empty' 2>/dev/null)
        if [ -n "$SAMPLE" ]; then
            echo "   Sample result: $(echo $SAMPLE | jq -c '.')"
        fi
    else
        echo "⚠️  Prometheus MCP responded but no results found"
    fi
fi

echo ""
echo "3. Testing Loki MCP..."
LOKI_RESULT=$(
{
    echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","clientInfo":{"name":"test","version":"1.0"},"capabilities":{}}}'
    echo '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}'
    echo '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_loki_labels","arguments":{}}}'
} | mcp-loki 2>&1 | tee /tmp/test-loki.raw
)

# Check for Loki errors
if echo "$LOKI_RESULT" | grep -q "401 Client Error"; then
    echo "❌ Loki MCP still getting 401 Unauthorized"
    echo "   Error details:"
    echo "$LOKI_RESULT" | grep -E "(Invalid API key|401|Unauthorized)" | head -3
elif echo "$LOKI_RESULT" | grep -q '"isError":true'; then
    echo "❌ Loki MCP returned other errors"
    ERROR_MSG=$(cat /tmp/test-loki.raw | tail -n +2 | jq -r 'select(.result.isError==true) | .result.content[0].text' 2>/dev/null | head -1)
    echo "   Error: $ERROR_MSG"
else
    if echo "$LOKI_RESULT" | grep -q "labels"; then
        echo "✅ Loki MCP working correctly!"
        # Extract labels if available
        LABELS=$(cat /tmp/test-loki.raw | tail -n +2 | jq -r 'select(.id==2) | .result.content[0].text' 2>/dev/null)
        if [ -n "$LABELS" ]; then
            echo "   Available labels: $LABELS"
        fi
    else
        echo "⚠️  Loki MCP responded but no clear success/error"
    fi
fi

echo ""
echo "4. Testing direct Grafana API access..."
GRAFANA_TEST=$(curl -s -H "Authorization: Bearer $GRAFANA_API_KEY" http://grafana:3000/api/datasources 2>&1)
if echo "$GRAFANA_TEST" | grep -q "Invalid API key"; then
    echo "❌ Direct Grafana API test failed - Invalid API key"
elif echo "$GRAFANA_TEST" | jq -e '.[0].name' >/dev/null 2>&1; then
    echo "✅ Direct Grafana API test passed"
    echo "   Datasources found: $(echo "$GRAFANA_TEST" | jq -r '.[].name' | tr '\n' ', ' | sed 's/, $//')"
else
    echo "⚠️  Grafana API returned unexpected response"
fi

echo ""
echo "=== Test Summary ==="
echo "Run the following to rebuild and test the full stack:"
echo "  cd /Users/akuldatta/src/test/apex-v3/tasks/django-13297-observability"
echo "  docker compose down -v"
echo "  docker compose build --no-cache client"
echo "  docker compose up -d"
echo "  # Wait ~60 seconds for all services"
echo "  docker compose exec client /app/test-mcp-fixes.sh"
