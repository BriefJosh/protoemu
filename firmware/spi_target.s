; SPI target, MSB first. CPOL does not matter: the program counts clock edges from the moment CS falls.
; Sends bytes from the host queue (zero when it is empty) and pushes every complete byte received.
; A byte taken from the queue but not started when CS rises is kept for the next frame.
; CS must be low for 0.5 us before the first clock edge.
.equ CPHA, 0
.equ CS,   0
.equ MOSI, 1
.equ MISO, 2
.equ SCK,  3
.equ CSB,  1
.equ EDGE, 9                    ; watch SCK and CS

        LDI   r0, 0             ; next byte to send
        LDI   r4, 8             ; bits left in the current byte
start:  PIN   MISO, release
        WAIT  CS, high
        XOR   r6, r4, 8
        BR    r6, z, idle       ; r0 was not started, so keep it
        LDI   r0, 0
idle:   PINS  r5
        AND   r6, r5, CSB
        BR    r6, z, begin
        BR    r0, nz, idle
        PULL  r0, nb
        JMP   idle
begin:  SHL   r2, r0, 24
        LDI   r4, 8
        LDI   r1, CPHA
        BR    r1, nz, lead1

        OUT   r2, MISO, msb     ; CPHA 0: the first bit goes out with CS
lead0:  WCHG  r5, EDGE
        IN    r3, MOSI, msb
        AND   r6, r5, CSB
        BR    r6, nz, start
        DJNZ  r4, trail0
        AND   r3, r3, 0xFF
        PUSH  r3, nb
        LDI   r0, 0
        PULL  r0, nb
        SHL   r2, r0, 24
        LDI   r4, 8
trail0: WCHG  r5, EDGE
        OUT   r2, MISO, msb
        AND   r6, r5, CSB
        BR    r6, z, lead0
        JMP   start

lead1:  WCHG  r5, EDGE          ; CPHA 1
        OUT   r2, MISO, msb
        AND   r6, r5, CSB
        BR    r6, nz, start
        WCHG  r5, EDGE
        IN    r3, MOSI, msb
        AND   r6, r5, CSB
        BR    r6, nz, start
        DJNZ  r4, lead1
        AND   r3, r3, 0xFF
        PUSH  r3, nb
        LDI   r0, 0
        PULL  r0, nb
        SHL   r2, r0, 24
        LDI   r4, 8
        JMP   lead1
