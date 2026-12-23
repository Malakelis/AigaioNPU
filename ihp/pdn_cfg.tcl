# LibreLane's standard power grid, plus a link from the SRAM's Metal4 power
# straps up to the vertical grid layer (TopMetal1).
source $::env(SCRIPTS_DIR)/openroad/common/pdn_cfg.tcl

add_pdn_connect \
    -grid macro \
    -layers "Metal4 $::env(PDN_VERTICAL_LAYER)"
