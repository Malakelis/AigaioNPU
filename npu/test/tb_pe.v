/*
 * Exhaustive test of the decoder and the PE: every pair of bytes in every pair of types,
 * then random accumulations with block-exponent offsets.
 * SPDX-License-Identifier: Apache-2.0
 *
 *   make pe
 */
`timescale 1ns/1ps
`default_nettype none

module tb_pe;
  reg         clk_mul = 0, clk_acc = 0, clk_ofs = 0;
  reg  [2:0]  a_type, w_type;
  reg  [7:0]  a_byte, w_byte;
  reg         first;
  reg  [2:0]  a_ofs, w_ofs;
  wire [9:0]  a, w;
  wire signed [27:0] acc;                      // as wide as on the chip

  wire        wide = w_type[2] & ~a_type[2];   // 4-bit weights with 8-bit activations
  reg         half;

  aigaio_npu_decode u_a (.dtype(a_type), .wide(1'b0), .half(1'b0), .swap(1'b0), .zero(1'b0), .data(a_byte), .q(a));
  aigaio_npu_decode u_w (.dtype(w_type), .wide(wide), .half(half), .swap(1'b1), .zero(1'b0), .data(w_byte), .q(w));
  aigaio_npu_pe #(.ACC_W(28)) u_pe (.clk_mul(clk_mul), .clk_acc(clk_acc), .clk_ofs(clk_ofs), .mode4(a_type[2]), .a(a), .w(w),
                          .first(first), .a_ofs(a_ofs), .w_ofs(w_ofs), .acc(acc));

  // The value of one element, times 2 for FP4 (worked out from the E2M1 definition)
  function integer value(input [2:0] t, input [7:0] v);
    integer e, m, mag;
    begin
      case (t)
        3'd0: value = v[7] ? v - 256 : v;
        3'd1: value = v;
        3'd4: value = v[3] ? v[3:0] - 16 : v[3:0];
        3'd5: value = v[3:0];
        3'd6: begin
          e = v[2:1]; m = v[0];
          mag = (e == 0) ? m : (2 + m) << (e - 1);   // 2 * (1 + m/2) * 2^(e-1), or 2 * m/2
          value = v[3] ? -mag : mag;
        end
        default: value = 0;
      endcase
    end
  endfunction

  // What one beat should add
  function integer beat(input [2:0] ta, input [2:0] tw, input [7:0] x, input [7:0] y, input h);
    if (ta[2])      beat = 16 * (value(ta, {4'd0, x[3:0]}) * value(tw, {4'd0, y[3:0]})
                               + value(ta, {4'd0, x[7:4]}) * value(tw, {4'd0, y[7:4]}));
    else if (tw[2]) beat = value(ta, x) * value(tw, {4'd0, h ? y[7:4] : y[3:0]});
    else            beat = value(ta, x) * value(tw, y);
  endfunction

  integer i, k, n, want, errors, checks;

  // One beat: clock the product register, then the shift, then the total
  task tick;
    begin
      #1 clk_mul = 1; #1 clk_mul = 0;
      #1 clk_ofs = 1; #1 clk_ofs = 0;
      #1 clk_acc = 1; #1 clk_acc = 0;
    end
  endtask

  task all_pairs(input [2:0] ta, input [2:0] tw);
    begin
      a_type = ta; w_type = tw; first = 1; a_ofs = 0; w_ofs = 0; half = 0;
      for (i = 0; i < 65536; i = i + 1) begin
        {a_byte, w_byte} = i[15:0];
        tick;
        want = beat(ta, tw, a_byte, w_byte, half);
        checks = checks + 1;
        if (acc !== want[27:0]) begin
          errors = errors + 1;
          if (errors < 10) $display("type %0d x %0d: %h * %h gave %0d, want %0d", ta, tw, a_byte, w_byte, acc, want);
        end
      end
    end
  endtask

  // Random runs of 40 beats with random block-exponent offsets
  task random_runs(input [2:0] ta, input [2:0] tw, input integer runs);
    for (n = 0; n < runs; n = n + 1) begin
      a_type = ta; w_type = tw; want = 0;
      for (k = 0; k < 40; k = k + 1) begin
        a_byte = $random; w_byte = $random; half = $random; a_ofs = $random; w_ofs = $random;
        first = (k == 0);
        tick;
        want = want + (beat(ta, tw, a_byte, w_byte, half) <<< ({1'b0, a_ofs} + w_ofs));
        checks = checks + 1;
        if (acc !== want[27:0]) begin
          errors = errors + 1;
          if (errors < 10) $display("run %0d beat %0d: total %0d, want %0d", n, k, acc, want);
        end
      end
    end
  endtask

  initial begin
    errors = 0; checks = 0;
    all_pairs(0, 0); all_pairs(1, 0);
    all_pairs(4, 4); all_pairs(5, 4); all_pairs(6, 6); all_pairs(5, 6); all_pairs(4, 6); all_pairs(6, 4);
    all_pairs(0, 4); all_pairs(1, 6);
    random_runs(0, 0, 300); random_runs(1, 0, 300); random_runs(6, 6, 300); random_runs(5, 4, 300);
    random_runs(0, 6, 300); random_runs(1, 4, 300);
    $display("%0d checks, %0d errors", checks, errors);
    if (errors == 0) $display("PASS"); else $display("FAIL");
    $finish;
  end
endmodule
