# SPDX-FileCopyrightText: 2026 Anthony Georgis
# SPDX-License-Identifier: Apache-2.0
"""Do the tests notice bugs? Plants one small bug at a time in a copy of the RTL and runs the
tests on it. A bug that goes unnoticed shows a hole in the tests.

    python mutants.py [parallel jobs]
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

NPU = pathlib.Path(__file__).resolve().parents[1]

TESTS = ("random_programs", "host_port", "queue_and_flags", "host_against_outputs", "tall_image")

# file, original text, bug, what it is
MUTANTS = [
    ("decode", "nibble = {v[3], 4'd12};", "nibble = {v[3], 4'd10};", "FP4: 6 read as 5"),
    ("decode", "half ? e1 : e0", "half ? e0 : e1", "4-bit weights in the wrong order"),
    ("decode", "data[7] & ~dtype[0]", "data[7]", "UINT8 read as signed"),
    ("pe", ".b(p10 ^ {8{flip}})", ".b(p10)", "4-bit mode: sign of the second product lost"),
    ("pe", ".ci(flip), .s(mid)", ".ci(1'b0), .s(mid)", "4-bit mode: negation off by one"),
    ("pe", "{by2, {4{neg_q}}}", "{by2, 4'd0}", "shifting a negative product fills in zeros"),
    ("pe", "shift <= a_ofs + w_ofs;", "shift <= {1'b0, a_ofs + w_ofs};", "sum of the scales cut to 3 bits"),
    ("pe", ".ci(neg_q), .s(next)", ".ci(1'b0), .s(next)", "negative products off by one"),
    ("array", ".en(acc_en[i])", ".en(mul_en[i])", "accumulator clocked one beat early"),
    ("array", ".w_ofs(w_ofs[3*j+:3])", ".w_ofs(w_ofs[3*i+:3])", "weight scale taken from the wrong column"),
    ("operands", "(from[4:3] == 2'b00)", "~from[4]", "lanes beyond the right edge wrap around"),
    ("operands", ".zero(~in_image[i] | a_flush[i])", ".zero(~in_image[i])", "blocks below the reference are not dropped"),
    ("operands", ".zero(w_flush[i])", ".zero(1'b0)", "the same for weights"),
    ("operands", "|a_next[10*i+:8]", "|a_next[10*i+:4]", "zero check misses the upper half"),
    ("operands", "ofs_en <= hdr;", "ofs_en <= hdr & ~clr;", "the array keeps the scales of the previous layer"),
    ("arith", "c0 | (c1 & c[k])", "c0", "carry lost behind a group of ones"),
    ("arith", "c[k] ? s1 : s0", "s0", "carry into a group lost"),
    ("output", "{7'd0, prm_3} << col_3", "{7'd0, prm_3} << col_4", "previous column read out"),
    ("operands", "a_mx & ~clr & in_image[i]", "a_mx & in_image[i]", "scales of the previous layer kept"),
    ("round", "mag >= 5'd10", "mag >= 5'd11", "FP4 rounds 2.5 down"),
    ("round", "| {8{~neg & ~fits_9}}", "", "UINT8 wraps instead of saturating"),
    ("round", "(v[4:3] == {2{neg}})", "(v[4] == neg)", "INT4 wraps instead of saturating"),
    ("round", "{{7{neg}}, sum[31:16]}", "{7'd0, sum[31:16]}", "shift without the sign"),
    ("output", "prm_6 & (~o_type[2] | col_6[0])", "prm_6", "4-bit outputs written twice"),
    ("output", "{q[7:4], o_data[8*i+4+:4]}", "{o_data[8*i+:4], q[7:4]}", "4-bit outputs in the wrong order"),
    ("output", "shift_5 <= shift_4", "shift_5 <= shift_3", "shift of the next column used"),
    ("memory", "& ~(is_a | is_w | is_o)", "& ~(is_a | is_w)", "host and output use a bank together"),
    ("memory", "rdata[{h_bank_2, 6'd0}+:64]", "rdata[{a_bank_2, 6'd0}+:64]", "host reads from the activations' bank"),
    ("seq", "wrap     = (col_from == strip)", "wrap     = (col_from == strip + 6'd1)", "strips one pixel too wide"),
    ("seq", "yk[10] | (yk[9:0] > height)", "yk[10] | (yk[9:0] >= height)", "last image row treated as padding"),
    ("seq", "yk[10] | (yk[9:0] > height)", "(yk[9:0] > height)", "rows above the image are read"),
    ("seq", "wide & ~half_now & ~last_c", "wide & ~half_now", "odd channel count shifts the next weights"),
    ("seq", "step < {3'd0, sx}", "step <= {3'd0, sx}", "kernel moves one pixel too far"),
    ("seq", "y0       <= y0 + {9'd0, sy};", "y0       <= y0 + 11'd1;", "vertical stride ignored for the padding"),
    ("seq", "else if (w_keep) w_addr <= w_grp;", "else if (w_keep) w_addr <= w_base;", "shared weights restart at the first group"),
    ("seq", "mode4 ? &c[3:0] : &c[4:0]", "&c[4:0]", "4-bit mode: blocks twice as long"),
    ("seq", "grp_off <= last_grp ? 12'd0 : grp_off + a_grp;", "grp_off <= last_grp ? 12'd0 : a_grp;", "third group reads the second one's channels"),
    ("seq", "if (step == 5'd5) begin\n          step  <= 5'd0;\n          state <= last", "if (step == 5'd0) begin\n          step  <= 5'd0;\n          state <= last", "next layer starts before the outputs are written"),
    ("host", "(n != 3'd7 | h_gnt)", "1'b1", "a write is lost when its bank is busy"),
    ("host", "if (count == 16'd1) state <= OP;", "if (count == 16'd2) state <= OP;", "block writes stop one word early"),
    ("host", "if (!rst_n || start) flags", "if (!rst_n) flags", "error flags never clear"),
    ("host", "RUN: if (!busy) state <= OP;", "RUN: state <= OP;", "a start during a run gets lost"),
    ("top", "(a_live_3 | {8{first_3}})", "a_live_3", "a zero in the first beat keeps the old total"),
]


def try_mutant(m):
    name, old, new, what = m
    with tempfile.TemporaryDirectory() as tmp:
        copy = pathlib.Path(tmp) / "npu"
        shutil.copytree(NPU, copy, ignore=shutil.ignore_patterns("runs", "sim_build", "__pycache__", "results.xml"))
        path = copy / "rtl" / ("aigaio_npu.v" if name == "top" else f"aigaio_npu_{name}.v")
        text = path.read_text()
        assert text.count(old) == 1, f"{name}: {old!r} occurs {text.count(old)} times"
        path.write_text(text.replace(old, new))
        env = {**os.environ, "COCOTB_RANDOM_SEED": "1"}
        run = subprocess.run(["make", "SEEDS=60"], cwd=copy / "test", env=env, capture_output=True, text=True, timeout=600)
        log = run.stdout + run.stderr
        if "TESTS=" not in log:
            return name, what, "DOES NOT COMPILE"
        failed = [t for t in TESTS if f"test_npu.{t} failed" in log]
        return name, what, ("caught by " + ", ".join(failed)) if failed else "NOT CAUGHT"


if __name__ == "__main__":
    jobs = int(sys.argv[1]) if len(sys.argv) > 1 else os.cpu_count()
    if try_mutant(("pe", "endmodule", "endmodule ", "no bug"))[2] != "NOT CAUGHT":
        sys.exit("the tests fail without any planted bug")
    with ThreadPoolExecutor(jobs) as pool:
        results = []
        for r in pool.map(try_mutant, MUTANTS):
            print(f"{r[0]:9} {r[1]:55} {r[2]}", flush=True)
            results.append(r[2])
    caught = sum(r.startswith("caught") for r in results)
    print(f"{caught} of {len(results)} planted bugs caught")
    sys.exit(caught != len(results))
