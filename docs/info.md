## How it works

Two identical 32-bit processors whose instructions read pins, drive pins and wait for exact clock counts. Protocols are
programs, so new ones can be loaded after the chip is made. Each core has its own 2 KB memory, and the two never slow
each other down. A host loads programs over SPI and exchanges data with each core through two four-word queues. The
cores share eight protocol pins. The host sets an owner for each pin, and can make it open-drain or connect the cores
to each other inside the chip. See [isa.md](isa.md) for the instruction set.

## How to test

Drive the clock at 50 MHz. Assemble a program with `tools/asm.py`, load it over the host SPI port with the frames in
`tools/hostproto.py`, and start the core. The comment at the top of each program describes its data format.

| Program in `firmware/` | Role | Protocol pins |
|---|---|---|
| `uart_tx.s` | Transmitter, 115200 baud, 8N1 | 0 TX |
| `uart_rx.s` | Receiver, 115200 baud, 8N1 | 1 RX |
| `spi_ctrl.s` | Controller, modes 0-3, 1 MHz | 0 CS, 1 MOSI, 2 MISO, 3 SCK |
| `spi_target.s` | Target, modes 0-3, up to 2 MHz | 0 CS, 1 MOSI, 2 MISO, 3 SCK |
| `i2c_ctrl.s` | Controller, 400 kHz, or 100 kHz with other constants | 2 SCL, 3 SDA |
| `i2c_target.s` | Target with 16 registers, address 0x42, up to 400 kHz | 2 SCL, 3 SDA |
| `ecg_ads1292r.s` | ECG sensor: ADS1292R subset, SPI mode 1, up to 1 MHz | 0 CS, 1 DIN, 2 DOUT, 3 SCLK, 4 DRDY |
| `ppg_max30102.s` | PPG sensor: MAX30102 subset, I2C address 0x57, up to 400 kHz | 2 SCL, 3 SDA, 4 INT |
| `ps2_keyboard.s` | PS/2 keyboard, 12.5 kHz | 2 clock, 3 data |
| `stopwatch.s` | Times an alarm after the other core's fault | `ui[3]` alarm |

See [sensors.md](sensors.md) for the sensor programs and their faults.

`asm.py -D NAME=VALUE` changes a program's constants, for example `-D CPOL=1`.

## External hardware

None for UART and SPI. I2C and PS/2 need pull-up resistors on their pins, set to open-drain. A real PS/2 port works at 5 V
and the chip's pins do not, so it also needs a level shifter.
