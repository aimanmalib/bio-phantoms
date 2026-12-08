---
name: Finding
about: The BIO RTL, the simulator or a board does something the documents do not lead you to expect
title: "Finding: "
labels: finding
---

<!-- Security problem (one core reaching another core's state, a way past the DMA address
filter, an access outside the documented range)? Do not open an issue: see SECURITY.md. -->

**Instruction word or program**

<!-- e.g. 0x00ff05b7 (lui x11,0xff0), or a link to the program -->

**Where it ran**

- [ ] RTL in the pinned bio-sim image (`make repro`)
- [ ] the sweep driver (`sweep/`)
- [ ] a Dabao board (attach the JSON file from `silicon/replay.py` or `silicon/xous/capture.py`)

**Command**

```
```

**What you expected, and what happened**

**Does `docs/ERRATA-MAP.md` or `docs/EVENTS-MAP.md` already cover it?**
