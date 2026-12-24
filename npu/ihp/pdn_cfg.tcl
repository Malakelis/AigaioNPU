# LibreLane's standard power grid, plus a grid over the SRAMs: Metal5 stripes that link the
# SRAMs' Metal4 power straps to the chip's TopMetal1 stripes. After IHP's chip template.
# SPDX-License-Identifier: Apache-2.0
source [file join [file dirname [info script]] share_ties.tcl]

source $::env(SCRIPTS_DIR)/openroad/common/pdn_cfg.tcl

define_pdn_grid \
    -macro \
    -cells RM_IHPSG13_1P_1024x64_c2_bm_bist \
    -name sram \
    -starts_with POWER

add_pdn_stripe \
    -grid sram \
    -layer Metal5 \
    -width 2.81 \
    -pitch 11.24 \
    -offset 2.81 \
    -spacing 2.81 \
    -nets "VSS VDD" \
    -starts_with POWER

add_pdn_connect -grid sram -layers "Metal4 Metal5"
add_pdn_connect -grid sram -layers "Metal5 TopMetal1"
