# Sensor programs, faults and the stopwatch

One core plays a biomedical sensor and applies a fault at a chosen sample. The other core times how long the device under
test takes to raise its alarm. Everything here is firmware. It has been simulated, not measured on silicon, and it is a
test aid, not a medical device.

## Faults
Send one word to the sensor's queue: `type << 28 | length << 16 | delay`. Length and delay count samples. Length 0 lasts
until the next word, and the word 0 ends a fault. The next sample is prepared early, so a word can take effect up to one
sample later than its delay says. Samples count from when the sensor makes them ready. In the PPG program a transfer can
hold that up.

| Type | ECG program | PPG program |
|---|---|---|
| 1 detached | Lead-off bit (IN2P_OFF) set, channel 2 at `0x7FFFFF` | Both readings near zero (200 and 240 counts) |
| 2 dropped | DRDY does not fall | The write pointer stands still |
| 3 frozen | The last sample is repeated | The last sample is repeated |
| 4 bus stuck | DOUT stays low | SCL is held low |

The core's flag rises in the clock after the fault takes effect, and its marker pin (`uo[2]` or `uo[3]`) one clock later.

## Stopwatch
Send the longest wait in clocks once. Each fault then returns one word: the time in 20 ns clocks, `0xFFFFFFFF` for no
alarm, or `0xFFFFFFFE` if the alarm was already on. In simulation the result was within 1 clock of the time between the
start of the fault and the alarm edge, for 1,245 random alarms with both sensors ([fault campaign](fault_campaign.md)).
The shortest was 12 clocks. Two faults without a good sample between them count as one.

## What the ECG sensor leaves out (ADS1292R, TI SBAS502C)
- SCLK up to 1 MHz, and CS must fall 500 ns before the first SCLK edge. The real part accepts 20 MHz. At 1.1 MHz a read
  that overlaps a new sample can already lose a bit.
- 250 samples per second whatever CONFIG1 says. The part's reset value means 500.
- Channel 1 (respiration) reads zero. Gain, input selection and lead-off settings are stored and have no effect. The
  lead-off bit is reported even if LOFF_SENS is off.
- No START, RESET or CLK pins: use the START and RESET commands. STANDBY, WAKEUP and OFFSETCAL do nothing. STOP takes
  effect at once instead of finishing the conversion, and the first sample comes one period after START.
- START, STOP and RESET also work in continuous mode. The datasheet asks for SDATAC first.
- If CS stays low from 20 us after a sample, and a transfer is still running 10 us before the next one, that next sample
  repeats the last one and its fault. If CS always stays low, do not start a read in the 10 us before DRDY falls.
- **It forgives a mistake that the real part may not.** In continuous mode a read that overlaps a new sample still gives
  the older sample, whole. The datasheet forbids reading within 4 tCLK (8 us) of DRDY in this mode. A monitor that
  breaks this rule passes here.

## What the PPG sensor leaves out (MAX30102, 19-7740 rev 1)
- 100 samples per second whatever the settings say. No averaging, no almost-full, temperature or ambient-light interrupt.
- LED current, range and pulse width are stored and have no effect. Multi-LED mode always sends red, then infrared.
- The revision ID reads 0.
- A sample that falls due during a transfer is added when the transfer ends, and a fault that starts with it starts then.
  The stopwatch counts from that moment.

## Recordings
Both are resampled, tilted so that the end meets the beginning, and looped. `tools/wave.py` repeats the conversion.

- **ECG:** MIT-BIH Arrhythmia Database, record 208, lead MLII, 22.46 s to 23.53 s: one normal and one ventricular beat.
  Moody GB, Mark RG. The impact of the MIT-BIH Arrhythmia Database. IEEE Eng in Med and Biol 20(3):45-50 (2001).
  <https://doi.org/10.13026/C2F305>. Steps are 12.3 uV.
- **PPG:** BIDMC PPG and Respiration Dataset, record bidmc01, PLETH, 0.24 s to 1.50 s: two pulses. Pimentel MAF et al.
  Toward a robust estimation of respiratory rate from pulse oximeters. IEEE Trans Biomed Eng 64(8):1914-1923 (2016).
  <https://doi.org/10.13026/C2208R>. The dataset has one optical signal, used here for infrared. **The red channel is made
  up from it, so no oxygen saturation can be computed from these readings.**

Both come from PhysioNet (Goldberger AL et al. Circulation 101(23):e215-e220, 2000) under the
[Open Data Commons Attribution License 1.0](https://opendatacommons.org/licenses/by/1-0/).
