COMPOSE        = docker compose
COMPOSE_DEV    = docker compose -f docker-compose.yml -f docker-compose.dev.yml
SERVICE_DIR    = services/payroll-journal
HRMS_IMAGE    ?= trentretail/frappe-hrms
HRMS_IMAGE_TAG ?= v15.99.1-hrms15

.PHONY: up down logs ps config dev-up dev-down build build-hrms test lint backup

up:            ## prod: start the stack behind Traefik
	$(COMPOSE) up -d

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=200

ps:
	$(COMPOSE) ps

config:        ## validate compose files (prod and dev shapes) and the realm export
	$(COMPOSE) config -q
	$(COMPOSE_DEV) config -q
	python3 -c "import json; json.load(open('keycloak/realm-trent-retail.json'))"

dev-up:        ## dev: laptop stack, http only, ports published
	$(COMPOSE_DEV) up -d

dev-down:
	$(COMPOSE_DEV) down

build:         ## build the payroll-journal image
	docker build -t trentretail/payroll-journal:dev $(SERVICE_DIR)

build-hrms:    ## build the Frappe + HRMS image from frappe_docker's layered Containerfile
	docker build \
	  --build-arg=FRAPPE_PATH=https://github.com/frappe/frappe \
	  --build-arg=FRAPPE_BRANCH=version-15 \
	  --build-arg=APPS_JSON_BASE64=$$(base64 < frappe/apps.json | tr -d '\n') \
	  --tag=$(HRMS_IMAGE):$(HRMS_IMAGE_TAG) \
	  --file=images/layered/Containerfile \
	  https://github.com/frappe/frappe_docker.git

test:
	cd $(SERVICE_DIR) && python -m pytest -q

lint:
	cd $(SERVICE_DIR) && ruff check . && ruff format --check .

backup:        ## nightly dumps of the three databases
	./ops/backup.sh
