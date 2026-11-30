# Test for the bit-serial MXINT8 pe
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../src/aigaio_pe_mx.v
COCOTB_TOPLEVEL = aigaio_pe_mx
COCOTB_TEST_MODULES = test_pe_mx
include $(shell cocotb-config --makefiles)/Makefile.sim
