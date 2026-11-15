# formal/

- `bio_spec.sv`, `bio_spec_pkg.sv`: SystemVerilog mirror of `spec/bio_spec.py` (`make spec-sv` cross-checks them).
- `Dockerfile`: Yosys, SymbiYosys and SMT solvers from one pinned OSS CAD Suite release (`config/formal.toml`).
- `checker.patch`: assertions, assumptions and covers added to a copy of the pinned `picorv32.v`. The patch adds
  lines only, all inside `` `ifdef FORMAL_BIO ``; `git diff` shows it. The RTL itself is fetched by `make fetch`
  and never copied into this repository.

`make formal-find` builds the design in `build/formal/`, runs two SymbiYosys tasks and writes
`results/formal-find.json`:

- `find`: one cover per phantom class (`config/formal.toml` [covers]); each reached cover gives the shortest
  instruction stream from reset, checked against `spec/bio_spec.py`.
- `raw`: A1-A3 asserted (a FIFO read, the quantum halt or the event wait only for an architectural access of
  that register); expected to fail, because the errata exist.

Scope: one core with every instruction stream and every FIFO, GPIO and event input free; bounded depth from
reset; the clock gate outside the core is not modelled. Design notes: `docs/decisions/0008-formal-find.md`.
