# bio-phantoms. Targets:
#   make check   unit tests + documentation lint (fast; run before every commit)
#   make repro        replay every known phantom-register case in the pinned bio-sim
#                     image and rewrite repro/RESULTS.md (fails on any difference)
#   make repro-quick  the quick subset of those cases (part of `make check`)
#   make demo         build demo/stuck/main.c with the unchanged upstream toolchain,
#                     simulate it and rewrite demo/stuck/RESULTS.md (needs make fetch)
#   make issue-draft  fill the upstream issue draft (build/issue-draft.md) from the
#                     replay cases, the demo results and the fetched sources (needs make fetch)
#   make params       re-read the core parameters from the fetched RTL into
#                     spec/bio_params.json (needs make fetch)
#   make fetch        fetch the pinned upstream sources into build/upstream and check
#                     the RTL hashes (needs network)
#
# Local overrides (not tracked) go in config.local.mk, for example
#   IMAGE_BUILD = my-image-builder
-include config.local.mk

PYTHON      ?= python3
IMAGE_BUILD ?= docker build
BUILD_DIR   ?= build

.PHONY: check test lint repro repro-quick demo issue-draft params fetch

check: test lint repro-quick

test:
	$(PYTHON) -m unittest discover -s tests -q

lint:
	$(PYTHON) tools/lint_docs.py

repro:
	$(PYTHON) tools/repro.py

repro-quick:
	$(PYTHON) tools/repro.py --quick

demo:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/demo_stuck.py

issue-draft:
	$(PYTHON) tools/issue_draft.py

params:
	$(PYTHON) spec/read_params.py

fetch:
	bash tools/fetch-upstream.sh
