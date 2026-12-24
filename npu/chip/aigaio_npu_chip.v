/*
 * AigaioNPU 8x8 - the chip, with IHP's open-source pad cells
 * Copyright (c) 2026 Anthony Georgis
 * SPDX-License-Identifier: Apache-2.0
 *
 * 40 pads: 24 signals, 4 pairs of core supply (1.2 V), 4 pairs of pad supply (3.3 V).
 */
`default_nettype none

module aigaio_npu_chip (
`ifdef USE_POWER_PINS
    inout wire       IOVDD,
    inout wire       IOVSS,
    inout wire       VDD,
    inout wire       VSS,
`endif
    inout wire       clk_PAD,
    inout wire       rst_n_PAD,
    inout wire       io_clk_PAD,
    inout wire [7:0] in_data_PAD,
    inout wire       in_valid_PAD,
    inout wire       in_ready_PAD,
    inout wire [7:0] out_data_PAD,
    inout wire       out_valid_PAD,
    inout wire       out_ready_PAD,
    inout wire       busy_PAD
);

`ifdef USE_POWER_PINS
  `define PAD_POWER .iovdd(IOVDD), .iovss(IOVSS), .vdd(VDD), .vss(VSS),
  `define PAD_POWER_ONLY .iovdd(IOVDD), .iovss(IOVSS), .vdd(VDD), .vss(VSS)
`else
  `define PAD_POWER
  `define PAD_POWER_ONLY
`endif

  wire       clk, rst_n, io_clk, in_valid, in_ready, out_valid, out_ready, busy;
  wire [7:0] in_data, out_data;

  (* keep *) sg13g2_IOPadVdd   vdd0_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVss   vss0_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVdd iovdd0_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVss iovss0_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVdd   vdd1_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVss   vss1_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVdd iovdd1_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVss iovss1_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVdd   vdd2_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVss   vss2_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVdd iovdd2_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVss iovss2_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVdd   vdd3_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadVss   vss3_pad    (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVdd iovdd3_pad  (`PAD_POWER_ONLY);
  (* keep *) sg13g2_IOPadIOVss iovss3_pad  (`PAD_POWER_ONLY);

  sg13g2_IOPadIn      clk_pad       (`PAD_POWER .p2c(clk), .pad(clk_PAD));
  sg13g2_IOPadIn      rst_n_pad     (`PAD_POWER .p2c(rst_n), .pad(rst_n_PAD));
  sg13g2_IOPadIn      io_clk_pad    (`PAD_POWER .p2c(io_clk), .pad(io_clk_PAD));
  sg13g2_IOPadIn      in_data0_pad  (`PAD_POWER .p2c(in_data[0]), .pad(in_data_PAD[0]));
  sg13g2_IOPadIn      in_data1_pad  (`PAD_POWER .p2c(in_data[1]), .pad(in_data_PAD[1]));
  sg13g2_IOPadIn      in_data2_pad  (`PAD_POWER .p2c(in_data[2]), .pad(in_data_PAD[2]));
  sg13g2_IOPadIn      in_data3_pad  (`PAD_POWER .p2c(in_data[3]), .pad(in_data_PAD[3]));
  sg13g2_IOPadIn      in_data4_pad  (`PAD_POWER .p2c(in_data[4]), .pad(in_data_PAD[4]));
  sg13g2_IOPadIn      in_data5_pad  (`PAD_POWER .p2c(in_data[5]), .pad(in_data_PAD[5]));
  sg13g2_IOPadIn      in_data6_pad  (`PAD_POWER .p2c(in_data[6]), .pad(in_data_PAD[6]));
  sg13g2_IOPadIn      in_data7_pad  (`PAD_POWER .p2c(in_data[7]), .pad(in_data_PAD[7]));
  sg13g2_IOPadIn      in_valid_pad  (`PAD_POWER .p2c(in_valid), .pad(in_valid_PAD));
  sg13g2_IOPadOut30mA in_ready_pad  (`PAD_POWER .c2p(in_ready), .pad(in_ready_PAD));
  sg13g2_IOPadOut30mA out_data0_pad (`PAD_POWER .c2p(out_data[0]), .pad(out_data_PAD[0]));
  sg13g2_IOPadOut30mA out_data1_pad (`PAD_POWER .c2p(out_data[1]), .pad(out_data_PAD[1]));
  sg13g2_IOPadOut30mA out_data2_pad (`PAD_POWER .c2p(out_data[2]), .pad(out_data_PAD[2]));
  sg13g2_IOPadOut30mA out_data3_pad (`PAD_POWER .c2p(out_data[3]), .pad(out_data_PAD[3]));
  sg13g2_IOPadOut30mA out_data4_pad (`PAD_POWER .c2p(out_data[4]), .pad(out_data_PAD[4]));
  sg13g2_IOPadOut30mA out_data5_pad (`PAD_POWER .c2p(out_data[5]), .pad(out_data_PAD[5]));
  sg13g2_IOPadOut30mA out_data6_pad (`PAD_POWER .c2p(out_data[6]), .pad(out_data_PAD[6]));
  sg13g2_IOPadOut30mA out_data7_pad (`PAD_POWER .c2p(out_data[7]), .pad(out_data_PAD[7]));
  sg13g2_IOPadOut30mA out_valid_pad (`PAD_POWER .c2p(out_valid), .pad(out_valid_PAD));
  sg13g2_IOPadIn      out_ready_pad (`PAD_POWER .p2c(out_ready), .pad(out_ready_PAD));
  sg13g2_IOPadOut30mA busy_pad      (`PAD_POWER .c2p(busy), .pad(busy_PAD));

  (* keep *) aigaio_npu_soc u_soc (
      .clk(clk), .rst_n(rst_n), .io_clk(io_clk),
      .in_data(in_data), .in_valid(in_valid), .in_ready(in_ready),
      .out_data(out_data), .out_valid(out_valid), .out_ready(out_ready),
      .busy(busy)
  );

endmodule

`default_nettype wire
