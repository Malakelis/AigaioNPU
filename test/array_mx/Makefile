# Test for the bit-serial MXINT8 array
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../src/aigaio_pe_mx.v $(PWD)/../../src/aigaio_array_mx.v
COCOTB_TOPLEVEL = aigaio_array_mx
COCOTB_TEST_MODULES = test_array_mx
include $(shell cocotb-config --makefiles)/Makefile.sim
