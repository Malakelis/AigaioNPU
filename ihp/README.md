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

## DRC and the SRAM

| Check | Our logic, routing and power grid | Inside IHP's SRAM |
|---|---|---|
| KLayout, with IHP's main rule set | checked | checked |
| Magic | checked | **not checked** |

With the full SRAM loaded, Magic reports 49,570 errors, all of them inside the SRAM and none
in our layout ([run](https://github.com/Malakelis/AigaioNPU/actions/runs/51420564912)). IHP tracked
Magic's SRAM errors in [IHP-Open-PDK issue 794](https://github.com/IHP-GmbH/IHP-Open-PDK/issues/794).
KLayout finds no errors in the same layout, SRAM included.

So Magic's DRC loads [an outline of the SRAM](maglef/RM_IHPSG13_2P_64x32_c2.mag) instead: its pins,
power straps and blockages, taken from IHP's LEF. The layout itself still contains the real SRAM.
To rebuild the outline from the LEF in the PDK:

```
python3 ihp/make_sram_outline.py RM_IHPSG13_2P_64x32_c2.lef ihp/maglef/RM_IHPSG13_2P_64x32_c2.mag
```
