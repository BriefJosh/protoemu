; PS/2 keyboard, from the IBM Personal System/2 Hardware Interface Technical Reference, October 1990. Set both pins to
; open-drain. The computer may hold the clock low at any time. An interrupted byte is sent again. All commands are answered.
;
; Host words in: up to four scan codes of one key, first code in the lowest byte. They are sent in this order. A key that
; does not fit in the 16-code buffer is replaced by the overrun code 00, and later keys are lost until a code has been
; sent. Keys are ignored after the command F5 (disable), and stay in the host queue while an option byte is expected.
; Host words out: every accepted command, and every option byte as command << 8 | option, for example ED02 = Num Lock on.
; They are dropped if the host queue is full.
; There is no key matrix and no automatic repeat: the rate, the lights and the scan-code set are only stored.
.equ US,   50                   ; clocks per microsecond
.equ BAT,  480000*US            ; the self-test takes 480 ms
.equ CLK,  2
.equ DATA, 3
.equ CLKB, 4
.equ DATB, 8
.equ BOTH, 12

; r3 is always 0. r5 last pin levels, r6 scratch, r7 return address.
        LDI   r3, 0
start:  PIN   CLK, release      ; power-on and reset: the lines are ignored during the self-test
        PIN   DATA, release
        LI    r6, BAT
        TSET  r6
        ST    r3, [r3+reset]
        ST    r3, [r3+want]
        ST    r3, [r3+redo]
        ST    r3, [r3+count]
        ST    r3, [r3+over]
        ST    r3, [r3+lights]
        LDI   r6, 1
        ST    r6, [r3+scan]
        LDI   r6, 2
        ST    r6, [r3+set]
        LDI   r6, 0x2B          ; 500 ms, then 10.9 per second
        ST    r6, [r3+rate]
        LDI   r6, 0x1AA         ; self-test passed
        ST    r6, [r3+answer]
        WAITT

; --- between frames ---
idle:   TSET  52*US             ; a frame may start when both lines have been high for 50 us
        PINS  r5
        AND   r6, r5, CLKB
        BR    r6, z, held
        AND   r6, r5, DATB
        BR    r6, z, recv
        WCHG  r5, BOTH, to
        BC    0, idle
ready:  LD    r1, [r3+last]
        LDI   r4, again
        LD    r6, [r3+redo]
        BR    r6, nz, send
        LD    r1, [r3+answer]
        LDI   r4, told
        SUB   r6, r1, 1
        BR    r6, nz, send
        LD    r6, [r3+reset]
        BR    r6, nz, restart
        JAL   r7, keys
        LD    r6, [r3+want]
        BR    r6, nz, rest
        LD    r6, [r3+count]
        BR    r6, z, rest
        LD    r6, [r3+head]
        LD    r1, [r6+ring]
        LDI   r4, typed
        JMP   send
rest:   TSET  50*US
        WCHG  r5, BOTH, to
        BC    1, ready
        JMP   idle
held:   JAL   r7, keys          ; the computer holds the clock low
        TSET  100*US
        WAIT  CLK, high, to
        JMP   idle
restart: TSET 500*US            ; the computer accepts the answer by leaving both lines high
        WCHG  r5, BOTH, to
        BC    0, idle
        JMP   start

; --- send the byte in r1, then jump to r4. If the computer pulls the clock low, forget the attempt ---
send:   AND   r1, r1, 0xFF
        JAL   r7, parity
        XOR   r6, r6, 1
        SHL   r6, r6, 9
        SHL   r0, r1, 1         ; start bit 0
        OR    r0, r0, r6
        OR    r0, r0, 0x400     ; stop bit 1
        LDI   r2, 11
        TSET  4
sbit:   WAITT
        PINS  r5
        AND   r6, r5, CLKB
        BR    r6, z, quit
        OUT   r0, DATA, lsb
        TADD  20*US
        WAITT
        PINS  r5
        AND   r6, r5, CLKB
        BR    r6, z, quit
        PIN   CLK, low
        TADD  40*US
        WAITT
        PIN   CLK, release
        DJNZ  r2, next
        XOR   r6, r1, 0xFE      ; after the last pulse the byte counts as sent, whatever the computer does
        BR    r6, z, sent
        ST    r1, [r3+last]     ; what the computer gets if it asks again
sent:   JR    r4
next:   TADD  5*US              ; time to rise
        WAITT
        PINS  r5
        AND   r6, r5, CLKB
        BR    r6, z, quit
        TADD  15*US
        JMP   sbit
again:  ST    r3, [r3+redo]
        JMP   idle
told:   LD    r6, [r3+answer]
        SHR   r6, r6, 8
        ST    r6, [r3+answer]
        LDI   r6, 1
        ST    r6, [r3+begun]
        JMP   idle
typed:  ST    r3, [r3+over]
        LD    r6, [r3+head]
        ADD   r6, r6, 1
        AND   r6, r6, 31
        ST    r6, [r3+head]
        LD    r6, [r3+count]
        SUB   r6, r6, 1
        ST    r6, [r3+count]
        JMP   idle
quit:   PIN   DATA, release
        JMP   idle

; --- receive a byte ---
recv:   TSET  20*US
        WAITT
        PINS  r5
        AND   r6, r5, BOTH
        XOR   r6, r6, CLKB
        BR    r6, nz, idle      ; no longer a request to send
        LDI   r2, 10            ; eight data bits, parity, stop bit
        LDI   r4, 0
rbit:   PINS  r5
        AND   r6, r5, CLKB
        BR    r6, z, quit       ; the computer gave up
        PIN   CLK, low
        TADD  40*US
        WAITT
        PIN   CLK, release
        TADD  15*US
        WAITT
        IN    r1, DATA, lsb
        TADD  5*US
        WAITT
        DJNZ  r2, more
        BR    r1, n, control
        LDI   r4, 1             ; no stop bit: clock on until the computer releases the line
        LDI   r2, 1
more:   TADD  20*US
        WAITT
        JMP   rbit
control: PIN  DATA, low         ; the line control bit
        TADD  20*US
        WAITT
        PINS  r5
        AND   r6, r5, CLKB
        BR    r6, z, quit
        PIN   CLK, low
        TADD  40*US
        WAITT
        PIN   CLK, release
        TADD  10*US
        WAITT
        PIN   DATA, release
        TADD  10*US             ; time to rise
        WAITT
        BR    r4, nz, bad
        SHR   r1, r1, 22
        AND   r1, r1, 0x1FF
        JAL   r7, parity
        BR    r6, z, bad
        AND   r1, r1, 0xFF
        SUB   r6, r1, 0xED
        BR    r6, nn, command

        LD    r4, [r3+want]     ; an option byte
        BR    r4, z, bad
        XOR   r6, r4, 0xED
        BR    r6, z, lamps
        XOR   r6, r4, 0xF3
        BR    r6, z, speed
        XOR   r6, r4, 0xF0
        BR    r6, z, codes
        JMP   report            ; FB to FD: a list of keys, until the next command
lamps:  SUB   r6, r1, 8
        BR    r6, nn, bad
        ST    r1, [r3+lights]
        JMP   close
speed:  SUB   r6, r1, 0x80
        BR    r6, nn, bad
        ST    r1, [r3+rate]
        JMP   close
codes:  SUB   r6, r1, 4
        BR    r6, nn, bad
        BR    r1, z, which
        ST    r1, [r3+set]
close:  ST    r3, [r3+want]
report: SHL   r4, r4, 8
        OR    r4, r4, r1
        PUSH  r4, nb
        LDI   r6, 0x1FA
        JMP   reply
which:  ST    r3, [r3+want]
        LDI   r4, 0xF000
        PUSH  r4, nb
        LD    r6, [r3+set]
        SHL   r6, r6, 8
        LI    r4, 0x100FA
        OR    r6, r6, r4
        JMP   reply

bad:    LDI   r6, 0x1FE         ; please send that again
reply:  ST    r6, [r3+answer]   ; the answer to a new byte replaces what was left of the old one
        ST    r3, [r3+begun]
        ST    r3, [r3+redo]
        ST    r3, [r3+reset]
        JMP   idle

command: XOR  r5, r1, 0xFE
        BR    r5, z, resend
        LD    r4, [r6+table]
        AND   r5, r4, INVALID
        BR    r5, nz, bad
        PUSH  r1, nb
        ST    r3, [r3+want]
        AND   r5, r4, OPTION
        BR    r5, z, noopt
        ST    r1, [r3+want]
noopt:  AND   r5, r4, CLEAR
        BR    r5, z, noclr
        ST    r3, [r3+count]
        ST    r3, [r3+over]
noclr:  AND   r5, r4, ENABLE
        BR    r5, z, noen
        LDI   r6, 1
        ST    r6, [r3+scan]
noen:   AND   r5, r4, DISABLE
        BR    r5, z, nodis
        ST    r3, [r3+scan]
nodis:  AND   r5, r4, DEFAULT
        BR    r5, z, nodef
        LDI   r6, 0x2B
        ST    r6, [r3+rate]
nodef:  LDI   r6, 0x1EE
        AND   r5, r4, ECHO
        BR    r5, nz, reply
        LI    r6, 0x183ABFA     ; acknowledge, AB, 83
        AND   r5, r4, IDENT
        BR    r5, nz, reply
        LDI   r6, 0x1FA
        ST    r6, [r3+answer]
        ST    r3, [r3+begun]
        ST    r3, [r3+redo]
        AND   r6, r4, RESET
        ST    r6, [r3+reset]
        JMP   idle

resend: LDI   r6, 1             ; the last byte again
        ST    r6, [r3+redo]
        LD    r5, [r3+begun]
        BR    r5, nz, idle
        ST    r6, [r3+answer]   ; an answer that was interrupted at its first byte is dropped
        ST    r3, [r3+reset]
        JMP   idle

; r6 = 1 if the 9 bits in r1 hold an odd number of ones. Uses r5.
parity: SHR   r6, r1, 8
        XOR   r6, r6, r1
        SHR   r5, r6, 4
        XOR   r6, r6, r5
        SHR   r5, r6, 2
        XOR   r6, r6, r5
        SHR   r5, r6, 1
        XOR   r6, r6, r5
        AND   r6, r6, 1
        JR    r7

; Move keys from the host queue to the buffer. Uses r1, r4 and r6.
keys:   LD    r6, [r3+want]
        BR    r6, nz, kdone
        PULL  r1, nb
        BC    1, kdone
        BR    r1, z, keys
        LD    r6, [r3+scan]
        BR    r6, z, keys
        LD    r6, [r3+over]
        BR    r6, nz, keys
        LDI   r4, 0
        ADD   r6, r1, 0
size:   ADD   r4, r4, 1
        SHR   r6, r6, 8
        BR    r6, nz, size
        LD    r6, [r3+count]
        ADD   r4, r4, r6
        SUB   r4, r4, 17
        BR    r4, nn, full
store:  LD    r4, [r3+head]
        LD    r6, [r3+count]
        ADD   r4, r4, r6
        AND   r4, r4, 31
        ADD   r6, r6, 1
        ST    r6, [r3+count]
        AND   r6, r1, 0xFF
        ST    r6, [r4+ring]
        SHR   r1, r1, 8
        BR    r1, nz, store
        JMP   keys
full:   LDI   r1, 1             ; one overrun code. Later keys are lost until a code has been sent
        ST    r1, [r3+over]
        LDI   r1, 0
        JMP   store
kdone:  JR    r7

.equ OPTION,  1                 ; an option byte follows
.equ CLEAR,   2                 ; empties the buffer
.equ ENABLE,  4
.equ DISABLE, 8
.equ DEFAULT, 16                ; default repeat rate
.equ ECHO,    32
.equ IDENT,   64
.equ RESET,   128
.equ INVALID, 256
table:  .word OPTION                    ; ED lights
        .word ECHO                      ; EE
        .word INVALID                   ; EF
        .word OPTION+CLEAR              ; F0 scan-code set
        .word INVALID                   ; F1
        .word IDENT                     ; F2
        .word OPTION                    ; F3 repeat rate
        .word CLEAR+ENABLE              ; F4
        .word CLEAR+DISABLE+DEFAULT     ; F5
        .word CLEAR+DEFAULT             ; F6
        .word CLEAR, CLEAR, CLEAR, CLEAR                ; F7 to FA, all keys
        .word OPTION+CLEAR, OPTION+CLEAR, OPTION+CLEAR  ; FB to FD, single keys
        .word 0                         ; FE is handled before the table
        .word RESET                     ; FF

answer: .word 1                 ; bytes to send, lowest first, with a 1 above them
begun:  .word 0                 ; the first byte of the answer has been sent
last:   .word 0xAA              ; last byte sent, other than FE
redo:   .word 0                 ; send `last` again
reset:  .word 0                 ; start again once the answer is accepted
want:   .word 0                 ; command that waits for an option byte
scan:   .word 1                 ; keys are accepted
count:  .word 0                 ; codes in the buffer
head:   .word 0                 ; the first of them
over:   .word 0                 ; the last code is the overrun code, and nothing has been sent since
lights: .word 0
rate:   .word 0
set:    .word 2
ring:   .word 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
