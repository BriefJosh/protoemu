; I2C target with 16 byte registers. Set both pins to open-drain first.
; The first byte written selects a register. Further writes and all reads move on to the next register.
; It never stretches the clock. The host can read the registers, one per word, at the end of the program.
.equ ADDR, 0x42
.equ SCL,  2
.equ SDA,  3
.equ SCLB, 4
.equ SDAB, 8
.equ BOTH, 12

        LDI   r1, 0             ; selected register
idle:   PIN   SDA, release
        WAIT  SCL, high
        WAIT  SDA, high
        PINS  r5
        AND   r6, r5, BOTH
        XOR   r6, r6, BOTH
        BR    r6, nz, idle
        WCHG  r5, BOTH          ; from both high, SDA falling alone is a START
        AND   r6, r5, BOTH
        XOR   r6, r6, SCLB
        BR    r6, nz, idle
start:  WAIT  SCL, low
        JAL   r7, rx
        SHR   r6, r3, 1
        XOR   r6, r6, ADDR
        BR    r6, nz, idle      ; not for us
        PIN   SDA, low          ; acknowledge
        AND   r6, r3, 1
        WAIT  SCL, high
        WAIT  SCL, low
        BR    r6, nz, send
        PIN   SDA, release
        JAL   r7, rx
        AND   r1, r3, 15
        JMP   ack
store:  JAL   r7, rx
        ST    r3, [r1+regs]
        ADD   r1, r1, 1
        AND   r1, r1, 15
ack:    PIN   SDA, low
        WAIT  SCL, high
        WAIT  SCL, low
        PIN   SDA, release
        JMP   store

send:   LD    r2, [r1+regs]
        SHL   r2, r2, 24
        LDI   r4, 8
        ADD   r1, r1, 1
        AND   r1, r1, 15
tbit:   OUT   r2, SDA, msb
        WAIT  SCL, high
        WAIT  SCL, low
        DJNZ  r4, tbit
        PIN   SDA, release
        WAIT  SCL, high
        PINS  r5
        AND   r6, r5, SDAB
        WAIT  SCL, low
        BR    r6, z, send       ; acknowledged: the controller wants more
        JMP   idle

; Receive a byte in r3. Leaves for `start` or `idle` when a START or STOP arrives instead.
rx:     LDI   r3, 0
        LDI   r4, 8
rbit:   WAIT  SCL, high
        PINS  r5
        IN    r3, SDA, msb
        WCHG  r5, BOTH
        AND   r6, r5, SCLB
        BR    r6, nz, cond      ; SDA moved while SCL was high
        DJNZ  r4, rbit
        JR    r7
cond:   AND   r6, r5, SDAB
        BR    r6, z, start
        JMP   idle
regs:   .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
