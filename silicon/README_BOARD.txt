bio-phantoms board replay kit - read me first (about two minutes)

What it does
  Runs 9 short BIO test programs on a stock Dabao through the console's own
  `bio` commands and compares what core 0 writes to FIFO0 with what the
  published RTL writes in simulation (expected.json). No firmware is built
  or flashed, no wires, no soldering. The board is left with `bio clear` at
  the end, also after an error or Ctrl-C.

You need
  - a Dabao with the official dabao-console firmware v0.10.2 or later
    (older consoles have no `bio rx`; the kit stops with exit 3 and changes
    nothing - update with the official firmware: https://baochip.com/dabao-intro/)
  - a USB cable, and Python 3.9 or later (pyserial is installed for your user
    when it is missing; nothing else)

Steps
  1. Plug in the Dabao. Close any program that holds its serial port
     (a terminal, bio-loader).
  2. Unpack this folder and run:
       Windows        double-click run.bat
       Linux, macOS   sh run.sh
     Use --port COM5 (or /dev/ttyACM0) when the board is not found by itself.
  3. Wait two to five minutes. Each line shows test, clock, verdict and the
     host time in ms. The last line is the score card, for example
     "18 of 18 readings match the RTL".
  4. Send back the .json and .txt files from the results folder (as files,
     not as screenshots). They hold every console line, the firmware version,
     your OS and Python version, and nothing else about your machine.

Reading the result
  match        the board read the same FIFO0 words as the RTL
  differs      the board read other words - a finding, not a fault; please
               send it as it is and do not change expected.json
  unread       the console did not log every read
  other-clock  the board set a different quantum frequency than the RTL run

Exit status: 0 all match, 1 finished with a difference, 2 no board or the
port went away, 3 firmware too old, 130 stopped with Ctrl-C.

Second board for tests only (optional): xous/FLASH.md puts a developer image
with an app that runs the tests on all four BIO cores and FIFOs. It erases
the chip's factory secrets; read the warning there first.

Licence: Apache-2.0. The upload chunk format follows baochip bio-loader.
