# Test for the bit-serial 2x2 systolic array
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../src/aigaio_pe_bs.v $(PWD)/../../src/aigaio_array_bs.v
COCOTB_TOPLEVEL = aigaio_array_bs
COCOTB_TEST_MODULES = test_array_bs
include $(shell cocotb-config --makefiles)/Makefile.sim
