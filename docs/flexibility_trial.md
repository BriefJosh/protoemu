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

       python3 -c "import hashlib,sys; print(int(hashlib.sha256(sys.argv[1].encode()).hexdigest(),16)%6)" $(git rev-parse 'rtl-freeze^{commit}')

   *Corrected after the draw:* the command first said `git rev-parse rtl-freeze`, which gives the hash of the tag and not
   of the commit. The rule above it was clear, and it was followed before either number was computed.

4. **There is one draw.** The result stands, however hard the protocol is.
5. **The pass criteria come first.** They are taken from the protocol's specification and committed before any firmware is
   written.
6. **The time limit is one day.** What does not work by then is reported as not working.

## The draw
26 December 2026, 12:10 (UTC+7). Commit `eab456f96c12c34b283da36d7ee6812984aca00f` gives **2: PS/2, as a keyboard.** The day ends on
27 December at 12:10.

## Pass criteria, committed before the firmware
From the IBM Personal System/2 Hardware Interface Technical Reference, Common Interfaces, October 1990: the chapters
"Keyboard and Auxiliary Device Controller" (pages 13 to 15) and "Keyboards (101- and 102-Key)" (pages 19 to 39). The
computer is a Python model written from these pages. It checks the timing of every edge.

The trial passes if **all** of these hold in simulation:

1. **Sending.** Frames of 11 bits: start bit 0, eight data bits with the lowest first, odd parity, stop bit 1. The clock
   is low for 30 to 50 us and high for 30 to 50 us. Data changes at least 5 us after a rising clock edge, and 5 to 25 us
   before a falling one. The clock has been high for 50 us before a frame starts. All 256 byte values arrive.
2. **Receiving.** After a request to send, the keyboard clocks in a byte within 10 ms, and acknowledges it with the line
   control bit. It samples 5 to 25 us after the rising clock edge: the computer's data is wrong outside that window. All
   256 byte values are received.
3. **Open drain.** Neither line is ever driven high.
4. **Commands.** All 19 commands `ED` to `FF`, and invalid codes, get the answers in the manual within 20 ms, and the
   second identification byte follows within 500 us. `FF` is followed by the self-test code `AA` after 300 to 500 ms. A
   command in place of an option byte replaces the first command.
5. **Errors.** Wrong parity, or a missing stop bit, gets `FE` and has no other effect. `FE` from the computer repeats the
   last byte.
6. **Interruptions.** 500 at random moments. The computer pulls the clock low during the first ten clock cycles of a
   frame, then releases it or sends a command. An interrupted scan code is sent again in full, and nothing is lost or
   doubled. An interrupted answer is dropped if a new command follows.
7. **Buffer.** Sixteen codes are kept while the computer holds the clock low. A code that does not fit is replaced by
   `00`.
8. **A second opinion.** sigrok's PS/2 decoder reads what the keyboard sends.
9. **Size.** One core and at most 512 words, with the frozen hardware and assembler.

**Decided beforehand:**

- The program sends scan codes that the host gives it. It has no key matrix, and does not repeat a held key by itself.
  The repeat rate, the lights and the scan-code set are stored and reported to the host.
- Some descriptions say that a keyboard repeats a whole key sequence after an interruption. The manual says nothing like
  that, so only the interrupted byte is repeated.
- The computer does not interrupt between the tenth clock pulse and the eleventh. The manual says that it must then
  receive the byte.
