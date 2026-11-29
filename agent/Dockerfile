# AI agent service (webhook receiver + Slack approvals). Build context: repo root.
#   docker compose -f monitoring/docker-compose.yml --profile agent up -d --build agent
FROM python:3.12-slim

WORKDIR /app
COPY agent/pyproject.toml ./agent/
COPY agent/src ./agent/src
RUN pip install --no-cache-dir ./agent

# Source of truth the agent reads: inventory, intended device configs, scenarios
COPY inventory ./inventory
COPY lab/configs ./lab/configs
COPY faults ./faults

ENV AINOC_REPO_ROOT=/app PYTHONUNBUFFERED=1
RUN useradd --system --uid 10001 ainoc && mkdir -p /app/logs && chown ainoc /app/logs
USER ainoc

EXPOSE 8000
CMD ["ainoc", "serve", "--host", "0.0.0.0", "--port", "8000"]
