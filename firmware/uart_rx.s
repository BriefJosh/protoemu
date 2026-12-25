; UART receiver, 8N1. Read bytes on pin 1 and push them to the host queue.
; A byte whose stop bit is low is reported with bit 8 set.
.equ RX, 1
.equ BIT, 50000000 / 115200

start:  WAIT  RX, high          ; line idle
        WAIT  RX, low           ; start bit
        TSET  BIT + BIT / 2     ; middle of the first data bit
        LDI   r2, 8
        LDI   r1, 0
bit:    WAITT
        IN    r1, RX, lsb
        TADD  BIT
        DJNZ  r2, bit
        SHR   r1, r1, 24
        LDI   r3, 0
        WAITT
        IN    r3, RX, msb       ; stop bit
        XOR   r3, r3, 1         ; 1 means framing error
        SHL   r3, r3, 8
        OR    r1, r1, r3
        PUSH  r1
        JMP   start
