; Stopwatch: clocks from the other core's fault flag to the alarm of the device under test.
; The host sends the longest time to wait, in clocks and below 2^31, once. Every fault then gives one result word:
; the reaction time, 0xFFFFFFFF if no alarm came in time, or 0xFFFFFFFE if the alarm was already on.
; The two synchronisers and the instructions around the wait cancel out: in simulation the result is within one clock of
; the time from the faulty DRDY edge to the alarm edge.
; The marker pin is high while the watch runs.
.equ FAULT,  13                 ; the other core's flag
.equ ALARM,  8                  ; ui[3]. Use 8 to 12 for ui[3] to ui[7]
.equ ACTIVE, 1                  ; level of the alarm pin when the alarm is on
.equ MASK,   256                ; 1 << ALARM

        PULL  r4
        LDI   r3, MASK*(1-ACTIVE)
again:  WAIT  FAULT, low
        WAIT  FAULT, high
        NOW   r0
        PINS  r1
        TSET  r4
        FLAG  mset
        XOR   r1, r1, r3
        AND   r1, r1, MASK
        BR    r1, nz, early
        ADD   r1, r3, 0
        WCHG  r1, MASK, to      ; until the alarm pin is no longer at rest
        NOW   r1
        BC    1, none
        SUB   r1, r1, r0
        JMP   report
none:   LI    r1, 0xFFFFFFFF
        JMP   report
early:  LI    r1, 0xFFFFFFFE
report: FLAG  mclr
        PUSH  r1
        JMP   again
