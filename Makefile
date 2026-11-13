# bio-phantoms. Targets:
#   make check   unit tests + documentation lint (fast; run before every commit)
#   make repro   replay the known phantom-register cases in the official bio-sim image
#
# Local overrides (not tracked) go in config.local.mk, for example
#   IMAGE_BUILD = my-image-builder
-include config.local.mk

PYTHON      ?= python3
IMAGE_BUILD ?= docker build
BUILD_DIR   ?= build

.PHONY: check test lint repro

check: test lint

test:
	$(PYTHON) -m unittest discover -s tests -q

lint:
	$(PYTHON) tools/lint_docs.py

repro:
	@echo "make repro: not implemented yet (next step: tools/fetch-upstream.sh + case replay)" >&2
	@exit 2
