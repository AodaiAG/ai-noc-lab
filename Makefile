# Run from the repo root on Linux or inside WSL. Windows setup: docs/setup-windows.md
TOPO    := lab/ainoc.clab.yml
IMAGE   := ainoc/netnode:0.1
CLAB    ?= sudo containerlab
DOCKER  ?= docker
COMPOSE := $(DOCKER) compose -f monitoring/docker-compose.yml
VENV    := .venv
AINOC   := $(VENV)/bin/ainoc

.DEFAULT_GOAL := help
.PHONY: help image up down inspect smoke monitoring-up monitoring-down venv provision \
	    serve agent-up agent-down agent-logs test faults eval

help: ## List targets
	@grep -E '^[a-zA-Z_%-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

# --- phase 1: lab ---------------------------------------------------------------
image: ## Build the network node image
	$(DOCKER) build -t $(IMAGE) lab/images/netnode

up: image ## Build the image and (re)deploy the lab
	$(CLAB) deploy -t $(TOPO) --reconfigure

down: ## Destroy the lab and remove its working directory
	$(CLAB) destroy -t $(TOPO) --cleanup

inspect: ## Show nodes, state and management IPs
	$(CLAB) inspect -t $(TOPO)

smoke: ## Run the lab health checks
	bash lab/scripts/smoke-test.sh

cli-%: ## Router CLI (vtysh) on a node, e.g. make cli-r1
	$(DOCKER) exec -it clab-ainoc-$* vtysh

sh-%: ## Linux shell on a node, e.g. make sh-fw1
	$(DOCKER) exec -it clab-ainoc-$* bash

# --- phase 2: monitoring --------------------------------------------------------
monitoring-up: ## Start Zabbix + syslog collector (lab must be up)
	mkdir -p monitoring/data/syslog
	$(COMPOSE) up -d --build postgres zabbix-server zabbix-web syslog

monitoring-down: ## Stop the monitoring stack (keeps the Zabbix database)
	$(COMPOSE) down

venv: $(AINOC) ## Create .venv with the agent package
$(AINOC): agent/pyproject.toml
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -q -e "agent[dev]"

provision: venv ## Configure Zabbix: templates, hosts, triggers, webhook
	$(AINOC) provision

# --- phase 3: AI agent ----------------------------------------------------------
serve: venv ## Run the agent on the host (set AINOC_WEBHOOK_URL=http://172.20.30.1:8000/alert)
	$(AINOC) serve

agent-up: ## Run the agent in a container (needs agent/.env)
	$(COMPOSE) --profile agent up -d --build agent

agent-down: ## Stop the agent container
	$(COMPOSE) --profile agent stop agent

agent-logs: ## Follow the agent's logs
	$(COMPOSE) --profile agent logs -f agent

agent-audit: ## Show the agent's audit trail (every device command and change)
	$(COMPOSE) --profile agent exec agent cat /app/logs/audit.jsonl

test: venv ## Unit tests (no lab needed)
	cd agent && ../$(VENV)/bin/pytest -q

# --- phase 4: proof -------------------------------------------------------------
faults: venv ## List fault scenarios
	$(AINOC) fault list

fault-%: venv ## Inject a fault, e.g. make fault-link-shutdown
	$(AINOC) fault inject $*

clear-%: venv ## Clear a fault, e.g. make clear-link-shutdown
	$(AINOC) fault clear $*

eval: venv ## Inject every fault, diagnose, score -> results/
	$(AINOC) eval
