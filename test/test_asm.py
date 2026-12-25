"""Plain pytest checks for the assembler. No simulator needed."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
from asm import AsmError, assemble  # noqa: E402


@pytest.mark.parametrize("text,word", [
    ("HALT", 0x00000000),
    ("LDI r1, 0x1234", 0x09001234),
    ("ADD r1, r2, r3", 0x194C0000),
    ("ADD r1, r2, -1", 0x1941FFFF),
    ("LD r3, [r1+4]", 0x53200004),
    ("DJNZ r2, 5", 0x82000005),
    ("PIN 2, toggle", 0x90030002),
    ("OUT r1, 0, msb", 0x99000010),
    ("WAIT 8, rise, to", 0xA8020028),
    ("WCHG r0, 3, to", 0xF0004003),
    ("PUSH r1, nb", 0xD1010000),
])
def test_encoding(text, word):
    assert assemble(text)[0] == [word]


def test_labels_constants_and_li():
    words, _ = assemble(".equ N, 10 / 3\nJMP end\nLI r1, 0xDEADBEEF\nend: LDI r2, N")
    assert words == [0x60000003, 0x0900BEEF, 0x1100DEAD, 0x0A000003]


@pytest.mark.parametrize("text", [
    "NOPE", "LDI r9, 1", "LDI r1, 70000", "ADD r1, r2, 40000", "PIN 8, low", "WAIT 1, up", "JMP nowhere",
    "a: HALT\na: HALT", "LDI r1", "WAIT 1, low, soon", "\n".join(["HALT"] * 513),
])
def test_errors(text):
    with pytest.raises(AsmError):
        assemble(text)


def test_defines_replace_equ():
    assert assemble(".equ N, 1\nLDI r1, N", {"N": 7})[0] == [0x09000007]
    with pytest.raises(AsmError):
        assemble("HALT", {"N": 7})
