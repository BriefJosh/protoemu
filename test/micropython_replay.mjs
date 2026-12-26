// Runs the unchanged hostproto.py and demo_board.py in MicroPython. Every pin write must match a run against the Verilog.
//   make GROUP=test_demo_board TRACE=$PWD/trace.txt
//   python ../tools/asm.py ../firmware/ecg_ads1292r.s -D PERIOD=10000 -o ecg.hex
//   python ../tools/asm.py ../firmware/stopwatch.s -o stopwatch.hex
//   npm install @micropython/micropython-webassembly-pyscript@1.29.0-6
//   node micropython_replay.mjs .. trace.txt .
import fs from "fs";
import { loadMicroPython } from "@micropython/micropython-webassembly-pyscript";
const [repo, trace, hex] = process.argv.slice(2);
const mp = await loadMicroPython({ heapsize: 400 * 1024, stdout: (l) => console.log(l) });
for (const [n, p] of [["hostproto.py", `${repo}/tools/hostproto.py`], ["demo_board.py", `${repo}/tools/demo_board.py`],
  ["ecg.hex", `${hex}/ecg.hex`], ["stopwatch.hex", `${hex}/stopwatch.hex`], ["trace.txt", trace]])
  mp.FS.writeFile("/" + n, fs.readFileSync(p));
mp.runPython(`
import sys
print(sys.implementation)
sys.path.insert(0, "/")
class T:                                  # streams the trace, so that it does not use the small heap
    def __init__(self): self.f = open("/trace.txt"); self.n = 0
    def next(self, kind):
        k, v = self.f.readline().split(); self.n += 1
        if k != kind: raise RuntimeError("step %d: script did %s, trace has %s" % (self.n, kind, k))
        return int(v)
t = T()
def put(kind):
    def f(v):
        want = t.next(kind)
        if v != want: raise RuntimeError("step %d: %s wrote %d, trace has %d" % (t.n, kind, v, want))
    return f
class M: pass
plat = M(); plat.write_ui_in_byte = put("ui"); plat.write_uio_byte = put("uio")
plat.read_uo_out_byte = lambda: t.next("uo?"); plat.read_uio_byte = lambda: t.next("uio?")
class TT:
    mode = 1
    def __init__(self): self.shuttle = self; self.uio_oe_pico = M()
    def get(self, name): print("design", name); return self
    def enable(self): pass
    def clock_project_PWM(self, hz): print("clock", hz)
    def reset_project(self, on): print("reset", on)
board = TT()
def mod(**kw):
    m = M()
    for k in kw: setattr(m, k, kw[k])
    return m
sys.modules["ttboard.util.platform"] = plat
sys.modules["ttboard.util"] = mod(platform=plat)
sys.modules["ttboard"] = mod(util=sys.modules["ttboard.util"])
sys.modules["ttboard.demoboard"] = mod(DemoBoard=mod(get=lambda: board))
sys.modules["ttboard.mode"] = mod(RPMode=mod(ASIC_RP_CONTROL=1))
sys.modules["ttboard"].demoboard = sys.modules["ttboard.demoboard"]; sys.modules["ttboard"].mode = sys.modules["ttboard.mode"]
import demo_board
demo_board.main(2)
rest = len(t.f.read())
print("%d steps match, %d characters of the trace left over" % (t.n, rest))
if rest: raise RuntimeError("the script stopped early")
`);
