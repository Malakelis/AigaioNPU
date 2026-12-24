# Share the tie cells. SPDX-License-Identifier: Apache-2.0
#
# IHP has no flip-flop without a reset, so synthesis ties the reset of every plain register
# high, each with a tie cell of its own: 5,000 cells, 4% of the logic. Here up to 16 registers
# of the same block share one. pdn_cfg.tcl runs this because it is the last script of ours
# before placement.
proc share_ties {master pin limit} {
    set count 0
    set removed 0
    array set keep {}
    array set load {}
    foreach inst [[ord::get_db_block] getInsts] {
        if { [[$inst getMaster] getName] ne $master } { continue }
        set net [[$inst findITerm $pin] getNet]
        if { $net eq "NULL" } { continue }
        set sinks {}
        set group ""
        foreach iterm [$net getITerms] {
            if { [$iterm isOutputSignal] } { continue }
            lappend sinks $iterm
            # The register's block, from the name of its output
            set q [[$iterm getInst] findITerm Q]
            if { $q ne "NULL" && [$q getNet] ne "NULL" } {
                regsub {\.[^.]*$} [[$q getNet] getName] {} group
            }
        }
        incr count
        if { $group eq "" } { continue }
        if { ![info exists keep($group)] || $load($group) + [llength $sinks] > $limit } {
            set keep($group) $net
            set load($group) [llength $sinks]
            continue
        }
        foreach iterm $sinks {
            $iterm disconnect
            $iterm connect $keep($group)
        }
        incr load($group) [llength $sinks]
        odb::dbInst_destroy $inst
        odb::dbNet_destroy $net
        incr removed
    }
    puts "\[INFO\] $master: $count tie cells, $removed removed by sharing"
}
share_ties sg13g2_tiehi L_HI 16
