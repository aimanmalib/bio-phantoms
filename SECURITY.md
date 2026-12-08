# Security policy

bio-phantoms is a verification project: it runs the published Baochip BIO RTL in a simulator
and maps what the cores do with unusual instruction words. Some findings of that kind can be
security problems in the chip or in its software.

## Reporting a problem

Please do not open a public issue for a suspected security problem. Report it privately:

1. On this repository, open the **Security** tab and choose **Report a vulnerability**. Include
   the instruction word or program, the command you ran and what you observed.
2. If that form is not shown, open an issue that says only "Security report: please open a
   private channel", without any details, and the maintainer will reply with one.

You should get a first reply within seven days.

## Problems in upstream projects

If the problem is in the Baochip chip or RTL, in bio-sim or in Xous rather than in this
repository, report it to that project through its own security policy (the `SECURITY` file or
the Security tab of [baochip/baochip-1x](https://github.com/baochip/baochip-1x),
[baochip/bio-sim](https://github.com/baochip/bio-sim) or
[betrusted-io/xous-core](https://github.com/betrusted-io/xous-core)). You are welcome to tell
us as well, privately, so that the map in this repository does not publish details early.

## What counts

- A BIO core reaching state that belongs to another core or to the host.
- A way past the BDMA address filter (`filter_base` / `filter_bounds`).
- A register or memory access outside its documented range.
- A flaw in the tools of this repository that hides a case from the check it reports on.

The phantom register accesses in `docs/ERRATA-MAP.md` are side effects inside one core's
register file, and the event register behaviour in `docs/EVENTS-MAP.md` is lost or kept bits in
a shared status register; both are correctness errata. The method does not test isolation
between cores or the host (see the limits in [the method](docs/METHOD.md)), so a report in
that area is new ground and welcome.
