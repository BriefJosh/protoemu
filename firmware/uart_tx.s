; UART transmitter, 8N1. Pull a byte from the host queue, send it on pin 0.
.equ TX, 0
.equ BIT, 50000000 / 115200     ; 434 clocks per bit at 50 MHz

        PIN   TX, high          ; idle level
next:   PULL  r1                ; wait for a byte
        LDI   r2, 8
        TSET  BIT
        PIN   TX, low           ; start bit, one clock after TSET
bit:    WAITT
        OUT   r1, TX, lsb       ; one clock after the deadline, every time
        TADD  BIT
        DJNZ  r2, bit
        WAITT
        PIN   TX, high          ; stop bit
        TADD  BIT
        WAITT
        JMP   next
