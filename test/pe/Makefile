# Unit test for one AigaioNPU processing element
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../src/aigaio_pe.v
COCOTB_TOPLEVEL = aigaio_pe
COCOTB_TEST_MODULES = test_pe
include $(shell cocotb-config --makefiles)/Makefile.sim
