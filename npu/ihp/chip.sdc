# Timing constraints of the chip. LibreLane's standard file knows only one clock.
# SPDX-License-Identifier: Apache-2.0
#
#   clk     the NPU's clock, CLOCK_PERIOD in config.yaml
#   io_clk  the host port's clock, 20 ns (50 MHz)
#
# Both are defined behind their input pads, where the clock trees start.
current_design $::env(DESIGN_NAME)
set_units -time ns

set clk_period $::env(CLOCK_PERIOD)
set io_period  20.0

create_clock [get_pins clk_pad/p2c]    -name clk    -period $clk_period
create_clock [get_pins io_clk_pad/p2c] -name io_clk -period $io_period

# The clocks are unrelated. The FIFOs between them only need that a Gray-coded count, and
# the data it announces, cross within one clock. This is stricter than cutting the paths,
# which would hide a slow bit.
set cross [expr min($clk_period, $io_period)]
set_max_delay -ignore_clock_latency $cross -from [get_clocks clk]    -to [get_clocks io_clk]
set_max_delay -ignore_clock_latency $cross -from [get_clocks io_clk] -to [get_clocks clk]
set_false_path -hold -from [get_clocks clk]    -to [get_clocks io_clk]
set_false_path -hold -from [get_clocks io_clk] -to [get_clocks clk]

# Host port. The host has IO_DELAY_CONSTRAINT percent of the period.
set io_delay [expr $io_period * $::env(IO_DELAY_CONSTRAINT) / 100.0]
set host_in  [get_ports {in_data_PAD[*] in_valid_PAD out_ready_PAD}]
set host_out [get_ports {out_data_PAD[*] out_valid_PAD in_ready_PAD}]
set_input_delay  -min 0         -clock io_clk $host_in
set_input_delay  -max $io_delay -clock io_clk $host_in
set_output_delay $io_delay      -clock io_clk $host_out

# The reset may come at any time, and busy is only a lamp
set_false_path -from [get_ports rst_n_PAD]
set_false_path -to   [get_ports busy_PAD]

set_load [expr $::env(OUTPUT_CAP_LOAD) / 1000.0] [all_outputs]

set_max_fanout $::env(MAX_FANOUT_CONSTRAINT) [current_design]
if { [info exists ::env(MAX_TRANSITION_CONSTRAINT)] } {
    set_max_transition $::env(MAX_TRANSITION_CONSTRAINT) [current_design]
}
if { [info exists ::env(MAX_CAPACITANCE_CONSTRAINT)] } {
    set_max_capacitance $::env(MAX_CAPACITANCE_CONSTRAINT) [current_design]
}

# Jitter eats into the clock period, but both sides of a hold check use the same clock edge,
# so hold needs less margin. The derating below comes on top of both.
set_clock_uncertainty -setup $::env(CLOCK_UNCERTAINTY_CONSTRAINT) [all_clocks]
set_clock_uncertainty -hold  0.1 [all_clocks]
set_clock_transition  $::env(CLOCK_TRANSITION_CONSTRAINT)  [all_clocks]
set_timing_derate -early [expr 1 - $::env(TIME_DERATING_CONSTRAINT) / 100.0]
set_timing_derate -late  [expr 1 + $::env(TIME_DERATING_CONSTRAINT) / 100.0]

if { [info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] && $::env(OPENLANE_SDC_IDEAL_CLOCKS) } {
    unset_propagated_clock [all_clocks]
} else {
    set_propagated_clock [all_clocks]
}
