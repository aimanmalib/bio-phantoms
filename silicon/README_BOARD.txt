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

If the board does not answer
  The kit first probes the port: it waits, reads what the board sends, sends
  one empty line and `ver xous`, and keeps every byte. Each port it tries is
  printed as "port: class, N bytes received".
  - boot1: the Dabao is in its boot loader, not in the Xous console (this
    happens when PROG was held while plugging in, or the board is set to
    wait in the boot loader). The kit sends `boot`, as the official VS Code
    extension does, up to three times, and looks for the board again: its
    port may come back under another name. `boot` is the only boot loader
    command the kit ever sends; nothing is flashed or changed. With
    --no-boot it only reports. Still stuck: unplug and plug in the board
    without pressing PROG.
  - Two ports: the boot loader and the Xous console can show up as two
    different serial ports. When --port does not answer, the kit tries the
    other USB ports and says which one it used.
  - silent (0 bytes) or busy: close every other program on the port (a
    serial terminal, bio-loader, VS Code), unplug and plug in the board, and
    run again. A board running an image without the USB console stays silent.
  In every case, send the .txt file from results/: its "probe:" part shows
  exactly what came back.

Stuck-LED demo on the header pins (optional, about one minute)
  The C program from demo/stuck/ in three builds, loaded with the same
  console commands; nothing is flashed. You need one LED and a 330 ohm to
  1 kohm resistor in series (long LED leg to the signal pin), or a meter.
  Pin numbers are the physical pins of the official Dabao pinout:
  https://github.com/baochip/dabao/tree/f1957a9f21be79f1a6c26d6807d0411eed38d357/docs/pinout
  Run (after run.bat or run.sh has installed pyserial once):
       Windows        python pin_demo.py
       Linux, macOS   python3 pin_demo.py
  For each build it names the pin, says what the RTL simulation predicts,
  and asks what you saw (on, off or skip):
    stuck    PC0, pin 14, LED to GND pin 13   stays dark: the core stops
                                              before it drives the pin
    control  PC7, pin 9,  LED to GND pin 8    lights
    patched  PC0, pin 14, LED to GND pin 13   lights
  Your answers go in results/*-pins.json and .txt. --hold 10 waits ten
  seconds per build and asks nothing (for filming).

Second board for tests only (optional): xous/FLASH.md puts a developer image
with an app that runs the tests on all four BIO cores and FIFOs. It erases
the chip's factory secrets; read the warning there first.

Licence: Apache-2.0. The upload chunk format follows baochip bio-loader.
