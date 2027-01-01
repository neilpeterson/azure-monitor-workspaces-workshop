PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
PARAMS ?= infra/parameters/local.bicepparam
COMPONENTS := monitoring network acr aks sql afd apim sre-agent health-model
SELECTED := $(filter $(COMPONENTS),$(MAKECMDGOALS))
LAB := $(PYTHON) scripts/lab.py --params "$(PARAMS)"

.DEFAULT_GOAL := help
.NOTPARALLEL:
.PHONY: help check test plan deploy what-if images bootstrap render apps smoke traffic health-check fault reset destroy $(COMPONENTS) $(addprefix deploy-,$(COMPONENTS))

ifneq ($(filter deploy,$(MAKECMDGOALS)),)
ifneq ($(word 2,$(SELECTED)),)
$(error Select one component, or use make deploy for the whole lab)
endif
ifneq ($(filter-out deploy $(COMPONENTS),$(MAKECMDGOALS)),)
$(error Do not combine deploy with other actions)
endif
else
ifneq ($(SELECTED),)
$(error Use make deploy-<component> or make deploy <component>)
endif
ifneq ($(filter deploy-% images bootstrap apps fault reset destroy,$(MAKECMDGOALS)),)
ifneq ($(word 2,$(MAKECMDGOALS)),)
$(error Run one mutating action at a time)
endif
endif
endif

help:
	@$(PYTHON) scripts/lab.py --help

check:
	@$(LAB) check

test:
	@$(LAB) test

plan:
	@$(LAB) plan

deploy:
	@$(LAB) deploy --component "$(if $(SELECTED),$(SELECTED),all)" $(if $(filter 1,$(ENABLE_HEALTH_MODEL)),--enable-health-model,)

$(addprefix deploy-,$(COMPONENTS)):
	@$(LAB) deploy --component "$(@:deploy-%=%)" $(if $(filter 1,$(ENABLE_HEALTH_MODEL)),--enable-health-model,)

$(COMPONENTS):
	@:

what-if:
	@$(LAB) what-if --component "$(or $(COMPONENT),all)" $(if $(filter 1,$(ENABLE_HEALTH_MODEL)),--enable-health-model,)

images bootstrap render apps smoke reset:
	@$(LAB) $@

traffic:
	@$(LAB) traffic --count "$(or $(COUNT),30)" --interval "$(or $(INTERVAL),5)" --duration "$(or $(DURATION),0)"

health-check:
	@$(LAB) health-check --expected-state "$(or $(EXPECTED_STATE),Healthy)"

fault:
	@$(LAB) fault --service "$(or $(SERVICE),catalog)" --error-rate "$(or $(ERROR_RATE),0)" --latency-ms "$(or $(LATENCY_MS),0)"

destroy:
	@$(LAB) destroy --confirm "$(CONFIRM)"
