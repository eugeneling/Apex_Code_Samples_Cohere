#!/bin/bash
# Setup script to add observability service environment variables to MCP config
# This should be run from the client container which has access to /config directory

echo "🔄 Setting up observability MCP environment variables..."

# Ensure config directory exists
if [ ! -d "/config" ]; then
    echo "⚠️ /config directory not found - observability MCP setup skipped"
    exit 0
fi

# Check if mcp-config.txt exists, if not create it
if [ ! -f "/config/mcp-config.txt" ]; then
    echo "📝 Creating /config/mcp-config.txt..."
    touch /config/mcp-config.txt
fi

###############################################
# Grafana (Loki) MCP configuration + token fix
###############################################

# Add Grafana configuration if not already present
if ! grep -q "export GRAFANA_URL=" "/config/mcp-config.txt"; then
    echo "🔄 Adding Grafana MCP configuration..."
    cat >> /config/mcp-config.txt << 'EOF'

# Grafana MCP Configuration (token is populated automatically below)
export GRAFANA_URL=http://grafana:3000
export GRAFANA_API_KEY=initial_placeholder
EOF
    echo "✅ Grafana MCP config added"
else
    echo "ℹ️ Grafana MCP config already present"
fi

# Add Prometheus configuration if not already present  
if ! grep -q "export PROMETHEUS_URL=" "/config/mcp-config.txt"; then
    echo "🔄 Adding Prometheus MCP configuration..."
    cat >> /config/mcp-config.txt << 'EOF'

# Prometheus MCP Configuration
export PROMETHEUS_URL=http://prometheus:9090
export PROMETHEUS_USERNAME=
export PROMETHEUS_PASSWORD=
export PROMETHEUS_TOKEN=
EOF
    echo "✅ Prometheus MCP config added"
else
    echo "ℹ️ Prometheus MCP config already present"
fi

ensure_grafana_token() {
  local GF_ADMIN_USER="${GRAFANA_ADMIN_USER:-admin}"
  local GF_ADMIN_PASSWORD="${GRAFANA_ADMIN_PASSWORD:-admin}"
  # Validate current token if present
  local existing_key
  existing_key=$(grep -E '^export GRAFANA_API_KEY=' /config/mcp-config.txt | tail -n 1 | cut -d'=' -f2-)
  if [ -n "$existing_key" ] && ! echo "$existing_key" | grep -qi 'placeholder'; then
    local code
    code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $existing_key" http://grafana:3000/api/datasources)
    if [ "$code" = "200" ]; then
      echo "✅ Existing Grafana token is valid"
      return 0
    fi
  fi

  echo "⏳ Waiting for Grafana to be ready for token generation..."
  local ready=false
  for i in {1..60}; do
    if curl -s http://grafana:3000/api/health 2>/dev/null | grep -q '"database":"ok"'; then
      ready=true
      echo "✅ Grafana is ready"
      break
    fi
    echo -n "."
    sleep 1
  done
  if [ "$ready" != true ]; then
    echo "❌ Grafana not healthy after timeout; cannot generate token"
    return 1
  fi

  echo "🔑 Creating/locating Grafana service account for MCP..."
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
    echo "❌ Failed to create or locate Grafana service account"
    return 1
  fi

  local token_resp token
  token_resp=$(curl -s -u "${GF_ADMIN_USER}:${GF_ADMIN_PASSWORD}" -H 'Content-Type: application/json' \
    -X POST http://grafana:3000/api/serviceaccounts/${sa_id}/tokens \
    -d "{\"name\":\"mcp-loki-token-$(date +%s)\"}")
  token=$(echo "$token_resp" | jq -r '.key // .token // empty')
  if [ -z "$token" ] || [ "$token" = "null" ]; then
    echo "❌ Failed to create Grafana service account token"
    echo "   Response: $token_resp"
    return 1
  fi

  sed -i '/^export GRAFANA_URL=/d' /config/mcp-config.txt || true
  sed -i '/^export GRAFANA_API_KEY=/d' /config/mcp-config.txt || true
  echo "export GRAFANA_URL=http://grafana:3000" >> /config/mcp-config.txt
  echo "export GRAFANA_API_KEY=$token" >> /config/mcp-config.txt
  echo "export GRAFANA_DATASOURCE_UID=${GRAFANA_DATASOURCE_UID:-loki}" >> /config/mcp-config.txt
  echo "✅ Grafana token saved to /config/mcp-config.txt"

  local vcode
  vcode=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $token" http://grafana:3000/api/datasources)
  if [ "$vcode" = "200" ]; then
    echo "✅ Token validation succeeded"
  else
    echo "⚠️ Token validation failed (HTTP $vcode)"
  fi
}

# Ensure Grafana token exists if URL is configured
if grep -q "export GRAFANA_URL=" "/config/mcp-config.txt"; then
  ensure_grafana_token || echo "⚠️ Proceeding without a validated Grafana token (Loki MCP may return 401)"
fi

echo "✅ Observability MCP environment variables setup completed!"
echo "📍 Config file: /config/mcp-config.txt"

# Display current MCP config contents for verification
if [ -f "/config/mcp-config.txt" ]; then
    echo "📄 Current MCP config contents:"
    cat /config/mcp-config.txt
fi
