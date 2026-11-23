# Unit test for the bit-serial PE
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../src/aigaio_pe_bs.v
COCOTB_TOPLEVEL = aigaio_pe_bs
COCOTB_TEST_MODULES = test_pe_bs
include $(shell cocotb-config --makefiles)/Makefile.sim
