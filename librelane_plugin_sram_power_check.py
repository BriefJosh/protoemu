# SPDX-License-Identifier: Apache-2.0
"""LibreLane plugin: check the power grid against the SRAM's real metal.

The LEF outline of each IHP SRAM has a Metal4 obstruction between its VDD! and VDDARRAY! columns. The GDS has no metal
there. Since LibreLane 3.1.0.dev8, OpenROAD's power check reports every power stripe that crosses it as a short
(PSM-0043, PSM-0069): https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/1

Project.SramIRDropReport replaces OpenROAD.IRDropReport. It rebuilds the finished layout in a scratch database, with a
check-only outline that leaves out the obstructions with no GDS metal in or within the minimum spacing of them, and runs
the same check on that. All other obstructions and all pins stay, so real shorts and unpowered pins are still errors.
The step has no layout output: the design, the PDK's LEF and the GDS are not changed, and LVS and DRC never see the
scratch files. The idea of a check-only view comes from issue 3 of the same repository.
"""
import os
import re

import klayout.db as kdb
from librelane.common import Path
from librelane.logging import info
from librelane.state import DesignFormat, State
from librelane.steps import OpenROAD, Step, StepException

LAYER, GDS_LAYER = "Metal4", (50, 0)
SPACING_UM = 0.21      # Metal4 minimum spacing
DBU_PER_UM = 1000


def split_outline(lef, name, is_hollow):
    """Remove the hollow LAYER obstructions of macro `name` from LEF text. Returns (text, removed, kept)."""
    macro = re.search(rf"^MACRO {re.escape(name)}\n(.*?)^END {re.escape(name)}", lef, re.S | re.M)
    if macro is None:
        raise StepException(f"macro {name} not found in its LEF")
    obs = re.search(r"^\s*OBS\s*\n(.*?)^\s*END\s*$", macro[1], re.S | re.M)
    if obs is None:
        return lef, 0, 0
    out, layer, removed, kept = [], None, 0, 0
    for line in obs[1].splitlines(keepends=True):
        w = line.split()
        if w[:1] == ["LAYER"]:
            layer = w[1]
        elif layer == LAYER and w:
            if w[0] != "RECT":
                raise StepException(f"{name}: cannot handle a {w[0]} obstruction on {LAYER}")
            if is_hollow([round(float(v) * DBU_PER_UM) for v in w[1:5]]):
                removed += 1
                continue
            kept += 1
        out.append(line)
    start = macro.start(1) + obs.start(1)
    return lef[:start] + "".join(out) + lef[start + len(obs[1]):], removed, kept


def gds_metal(gds_path, name):
    layout = kdb.Layout()
    layout.read(gds_path)
    if abs(layout.dbu * DBU_PER_UM - 1) > 1e-9:
        raise StepException(f"{gds_path}: unexpected database unit {layout.dbu}")
    cell, index = layout.cell(name), layout.find_layer(*GDS_LAYER)
    if cell is None or index is None:
        raise StepException(f"{gds_path}: no cell {name} or no layer {GDS_LAYER}")
    metal = kdb.Region(cell.begin_shapes_rec(index)).merged()
    if metal.is_empty():
        raise StepException(f"{gds_path}: no metal on layer {GDS_LAYER}, so nothing can be concluded from it")
    return metal


def check_only_lef(lef_path, gds_path, name):
    metal, margin = gds_metal(gds_path, name), round(SPACING_UM * DBU_PER_UM)
    with open(lef_path) as f:
        text = f.read()
    return split_outline(text, name, lambda r: (kdb.Region(kdb.Box(*r).enlarged(margin, margin)) & metal).is_empty())


@Step.factory.register()
class SramIRDropReport(OpenROAD.IRDropReport):
    id = "Project.SramIRDropReport"
    name = "IR Drop Report With the SRAM's Real Metal"
    inputs = OpenROAD.IRDropReport.inputs + [DesignFormat.DEF]

    def run(self, state_in, **kwargs):
        lefs = [str(self.toolbox.filter_views(self.config, self.config["TECH_LEFS"])[0])]
        lefs += [str(p) for p in self.config["CELL_LEFS"]] + [str(p) for p in self.config["PAD_LEFS"] or []]
        expect, scratch = [], os.path.join(self.step_dir, "power_check_only.odb")
        for name, macro in (self.config["MACROS"] or {}).items():
            if not name.startswith("RM_IHPSG13_"):
                lefs += [str(p) for p in macro.lef]
                continue
            text, removed, kept = check_only_lef(str(macro.lef[0]), str(macro.gds[0]), name)
            info(f"{name}: {removed} of {removed + kept} {LAYER} obstructions have no metal in the GDS")
            path = os.path.join(self.step_dir, f"{name}.power_check_only.lef")
            with open(path, "w") as f:
                f.write(text)
            lefs.append(path)
            expect += [name, LAYER, str(kept)]
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sram_power_view.tcl")
        env = {**os.environ, "VIEW_LEFS": " ".join(lefs), "VIEW_DEF": str(state_in[DesignFormat.DEF]),
               "VIEW_ODB": scratch, "VIEW_EXPECT": " ".join(expect)}
        self.run_subprocess(["openroad", "-exit", "-no_splash", script], env=env,
                            log_to=os.path.join(self.step_dir, "power_check_view.log"))
        checked = State(state_in, overrides={DesignFormat.ODB: Path(scratch)}, metrics=state_in.metrics)
        try:
            return super().run(checked, **kwargs)
        finally:
            os.remove(scratch)     # so that nothing can use it by mistake
