## How it works

A small 32-bit processor whose instructions read pins, drive pins and wait for exact clock counts. Protocols are
programs, so new ones can be loaded after the chip is made. A host loads programs over SPI and exchanges data
through two four-word queues. See [isa.md](isa.md) for the instruction set.

## How to test

Drive the clock at 50 MHz. Assemble `firmware/uart_tx.s` with `tools/asm.py`, load it over the host SPI port with the
frames in `tools/hostproto.py`, start core 0 and write bytes to its queue. They appear on `uio[0]` at 115200 baud, 8N1.

## External hardware

None for UART. I2C needs pull-up resistors on its two pins.
