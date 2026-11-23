# Test for the 2x2 AigaioNPU systolic array
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../src/aigaio_pe.v $(PWD)/../../src/aigaio_array.v
COCOTB_TOPLEVEL = aigaio_array
COCOTB_TEST_MODULES = test_array
include $(shell cocotb-config --makefiles)/Makefile.sim
