# Run everything: make            Run one group: make GROUP=test_uart
# Run all groups at once: make -j4 parallel
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = tt_um_briefjosh_protoemu.v host.v core.v pins.v fifo.v imem.v sram_bb.v
GROUPS_ALL = test_host test_core test_uart test_spi test_i2c test_ecg test_ppg test_scenario test_sigrok test_campaign test_demo_board test_ps2 test_lockstep

COMPILE_ARGS += -DFUNCTIONAL -DSIM -I$(SRC_DIR)
VERILOG_SOURCES += $(PWD)/sram_model/RM_IHPSG13_1P_512x32_c2_bm_bist.v $(PWD)/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v

ifneq ($(GATES),yes)
KIND = rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
else
KIND = gl
COMPILE_ARGS += -DGL_TEST
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v
endif

VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb
empty :=
space := $(empty) $(empty)
comma := ,
ifdef GROUP
COCOTB_TEST_MODULES = $(GROUP)
SIM_BUILD = sim_build/$(KIND)_$(GROUP)
COCOTB_RESULTS_FILE = $(PWD)/results_$(GROUP).xml
else
COCOTB_TEST_MODULES = $(subst $(space),$(comma),$(GROUPS_ALL))
SIM_BUILD = sim_build/$(KIND)
COCOTB_RESULTS_FILE = $(PWD)/results.xml
endif
export COCOTB_RESULTS_FILE

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: parallel $(GROUPS_ALL)
parallel: $(GROUPS_ALL)
$(GROUPS_ALL):
	rm -f results_$@.xml          # with -j, a result left from the last run would make cocotb skip the simulation
	$(MAKE) GROUP=$@ sim
