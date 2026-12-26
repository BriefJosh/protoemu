# Flexibility trial

Can the chip run a protocol it was not designed for? UART, SPI and I2C shaped the instruction set, so they cannot answer
that. This trial takes a protocol at random, after the hardware is frozen.

## Rules, committed before the draw
1. **The hardware is frozen.** `src/` and `tools/asm.py` do not change, whatever the draw gives.
2. **The list** is from the design of 25 December 2026, when no protocol on it had been tried on this chip. The roles and
   the order were fixed with these rules.

   | Number | Protocol | What must work |
   |---|---|---|
   | 0 | 1-Wire | A device that a controller can find and read |
   | 1 | WS2812 | A controller that sets a chain of LEDs |
   | 2 | PS/2 | A keyboard that a computer can read and send commands to |
   | 3 | JTAG | A controller that reads a device's ID and shifts data |
   | 4 | SWD | A host that reads a debug port's ID, and reads and writes registers |
   | 5 | DMX512 | A transmitter and a receiver |

3. **The draw:** the SHA-256 of the full hash of the commit that adds this page (40 lower-case hexadecimal characters,
   no line end), read as a number, modulo 6. That commit is tagged `rtl-freeze`. To repeat it:

       python3 -c "import hashlib,sys; print(int(hashlib.sha256(sys.argv[1].encode()).hexdigest(),16)%6)" $(git rev-parse rtl-freeze)

4. **There is one draw.** The result stands, however hard the protocol is.
5. **The pass criteria come first.** They are taken from the protocol's specification and committed before any firmware is
   written.
6. **The time limit is one day.** What does not work by then is reported as not working.
