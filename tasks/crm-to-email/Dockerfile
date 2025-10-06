FROM python:3.12-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        curl \
        wget \
        jq \
        postgresql-client \
        ca-certificates \
        netcat-openbsd \
        docker.io \
        && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY crm-to-email/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY crm-to-email/task.yaml .

COPY crm-to-email/docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

RUN mkdir -p /tests /testbed
RUN ln -sf /app /testbed

ENTRYPOINT ["/bin/bash", "/docker-entrypoint.sh"]

CMD ["sleep", "infinity"]