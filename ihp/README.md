# AigaioNPU on IHP SG13G2

Layout of `aigaio_core_ihp`: the 2x2 MX array fed by a FIFO built on IHP's open-source
64x32 two-port SRAM. It is a block for a larger chip, so it has no pad ring yet.

```
in_data --> [SRAM FIFO] --> [feeder] --> [2x2 array] --> acc00..acc11
```

| Tool | Version |
|---|---|
| LibreLane | 3.1.0 (container) |
| PDK | [IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) `e73adb4045731ddec21634146d536380057f6a26` |
| Simulation | Icarus Verilog, cocotb 2.1.0 |

## Reproduce

Needs Docker. LibreLane downloads the PDK by itself.

```
pip install librelane==3.1.0
librelane --dockerized --pdk ihp-sg13g2 ihp/config.yaml
```

Tests (the path to the repo must not contain spaces):

```
pip install -r test/requirements.txt
cd test/ihp_core
make COCOTB_TOPLEVEL=aigaio_sram_fifo COCOTB_TEST_MODULES=test_sram_fifo
make
```

The [ihp workflow](../.github/workflows/ihp.yaml) runs both and uploads the layout and its
DRC and LVS reports.
