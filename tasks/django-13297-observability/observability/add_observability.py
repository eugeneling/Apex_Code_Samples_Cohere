#!/usr/bin/env python3
"""
Add observability to generated tasks.
This script is included in each generated task to add monitoring.
"""

import re
from pathlib import Path


def add_observability_to_docker_compose():
    """Add observability services to the task's docker-compose.yaml"""

    compose_file = Path("docker-compose.yaml")
    if not compose_file.exists():
        print("Error: docker-compose.yaml not found")
        return False

    content = compose_file.read_text()

    # Check if observability already added
    if "loki:" in content:
        print("Observability already added")
        return True

    # Add observability services before volumes section
    observability_services = """
  # Observability Stack
  loki:
    image: grafana/loki:latest
    container_name: loki
    ports:
      - "3100:3100"
    volumes:
      - ./observability/loki/loki-config.yml:/etc/loki/local-config.yaml
      - loki_data:/loki
    networks:
      - task-network
      - demo-network
    restart: unless-stopped
    command: -config.file=/etc/loki/local-config.yaml
    healthcheck:
      test: ["CMD-SHELL", "wget --no-verbose --tries=1 --spider http://localhost:3100/ready || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 5

  prometheus:
    image: prom/prometheus:latest
    container_name: prometheus
    ports:
      - "9090:9090"
    volumes:
      - ./observability/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml
      - prometheus_data:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
    networks:
      - task-network
      - demo-network
    restart: unless-stopped
    depends_on:
      - loki

  grafana:
    image: grafana/grafana:latest
    container_name: grafana
    ports:
      - "3333:3000"
    volumes:
      - grafana_data:/var/lib/grafana
      - ./observability/grafana/datasources:/etc/grafana/provisioning/datasources
      - ./observability/grafana/dashboards:/etc/grafana/provisioning/dashboards
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
      - GF_USERS_ALLOW_SIGN_UP=false
    networks:
      - task-network
      - demo-network
    restart: unless-stopped
    depends_on:
      - prometheus
      - loki

  locust:
    image: locustio/locust:latest
    container_name: locust
    ports:
      - "8089:8089"
    volumes:
      - ./observability/locustfile.py:/mnt/locust/locustfile.py
    command: -f /mnt/locust/locustfile.py --host http://client:8000
    environment:
      - PYTHONUNBUFFERED=1
    networks:
      - task-network
      - demo-network
    restart: unless-stopped
    depends_on:
      - client
      - loki
"""

    # Update client service to add logging
    content = re.sub(
        r"(client:\s*\n(?:.*\n)*?)(\s+networks:)",
        r'\1    logging:\n      driver: loki\n      options:\n        loki-url: "http://127.0.0.1:3100/loki/api/v1/push"\n        labels: "service"\n\2',
        content,
        flags=re.MULTILINE,
    )

    # Add observability services
    volumes_match = re.search(r"^volumes:", content, re.MULTILINE)
    if volumes_match:
        insert_pos = volumes_match.start()
        content = (
            content[:insert_pos] + observability_services + "\n" + content[insert_pos:]
        )

    # Add volumes
    content = re.sub(
        r"(^volumes:\s*$)",
        r"\1\n  prometheus_data:\n  grafana_data:\n  loki_data:",
        content,
        flags=re.MULTILINE,
    )

    compose_file.write_text(content)
    print("✅ Added observability to docker-compose.yaml")
    return True


if __name__ == "__main__":
    add_observability_to_docker_compose()
