# Tests for the SRAM-fed core, run against IHP's own SRAM model
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
ROOT = $(PWD)/../..
VERILOG_SOURCES = $(ROOT)/third_party/ihp-sg13g2-sram/RM_IHPSG13_2P_core_behavioral_ideal.v \
                  $(ROOT)/third_party/ihp-sg13g2-sram/RM_IHPSG13_2P_64x32_c2.v \
                  $(ROOT)/src/ihp/aigaio_sram_fifo.v $(ROOT)/src/ihp/aigaio_feeder.v \
                  $(ROOT)/src/ihp/aigaio_core_ihp.v \
                  $(ROOT)/src/aigaio_pe_mx.v $(ROOT)/src/aigaio_array_mx.v
COMPILE_ARGS += -DFUNCTIONAL
COCOTB_TOPLEVEL ?= aigaio_core_ihp
COCOTB_TEST_MODULES ?= test_ihp_core
SIM_BUILD = sim_build/$(COCOTB_TOPLEVEL)
include $(shell cocotb-config --makefiles)/Makefile.sim
