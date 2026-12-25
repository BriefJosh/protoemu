#!/usr/bin/env python3
"""Two-pass assembler for the protocol emulator. One 32-bit word per instruction.

Usage: asm.py program.s [-o program.hex] [-l]
"""
import argparse
import re
import sys

ALU = {"ADD": 3, "SUB": 4, "AND": 5, "OR": 6, "XOR": 7, "SHL": 8, "SHR": 9}
CONDS = {"z": 0, "nz": 1, "n": 2, "nn": 3}
ACTIONS = {"low": 0, "high": 1, "release": 2, "toggle": 3}
WAITS = {"low": 0, "high": 1, "rise": 2, "fall": 3}
FLAGS = {"clr": 0, "set": 1, "mclr": 2, "mset": 3}
DIRS = {"lsb": 0, "msb": 1}
TWO_CLOCKS = {"LD", "ST", "JMP", "JAL", "JR"}
TAKEN_TWO = {"BR", "DJNZ", "BC"}


class AsmError(Exception):
    pass


def value(text, syms):
    """Evaluate + - * / ( ) over integers and symbols. Division rounds down."""
    text = text.strip()
    if not re.fullmatch(r"[\w\s+\-*/()]+", text):
        raise AsmError(f"bad expression '{text}'")

    def sub(m):
        t = m.group(0)
        if t[0].isdigit():
            return str(int(t, 0))
        if t not in syms:
            raise AsmError(f"unknown symbol '{t}'")
        return f"({syms[t]})"

    try:
        return int(eval(re.sub(r"\w+", sub, text).replace("/", "//"), {"__builtins__": {}}))
    except (SyntaxError, ValueError, ZeroDivisionError, TypeError) as e:
        raise AsmError(f"bad expression '{text}'") from e


def word(op, rd=0, ra=0, rb=0, mode=0, imm=0):
    return op << 27 | rd << 24 | ra << 21 | rb << 18 | mode << 16 | (imm & 0xFFFF)


def ranged(v, lo, hi, what):
    if not lo <= v <= hi:
        raise AsmError(f"{what} {v} is outside {lo}..{hi}")
    return v


def reg(t):
    if not re.fullmatch(r"r[0-7]", t):
        raise AsmError(f"expected r0-r7, got '{t}'")
    return int(t[1])


def pick(table, t):
    if t not in table:
        raise AsmError(f"expected one of {', '.join(table)}, got '{t}'")
    return table[t]


def encode(op, a, syms):
    """Return the list of words for one source instruction."""
    def u16(t): return ranged(value(t, syms), 0, 0xFFFF, "immediate")
    def s16(t): return ranged(value(t, syms), -0x8000, 0x7FFF, "immediate")
    def addr(t): return ranged(value(t, syms), 0, 511, "address")
    def pin(t): return ranged(value(t, syms), 0, 13, "pin")
    def src2(t): return dict(rb=reg(t)) if re.fullmatch(r"r[0-7]", t) else dict(mode=1, imm=s16(t))

    def need(*counts):
        if len(a) not in counts:
            raise AsmError(f"{op} takes {' or '.join(map(str, counts))} operands, got {len(a)}")

    def flag_word(i, name):
        if len(a) <= i:
            return 0
        if a[i] != name:
            raise AsmError(f"expected '{name}', got '{a[i]}'")
        return 1

    if op == "HALT": need(0); return [word(0)]
    if op == "LDI": need(2); return [word(1, reg(a[0]), imm=u16(a[1]))]
    if op == "LUI": need(2); return [word(2, reg(a[0]), imm=u16(a[1]))]
    if op == "LI":
        need(2)
        v = ranged(value(a[1], syms), -(1 << 31), (1 << 32) - 1, "constant") & 0xFFFFFFFF
        return [word(1, reg(a[0]), imm=v), word(2, reg(a[0]), imm=v >> 16)]
    if op in ALU: need(3); return [word(ALU[op], reg(a[0]), reg(a[1]), **src2(a[2]))]
    if op in ("LD", "ST"):
        need(2)
        m = re.fullmatch(r"\[\s*(r[0-7])\s*(?:([+-].*))?\]", a[1])
        if not m:
            raise AsmError(f"expected [rN+offset], got '{a[1]}'")
        return [word(10 if op == "LD" else 11, reg(a[0]), reg(m[1]), imm=s16(m[2] or "0"))]
    if op == "JMP": need(1); return [word(12, imm=addr(a[0]))]
    if op == "JAL": need(2); return [word(13, reg(a[0]), imm=addr(a[1]))]
    if op == "JR": need(1); return [word(14, ra=reg(a[0]))]
    if op == "BR": need(3); return [word(15, ra=reg(a[0]), mode=pick(CONDS, a[1]), imm=addr(a[2]))]
    if op == "DJNZ": need(2); return [word(16, reg(a[0]), imm=addr(a[1]))]
    if op == "BC": need(2); return [word(17, mode=ranged(value(a[0], syms), 0, 1, "carry"), imm=addr(a[1]))]
    if op == "PIN": need(2); return [word(18, mode=pick(ACTIONS, a[1]), imm=ranged(value(a[0], syms), 0, 7, "output pin"))]
    if op == "OUT": need(3); return [word(19, reg(a[0]), imm=ranged(value(a[1], syms), 0, 7, "output pin") | pick(DIRS, a[2]) << 4)]
    if op == "IN": need(3); return [word(20, reg(a[0]), imm=pin(a[1]) | pick(DIRS, a[2]) << 4)]
    if op == "WAIT": need(2, 3); return [word(21, mode=pick(WAITS, a[1]), imm=pin(a[0]) | flag_word(2, "to") << 5)]
    if op == "TSET": need(1); return [word(22, **src2(a[0]))]
    if op == "TADD": need(1); return [word(23, **src2(a[0]))]
    if op == "WAITT": need(0); return [word(24)]
    if op == "NOW": need(1); return [word(25, reg(a[0]))]
    if op == "PUSH": need(1, 2); return [word(26, reg(a[0]), mode=flag_word(1, "nb"))]
    if op == "PULL": need(1, 2); return [word(27, reg(a[0]), mode=flag_word(1, "nb"))]
    if op == "FLAG": need(1); return [word(28, mode=pick(FLAGS, a[0]))]
    if op == "PINS": need(1); return [word(29, reg(a[0]))]
    if op == "WCHG":
        need(2, 3)
        return [word(30, reg(a[0]), imm=ranged(value(a[1], syms), 0, 0x3FFF, "mask") | flag_word(2, "to") << 14)]
    raise AsmError(f"unknown instruction '{op}'")


def assemble(text, defines=None):
    """Return (words, listing). The listing holds (address, word, clocks, source).

    `defines` replaces the values of .equ constants that the program declares.
    """
    defines = dict(defines or {})
    syms, items, pc = {}, [], 0
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split(";")[0].strip()
        try:
            while m := re.match(r"([A-Za-z_]\w*)\s*:\s*", line):
                if m[1] in syms:
                    raise AsmError(f"'{m[1]}' is defined twice")
                syms[m[1]] = pc
                line = line[m.end():]
            if not line:
                continue
            op, _, rest = line.partition(" ")
            args = [x.strip() for x in rest.split(",")] if rest.strip() else []
            if op == ".equ":
                if len(args) != 2:
                    raise AsmError(".equ takes a name and a value")
                if args[0] in syms:
                    raise AsmError(f"'{args[0]}' is defined twice")
                syms[args[0]] = defines.pop(args[0]) if args[0] in defines else value(args[1], syms)
                continue
            items.append((n, pc, op, args, raw.rstrip()))
            pc += len(args) if op == ".word" else 2 if op.upper() == "LI" else 1
        except AsmError as e:
            raise AsmError(f"line {n}: {e}") from None
    if defines:
        raise AsmError(f"the program has no .equ for {', '.join(defines)}")
    if pc > 512:
        raise AsmError(f"program is {pc} words, the memory holds 512")
    words, listing = [], []
    for n, at, op, args, raw in items:
        try:
            if op == ".word":
                ws = [ranged(value(x, syms), -(1 << 31), (1 << 32) - 1, "word") & 0xFFFFFFFF for x in args]
                clocks = "-"
            else:
                ws = encode(op.upper(), args, syms)
                clocks = "2" if op.upper() in TWO_CLOCKS or len(ws) == 2 else "1-2" if op.upper() in TAKEN_TWO else "1"
        except AsmError as e:
            raise AsmError(f"line {n}: {e}") from None
        for i, w in enumerate(ws):
            listing.append((at + i, w, clocks if i == 0 else "", raw if i == 0 else ""))
        words += ws
    return words, listing


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source")
    ap.add_argument("-o", "--output")
    ap.add_argument("-l", "--listing", action="store_true")
    ap.add_argument("-D", "--define", action="append", default=[], metavar="NAME=VALUE")
    o = ap.parse_args()
    try:
        words, listing = assemble(open(o.source).read(), {k: int(v, 0) for k, v in (d.split("=") for d in o.define)})
    except AsmError as e:
        sys.exit(f"{o.source}: {e}")
    if o.listing:
        for at, w, clocks, src in listing:
            print(f"{at:03x}  {w:08x}  {clocks:>3}  {src}")
    if o.output:
        with open(o.output, "w") as f:
            f.writelines(f"{w:08x}\n" for w in words)


if __name__ == "__main__":
    main()
