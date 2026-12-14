# Design decisions

Each design decision in this repository is recorded in its own file in `decisions/`; this table lists them in order.

| No. | Decision | Status | Date |
|---|---|---|---|
| [0001](decisions/0001-scope-language-license.md) | Scope, language and license | accepted | 2026-11-13 |
| [0002](decisions/0002-specification-reading.md) | How the specification reads the documents | accepted | 2026-11-13 |
| [0003](decisions/0003-specification-mirror.md) | SystemVerilog mirror of the specification | accepted | 2026-11-13 |
| [0004](decisions/0004-sweep-driver.md) | Sweep driver and verdict | accepted | 2026-11-13 |
| [0005](decisions/0005-space-b-contexts.md) | Contexts for the 32-bit space | accepted | 2026-11-14 |
| [0006](decisions/0006-explaining-mismatches.md) | Explaining the sweep mismatches | accepted | 2026-11-14 |
| [0007](decisions/0007-upstream-tool-patches.md) | Patches to the upstream errata tools | accepted | 2026-11-14 |
| [0008](decisions/0008-formal-find.md) | Bounded formal check: DUT-F, checker and the `find` task | accepted | 2026-11-15 |
| [0009](decisions/0009-formal-clean-crosscheck.md) | Formal `clean` task and the two-way check with the sweep map | accepted | 2026-11-15 |
| [0010](decisions/0010-upstream-scan.md) | Upstream scan (M5) | accepted | 2026-11-15 |
| [0011](decisions/0011-silicon-expectations.md) | Board test programs and their RTL expectations | accepted | 2026-11-15 |
| [0012](decisions/0012-board-replay.md) | Board replay script and its fake console | accepted | 2026-11-15 |
| [0013](decisions/0013-hit-contexts.md) | Wider contexts for the hit words, and H4 | accepted | 2026-11-15 |
| [0014](decisions/0014-sweep-retention.md) | Retention in the sweep work directory | accepted | 2026-11-15 |
| [0015](decisions/0015-demo-video.md) | Demo video and README GIF from terminal recordings | accepted | 2026-11-16 |
| [0016](decisions/0016-submission-text.md) | Submission text | accepted, amended by 0038 | 2026-11-16 |
| [0017](decisions/0017-history-scan.md) | History scan before the repository is public | accepted | 2026-12-05 |
| [0018](decisions/0018-judge-facing-readme.md) | Judge-facing README header | accepted, amended by 0038 | 2026-12-07 |
| [0019](decisions/0019-xous-self-test-app.md) | A Xous app for every BIO core and FIFO | accepted | 2026-12-08 |
| [0020](decisions/0020-xous-board-image.md) | Board build of the Xous app: developer image, kernel TRNG seed, software digest | accepted | 2026-12-08 |
| [0021](decisions/0021-second-block-event-register.md) | Second block: the BIO event register | accepted | 2026-12-08 |
| [0022](decisions/0022-event-register-sweep.md) | Event register sweep: lined-up writes, a verdict per cycle, the dropped-write class | accepted | 2026-12-08 |
| [0023](decisions/0023-event-register-split-var.md) | Event register writes in the Verilator models: measure the split_var artifact, keep the old results | accepted | 2026-12-08 |
| [0024](decisions/0024-public-ci.md) | Public CI on GitHub Actions | accepted | 2026-12-08 |
| [0025](decisions/0025-hackathon-scan.md) | Scan the BIO programs of other public entries as data | accepted | 2026-12-08 |
| [0026](decisions/0026-narrated-video.md) | A narrated video built from the repository's numbers | accepted | 2026-12-08 |
| [0027](decisions/0027-xous-event-cases.md) | Event register cases in the Xous app | accepted | 2026-12-08 |
| [0028](decisions/0028-demo-fetches-sources.md) | `make demo` fetches the pinned sources itself | accepted | 2026-12-10 |
| [0029](decisions/0029-reproducible-builds.md) | Same bytes from clean builds on two machines | accepted | 2026-12-10 |
| [0030](decisions/0030-browser-checker.md) | A static checker in the browser | accepted | 2026-12-11 |
| [0031](decisions/0031-xous-app-without-a-board.md) | Running the Xous app without a board | accepted | 2026-12-11 |
| [0032](decisions/0032-third-block-fifos.md) | Third block: the FIFOs between the host and the cores | accepted | 2026-12-11 |
| [0033](decisions/0033-demo-in-ci.md) | The C demo in the public CI | accepted | 2026-12-11 |
| [0034](decisions/0034-video-opens-on-a-real-run.md) | The narrated video opens on a real run of make demo | accepted | 2026-12-12 |
| [0035](decisions/0035-four-more-recorded-scenes.md) | Four more scenes of the narrated video show real recordings | accepted | 2026-12-12 |
| [0036](decisions/0036-simulating-the-public-key-engine.md) | Simulating the public-key engine | accepted, amended by 0044 | 2026-12-12 |
| [0037](decisions/0037-public-key-engine-table.md) | The public-key engine table and its modular operations | accepted, amended by 0042 and 0044 | 2026-12-12 |
| [0038](decisions/0038-required-ai-answer.md) | The form's required AI answer | accepted | 2026-12-12 |
| [0039](decisions/0039-simulating-the-keccak-core.md) | Simulating the Keccak core of the hash engine | accepted | 2026-12-12 |
| [0040](decisions/0040-hash-engine-table.md) | The hash engine table and the larger state run | accepted | 2026-12-12 |
| [0041](decisions/0041-pages-manual-run-and-preview.md) | A manual Pages run and a link preview for the checker | accepted | 2026-12-12 |
| [0042](decisions/0042-modular-product-needs-h.md) | The modular product needs H, and the harness supplies its start value | accepted, amended by 0044 | 2026-12-12 |
| [0043](decisions/0043-board-console-line-ending.md) | The board kit ends commands with CR and says what a silent board sent | accepted | 2026-12-12 |
| [0044](decisions/0044-pke-stall-clock-setup.md) | PKE stall: clock setup, not a chip–RTL difference | accepted | 2026-12-12 |
| [0045](decisions/0045-bio-boards.md) | Other teams' BIO board records, set against the RTL maps | accepted | 2026-12-14 |

A new decision adds a file in `decisions/` and a row here.
