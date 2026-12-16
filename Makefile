# bio-phantoms. Targets:
#   make check   unit tests + documentation lint (fast; run before every commit)
#   make repro        replay every known phantom-register case in the pinned bio-sim
#                     image and rewrite repro/RESULTS.md (fails on any difference)
#   make repro-quick  the quick subset of those cases (part of `make check`)
#   make demo         build demo/stuck/main.c with the unchanged upstream toolchain,
#                     simulate it and rewrite demo/stuck/RESULTS.md (needs make fetch)
#   make board-demo   copy the three demo binaries into the board kit (silicon/demo/) and write
#                     demo.json: pins and probe point on the Dabao header (config/board_demo.toml;
#                     run make demo first); make board-demo-check (in make check) fails when stale;
#                     make board-demo-sim watches every claimed pin of each build in bio-sim
#   make reproducible  hash the demo binaries (and, with XOUS_IMAGE=DIR, the Xous board image)
#                     on this machine into build/reproducible/<host>.json (run make demo first);
#                     tools/reproducible.py compare puts records of several machines side by side
#                     and fails when a file has two hashes (results/reproducible.json, ADR 0029)
#   make live-demo    the terminal part of the 10-minute live demo (docs/LIVE-DEMO.md): the demo,
#                     its pins as text, make repro, the board kit, make events-check, with step
#                     times; exit 1 over the budget in config/live_demo.toml (needs make fetch)
#   make issue-draft  fill the upstream issue draft (build/issue-draft.md) from the
#                     replay cases, the demo results and the fetched sources (needs make fetch)
#   make social       redraw docs/media/social.png, the link preview card, from config/social.toml
#                     and config/logo.toml; make social-check (in make check) fails when stale
#   make figures      redraw docs/media/bitfield.svg and waveform.svg from demo/stuck/RESULTS.md
#                     and spec/bio_spec.py; make figures-check (in make check) fails when stale
#   make video-clip-record  record the terminal scenes of the narrated video under asciinema
#                     (video/assets/*.cast; run make demo once first; ADR 0034, ADR 0035)
#   make video-clip   render those casts to video/assets/*.mp4 (agg, ffmpeg)
#   make video-film   rewrite video/filem.json (times, cues, on-screen data) from config/video_film.toml,
#                     the voice timings in video/work/ and repository files; make test checks the data
#   make spec-sv      cross-check the SystemVerilog mirror formal/bio_spec.sv against
#                     spec/bio_spec.py on random words (Verilator in the bio-sim image)
#   make sweep-check  build the sweep driver (sweep/) and check that the known cases
#                     get their class from it (Verilator in the bio-sim image)
#   make events-sweep  sweep the BIO event register (the second block) in the RTL: spaces
#                     `one` and `two` of config/events.toml; rewrites results/events-*.csv.gz
#                     and results/events-classes.json (tools/events_sweep.py; resumes)
#   make events-map   rewrite docs/EVENTS-MAP.md from results/events-*.csv.gz (no simulation);
#                     make events-map-check (in make check) fails when it is stale
#   make split-check  ADR 0023: does an event register write survive the Verilator build? The
#                     pinned bio-sim harness and the first sweep driver, as built and with
#                     sweep/split.vlt; writes results/split-check.json (about 10 min)
#   make events-check  the known event-register cases through the driver, and
#                     results/events-classes.json against the committed csv files
#   make fifo-sweep   sweep the BIO FIFOs (the third block) in the RTL: spaces `one` and `two`
#                     of config/fifo.toml; rewrites results/fifo-*.csv.gz and
#                     results/fifo-classes.json (tools/fifo_sweep.py; resumes)
#   make fifo-map     rewrite docs/FIFO-MAP.md from results/fifo-*.csv.gz (no simulation);
#                     make fifo-map-check (in make check) fails when it is stale
#   make fifo-check   the known FIFO cases through the driver, and results/fifo-classes.json
#                     against the committed csv files
#   make pke-spike    run the public-key engine of the crypto block in the RTL (config/pke.toml,
#                     ADR 0036): fetch, build and run in the pinned bio-sim image; rewrites
#                     results/pke-spike.json and fails on a wrong answer
#   make bio-boards   rewrite docs/BIO-BOARDS.md (other teams' BIO board records against the
#                     RTL maps) from config/bio_boards.toml; make bio-boards-check is in make check
#   make pke-map      rewrite docs/PKE-STALL.md (their boards against the RTL) from
#                     results/pke-spike.json; make pke-check (in make check) fails on a
#                     wrong answer or a stale file (ADR 0037; no simulation)
#   make hash-spike   run the Keccak core of the hash engine in the RTL against
#                     spec/hash_spec.py (config/hash.toml, ADR 0039) in the pinned bio-sim
#                     image; rewrites results/hash-spike.json and fails on any lane that differs
#   make hash-map     rewrite docs/HASH-MAP.md (their boards against the RTL) from
#                     results/hash-spike.json; make hash-check (in make check) fails on a
#                     state that differs from spec/hash_spec.py or a stale map (ADR 0040)
#   make sweep-tidy   list the old driver builds and finished raw sweep files that
#                     `tools/sweep.py tidy --apply` would remove or compress (ADR 0014)
#   make errata-map   explain the sweep mismatches (tools/explain.py) and regenerate
#                     results/classes.json and docs/ERRATA-MAP.md from results/
#   make errata-map-check  exit 1 when those two files differ from a fresh run
#   make upstream-test     apply upstream/patches to a copy of bio-sim sw/ (fetched when
#                          missing) and run its tests, old and new
#   make check-against-sweep  M4: the patched post-link check against every sweep word;
#                          rewrites results/checker.json (fails on a false negative)
#   make check-against-sweep-check  the same, exit 1 when results/checker.json is stale
#   make upstream-scan  M5: the patched post-link check over every bio_code! program in
#                     the pinned sources; rewrites results/upstream-scan.json and
#                     docs/UPSTREAM-SCAN.md (toolchain image of make demo; network
#                     only to add *.rs to the xous-core sparse checkout)
#   make upstream-scan-check  the same, exit 1 when those two files are stale
#   make hackathon-scan  S1: the official and the patched check over the BIO programs of other
#                     public entries at pinned commits (config/hackathon_scan.toml); their code is
#                     read and assembled with our toolchain, never built or run; rewrites
#                     results/hackathon-scan.json and docs/HACKATHON-SCAN.md (network for the clones)
#   make hackathon-scan-check  (in make check) the checks and the page again from the tracked
#                     result only, exit 1 when docs/HACKATHON-SCAN.md is stale
#   make formal-find  bounded formal check of the core (formal/): one cover per phantom
#                     class, witnesses to results/formal-find.json (image from
#                     formal/Dockerfile; needs make fetch)
#   make crosscheck   the formal check against the sweep map both ways: `clean` (A1-A3
#                     outside the errata predicate from results/classes.json hold to
#                     depth N) and one cover per predicate clause; writes
#                     results/formal-clean.json (image as formal-find)
#   make silicon      build silicon/bins/ from config/silicon.toml and run each program
#                     in the bio-sim image as the console sets up core 0; rewrites
#                     silicon/expected.json (the board expectations come from the RTL)
#   make silicon-check  the same, exit 1 when silicon/bins/ or expected.json is stale
#   make contexts     run the words that hit in wider contexts (dividers, an instruction
#                     before W, core 3) and trace the quantum halts (H4); rewrites
#                     results/contexts.*, results/h4*.* and docs/CONTEXTS.md
#   make contexts-check  exit 1 when those json files or docs/CONTEXTS.md do not follow
#                     from the committed csv files (no simulation)
#   make kit          build the two board kit zips (English, and with the Malay
#                     launcher and guides) from the committed silicon/ at HEAD into
#                     build/kit (tools/kit_zip.py, config/kit.toml)
#   make xous-plan    write silicon/xous/plan.txt, the Xous self-test app's run plan
#                     (tools/xous_plan.py, config/xous.toml); make xous-plan-check (in
#                     make check) fails when stale
#   make xous-test    cargo test of the app's host build (silicon/xous/; needs cargo)
#   make xous-emu     run the app as a Xous process under the pinned xous-core kernel in
#                     hosted mode (silicon/xous/hosted/run-hosted.sh; needs git, cargo and
#                     network; about 2 minutes) and write results/xous-emu.json; stand-in
#                     BIO block, no chip (ADR 0031). make xous-emu-check (in make check)
#                     checks the committed file
#   make video-record  run the commands of each terminal scene of config/video_film.toml under
#                     asciinema; rewrites docs/media/casts/ (needs make fetch and the demo
#                     and formal images; about 6 minutes)
#   make video        render docs/media/demo.mp4 from the casts (agg, ffmpeg; captions
#                     and text cards from config/video_film.toml) and check its limits
#   make gif          render the README GIF docs/media/demo.gif from one cast
#   make spec-sv-gen  regenerate formal/bio_spec_pkg.sv after spec/ changes
#   make params       re-read the core parameters from the fetched RTL into
#                     spec/bio_params.json (needs make fetch)
#   make upstream-head  compare the pins with the current upstream heads: changed files
#                     under the watched paths, RTL moved or not, image tag digest (needs network)
#   make fetch        fetch the pinned upstream sources into build/upstream and check
#                     the RTL hashes (needs network)
#
# Local overrides (not tracked) go in config.local.mk, for example
#   IMAGE_BUILD = my-image-builder
-include config.local.mk

PYTHON      ?= python3
IMAGE_BUILD ?= docker build
BUILD_DIR   ?= build

.PHONY: check test lint repro repro-quick sweep-check sweep-tidy errata-map errata-map-check upstream-test check-against-sweep check-against-sweep-check legal-split upstream-scan upstream-scan-check silicon silicon-check contexts contexts-check spec-sv spec-sv-gen formal-find crosscheck demo issue-draft params fetch video-record video gif upstream-head history-scan logo logo-check social social-check figures figures-check video-film video-clip-record video-clip kit xous-plan xous-plan-check xous-test xous-emu xous-emu-check events-sweep events-check events-map events-map-check split-check live-demo board-demo board-demo-check board-demo-sim web web-check web-assets web-serve web-shot fifo-sweep fifo-check fifo-map fifo-map-check bio-boards bio-boards-check pke-spike pke-map pke-check hash-spike hash-map hash-check reproducible

check: test lint spec-sv sweep-check repro-quick upstream-test check-against-sweep-check silicon-check contexts-check logo-check social-check figures-check xous-plan-check events-check events-map-check hackathon-scan-check board-demo-check web-check xous-emu-check fifo-check fifo-map-check pke-check hash-check bio-boards-check

test:
	$(PYTHON) -m unittest discover -s tests -q

lint:
	$(PYTHON) tools/lint_docs.py

kit:
	$(PYTHON) tools/kit_zip.py --out-dir $(BUILD_DIR)/kit $(if $(XOUS_IMAGE),--image-dir $(XOUS_IMAGE))

logo:
	$(PYTHON) tools/logo.py

logo-check:
	$(PYTHON) tools/logo.py --check

social:
	$(PYTHON) tools/social_card.py

social-check:
	$(PYTHON) tools/social_card.py --check

figures:
	$(PYTHON) tools/figures.py

figures-check:
	$(PYTHON) tools/figures.py --check

video-film:
	$(PYTHON) tools/video_film.py --write

xous-plan:
	$(PYTHON) tools/xous_plan.py

xous-plan-check:
	$(PYTHON) tools/xous_plan.py --check

xous-test:
	cd silicon/xous && cargo test --offline --locked

XOUS_EMU_OUT ?= build/xous-emu
xous-emu:
	silicon/xous/hosted/run-hosted.sh $(XOUS_EMU_OUT)
	$(PYTHON) tools/xous_emu.py record --log $(XOUS_EMU_OUT)/hosted-run.txt --info $(XOUS_EMU_OUT)/BUILD-INFO.txt

xous-emu-check:
	$(PYTHON) tools/xous_emu.py check

repro:
	$(PYTHON) tools/repro.py

repro-quick:
	$(PYTHON) tools/repro.py --quick

spec-sv:
	$(PYTHON) tools/spec_sv.py crosscheck

sweep-check:
	$(PYTHON) tools/sweep.py check

events-sweep:
	$(PYTHON) tools/events_sweep.py run one
	$(PYTHON) tools/events_sweep.py run two

events-map:
	$(PYTHON) tools/events_map.py

events-map-check:
	$(PYTHON) tools/events_map.py --check

split-check:
	$(PYTHON) tools/split_check.py all

events-check:
	$(PYTHON) tools/events_sweep.py check
	$(PYTHON) tools/events_sweep.py classes --check

fifo-sweep:
	$(PYTHON) tools/fifo_sweep.py run one
	$(PYTHON) tools/fifo_sweep.py run two

fifo-check:
	$(PYTHON) tools/fifo_sweep.py check
	$(PYTHON) tools/fifo_sweep.py classes --check

fifo-map:
	$(PYTHON) tools/fifo_map.py

fifo-map-check:
	$(PYTHON) tools/fifo_map.py --check

pke-spike:
	$(PYTHON) tools/pke_spike.py run

bio-boards:
	$(PYTHON) tools/bio_boards.py

bio-boards-check:
	$(PYTHON) tools/bio_boards.py --check

pke-map:
	$(PYTHON) tools/pke_map.py

pke-check:
	$(PYTHON) tools/pke_map.py --check

hash-spike:
	$(PYTHON) tools/hash_spike.py run

hash-map:
	$(PYTHON) tools/hash_map.py

hash-check:
	$(PYTHON) tools/hash_map.py --check

sweep-tidy:
	$(PYTHON) tools/sweep.py tidy

silicon:
	$(PYTHON) silicon/gen.py

silicon-check:
	$(PYTHON) silicon/gen.py --check

board-demo:
	$(PYTHON) tools/board_demo.py

board-demo-check:
	$(PYTHON) tools/board_demo.py --check

board-demo-sim:
	$(PYTHON) tools/board_demo.py --sim

reproducible:
	$(PYTHON) tools/reproducible.py record --label $(or $(LABEL),$(shell uname -n)) $(if $(XOUS_IMAGE),--image-dir $(XOUS_IMAGE))

contexts:
	$(PYTHON) tools/contexts.py run
	$(PYTHON) tools/contexts.py h4

contexts-check:
	$(PYTHON) tools/contexts.py check

errata-map:
	$(PYTHON) tools/errata_map.py

errata-map-check:
	$(PYTHON) tools/errata_map.py --check

# Browser checker tables (web/tables.js, ADR 0030); tests/test_web_parity.py compares it with the Python reference.
web:
	$(PYTHON) tools/web_tables.py

web-check:
	$(PYTHON) tools/web_tables.py --check

# The icon and the link preview card the page's <head> names (ADR 0041), copied from
# docs/media/ so each image has one source; the Pages job runs this before upload.
WEB_ASSETS := docs/media/logo.svg=favicon.svg docs/media/social.png=social.png
web-assets:
	@$(foreach a,$(WEB_ASSETS),cp $(word 1,$(subst =, ,$(a))) web/$(word 2,$(subst =, ,$(a))) &&) true

# The checker page (web/index.html) on a local port; the page needs http, not file://.
web-serve: web-assets
	$(PYTHON) -m http.server --bind 127.0.0.1 --directory web 8000

# Screenshots and layout checks of the page in WebKit and Chromium (needs Playwright).
web-shot: web-assets
	$(PYTHON) tools/web_shot.py --web web --out build/web-shot

upstream-test:
	$(PYTHON) upstream/run_tests.py

check-against-sweep:
	$(PYTHON) upstream/check_against_sweep.py

check-against-sweep-check:
	$(PYTHON) upstream/check_against_sweep.py --check

legal-split:
	$(PYTHON) tools/legal_split.py

upstream-scan:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/upstream_scan.py

upstream-scan-check:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/upstream_scan.py --check

hackathon-scan:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/hackathon_scan.py --scan

hackathon-scan-check:
	$(PYTHON) tools/hackathon_scan.py --check

formal-find:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/formal.py

crosscheck:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/formal.py --task crosscheck

spec-sv-gen:
	$(PYTHON) tools/spec_sv.py gen

video-record:
	$(PYTHON) tools/video.py record

video-clip-record: fetch
	$(PYTHON) tools/video.py --config config/video_clip.toml record

video-clip:
	$(PYTHON) tools/video.py --config config/video_clip.toml clip

video:
	$(PYTHON) tools/video.py render

gif:
	$(PYTHON) tools/video.py gif

demo: fetch
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/demo_stuck.py

live-demo:
	IMAGE_BUILD='$(IMAGE_BUILD)' $(PYTHON) tools/live_demo.py $(if $(PAUSE),--pause)

issue-draft:
	$(PYTHON) tools/issue_draft.py

params:
	$(PYTHON) spec/read_params.py

upstream-head:
	$(PYTHON) tools/upstream_head.py

history-scan:
	$(PYTHON) tools/history_scan.py

fetch:
	bash tools/fetch-upstream.sh
