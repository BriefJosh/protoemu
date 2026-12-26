; ECG sensor: a subset of the ADS1292R (TI SBAS502C) as an SPI target, mode 1, MSB first, SCLK up to 1 MHz.
; 250 samples per second. Channel 2 plays the ECG, channel 1 (respiration) reads zero, as if powered down.
; Works: START, STOP, RESET, RDATAC, SDATAC, RDATA, RREG, WREG. STANDBY, WAKEUP and OFFSETCAL do nothing.
; Registers can be written and read back, but do not change the signal, the sample rate or the gain.
;
; Host word: type << 28 | length << 16 | delay, counted in samples. Length 0 means until the next word. 0 = no fault.
; Types: 1 electrode detached, 2 samples dropped, 3 reading frozen, 4 DOUT stuck low.
; The flag to the other core rises in the clock after DRDY falls (or should have fallen) for the first faulty sample.
.equ PERIOD, 200000             ; 4 ms
.equ CS,   0
.equ DIN,  1
.equ DOUT, 2
.equ SCLK, 3
.equ DRDY, 4
.equ CSB,  1
.equ SCLKB, 8
.equ EDGE, 9                    ; watch SCLK and CS

; r0 bits to send     r1 bits received, with a 1 above them    r2 always 0        r3 what to do at the next deadline
; r4 return address   r5 last pin levels                       r6 scratch         r7 what to do with the next byte
; A frame is four words: status, channel 1, channel 2, lead-off register. The first three hold 24 bits << 8 | 0x80, so
; the word is used up when only the top bit is left.

        LDI   r2, 0
        PIN   DRDY, high
        LDI   r6, 8             ; nothing to send yet: zeros
        LDI   r1, 0x80
blank:  ST    r1, [r6+FRAMES-1]
        DJNZ  r6, blank
        LI    r1, 0xC0000080    ; a normal status word
        ST    r1, [r6+FRAMES]
        PINS  r5
        JAL   r7, reset

; CS is high, or just went high. The program also starts here if CS is low: `look` finds that out.
desel:  PIN   DOUT, release
        LDI   r1, 1
        LD    r7, [r2+home]
        JAL   r4, point
        ; Prepare the next sample in steps, looking at CS after each. A step may delay a read by 40 clocks, which is why
        ; CS must fall 500 ns before SCLK rises. No steps near a deadline, or before the usual read after DRDY.
idle:   SUB   r6, r3, mid
        BR    r6, nn, high
        LD    r6, [r2+step]
        JR    r6
high:   WCHG  r5, CSB, to
        BC    1, tickh
        AND   r6, r5, CSB
        BR    r6, nz, high
select: PIN   DOUT, low
        AND   r6, r5, SCLKB     ; SCLK may have risen already
        BR    r6, nz, shift

rise:   WCHG  r5, EDGE, to
        BC    1, tickr
shift:  OUT   r0, DOUT, msb
        AND   r6, r5, CSB
        BR    r6, nz, desel
fall:   WCHG  r5, EDGE, to
        BC    1, tickf
        IN    r1, DIN, msb
        PIN   DRDY, high
        AND   r6, r5, CSB
        BR    r6, nz, desel
        AND   r6, r1, 0x100
        BR    r6, z, rise
        AND   r1, r1, 0xFF
        JR    r7

tickh:  LDI   r4, look
        JR    r3
tickr:  LDI   r4, rise
        JR    r3
tickf:  LDI   r4, fall
        JR    r3

; --- a byte arrived ---
cmd:    LDI   r0, 0             ; waiting for a command
        BR    r1, z, next
op:     XOR   r6, r1, 0x12
        BR    r6, z, rdata
        SHR   r6, r1, 5
        XOR   r6, r6, 1
        BR    r6, z, regop
        XOR   r6, r6, 3
        BR    r6, z, regop
        XOR   r6, r1, 0x11
        BR    r6, z, sdatac
        XOR   r6, r1, 0x10
        BR    r6, z, rdatac
        XOR   r6, r1, 0x08
        BR    r6, z, begin
        XOR   r6, r1, 0x0A
        BR    r6, z, halt
        XOR   r6, r1, 0x06
        BR    r6, nz, done
        JAL   r7, reset
        JMP   done

cont:   BR    r1, z, stream     ; sending samples without being asked
        SHR   r6, r1, 5
        BR    r6, z, op         ; register commands are ignored in this mode
        JMP   done
once:   BR    r1, nz, op        ; sending one sample after RDATA
stream: SHL   r6, r0, 1
        BR    r6, nz, next
        LD    r6, [r2+pos]      ; next word of the frame, back to the first after the third
        ADD   r6, r6, 1
        AND   r1, r6, 3
        XOR   r1, r1, 3
        BR    r1, nz, word
        SUB   r6, r6, 3
word:   ST    r6, [r2+pos]
        LD    r0, [r6]
next:   LDI   r1, 1
        JMP   rise

rdata:  LD    r6, [r2+cur]
        ST    r6, [r2+pos]
        LD    r0, [r6]
        LDI   r7, once
        JMP   next
sdatac: LDI   r6, cmd
        JMP   mode
rdatac: LDI   r6, cont
mode:   ST    r6, [r2+home]
done:   LD    r7, [r2+home]     ; the command is finished
        LDI   r1, 1
        JAL   r4, point
        XOR   r6, r7, cont
        XOR   r6, r6, r0
        ST    r6, [r2+seen]
        JMP   rise
begin:  XOR   r6, r3, sleep
        BR    r6, nz, done      ; already running
        LI    r6, PERIOD-600
        TSET  r6
        LDI   r3, lift
        JMP   done
halt:   LDI   r3, sleep
        JMP   done

regop:  ST    r1, [r2+opcode]
        LDI   r7, count
        LDI   r0, 0
        LD    r6, [r2+cur]
        LD    r6, [r6]
        BR    r6, n, next
        AND   r6, r1, 0x40      ; DOUT is stuck low: registers read as zero too
        BR    r6, nz, next
        LDI   r7, next
        JMP   next
count:  LD    r0, [r2+opcode]   ; second byte: how many registers, less one
        AND   r1, r1, 31
        SHL   r1, r1, 4
        AND   r6, r0, 15
        OR    r6, r6, r1        ; r6 = registers still to come << 4 | register number
        AND   r1, r0, 0x40
        BR    r1, z, reg
        ST    r6, [r2+opcode]
        LDI   r7, put
        LDI   r0, 0
        JMP   next
get:    SHR   r6, r0, 8         ; r6 travels below the byte being sent, which saves the time of loading it
        SUB   r6, r6, 16
        BR    r6, n, done
reg:    LDI   r7, get
        AND   r1, r6, 15
        LD    r1, [r1+regs]
        SHL   r1, r1, 24
        ADD   r6, r6, 1
        OR    r0, r1, r6
        JMP   next
put:    LD    r6, [r2+opcode]
        AND   r0, r6, 15
        BR    r0, z, skip       ; the ID register is read-only
        ST    r1, [r0+regs]
skip:   LDI   r0, 0
        SUB   r6, r6, 15        ; one fewer to come, next register
        ST    r6, [r2+opcode]
        BR    r6, nn, next
        JMP   done

reset:  LDI   r6, 16            ; returns through r7
clear:  ST    r2, [r6+regs-1]
        DJNZ  r6, clear
        LDI   r1, 0x73
        ST    r1, [r2+regs]
        LDI   r1, 0x02
        ST    r1, [r2+regs+1]
        ST    r1, [r2+regs+10]
        LDI   r1, 0x80
        ST    r1, [r2+regs+2]
        LDI   r1, 0x10
        ST    r1, [r2+regs+3]
        LDI   r1, 0x0C
        ST    r1, [r2+regs+11]
        LDI   r6, cont
        ST    r6, [r2+home]
        LDI   r3, sleep
        TSET  0
        JR    r7

; --- deadlines. The other registers belong to the transfer, so these use r6 only. At 1 MHz there is time for about 14
; clocks each. `sleep` and `lift` come first: preparing is allowed while they are next.
sleep:  TSET  30000
        JR    r4
lift:   PIN   DRDY, high        ; 600 clocks before the next sample
        XOR   r6, r7, cont
        XOR   r6, r6, r0
        ST    r6, [r2+seen]
        TADD  100
        LDI   r3, flip
        JR    r4
mid:    LDI   r6, fetch         ; 1000 clocks after the sample
        ST    r6, [r2+step]
        LI    r6, PERIOD-1600
        TADD  r6
        LDI   r3, lift
        JR    r4
flip:   LD    r6, [r2+step]
        XOR   r6, r6, high
        BR    r6, nz, late
        TADD  250
        LDI   r3, swap
        JR    r4
late:   LD    r6, [r2+seen]     ; not prepared, because CS stayed low. Do it now if no transfer is under way
        XOR   r6, r6, r0
        BR    r6, z, now
        XOR   r6, r7, cont
        BR    r6, z, same
        XOR   r6, r1, 1
        BR    r6, nz, same
now:    LD    r6, [r2+step]     ; one step. T has passed, so the next look at the pins comes straight back here
        JR    r6
same:   TADD  500               ; repeat the sample and its fault
        LDI   r3, ends
        JR    r4
swap:   LD    r6, [r2+cur]
        XOR   r6, r6, 4
        ST    r6, [r2+cur]
        TADD  50
        LDI   r3, aim
        JR    r4
aim:    LDI   r3, leads         ; send the new frame, unless a bit has gone out in the last 8 us
        LD    r6, [r2+seen]
        XOR   r6, r6, r0
        BR    r6, z, load
        JR    r4
        ; Start at the first word when samples are sent without being asked.
point:  XOR   r6, r7, cont
        BR    r6, nz, back
load:   LD    r6, [r2+cur]
        ST    r6, [r2+pos]
        LD    r0, [r6]
back:   JR    r4
leads:  LD    r6, [r2+cur]
        LD    r6, [r6+3]
        ST    r6, [r2+regs+8]
        TADD  200               ; `aim` left this to do
        LDI   r3, ends
        JR    r4
ends:   LD    r3, [r2+after]
        JR    r3

good:   PIN   DRDY, low
        FLAG  clr
        FLAG  mclr
        JMP   tail
drop:   PIN   DRDY, high        ; keeps the flag on the same clock as `bad`
        FLAG  set
        FLAG  mset
        JMP   tail
bad:    PIN   DRDY, low
        FLAG  set
        FLAG  mset
tail:   TADD  1000
        LDI   r3, mid
        JR    r4

; --- prepare the next sample in the spare frame. Each step uses r4, r5 and r6 and takes at most 27 clocks ---
fetch:  PULL  r6, nb
        BC    1, kept
        ST    r6, [r2+fault]
kept:   LDI   r5, 0             ; fault type of this sample
        LD    r6, [r2+fault]
        BR    r6, z, typed
        SHL   r4, r6, 16
        BR    r4, z, active
        SUB   r6, r6, 1         ; still counting down the delay
        JMP   keep
active: SHR   r5, r6, 28
        SHL   r4, r6, 4
        BR    r4, z, typed      ; no length: stays until the next word
        LI    r4, 0x10000
        SUB   r6, r6, r4
        SHL   r4, r6, 4
        BR    r4, nz, keep
        LDI   r6, 0             ; that was the last faulty sample
keep:   ST    r6, [r2+fault]
typed:  ST    r5, [r2+type]
        LDI   r6, sample
stepped: ST   r6, [r2+step]
look:   PINS  r5
        AND   r6, r5, CSB
        BR    r6, nz, idle
        JMP   select

sample: LD    r6, [r2+index]
        ADD   r6, r6, 1
        XOR   r4, r6, HALF
        BR    r4, nz, inside
        LDI   r6, 0
inside: ST    r6, [r2+index]
        SHR   r4, r6, 1
        LD    r4, [r4+wave]
        AND   r6, r6, 1
        BR    r6, z, even
        SHR   r4, r4, 16
even:   SHL   r4, r4, 16
        LD    r6, [r2+type]
        XOR   r6, r6, 3
        BR    r6, z, froze
        ST    r4, [r2+last]
froze:  LDI   r6, frame
        JMP   stepped

frame:  LD    r6, [r2+cur]
        XOR   r6, r6, 4
        LD    r5, [r2+last]
        LDI   r4, 0x80
        OR    r5, r5, r4
        ST    r5, [r6+2]
        ST    r4, [r6+1]
        ST    r2, [r6+3]
        LUI   r4, 0xC000
        ST    r4, [r6]
        LDI   r6, finish
        JMP   stepped

finish: LD    r6, [r2+cur]
        XOR   r6, r6, 4
        LD    r5, [r2+type]
        LDI   r4, good
        BR    r5, z, write
        LDI   r4, drop
        XOR   r5, r5, 2
        BR    r5, z, write
        LDI   r4, bad
        XOR   r5, r5, 1         ; type 3, frozen
        BR    r5, z, write
        XOR   r5, r5, 2         ; type 1, detached
        BR    r5, z, leadoff
        LDI   r5, 0x80          ; stuck low
        ST    r5, [r6]
        ST    r5, [r6+2]
write:  ST    r4, [r2+after]
        LDI   r6, high
        JMP   stepped
leadoff: LDI  r6, open
        JMP   stepped
open:   LD    r6, [r2+cur]
        XOR   r6, r6, 4
        LDI   r4, bad
        LI    r5, 0xC2000080    ; IN2P_OFF
        ST    r5, [r6]
        LI    r5, 0x7FFFFF80
        ST    r5, [r6+2]
        LDI   r5, 4
        ST    r5, [r6+3]
        JMP   write

cur:    .word FRAMES                 ; frame being sent
pos:    .word 0                 ; word being sent
step:   .word fetch             ; next step of the preparation, or `high` when a sample is ready
after:  .word good              ; what to do when the prepared sample is due, or what was done for the last one
home:   .word 0                 ; cmd or cont
fault:  .word 0
type:   .word 0
index:  .word 0
last:   .word 0
seen:   .word 0                 ; r0 at the last `lift`, or another value when samples are not sent unasked
opcode: .word 0
regs:   .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
.equ FRAMES, 504                ; two frames, 504-507 and 508-511

; MIT-BIH Arrhythmia Database, record 208, lead MLII, 22.46 s to 23.53 s: one normal and one ventricular beat.
; Moody GB, Mark RG. https://doi.org/10.13026/C2F305. Open Data Commons Attribution License 1.0. Resampled, tilted.
.equ WAVELEN, 134
.equ HALF, WAVELEN*2            ; samples in the loop
wave:
; 134 words from tools/wave.py ecg
        .word 0xFFF0FFEF, 0xFFF0FFF0, 0xFFF3FFF1, 0xFFF4FFF6, 0xFFF4FFF3, 0xFFF1FFF3, 0xFFF0FFF1, 0xFFEBFFEE
        .word 0xFFE7FFE7, 0xFFE8FFE8, 0xFFE7FFE8, 0xFFE8FFE8, 0xFFE8FFE8, 0xFFEAFFEA, 0xFFEBFFEA, 0xFFEDFFED
        .word 0xFFEEFFEE, 0xFFF0FFEE, 0x000BFFFA, 0x00440024, 0x00860066, 0x007C0094, 0x00150047, 0xFFF6FFFC
        .word 0xFFF0FFF3, 0xFFF1FFF0, 0xFFEEFFEF, 0xFFEBFFEC, 0xFFE7FFE9, 0xFFEBFFE9, 0xFFE7FFEA, 0xFFEAFFE8
        .word 0xFFE7FFEA, 0xFFE7FFE6, 0xFFEBFFEA, 0xFFEAFFEA, 0xFFEBFFEB, 0xFFEAFFEA, 0xFFEDFFEC, 0xFFEAFFEB
        .word 0xFFEFFFEC, 0xFFEEFFEE, 0xFFF1FFF0, 0xFFF2FFEF, 0xFFF6FFF5, 0xFFF4FFF4, 0xFFF9FFF6, 0xFFFAFFF9
        .word 0xFFFFFFFD, 0xFFFDFFFD, 0x00030001, 0x00010002, 0xFFFF0000, 0xFFFEFFFF, 0xFFFEFFFD, 0xFFFDFFFE
        .word 0xFFFBFFFB, 0xFFFCFFFC, 0xFFF8FFF9, 0xFFFBFFFA, 0xFFFAFFFA, 0xFFF8FFF9, 0xFFF7FFF7, 0xFFF9FFFA
        .word 0xFFFAFFF7, 0xFFF9FFFA, 0xFFFAFFF8, 0xFFFFFFFD, 0xFFFFFFFD, 0x00050003, 0x00040004, 0x00090006
        .word 0x00080007, 0x0012000C, 0x00170014, 0x002A001F, 0x00380031, 0x004D0040, 0x0066005C, 0x007F0073
        .word 0x007B0081, 0x00660070, 0x0050005B, 0x00410046, 0x0032003A, 0x002F002E, 0x0027002E, 0x0013001E
        .word 0xFFF00003, 0xFFD9FFE2, 0xFFD2FFD6, 0xFFCCFFCE, 0xFFC9FFCB, 0xFFC6FFC7, 0xFFC5FFC5, 0xFFC1FFC3
        .word 0xFFC0FFC2, 0xFFBAFFBE, 0xFFB8FFB9, 0xFFB0FFB5, 0xFFAFFFAF, 0xFFAAFFAE, 0xFFA9FFA9, 0xFFA5FFA8
        .word 0xFFA6FFA5, 0xFFA4FFA5, 0xFFA7FFA5, 0xFFA9FFA8, 0xFFAFFFAB, 0xFFB4FFB3, 0xFFC0FFB8, 0xFFCAFFC7
        .word 0xFFD4FFCD, 0xFFE0FFDB, 0xFFE8FFE3, 0xFFEEFFED, 0xFFF1FFEE, 0xFFF4FFF4, 0xFFF0FFF1, 0xFFF1FFF1
        .word 0xFFEDFFEE, 0xFFEEFFEE, 0xFFEEFFEE, 0xFFEFFFEE, 0xFFEBFFEE, 0xFFF0FFEE, 0xFFEEFFEE, 0xFFF0FFF0
        .word 0xFFEEFFEF, 0xFFEFFFED, 0xFFEDFFEF, 0xFFEDFFED, 0xFFECFFED, 0xFFECFFEC
