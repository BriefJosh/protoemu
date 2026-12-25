; SPI controller, all four modes, MSB first.
; Host word: bits 7-0 = byte to send, bit 8 = release CS after this byte. Every byte sent pushes the byte received.
.equ CPOL, 0
.equ CPHA, 0
.equ HALF, 25                   ; clocks per half period: 25 gives 1 MHz at 50 MHz
.equ CS,   0
.equ MOSI, 1
.equ MISO, 2
.equ SCK,  3

        LDI   r6, CPOL
        OUT   r6, SCK, lsb      ; idle clock level
        PIN   CS, high
        PIN   MOSI, low
        LDI   r5, CPHA
next:   PULL  r1
        PIN   CS, low
        SHL   r2, r1, 24
        LDI   r3, 0
        LDI   r4, 8
        TSET  HALF
        BR    r5, nz, late
early:  OUT   r2, MOSI, msb     ; CPHA 0: change on the trailing edge, sample on the leading edge
        WAITT
        PIN   SCK, toggle
        IN    r3, MISO, msb     ; the synchroniser returns the level from just before the edge
        TADD  HALF
        WAITT
        PIN   SCK, toggle
        TADD  HALF
        DJNZ  r4, early
        JMP   done
late:   WAITT                   ; CPHA 1: change on the leading edge, sample on the trailing edge
        PIN   SCK, toggle
        OUT   r2, MOSI, msb
        TADD  HALF
        WAITT
        PIN   SCK, toggle
        IN    r3, MISO, msb
        TADD  HALF
        DJNZ  r4, late
done:   PUSH  r3
        AND   r1, r1, 0x100
        BR    r1, z, next
        WAITT
        PIN   CS, high
        TADD  HALF
        WAITT
        JMP   next
