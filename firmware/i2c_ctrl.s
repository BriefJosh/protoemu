; I2C controller. Set both pins to open-drain first. Supports repeated START and clock stretching.
; Host word: bits 7-0 = byte, bit 8 = START first, bit 9 = STOP after, bit 10 = read, bit 11 = NACK the byte read.
; Each byte pushes nine bits: the byte on the bus, then the acknowledge bit (0 = acknowledged).
; A bus held low stops the program at a WAIT; the host can halt the core.
.equ LOW,  75                   ; 1.5 us low + 1 us high = 400 kHz at 50 MHz. Use 260 and 240 for 100 kHz.
.equ HIGH, 50
.equ SCL,  2
.equ SDA,  3

        PIN   SCL, release
        PIN   SDA, release
next:   PULL  r1
        AND   r6, r1, 0x100
        BR    r6, z, byte
        PIN   SDA, release      ; START, also after an unfinished transfer
        TSET  LOW
        WAITT
        PIN   SCL, release
        WAIT  SCL, high
        TSET  LOW
        WAITT
        PIN   SDA, low
        TSET  HIGH
        WAITT
        PIN   SCL, low
byte:   SHL   r2, r1, 24
        AND   r6, r1, 0x400
        BR    r6, nz, read
        LI    r3, 0x00800000    ; write: release SDA for the acknowledge bit
        OR    r2, r2, r3
        JMP   shift
read:   LI    r2, 0xFF000000    ; read: release SDA for eight bits, then send our acknowledge
        AND   r6, r1, 0x800
        SHL   r6, r6, 12
        OR    r2, r2, r6
shift:  LDI   r3, 0
        LDI   r4, 9
bit:    OUT   r2, SDA, msb
        TSET  LOW
        WAITT
        PIN   SCL, release
        WAIT  SCL, high         ; the target may stretch the clock here
        TSET  HIGH
        WAITT
        IN    r3, SDA, msb
        PIN   SCL, low
        DJNZ  r4, bit
        PUSH  r3
        AND   r6, r1, 0x200
        BR    r6, z, next
        PIN   SDA, low          ; STOP
        TSET  LOW
        WAITT
        PIN   SCL, release
        WAIT  SCL, high
        TSET  HIGH
        WAITT
        PIN   SDA, release
        TSET  LOW
        WAITT
        JMP   next
