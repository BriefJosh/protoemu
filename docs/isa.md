# Instruction set and timing contract

## Timing contract
The fetched word is registered before it executes. Costs are fixed:

| Instruction | Clocks |
|---|---|
| Everything not listed below | 1 |
| Jump, or a branch that is taken | 2 |
| Branch not taken | 1 |
| `LD`, `ST` | 2 |
| `WAIT`, `WCHG`, `WAITT`, blocking `PUSH`/`PULL` | 1 plus the time waited |

The two cores never slow each other down. The only shared state is the pins, the flags and the read-only counter.

Input pins pass through two flip-flops. Pin outputs are registered. A `WAIT` followed by a `PIN` changes the output at
the fourth clock edge after the outside edge, so 60 to 80 ns later at 50 MHz, plus the delay of the pads. The test
`reaction_time` in `test/test_core.py` measures this in simulation.

## Instruction set

32-bit instructions, eight 32-bit registers `r0`-`r7`, a carry flag `C`, and a 32-bit deadline `T`.

```
 31    27 26  24 23  21 20  18 17 16 15            0
 [  op  ] [ rd ] [ ra ] [ rb ] [mode] [   imm16    ]
```

`src2` means `rb` when mode[0]=0 and sign-extended `imm16` when mode[0]=1.

| Op | Name | Effect |
|---|---|---|
| 00 | `HALT` | Stop the core, release its pins |
| 01 | `LDI rd, imm` | rd = zero-extended imm |
| 02 | `LUI rd, imm` | rd[31:16] = imm, low half kept |
| 03 / 04 | `ADD` / `SUB rd, ra, src2` | Sum / difference |
| 05 / 06 / 07 | `AND` / `OR` / `XOR rd, ra, src2` | Bitwise |
| 08 / 09 | `SHL` / `SHR rd, ra, src2` | Logical shift by src2[4:0] |
| 0A / 0B | `LD` / `ST rd, [ra+imm]` | Load / store one word (address modulo 512) |
| 0C / 0D / 0E | `JMP imm` / `JAL rd, imm` / `JR ra` | Jump / jump and link / jump to register |
| 0F | `BR ra, cond, imm` | mode: 0 zero, 1 non-zero, 2 negative, 3 not negative |
| 10 | `DJNZ rd, imm` | rd = rd - 1, branch if the result is not zero |
| 11 | `BC mode, imm` | mode[0]=1 branch if C set, 0 branch if C clear |
| 12 | `PIN p, action` | mode: 0 drive low, 1 drive high, 2 release, 3 toggle |
| 13 | `OUT rd, p, dir` | Drive the next bit of rd on pin p, then shift rd by one |
| 14 | `IN rd, p, dir` | Shift rd by one and insert the value of pin p |
| 15 | `WAIT p, cond[, to]` | mode: 0 low, 1 high, 2 rising, 3 falling. With `to`, stop at T |
| 16 / 17 | `TSET` / `TADD src2` | T = now + src2 / T = T + src2 |
| 18 | `WAITT` | Wait until now reaches T. C = 1 if T had already passed |
| 19 | `NOW rd` | rd = shared cycle counter |
| 1A / 1B | `PUSH` / `PULL rd` | To / from the host FIFO. mode[0]=1 never blocks |
| 1C | `FLAG` | mode: 0 clear flag, 1 set flag, 2 clear marker, 3 set marker |
| 1D | `PINS rd` | rd = all 14 pin inputs |
| 1E | `WCHG rd, mask[, to]` | Wait until a masked pin differs from rd, then rd = all pin inputs |
| 1F | reserved | Traps |

Field details:
- `p` is imm[3:0]. `dir` is imm[4]: 0 = LSB first (shift right, insert at bit 31), 1 = MSB first (shift left, insert
  at bit 0).
- `to` is imm[5] for `WAIT` and imm[14] for `WCHG`. The mask is imm[13:0].
- Only these change `C`: `WAITT` as above; `WAIT`/`WCHG` with `to` (1 = timed out, 0 = condition met); non-blocking
  `PUSH`/`PULL` (1 = nothing transferred).
- If a condition and its timeout arrive in the same clock, the condition wins.
- Edge conditions compare consecutive synchronised samples taken while the `WAIT` is executing. An edge that
  happened earlier is missed. Firmware uses levels or `WCHG` where that matters.
- Time comparisons use the sign of `now - T`, so deadlines must be less than 2^31 clocks (42.9 s) ahead.
- A trap stops the core, releases its pins and sets its sticky error bit.

