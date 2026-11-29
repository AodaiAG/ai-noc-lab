# Run from the repo root on Linux or inside WSL. Windows setup: docs/setup-windows.md
TOPO   := lab/ainoc.clab.yml
IMAGE  := ainoc/netnode:0.1
CLAB   ?= sudo containerlab
DOCKER ?= docker

.DEFAULT_GOAL := help
.PHONY: help image up down inspect smoke

help: ## List targets
	@grep -E '^[a-zA-Z_%-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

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
