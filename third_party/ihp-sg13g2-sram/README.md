# IHP SG13G2 two-port SRAM (simulation models)

Unmodified copies from [IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK),
`ihp-sg13g2/libs.ref/sg13g2_sram/verilog/`, commit `e73adb4045731ddec21634146d536380057f6a26`.
Apache-2.0, Copyright 2023 IHP PDK Authors.

For simulation only. The layout flow takes LEF, GDS, Liberty and CDL from the PDK itself.
Compile with `-DFUNCTIONAL`: the timing version relies on delayed `$setuphold` signals.
