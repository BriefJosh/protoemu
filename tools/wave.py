#!/usr/bin/env python3
"""Turn a piece of a PhysioNet recording into .word data for the sensor programs.

The excerpt is resampled, its ends are joined so that it can loop, and two samples or two channels go into each word.

Usage: wave.py ecg DIR   needs 208.dat from https://physionet.org/content/mitdb/1.0.0/
       wave.py ppg DIR   needs bidmc01.dat from https://physionet.org/content/bidmc/1.0.0/
"""
import sys
from pathlib import Path


def format_212(data, channel):
    """Two 12-bit signals packed into three bytes (MIT-BIH)."""
    out = []
    for i in range(0, len(data) - 2, 3):
        v = data[i + 2] | (data[i + 1] & 0xF0) << 4 if channel else data[i] | (data[i + 1] & 0x0F) << 8
        out.append(v - 4096 if v > 2047 else v)
    return out


def format_16(data, channel, channels):
    """Interleaved 16-bit little-endian signals (BIDMC)."""
    step = 2 * channels
    return [int.from_bytes(data[i:i + 2], "little", signed=True) for i in range(2 * channel, len(data) - 1, step)]


def excerpt(samples, start, stop, rate_in, rate_out):
    """Samples from start up to stop at the new rate, tilted so that the end meets the beginning."""
    count = round((stop - start) * rate_out / rate_in)
    tilt = samples[stop] - samples[start]
    out = []
    for k in range(count):
        at = start + k * (stop - start) / count
        i = int(at)
        out.append(samples[i] + (at - i) * (samples[i + 1] - samples[i]) - tilt * k / count)
    return out


def words(values, per_line=8):
    return "\n".join("        .word " + ", ".join(f"0x{v:08X}" for v in values[i:i + per_line])
                     for i in range(0, len(values), per_line))


def ecg(folder):
    """One normal and one ventricular beat, lead MLII. One unit is 256 ADS1292R codes, 12.3 uV at gain 6."""
    raw = format_212((folder / "208.dat").read_bytes(), 0)
    mv = [(v - 1024) / 200 for v in raw[:20000]]
    beat = excerpt(mv, *ECG_CUT, 360, 250)
    codes_per_mv = 6 * 2 ** 23 / 2420
    s = [round(v * codes_per_mv / 256) & 0xFFFF for v in beat]
    s += s[-1:] * (len(s) % 2)
    return [s[i + 1] << 16 | s[i] for i in range(0, len(s), 2)]


def ppg(folder):
    """Two pulses, last sample first. Each word is {red, infrared}, in units of 4 counts.

    Only one optical signal was recorded. It becomes the infrared channel, upside down because a reflective sensor
    reads less light when the vessel is full. The red channel is made up: the same shape at half the size.
    """
    raw = format_16((folder / "bidmc01.dat").read_bytes(), 1, 5)
    pulse = excerpt(raw[:20000], *PPG_CUT, 125, 100)
    lo, hi = min(pulse), max(pulse)
    x = [(v - lo) / (hi - lo) for v in pulse]
    return [round(20000 - 200 * v) << 16 | round(25000 - 400 * v) for v in reversed(x)]


ECG_CUT = (8087, 8472)
PPG_CUT = (30, 188)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("ecg", "ppg"):
        sys.exit(__doc__)
    data = {"ecg": ecg, "ppg": ppg}[sys.argv[1]](Path(sys.argv[2]))
    print(f"; {len(data)} words from tools/wave.py {sys.argv[1]}\n{words(data)}")
