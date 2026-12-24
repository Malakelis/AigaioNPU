# Tests of the NPU against the golden model. Needs Icarus Verilog, cocotb and numpy.
# SPDX-License-Identifier: Apache-2.0
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
NPU = $(abspath $(CURDIR)/..)
VERILOG_SOURCES = $(sort $(wildcard $(NPU)/rtl/*.v))
ifdef CHIP
# make CHIP=1: the whole chip, through its pads
VERILOG_SOURCES += $(sort $(wildcard $(NPU)/chip/*.v)) $(NPU)/test/pads.v
COCOTB_TOPLEVEL = aigaio_npu_chip
COCOTB_TEST_MODULES = test_chip
else
COCOTB_TOPLEVEL = aigaio_npu
COCOTB_TEST_MODULES ?= test_npu
endif
SIM_BUILD = sim_build/$(COCOTB_TOPLEVEL)
export PYTHONPATH := $(NPU)/model:$(NPU)/nets:$(NPU)/test:$(PYTHONPATH)
SEEDS ?= 200
FIRST_SEED ?= 0
export SEEDS FIRST_SEED
include $(shell cocotb-config --makefiles)/Makefile.sim

# The PE on its own: every pair of inputs in every number format
.PHONY: pe
pe:
	mkdir -p sim_build
	iverilog -g2005 -o sim_build/tb_pe.vvp tb_pe.v $(addprefix $(NPU)/rtl/aigaio_npu_,pe.v arith.v decode.v)
	vvp sim_build/tb_pe.vvp | tee sim_build/tb_pe.log
	grep -q PASS sim_build/tb_pe.log
