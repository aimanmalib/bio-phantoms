# Running the Xous app on a dedicated test board

The replay kit (`replay.py`) needs no firmware change and stays the way to test a stock Dabao. This page is
for a second board that you keep for tests: it puts a developer image with the `bio-phantoms-check` app on
it, and the app runs the board cases on all four BIO cores and all four FIFOs (see `README.md`).

## Read this first: use a test board only

The image is signed with the public developer key of the Baochip boot chain. Baochip's own documentation
(`README-baochip.md`, section "Security Model", in xous-core at the commit pinned in
`config/upstream.toml`) says that when the chip meets a developer image, all its initial secrets are
erased and a one-way counter marks it as a developer device. Going back to the stock firmware afterwards
does not undo that. Use a board that holds nothing you need, and do not use it for anything that relies on
the factory secrets.

## What you need

- A Dabao and a USB cable.
- The three files in `xous-image/` of the kit (`loader.uf2`, `xous.uf2`, `apps.uf2`). Check them against
  `xous-image/SHA256SUMS` (`sha256sum -c SHA256SUMS` on Linux and macOS,
  `certutil -hashfile apps.uf2 SHA256` on Windows).
- Python 3.9 or later with pyserial, to save the result (`python -m pip install --user pyserial`).

## Put the image on the board

These are the steps of `README-baochip.md` at the pinned commit:

1. Hold the `PROG` button (the one closest to the USB connector) while you plug the board into USB. A
   drive named `BAOCHIP` appears.
2. Copy `loader.uf2`, `xous.uf2` and `apps.uf2` to that drive. All three are needed the first time, so
   the loader, kernel and app are at the same revision. On Linux, run `sync` before the next step.
3. Press `PROG` again. The board runs the image.

## Run and save the result

After boot the app waits `start_delay_s` seconds (from `config/xous.toml`), runs the whole plan once,
and then prints the result file on the USB serial console every `print_every_s` seconds. From the kit
folder:

    python3 xous/capture.py                  # tries each serial port
    python3 xous/capture.py --port COM5      # or name the port

It saves one copy to `results/<time>-xous.json` and prints the score line ("N of M readings match the
RTL") and the event register line ("N merged, N one-writer, N outside"). Exit status 0 means every
reading matched and no event reading was outside what the specification permits; 1 means at least one
was, which is a finding: send the file as it is and do not change anything to make it match.

To record a video, film the board and the screen together for 60 to 90 seconds, from plugging the board
in until the score line appears.

## Go back to the stock firmware

Enter the drive the same way (hold `PROG` while plugging in) and copy the `.uf2` files of the Dabao
release from the release folder that `README-baochip.md` names (https://ci.betrusted.io/releases/latest/baochip/).
The stock console then answers `ver xous` again and the replay kit works as before. The developer
marking from the warning above stays.

## Build the image yourself

    silicon/xous/board/build-image.sh OUT_DIR

The script needs git, rustup and network access. It clones xous-core, checks out the commit pinned in
`config/upstream.toml`, adds the app to the tree's `apps-dabao/`, installs the Xous Rust toolchain that
matches your `rustc`, runs `cargo xtask dabao bio-phantoms-board --no-timestamp`, and copies the three
`.uf2` files with their `SHA256SUMS` and a `BUILD-INFO.txt` (commit and `rustc` version) to `OUT_DIR`.
