#!/bin/bash
# Comprehensive observability stack health check script

echo "🔍 OBSERVABILITY STACK HEALTH CHECK"
echo "=================================="
echo ""

TOTAL_SERVICES=7
READY_SERVICES=0

# Check Django application
echo -n "🎯 Django (main app): "
if curl -s http://localhost:8000/health/ 2>/dev/null | grep -q "OK"; then
    echo "✅ READY (http://localhost:8000)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY"
fi

# Check Task wrapper
echo -n "🔧 Task wrapper: "
if curl -s http://localhost:8001/health 2>/dev/null | grep -q "healthy"; then
    echo "✅ READY (http://localhost:8001)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY"
fi

# Check Loki (log aggregation)
echo -n "🗂️  Loki (logs): "
if curl -s http://loki:3100/ready 2>/dev/null | grep -q "ready"; then
    echo "✅ READY (http://loki:3100)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY"
fi

# Check Prometheus (metrics collection)
echo -n "📊 Prometheus (metrics): "
PROM_RESPONSE=$(curl -s http://prometheus:9090/-/ready 2>/dev/null)
if echo "$PROM_RESPONSE" | grep -q "Ready"; then
    echo "✅ READY (http://prometheus:9090)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY"
fi

# Check Grafana (dashboards)
echo -n "📈 Grafana (dashboards): "
GRAFANA_RESPONSE=$(curl -s http://grafana:3000/api/health 2>/dev/null)
if echo "$GRAFANA_RESPONSE" | grep -q '"database":"ok"'; then
    GRAFANA_VERSION=$(echo "$GRAFANA_RESPONSE" | jq -r '.version // "unknown"' 2>/dev/null || echo "unknown")
    echo "✅ READY v$GRAFANA_VERSION (http://grafana:3000 - admin/admin)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY"
fi

# Check Locust (load testing)
echo -n "🔥 Locust (load testing): "
LOCUST_RESPONSE=$(curl -s http://locust:8089/ 2>/dev/null)
if echo "$LOCUST_RESPONSE" | grep -q "Locust"; then
    echo "✅ READY (http://locust:8089)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY (may still be starting)"
fi

# Check Mattermost (if enabled)
echo -n "💬 Mattermost (optional): "
if curl -s http://mattermost-server:8065/api/v4/system/ping 2>/dev/null | grep -q "OK"; then
    echo "✅ READY (http://mattermost-server:8065)"
    ((READY_SERVICES++))
else
    echo "❌ NOT READY (optional service)"
fi

echo ""
echo "📊 HEALTH SUMMARY: $READY_SERVICES/$TOTAL_SERVICES services ready"
echo ""

if [ $READY_SERVICES -ge 5 ]; then
    echo "🎉 OBSERVABILITY STACK IS OPERATIONAL!"
    echo ""
    echo "🔗 Quick Access Links:"
    echo "   📱 Django App:        http://localhost:8000"
    echo "   🔧 Task Wrapper:      http://localhost:8001"
    echo "   🗂️  Loki Logs:         http://localhost:3100"
    echo "   📊 Prometheus:        http://localhost:9090"
    echo "   📈 Grafana:           http://localhost:3000 (admin/admin)"
    echo "   🔥 Locust:            http://localhost:8089"
    echo ""
    echo "🚀 Ready for debugging and monitoring!"
    exit 0
else
    echo "⚠️  Some services are not ready. Wait a few minutes for startup to complete."
    echo "💡 Tip: Docker services may take 2-5 minutes to fully initialize"
    exit 1
fi
