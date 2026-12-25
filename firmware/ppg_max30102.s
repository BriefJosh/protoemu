; PPG sensor: a subset of the MAX30102 (Maxim 19-7740 rev 1) as an I2C target at address 0x57, up to 400 kHz.
; 100 samples per second, each two 18-bit readings (red, infrared). Set all three pins to open-drain first.
; Works: the 32-sample FIFO with its pointers and overflow counter, modes 2, 3 and 7, shutdown, reset, part ID, and the
; new-sample interrupt. Other registers can be written and read back, but do not change the signal or the rate.
; A sample that falls due during a transfer is added when the transfer ends. The clock is never stretched.
;
; Host word: type << 28 | length << 16 | delay, counted in samples. Length 0 means until the next word. 0 = no fault.
; Types: 1 sensor detached (near zero), 2 samples dropped, 3 reading frozen, 4 SCL held low.
; The flag to the other core rises when the first faulty sample is added (or should have been).
.equ PERIOD, 500000             ; 10 ms
.equ SCL,  2
.equ SDA,  3
.equ INT,  4
.equ ADDR, 0x57
.equ SCLB, 4
.equ SDAB, 8
.equ BOTH, 12

; r1 selected register   r5 last pin levels   r7 what to do at the next deadline, or return address of rx
        LDI   r1, 0
        TSET  PERIOD/16
idle:   PIN   SDA, release
        LDI   r6, 0
        LD    r7, [r6+due]
        PINS  r5
look:   AND   r4, r5, BOTH
        WCHG  r5, BOTH, to
        BC    1, tick
        XOR   r4, r4, BOTH
        BR    r4, nz, look
        ; From both high, any change is a START. More may have happened during a tick, so its details do not count.
start:  WAIT  SCL, low
        JAL   r7, rx
        SHR   r6, r3, 1
        XOR   r6, r6, ADDR
        BR    r6, nz, idle
        PIN   SDA, low          ; acknowledge
        AND   r6, r3, 1
        WAIT  SCL, high
        WAIT  SCL, low
        BR    r6, nz, read
        PIN   SDA, release
        JAL   r7, rx
        ADD   r1, r3, 0
        PIN   SDA, low
ack:    WAIT  SCL, high
        WAIT  SCL, low
        PIN   SDA, release
        JAL   r7, rx
        PIN   SDA, low
        SUB   r6, r1, 0x22      ; write a register
        BR    r6, nn, skip
        XOR   r6, r1, 7
        BR    r6, z, ack        ; FIFO data: the address stays
        XOR   r6, r1, 9
        BR    r6, nz, keep
        AND   r6, r3, 0x40
        BR    r6, nz, reset
keep:   AND   r6, r1, 0xFD
        XOR   r6, r6, 4
        BR    r6, z, ptrs
        ST    r3, [r1+regs]
skip:   ADD   r1, r1, 1
        JMP   ack
ptrs:   AND   r3, r3, 31        ; a pointer was written: work out the number of unread samples again
        ST    r3, [r1+regs]
        LDI   r6, 0
        LD    r3, [r6+regs+4]
        LD    r6, [r6+regs+6]
        SUB   r3, r3, r6
        AND   r3, r3, 31
        LDI   r6, 0
        ST    r3, [r6+unread]
        JMP   skip
reset:  LDI   r3, 0
        LDI   r6, 0x12
wipe:   ST    r3, [r6+regs]
        DJNZ  r6, wipe
        ST    r3, [r6+regs]
        ST    r3, [r6+unread]
        PIN   INT, release
        JMP   skip

read:   LDI   r0, 0             ; r0 bits to send, r3 which reading of the sample comes next (2 = none)
        LDI   r3, 0
byte:   XOR   r6, r1, 7
        BR    r6, nz, plain
        SHL   r6, r0, 1
        BR    r6, nz, send      ; more bytes of this reading
        BR    r3, nz, infra
        LD    r6, [r3+regs+6]
        LD    r0, [r6+ring]
        SHR   r0, r0, 16
        SHL   r0, r0, 10
        LD    r3, [r3+regs+9]   ; heart-rate mode (2) has the red reading only
        AND   r3, r3, 7
        XOR   r3, r3, 2
        BR    r3, z, red
        LDI   r3, 1
        JMP   mark
red:    LDI   r3, 2
        JMP   mark
infra:  LDI   r6, 0
        LD    r6, [r6+regs+6]
        LD    r0, [r6+ring]
        SHL   r0, r0, 16
        SHR   r0, r0, 6
        LDI   r3, 2
mark:   OR    r0, r0, 0x80
send:   LDI   r4, 8
bit:    OUT   r0, SDA, msb
        WAIT  SCL, high
        WAIT  SCL, low
        DJNZ  r4, bit
        PIN   SDA, release
        XOR   r6, r3, 2
        BR    r6, nz, nack
        SHL   r6, r0, 1
        BR    r6, nz, nack
        LDI   r3, 0             ; the whole sample was read
        PIN   INT, release
        ST    r3, [r3+regs]
        ST    r3, [r3+regs+5]
        LD    r6, [r3+unread]
        BR    r6, z, nack
        SUB   r6, r6, 1
        ST    r6, [r3+unread]
        LD    r6, [r3+regs+6]
        ADD   r6, r6, 1
        AND   r6, r6, 31
        ST    r6, [r3+regs+6]
nack:   WAIT  SCL, high
        PINS  r5
        AND   r6, r5, SDAB
        WAIT  SCL, low
        BR    r6, z, byte
        JMP   idle
plain:  SUB   r6, r1, 0x22
        BR    r6, nn, upper
        LD    r0, [r1+regs]
        BR    r1, nz, next
        ST    r1, [r1+regs]     ; reading the interrupt status clears it
        PIN   INT, release
next:   SHL   r0, r0, 24
        ADD   r1, r1, 1
        JMP   send
upper:  LDI   r0, 0             ; the revision ID, 0xFE, reads 0
        XOR   r6, r1, 0xFF
        BR    r6, nz, next
        LUI   r0, 0x1500        ; part ID. The address stops here
        JMP   send

; Receive a byte in r3. Leaves for `start` or `idle` when a START or STOP arrives instead.
rx:     LDI   r3, 0
        LDI   r4, 8
rbit:   WAIT  SCL, high
        PINS  r5
        IN    r3, SDA, msb
        WCHG  r5, BOTH
        AND   r6, r5, SCLB
        BR    r6, nz, cond
        DJNZ  r4, rbit
        JR    r7
cond:   AND   r6, r5, SDAB
        BR    r6, z, start
        JMP   idle

; --- deadlines: choose the sample 500 clocks early, then add it. Each step must take less than 1.3 us (65 clocks) ---
tick:   LDI   r6, 0
        JR    r7
think:  PULL  r0, nb
        BC    1, kept
        ST    r0, [r6+fault]
kept:   LD    r0, [r6+fault]
        LDI   r3, 0             ; fault type of this sample
        BR    r0, z, sample
        SHL   r2, r0, 16
        BR    r2, z, active
        SUB   r0, r0, 1         ; still counting down the delay
        JMP   count
active: SHR   r3, r0, 28
        SHL   r2, r0, 4
        BR    r2, z, sample     ; no length: stays until the next word
        LI    r2, 0x10000
        SUB   r0, r0, r2
        SHL   r2, r0, 4
        BR    r2, nz, count
        LDI   r0, 0             ; that was the last faulty sample
count:  ST    r0, [r6+fault]
sample: ST    r3, [r6+type]
        LD    r2, [r6+index]
        DJNZ  r2, inside
        LDI   r2, WAVELEN
inside: ST    r2, [r6+index]
        LD    r0, [r2+wave-1]
        XOR   r2, r3, 1
        BR    r2, nz, there
        LI    r0, 0x0032003C    ; detached: 200 and 240 counts
there:  XOR   r3, r3, 3
        BR    r3, z, chosen     ; frozen: keep the last one
        ST    r0, [r6+last]
chosen: LDI   r7, add
        TADD  500
        ST    r7, [r6+due]
        JMP   look

add:    LD    r3, [r6+type]
        XOR   r0, r3, 4
        BR    r0, z, stuck
        PIN   SCL, release
        LD    r0, [r6+regs+9]
        AND   r0, r0, 0x82
        XOR   r0, r0, 2         ; modes 2, 3 and 7 run, unless shut down
        BR    r0, nz, set
        XOR   r0, r3, 2
        BR    r0, z, set
        LD    r2, [r6+regs+4]
        LD    r0, [r6+unread]
        XOR   r4, r0, 32
        BR    r4, z, full
        ADD   r0, r0, 1
        ST    r0, [r6+unread]
        LD    r0, [r6+last]
        ST    r0, [r2+ring]
        ADD   r2, r2, 1
        AND   r2, r2, 31
        ST    r2, [r6+regs+4]
ready:  LDI   r0, 0x40          ; new-sample interrupt
        ST    r0, [r6+regs]
        LD    r2, [r6+regs+2]
        AND   r2, r2, r0
        BR    r2, z, set
        PIN   INT, low
set:    BR    r3, nz, bad
        FLAG  clr
        FLAG  mclr
        JMP   tail
stuck:  PIN   SCL, low
        FLAG  set
        FLAG  mset
        LDI   r5, 0             ; SCL is low because of us: not a START
        JMP   tail
bad:    FLAG  set
        FLAG  mset
tail:   LI    r0, PERIOD-500
        TADD  r0
        LDI   r7, think
        ST    r7, [r6+due]
        JMP   look
full:   LD    r0, [r6+regs+5]   ; no room: the sample is lost
        XOR   r4, r0, 31
        BR    r4, z, set
        ADD   r0, r0, 1
        ST    r0, [r6+regs+5]
        JMP   set

due:    .word think
fault:  .word 0
type:   .word 0
last:   .word 0
index:  .word 1
unread: .word 0
regs:   .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
        .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
ring:   .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
        .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0

; BIDMC PPG and Respiration Dataset, record bidmc01, PLETH, 0.24 s to 1.50 s: two pulses, stored last sample first.
; Pimentel MAF et al. https://doi.org/10.13026/C2208R. Open Data Commons Attribution License 1.0. Resampled, tilted,
; scaled and turned upside down. The infrared reading is this signal. The red one is made up from it, at half the size.
.equ WAVELEN, 126
wave:
; 126 words from tools/wave.py ppg
        .word 0x4E1D61A3, 0x4E1B619E, 0x4E19619A, 0x4E176195, 0x4E166194, 0x4E176195, 0x4E176197, 0x4E196199
        .word 0x4E196199, 0x4E19619B, 0x4E1A619C, 0x4E1B619E, 0x4E1B619E, 0x4E1C61A1, 0x4E1E61A3, 0x4E1E61A4
        .word 0x4E1F61A7, 0x4E2061A8, 0x4E2061A8, 0x4E1F61A6, 0x4E1D61A3, 0x4E1B619D, 0x4E186198, 0x4E146191
        .word 0x4E11618A, 0x4E0E6184, 0x4E0A617C, 0x4E03616E, 0x4DFD6162, 0x4DF76156, 0x4DF1614B, 0x4DEC6141
        .word 0x4DE86138, 0x4DE66134, 0x4DE56132, 0x4DE2612C, 0x4DDC6120, 0x4DD3610E, 0x4DC760F6, 0x4DBA60DC
        .word 0x4DAC60C1, 0x4D9D60A2, 0x4D8E6083, 0x4D806068, 0x4D766054, 0x4D6F6045, 0x4D69603A, 0x4D666033
        .word 0x4D646031, 0x4D656031, 0x4D656032, 0x4D69603A, 0x4D73604E, 0x4D83606D, 0x4D986097, 0x4DAF60C6
        .word 0x4DC760F6, 0x4DE06127, 0x4DF76156, 0x4E086178, 0x4E12618D, 0x4E1A619C, 0x4E1E61A5, 0x4E1E61A4
        .word 0x4E1C61A1, 0x4E19619A, 0x4E176196, 0x4E166194, 0x4E176195, 0x4E186198, 0x4E1A619D, 0x4E1D61A2
        .word 0x4E1F61A6, 0x4E1F61A7, 0x4E1F61A7, 0x4E1F61A7, 0x4E1F61A6, 0x4E1E61A3, 0x4E1D61A3, 0x4E1B619D
        .word 0x4E186198, 0x4E156192, 0x4E116189, 0x4E0B617D, 0x4E066173, 0x4E006167, 0x4DF9615A, 0x4DF3614D
        .word 0x4DEC6141, 0x4DE66134, 0x4DE2612B, 0x4DDD6122, 0x4DD9611A, 0x4DD56112, 0x4DD1610B, 0x4DCF6105
        .word 0x4DCB60FF, 0x4DCB60FD, 0x4DCA60FD, 0x4DC960FA, 0x4DC760F6, 0x4DC260EC, 0x4DB860D9, 0x4DA860B9
        .word 0x4D976096, 0x4D846070, 0x4D786057, 0x4D6F6046, 0x4D656032, 0x4D5D6023, 0x4D5A601B, 0x4D586018
        .word 0x4D596019, 0x4D5A601C, 0x4D5D6022, 0x4D61602A, 0x4D69603A, 0x4D746051, 0x4D846070, 0x4D976096
        .word 0x4DAC60C1, 0x4DC860F9, 0x4DE56131, 0x4E006169, 0x4E156191, 0x4E2061A8
