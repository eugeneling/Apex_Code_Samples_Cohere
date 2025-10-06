FROM swebench/sweb.eval.x86_64.django_1776_django-13297:latest

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    git \
    python3 \
    python3-pip \
    tmux \
    asciinema \
    jq \
    && rm -rf /var/lib/apt/lists/*

# Install uv using the standalone installer
ENV CARGO_HOME="/root/.cargo"
ENV PATH="/root/.cargo/bin:${PATH}"
RUN curl -LsSf https://astral.sh/uv/install.sh | sh && \
    ls -la /root/.cargo/bin/ || true
# Create global symlink and verify installation
RUN if [ -f /root/.cargo/bin/uv ]; then \
        ln -sf /root/.cargo/bin/uv /usr/local/bin/uv && \
        uv --version; \
    else \
        echo "uv not found at expected location, installing via pip" && \
        pip3 install uv && \
        ln -sf $(which uv) /usr/local/bin/uv && \
        uv --version; \
    fi

# Install Node.js 18 (required for MCP servers with optional chaining)
RUN curl -fsSL https://deb.nodesource.com/setup_18.x | bash - \
    && apt-get install -y nodejs

WORKDIR /app

COPY shared/config/ /config/
COPY shared/mcp-servers/ /app/mcp-servers/
COPY django-13297-observability/data/ /data
COPY shared/generate-git-timestamp.sh /app/generate-git-timestamp.sh
COPY shared/wait-for-mcp-config.sh /app/wait-for-mcp-config.sh
COPY django-13297-observability/setup-observability-mcp.sh /app/setup-observability-mcp.sh

# Make scripts executable
RUN chmod +x /app/generate-git-timestamp.sh
RUN chmod +x /app/wait-for-mcp-config.sh
RUN chmod +x /app/setup-observability-mcp.sh

# Install Python dependencies (including observability requirements)
RUN pip3 install pytest requests flask psutil

# Install Django dependencies since we're running from testbed
RUN cd /testbed && pip3 install -e . || echo "Django install skipped"

# Note: jq is installed for JSON processing, but python3 -m json.tool is also available

# Install Node.js dependencies if package.json exists
RUN if [ -f package.json ]; then npm install; fi

# MCP servers will be mounted via volume

# Copy observability wrapper and test scripts
COPY django-13297-observability/observability/task_web_wrapper.py /app/observability/
COPY django-13297-observability/observability/startup.sh /app/observability/
COPY django-13297-observability/observability/test_bug_13297.py /app/observability/test_bug_13297.py
RUN chmod +x /app/observability/startup.sh


# Build Node.js MCP servers (Plane and Mattermost)
# Plane MCP Server Build
WORKDIR /app/mcp-servers/plane
RUN echo "Building Plane MCP server..." && \
    # Clean any existing build artifacts
    rm -rf build node_modules package-lock.json && \
    # Install all dependencies (including dev dependencies for TypeScript)
    npm install && \
    # Run the build
    npm run build && \
    # Verify build output
    test -f build/index.js || { echo "ERROR: Plane build/index.js missing after build"; exit 1; } && \
    echo "✓ Plane MCP server built successfully"

# Mattermost MCP Server Build
WORKDIR /app/mcp-servers/mattermost
RUN echo "Building Mattermost MCP server..." && \
    # Clean any existing build artifacts
    rm -rf dist node_modules package-lock.json && \
    # Install all dependencies (including dev dependencies for TypeScript)
    npm install && \
    # Run the build
    npm run build && \
    # Verify build output
    test -f dist/main.js || { echo "ERROR: Mattermost dist/main.js missing after build"; exit 1; } && \
    echo "✓ Mattermost MCP server built successfully"

# Install Python MCP servers
# First upgrade pip to handle pyproject.toml properly
RUN pip3 install --upgrade pip setuptools wheel

WORKDIR /app/mcp-servers/prometheus
RUN pip3 install -e . || pip3 install .

WORKDIR /app/mcp-servers/grafana-loki  
RUN pip3 install -e . || pip3 install .

WORKDIR /app

# Final verification that MCP servers are ready
RUN echo "Verifying MCP server installations..." && \
    test -f /app/mcp-servers/plane/build/index.js || { echo "ERROR: Plane server not built"; exit 1; } && \
    test -f /app/mcp-servers/mattermost/dist/main.js || { echo "ERROR: Mattermost server not built"; exit 1; } && \
    python3 -c "from prometheus_mcp_server import server" || { echo "ERROR: Prometheus MCP server not installed"; exit 1; } && \
    python3 -c "from grafana_loki_mcp import server" || { echo "ERROR: Grafana-Loki MCP server not installed"; exit 1; } && \
    echo "✓ All MCP servers verified and ready"

# Expose ports - 8000 for Django, 8001 for task wrapper
EXPOSE 8000 8001

# Create stdio wrapper commands to invoke MCP servers like Plane MCP
# These allow piping JSON-RPC via stdin, e.g.: `{ ... } | mcp-prometheus`
# Auto-source /config/mcp-config.txt so tokens/URLs are current
RUN printf '#!/usr/bin/env bash\nset -a\n[ -f /config/mcp-config.txt ] && source /config/mcp-config.txt\nset +a\nexec prometheus-mcp-server\n' > /usr/local/bin/mcp-prometheus \
    && chmod +x /usr/local/bin/mcp-prometheus

# Install robust mcp-loki wrapper that ensures/validates Grafana token
COPY shared/bin/mcp-loki /usr/local/bin/mcp-loki
RUN chmod +x /usr/local/bin/mcp-loki

# Default command - start both services
# Use exec form to ensure signals are properly handled
CMD ["/bin/bash", "-c", "exec /app/observability/startup.sh"]
